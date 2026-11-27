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

main.py needs one line:  app.include_router(opportunities.router, dependencies=signed_in)
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import auth
from app.db import get_db
from app.demand import settings, store
from app.demand.store import DemandCompany, DemandSignal, DemandSnapshot, DemandTrigger, DemandTriggerHistory, OpeningLedger
from app.models import Job, User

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


def _summary(t: DemandTrigger) -> dict:
    metrics = t.metrics or {}
    return {
        "id": t.id, "company": t.company, "company_key": t.company_key, "role_family": t.role_family,
        "target_id": t.target_id, "demand_kind": t.demand_kind, "status": t.status, "score": t.score,
        "score_max_now": 50.0, "h": t.h, "f": t.f, "c": t.c, "p": t.p, "r": t.r, "f_provisional": t.f_provisional,
        "signal_active": t.signal_active, "low_history": bool(metrics.get("low_history")),
        # for the page (Kratika, 27 Nov): the first ~4 weeks show hiring volume, not acceleration
        "signal_kind": "volume" if metrics.get("low_history") else "acceleration",
        "signal_note": ("Hiring volume, not acceleration: the first ~4 weeks have no history to compare with"
                        if metrics.get("low_history") else None),
        "recent_openings": metrics.get("recent"), "velocity": metrics.get("velocity"),
        "excluded_reason": t.excluded_reason, "why": t.why, "next_action": t.next_action,
        "first_detected_at": _iso(t.first_detected_at), "last_scored_at": _iso(t.last_scored_at),
        "status_changed_at": _iso(t.status_changed_at),
    }


def _get(db: Session, trigger_id: int) -> DemandTrigger:
    t = db.get(DemandTrigger, trigger_id)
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
    db: Session = Depends(get_db),
) -> dict:
    q = select(DemandTrigger)
    q = q.where(DemandTrigger.status == status) if status else q.where(DemandTrigger.status.in_(settings.OPEN_STATUSES))
    if role_family:
        q = q.where(DemandTrigger.role_family == role_family)
    if company:
        q = q.where(DemandTrigger.company.ilike(f"%{company.strip()}%"))
    if min_score:
        q = q.where(DemandTrigger.score >= min_score)
    if not include_excluded:
        q = q.where(DemandTrigger.excluded_reason.is_(None))
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    rows = db.scalars(q.order_by(DemandTrigger.score.desc(), DemandTrigger.id)
                      .offset((page - 1) * page_size).limit(page_size)).all()
    return {"items": [_summary(t) for t in rows], "total": total, "page": page, "page_size": page_size,
            "pages": (total + page_size - 1) // page_size}


@router.get("/v1/opportunities/{trigger_id}")
def get_opportunity(trigger_id: int, db: Session = Depends(get_db)) -> dict:
    t = _get(db, trigger_id)
    since = datetime.now(timezone.utc).date() - timedelta(days=30)
    signals = db.scalars(select(DemandSignal).where(DemandSignal.company_key == t.company_key,
                                                    DemandSignal.role_family == t.role_family,
                                                    DemandSignal.observed_on >= since)
                         .order_by(DemandSignal.observed_on)).all()
    history = db.scalars(select(DemandTriggerHistory).where(DemandTriggerHistory.trigger_id == t.id)
                         .order_by(DemandTriggerHistory.id)).all()
    company = db.get(DemandCompany, t.company_key)
    return {
        **_summary(t),
        "metrics": t.metrics, "skills": t.skills or [], "signal_types": t.signal_types or [],
        "history_start": _iso(company.history_start) if company else None,
        "company_type": company.company_type if company else None,
        "signals": [{"type": s.signal_type, "observed_on": _iso(s.observed_on), "metrics": s.metrics,
                     "credibility": s.credibility, "freshness": s.freshness} for s in signals],
        "status_history": [{"from": h.from_status, "to": h.to_status, "by_user": h.by_user, "at": _iso(h.at),
                            "note": h.note} for h in history],
    }


@router.get("/v1/opportunities/{trigger_id}/evidence")
def opportunity_evidence(trigger_id: int, db: Session = Depends(get_db)) -> dict:
    t = _get(db, trigger_id)
    since = datetime.now(timezone.utc).date() - timedelta(days=settings.RECENT_DAYS - 1)
    rows = db.scalars(select(OpeningLedger).where(OpeningLedger.company_key == t.company_key,
                                                  OpeningLedger.role_family == t.role_family,
                                                  OpeningLedger.first_seen_on >= since)
                      .order_by(OpeningLedger.first_seen_on.desc(), OpeningLedger.id).limit(100)).all()
    ids = sorted({j for r in rows for j in (r.job_ids or [])})
    jobs = {j.id: j for j in db.scalars(select(Job).where(Job.id.in_(ids or [0])))}
    openings = []
    for r in rows:
        live = [jobs[j] for j in (r.job_ids or []) if j in jobs]
        openings.append({
            "cluster_key": r.cluster_key, "first_seen_on": _iso(r.first_seen_on), "last_seen_on": _iso(r.last_seen_on),
            "posting_count": r.posting_count, "positions_explicit": r.positions_explicit,
            "sources": (r.sources or "").split(",") if r.sources else [], "offshore_class": r.offshore_class,
            "title": live[0].title if live else None,
            "jobs": [{"id": j.id, "title": j.title, "source": j.source, "url": j.job_url or j.apply_url} for j in live],
        })
    return {"id": t.id, "company": t.company, "role_family": t.role_family, "since": _iso(since),
            "openings": openings}


@router.post("/v1/opportunities/{trigger_id}/status")
def change_status(trigger_id: int, body: StatusChange, user: User = Depends(auth.require_user),
                  db: Session = Depends(get_db)) -> dict:
    t = _get(db, trigger_id)
    if body.status in ADMIN_ONLY and not user.is_admin:
        raise HTTPException(status_code=403, detail="Only an admin can confirm an opportunity")
    if body.status not in TRANSITIONS.get(t.status, set()):
        raise HTTPException(status_code=409, detail=f"Cannot move from {t.status} to {body.status}")
    now = datetime.now(timezone.utc)
    db.add(DemandTriggerHistory(trigger_id=t.id, from_status=t.status, to_status=body.status, by_user=user.id,
                                at=now, note=(body.note or "").strip() or None))
    t.status, t.status_changed_at, t.status_changed_by = body.status, now, user.id
    db.commit()
    return _summary(t)


@router.get("/v1/demand/velocity")
def demand_velocity(company_key: str = Query(min_length=1, max_length=200),
                    role_family: str = Query(min_length=1, max_length=40),
                    days: int = Query(default=90, ge=7, le=180),
                    db: Session = Depends(get_db)) -> dict:
    today = datetime.now(timezone.utc).date()
    lo = today - timedelta(days=days - 1)
    rows = {r.day: r for r in db.scalars(select(DemandSnapshot).where(DemandSnapshot.company_key == company_key,
                                                                      DemandSnapshot.role_family == role_family,
                                                                      DemandSnapshot.day >= lo))}
    company = db.get(DemandCompany, company_key)
    series = []
    for i in range(days):  # missing days are zero (only non-zero rows are stored)
        day = lo + timedelta(days=i)
        r = rows.get(day)
        series.append({"day": day.isoformat(), "new_openings": r.new_openings if r else 0,
                       "open_openings": r.open_openings if r else 0, "postings": r.postings if r else 0})
    return {"company_key": company_key, "role_family": role_family, "days": days,
            "history_start": _iso(company.history_start) if company else None, "series": series}


@router.get("/v1/demand/stats")
def demand_stats(db: Session = Depends(get_db)) -> dict:
    by_status = dict(db.execute(select(DemandTrigger.status, func.count()).group_by(DemandTrigger.status)).all())
    last_signal = db.scalar(select(func.max(DemandSignal.observed_on)))
    excluded = db.scalar(select(func.count()).select_from(DemandTrigger)
                         .where(DemandTrigger.excluded_reason.is_not(None))) or 0
    return {**store.stats(db), "triggers_by_status": {s: by_status.get(s, 0) for s in settings.STATUSES},
            "triggers_excluded": excluded, "last_signal_day": _iso(last_signal)}
