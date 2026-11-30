"""
Agent 4 API (Project Trigger Detective). Every route needs sign-in (router dependency in main.py). Reads the demand
tables; only POST .../status writes (the trigger's status and one demand_trigger_history row).

    GET  /v1/opportunities                    ranked queue (filters: status, role_family, company, min_score,
                                              include_excluded; paged, at most 100 a page)
    GET  /v1/opportunities/{id}               one trigger: metrics, skills, signals (30 days), status history
    GET  /v1/opportunities/{id}/evidence      the openings behind it (job link while the job still exists)
    POST /v1/opportunities/{id}/status        {status, note}: buyer_qualification / nurture / rejected by any
                                              signed-in user, confirmed by an admin only (Kratika, 27 Nov)
    GET  /v1/demand/velocity                  daily series for one company_key + role_family (up to 180 days)
    GET  /v1/demand/stats                     coverage, ledger, snapshot days, triggers per status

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


def _summary(t: dict) -> dict:
    metrics = t.get("metrics") or {}
    return {
        "id": t["_id"], "company": t.get("company"), "company_key": t.get("company_key"),
        "role_family": t.get("role_family"), "target_id": t.get("target_id"), "demand_kind": t.get("demand_kind"),
        "status": t.get("status"), "score": t.get("score"), "score_max_now": 50.0, "h": t.get("h"), "f": t.get("f"),
        "c": t.get("c"), "p": t.get("p"), "r": t.get("r"), "f_provisional": t.get("f_provisional"),
        "signal_active": t.get("signal_active"), "low_history": bool(metrics.get("low_history")),
        # for the page (Kratika, 27 Nov): the first ~4 weeks show hiring volume, not acceleration
        "signal_kind": "volume" if metrics.get("low_history") else "acceleration",
        "signal_note": ("Hiring volume, not acceleration: the first ~4 weeks have no history to compare with"
                        if metrics.get("low_history") else None),
        "recent_openings": metrics.get("recent"), "velocity": metrics.get("velocity"),
        "excluded_reason": t.get("excluded_reason"), "why": t.get("why"), "next_action": t.get("next_action"),
        "first_detected_at": _iso(t.get("first_detected_at")), "last_scored_at": _iso(t.get("last_scored_at")),
        "status_changed_at": _iso(t.get("status_changed_at")),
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
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
) -> dict:
    flt: dict = {"status": status} if status else {"status": {"$in": list(settings.OPEN_STATUSES)}}
    if role_family:
        flt["role_family"] = role_family
    if company:
        flt["company"] = {"$regex": re.escape(company.strip()), "$options": "i"}
    if min_score:
        flt["score"] = {"$gte": min_score}
    if not include_excluded:
        flt["excluded_reason"] = None
    col = _db()["demand_triggers"]
    total = col.count_documents(flt)
    rows = col.find(flt).sort([("score", -1), ("_id", 1)]).skip((page - 1) * page_size).limit(page_size)
    return {"items": [_summary(t) for t in rows], "total": total, "page": page, "page_size": page_size,
            "pages": (total + page_size - 1) // page_size}


@router.get("/v1/opportunities/{trigger_id}")
def get_opportunity(trigger_id: int) -> dict:
    from app.mongo import router as storage

    t = _get(trigger_id)
    since = datetime.now(timezone.utc).date() - timedelta(days=30)
    signals = [s for col in storage.collections_for_read("demand_signals")
               for s in col.find({"company_key": t["company_key"], "role_family": t["role_family"],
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
            "title": live[0].get("title") if live else None,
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
