"""
Agent 4 API (Project Trigger Detective). Every route needs sign-in (router dependency in main.py). Reads the demand
tables; only POST .../status writes (the trigger's status and one demand_trigger_history row).

    GET  /v1/opportunities                    ranked queue (filters: status, role_family, company, min_score,
                                              include_excluded, sales_stage, relationship = any | past_client;
                                              Command Center: client_type, trigger, source, fresh_days, offshore,
                                              min_openings, owner, country; paged, at most 100 a page)
    GET  /v1/opportunities/owners             account owners of open opportunities (id, name) for the filter
    GET  /v1/opportunities/{id}               one trigger: metrics, skills, signals (30 days), status history
    GET  /v1/opportunities/{id}/evidence      the openings behind it (job link while the job still exists, else the
                                              original posting url stored in the ledger)
    POST /v1/opportunities/{id}/status        {status, note}: buyer_qualification / nurture / rejected by any
                                              signed-in user, confirmed by an admin only (Kratika, 27 Nov)
    GET  /v1/demand/velocity                  daily series for one company_key + role_family (up to 180 days)
    GET  /v1/demand/stats                     coverage, ledger, snapshot days, triggers per status
    GET  /v1/demand/tuning                    admins: the latest weekly tuning report (app/demand/tuning.py)

Sales outcomes (app/demand/outcomes.py; append-only, no edit / delete):
    GET  /v1/opportunities/{id}/outcomes      the sales steps of one opportunity, oldest first
    POST /v1/opportunities/{id}/outcomes      add a step to it (any signed-in user); may return suggest_status
    POST /v1/outcomes                         add a step for a company without a trigger (company_key or job_ids)
    GET  /v1/outcomes?company_key=...         the steps of one company
    GET  /v1/outcomes/summary                 counts per stage, skill area, month; lost reasons
    GET  /v1/outcomes/export.csv              every step as CSV (admin only)
    GET  /v1/opportunities/{id}/contacts      people at the company (vendor_contacts), best first: the page's picker

Stored in MongoDB (app/demand/store.py).
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app import auth
from app.demand import settings, store
from app.demand.store import D, day_of

router = APIRouter(tags=["demand"])

# Status steps a person may take (Agent 4 itself only creates "detected" and moves it to "prioritized")
TRANSITIONS: dict[str, set[str]] = {
    "detected": {"buyer_qualification", "rejected"},
    "corroborated": {"buyer_qualification", "rejected"},
    "prioritized": {"buyer_qualification", "rejected"},
    "buyer_qualification": {"confirmed", "rejected", "nurture"},
    "nurture": {"buyer_qualification", "rejected"},
    "confirmed": set(),
    "rejected": set(),
}
ADMIN_ONLY = {"confirmed"}


class StatusChange(BaseModel):
    status: Literal["buyer_qualification", "nurture", "rejected", "confirmed"]
    note: str | None = Field(default=None, max_length=2000)


def _iso(value) -> str | None:
    return value.isoformat() if value is not None else None


def _db():
    from app.mongo.client import main_db

    return main_db()


def _score_max() -> float:
    from app.demand import project

    return 100.0 if project.news_enabled() else settings.SCORE_MAX_NOW


def _summary(t: dict) -> dict:
    metrics = t.get("metrics") or {}
    return {
        "id": t["_id"], "company": t.get("company"), "company_key": t.get("company_key"),
        "role_family": t.get("role_family"), "target_id": t.get("target_id"), "demand_kind": t.get("demand_kind"),
        "status": t.get("status"), "score": t.get("score"), "score_max_now": _score_max(), "h": t.get("h"), "f": t.get("f"),
        "c": t.get("c"), "p": t.get("p"), "r": t.get("r"), "f_provisional": t.get("f_provisional"),
        "signal_active": t.get("signal_active"), "low_history": bool(metrics.get("low_history")),
        # for the page (Kratika, 27 Nov): the first ~4 weeks show hiring volume, not acceleration
        "signal_kind": "volume" if metrics.get("low_history") else "acceleration",
        "signal_note": ("Hiring volume, not acceleration: the first ~4 weeks have no history to compare with"
                        if metrics.get("low_history") else None),
        "recent_openings": metrics.get("recent"), "velocity": metrics.get("velocity"),
        # relationship (R) and Trigger E (app/demand/relationship.py, 2 Dec)
        "signal_types": t.get("signal_types") or ["hiring_velocity"],
        "past_client": "demand_recurrence" in (t.get("signal_types") or []),
        "relationship": metrics.get("relationship"), "account_owner": metrics.get("account_owner"),
        "project": metrics.get("project"), "corroborated": bool(t.get("corroborated")),
        "recurrence": metrics.get("recurrence") or [],
        "excluded_reason": t.get("excluded_reason"), "why": t.get("why"), "next_action": t.get("next_action"),
        "first_detected_at": _iso(t.get("first_detected_at")), "last_scored_at": _iso(t.get("last_scored_at")),
        "status_changed_at": _iso(t.get("status_changed_at")),
        # sales outcomes (app/demand/outcomes.py): the furthest step of the current sales track
        "outcome_stage": t.get("outcome_stage"), "outcome_at": _iso(day_of(t.get("outcome_at"))),
    }


def _get(trigger_id: int) -> dict:
    t = _db()["demand_triggers"].find_one({"_id": trigger_id})
    if t is None:
        raise HTTPException(status_code=404, detail="Opportunity not found")
    return t


@router.get("/v1/opportunities")
def list_opportunities(
    status: Literal["detected", "corroborated", "prioritized", "buyer_qualification", "confirmed", "rejected",
                    "nurture"] | None = Query(default=None, description="default: all open statuses"),
    role_family: str | None = Query(default=None, max_length=40),
    company: str | None = Query(default=None, max_length=200, description="part of the company name"),
    min_score: float = Query(default=0.0, ge=0, le=100),
    include_excluded: bool = False,
    sales_stage: Literal["none", "in_progress", "placed", "lost"] | None = Query(
        default=None, description="none = not contacted yet; in_progress = contacted, not placed or lost"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    relationship: Literal["any", "past_client"] | None = None,  # any = R > 0; past_client = Trigger E
    # Command Center filters (plan section 9, 2 Dec); plain defaults so the function can be called directly
    client_type: Literal["own", "client_demand"] | None = None,  # client_demand = a staffing firm's clients
    trigger: Literal["hiring_velocity", "demand_recurrence"] | None = None,
    source: str | None = Query(default=None, max_length=40, pattern=r"^[a-z0-9_]+$"),
    fresh_days: int | None = Query(default=None, ge=1, le=90, description="newest opening at most N days old"),
    offshore: Literal["fits", "eligible"] | None = None,  # fits = an Eligible or Likely recent opening
    min_openings: int | None = Query(default=None, ge=1, le=500, description="new openings in 14 days"),
    owner: int | None = None,  # account owner: who logged the newest sales step / requirement
    country: str | None = Query(default=None, max_length=80, description="the company hires in this country"),
) -> dict:
    flt: dict = {"status": status} if status else {"status": {"$in": list(settings.OPEN_STATUSES)}}
    flt.update(_command_filters(client_type, trigger, source, fresh_days, offshore, min_openings, owner, country,
                                role_family))
    if relationship == "any":
        flt["r"] = {"$gt": 0}
    elif relationship == "past_client":
        flt["signal_types"] = "demand_recurrence"
    if role_family:
        flt["role_family"] = role_family
    if company:
        flt["company"] = {"$regex": re.escape(company.strip()), "$options": "i"}
    if min_score:
        flt["score"] = {"$gte": min_score}
    if not include_excluded:
        flt["excluded_reason"] = None
    if sales_stage == "none":
        flt["outcome_stage"] = None
    elif sales_stage == "in_progress":
        flt["outcome_stage"] = {"$nin": [None, "placed", "lost"]}
    elif sales_stage:
        flt["outcome_stage"] = sales_stage
    col = _db()["demand_triggers"]
    total = col.count_documents(flt)
    rows = col.find(flt).sort([("score", -1), ("_id", 1)]).skip((page - 1) * page_size).limit(page_size)
    return {"items": [_summary(t) for t in rows], "total": total, "page": page, "page_size": page_size,
            "pages": (total + page_size - 1) // page_size}


def _command_filters(client_type, trigger, source, fresh_days, offshore, min_openings, owner, country,
                     role_family) -> dict:
    """Mongo conditions for the Command Center filters (None / unset = no condition)."""
    def given(v):  # called directly (tests) a FastAPI Query default is an object, not a value
        return None if v is None or type(v).__name__ in ("Query", "FieldInfo") else v

    client_type, trigger, source, fresh_days = map(given, (client_type, trigger, source, fresh_days))
    offshore, min_openings, owner, country = map(given, (offshore, min_openings, owner, country))
    flt: dict = {}
    if client_type:
        flt["demand_kind"] = client_type
    if trigger:
        flt["signal_types"] = trigger
    if source:
        flt["metrics.sources"] = source
    if fresh_days:
        since = datetime.now(timezone.utc).date() - timedelta(days=fresh_days - 1)
        flt["metrics.newest_on"] = {"$gte": since.isoformat()}  # stored as YYYY-MM-DD: text order is date order
    if offshore == "fits":
        flt["$or"] = [{"metrics.classes.Eligible": {"$gt": 0}}, {"metrics.classes.Likely": {"$gt": 0}}]
    elif offshore == "eligible":
        flt["metrics.classes.Eligible"] = {"$gt": 0}
    if min_openings:
        flt["metrics.recent"] = {"$gte": min_openings}
    if owner is not None:
        flt["metrics.account_owner"] = owner
    if country:  # companies with an opening in that country (in the skill area when one is chosen), 90 days
        lf: dict = {"country": country}
        if given(role_family):
            lf["role_family"] = role_family
        flt["company_key"] = {"$in": sorted(_db()["opening_ledger"].distinct("company_key", lf))}
    return flt


@router.get("/v1/opportunities/owners")
def opportunity_owners() -> list[dict]:
    """Account owners of open opportunities (for the filter): id and name, most opportunities first."""
    col = _db()["demand_triggers"]
    counts: dict[int, int] = {}
    for t in col.find({"status": {"$in": list(settings.OPEN_STATUSES)}, "metrics.account_owner": {"$ne": None}},
                      {"metrics.account_owner": 1}):
        uid = (t.get("metrics") or {}).get("account_owner")
        if uid is not None:
            counts[uid] = counts.get(uid, 0) + 1
    users = {u["_id"]: u for u in _db()["users"].find({"_id": {"$in": list(counts)}}, {"name": 1, "email": 1})}
    return [{"id": uid, "name": (users.get(uid) or {}).get("name") or ((users.get(uid) or {}).get("email") or
                                                                        f"user {uid}").split("@")[0],
             "opportunities": n} for uid, n in sorted(counts.items(), key=lambda kv: -kv[1])]


@router.get("/v1/opportunities/{trigger_id}")
def get_opportunity(trigger_id: int) -> dict:
    from app.mongo import router as storage

    t = _get(trigger_id)
    since = datetime.now(timezone.utc).date() - timedelta(days=30)
    signals = [s for col in storage.collections_for_read("demand_signals")
               # company-wide signals (news: role_family None) corroborate every trigger of the company
               for s in col.find({"company_key": t["company_key"], "role_family": {"$in": [t["role_family"], None]},
                                  "observed_on": {"$gte": D(since)}})]
    signals.sort(key=lambda s: s["observed_on"])
    history = store.trigger_history(t["_id"])
    company = _db()["demand_companies"].find_one({"_id": t["company_key"]})
    return {
        **_summary(t),
        "metrics": t.get("metrics"), "skills": t.get("skills") or [], "signal_types": t.get("signal_types") or [],
        "history_start": _iso(day_of(company.get("history_start"))) if company else None,
        "company_type": company.get("company_type") if company else None,
        "signals": [{"type": s.get("signal_type"), "observed_on": _iso(day_of(s.get("observed_on"))),
                     "source": s.get("source"), "evidence": s.get("evidence"),
                     "metrics": s.get("metrics"), "credibility": s.get("credibility"), "freshness": s.get("freshness")}
                    for s in signals],
        "status_history": [{"from": h.get("from_status"), "to": h.get("to_status"), "by_user": h.get("by_user"),
                            "at": _iso(h.get("at")), "note": h.get("note")} for h in history],
    }


@router.get("/v1/opportunities/{trigger_id}/evidence")
def opportunity_evidence(trigger_id: int) -> dict:
    t = _get(trigger_id)
    mdb = _db()
    since = datetime.now(timezone.utc).date() - timedelta(days=settings.RECENT_DAYS - 1)
    rows = list(mdb["opening_ledger"].find({"company_key": t["company_key"], "role_family": t["role_family"],
                                            "first_seen_on": {"$gte": D(since)}})
                .sort([("first_seen_on", -1), ("_id", 1)]).limit(100))
    ids = sorted({j for r in rows for j in (r.get("job_ids") or [])})
    jobs = {j["_id"]: j for j in mdb["jobs"].find({"_id": {"$in": ids}},
                                                  {"title": 1, "source": 1, "job_url": 1, "apply_url": 1})}
    openings = []
    for r in rows:
        live = [jobs[j] for j in (r.get("job_ids") or []) if j in jobs]
        openings.append({
            "cluster_key": r["cluster_key"], "first_seen_on": _iso(day_of(r.get("first_seen_on"))),
            "last_seen_on": _iso(day_of(r.get("last_seen_on"))), "posting_count": r.get("posting_count"),
            "positions_explicit": r.get("positions_explicit"),
            "sources": r["sources"].split(",") if r.get("sources") else [], "offshore_class": r.get("offshore_class"),
            "title": (live[0].get("title") if live else None) or r.get("title"),
            # original posting: still opens after the cleanup removed the job here (rows recorded since 1 Dec)
            "url": r.get("url"),
            "jobs": [{"id": j["_id"], "title": j.get("title"), "source": j.get("source"),
                      "url": j.get("job_url") or j.get("apply_url")} for j in live],
        })
    return {"id": t["_id"], "company": t.get("company"), "role_family": t.get("role_family"), "since": _iso(since),
            "openings": openings}


@router.post("/v1/opportunities/{trigger_id}/status")
def change_status(trigger_id: int, body: StatusChange, user=Depends(auth.require_user)) -> dict:
    t = _get(trigger_id)
    if body.status in ADMIN_ONLY and not user.is_admin:
        raise HTTPException(status_code=403, detail="Only an admin can confirm an opportunity")
    if body.status not in TRANSITIONS.get(t["status"], set()):
        raise HTTPException(status_code=409, detail=f"Cannot move from {t['status']} to {body.status}")
    now = datetime.now(timezone.utc)
    # only if nobody moved it meanwhile (same status as read above)
    res = _db()["demand_triggers"].update_one({"_id": t["_id"], "status": t["status"]},
                                              {"$set": {"status": body.status, "status_changed_at": now,
                                                        "status_changed_by": user.id}})
    if res.modified_count != 1:
        raise HTTPException(status_code=409, detail="The status was changed a moment ago: reload and try again")
    store._history(t["_id"], t["status"], body.status, user.id, now, (body.note or "").strip() or None)
    from app import audit

    audit.record("opportunity.status", user, "opportunity", t["_id"], changes={"status": [t["status"], body.status]},
                 note=(body.note or "").strip() or f"{t.get('company')} · {t.get('role_family')}")
    return _summary(_get(trigger_id))


@router.get("/v1/demand/velocity")
def demand_velocity(company_key: str = Query(min_length=1, max_length=200),
                    role_family: str = Query(min_length=1, max_length=40),
                    days: int = Query(default=90, ge=7, le=180)) -> dict:
    today = datetime.now(timezone.utc).date()
    lo = today - timedelta(days=days - 1)
    mdb = _db()
    rows = {day_of(r["day"]): r for r in mdb["demand_snapshots"].find(
        {"company_key": company_key, "role_family": role_family, "day": {"$gte": D(lo)}})}
    company = mdb["demand_companies"].find_one({"_id": company_key})
    series = []
    for i in range(days):  # missing days are zero (only non-zero rows are stored)
        day = lo + timedelta(days=i)
        r = rows.get(day) or {}
        series.append({"day": day.isoformat(), "new_openings": r.get("new_openings", 0),
                       "open_openings": r.get("open_openings", 0), "postings": r.get("postings", 0)})
    return {"company_key": company_key, "role_family": role_family, "days": days,
            "history_start": _iso(day_of(company.get("history_start"))) if company else None, "series": series}


@router.get("/v1/demand/tuning")
def demand_tuning(user=Depends(auth.require_admin)) -> dict:
    from app.demand import tuning

    return tuning.public(tuning.latest())


@router.get("/v1/demand/stats")
def demand_stats() -> dict:
    from app.mongo import router as storage

    col = _db()["demand_triggers"]
    by_status = {r["_id"]: r["n"] for r in col.aggregate([{"$group": {"_id": "$status", "n": {"$sum": 1}}}])}
    last = [s["observed_on"] for c in storage.collections_for_read("demand_signals")
            for s in c.find({}, {"observed_on": 1}).sort("observed_on", -1).limit(1)]
    return {**store.stats(), "triggers_by_status": {s: by_status.get(s, 0) for s in settings.STATUSES},
            "triggers_excluded": col.count_documents({"excluded_reason": {"$ne": None}}),
            "last_signal_day": _iso(day_of(max(last))) if last else None}


# ---------------------------------------------------------------- sales outcomes (design doc, 1 Dec)


class OutcomeRate(BaseModel):
    amount: float
    currency: str = Field(min_length=3, max_length=3)
    unit: Literal["hour", "day", "week", "month", "year"]


class OutcomeIn(BaseModel):
    stage: Literal["contacted", "reply", "meeting", "submitted", "interview", "offer", "placed", "lost"]
    happened_on: str | None = Field(default=None, description="YYYY-MM-DD, default today, never in the future")
    channel: Literal["email", "linkedin", "phone", "vendor_portal", "referral", "other"] | None = None
    contact_id: int | None = None
    requirement_id: int | None = None  # a step on a buyer-confirmed requirement (app/demand/requirements.py)
    job_ids: list[int] | None = Field(default=None, max_length=50)
    candidates: int | None = Field(default=None, ge=0, le=1000)
    rate: OutcomeRate | None = None
    lost_reason: Literal["no_reply", "no_offshore", "rate", "filled_elsewhere", "on_hold", "not_a_fit",
                         "no_candidate", "other"] | None = None
    note: str | None = Field(default=None, max_length=2000)


class CompanyOutcomeIn(OutcomeIn):
    company_key: str | None = Field(default=None, max_length=200)
    company: str | None = Field(default=None, max_length=200)


def _add_outcome(values: dict, user) -> dict:
    from app.demand import outcomes

    try:
        out = outcomes.add(values, user.id)
    except outcomes.OutcomeError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    from app import audit

    audit.record("sales_step.added", user, "sales_step", out["id"],
                 changes={k: [None, out.get(k)] for k in ("stage", "company", "trigger_id", "requirement_id")
                          if out.get(k) is not None}, note=out.get("note"))
    return out


@router.get("/v1/opportunities/{trigger_id}/outcomes")
def opportunity_outcomes(trigger_id: int) -> dict:
    from app.demand import outcomes

    t = _get(trigger_id)
    return {"id": t["_id"], "outcome_stage": t.get("outcome_stage"), "items": outcomes.for_trigger(t["_id"])}


@router.post("/v1/opportunities/{trigger_id}/outcomes")
def add_opportunity_outcome(trigger_id: int, body: OutcomeIn, user=Depends(auth.require_user)) -> dict:
    _get(trigger_id)
    return _add_outcome({**body.model_dump(exclude_none=True),
                         "rate": body.rate.model_dump() if body.rate else None, "trigger_id": trigger_id}, user)


@router.post("/v1/outcomes")
def add_company_outcome(body: CompanyOutcomeIn, user=Depends(auth.require_user)) -> dict:
    return _add_outcome({**body.model_dump(exclude_none=True), "rate": body.rate.model_dump() if body.rate else None},
                        user)


@router.get("/v1/outcomes")
def company_outcomes(company_key: str = Query(min_length=1, max_length=200)) -> dict:
    from app.demand import outcomes

    return {"company_key": company_key, "items": outcomes.for_company(company_key)}


@router.get("/v1/outcomes/summary")
def outcomes_summary() -> dict:
    from app.demand import outcomes

    return outcomes.summary()


@router.get("/v1/outcomes/export.csv")
def outcomes_export(user=Depends(auth.require_admin)):
    import csv
    import io

    from fastapi.responses import Response

    from app.demand import outcomes

    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(outcomes.EXPORT_COLUMNS))
    w.writeheader()
    for row in outcomes.export_rows():
        w.writerow(row)
    return Response(content="\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=opportunity_outcomes.csv"})


@router.get("/v1/opportunities/{trigger_id}/contacts")
def opportunity_contacts(trigger_id: int) -> list:
    """The company's people from the contact sheet (same matching and order as a job's "Contact vendor" button)."""
    from app.routes.contacts import _as_dict, _with_kind
    from app.targets.contacts import rank, vendor_keys_for_company

    t = _get(trigger_id)
    keys, target_ids = vendor_keys_for_company(None, t.get("company"))
    conds = [{"vendor_key": {"$in": sorted(keys)}}] if keys else []
    if target_ids or t.get("target_id"):
        conds.append({"target_id": {"$in": sorted(target_ids | ({t["target_id"]} if t.get("target_id") else set()))}})
    if not conds:
        return []
    rows = list(_db()["vendor_contacts"].find({"$or": conds}))
    return _with_kind(rank([_as_dict(r) for r in rows], role_family=t.get("role_family")), rows) if rows else []

