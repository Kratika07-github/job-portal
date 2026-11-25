"""Job events (outbox) for the next agents: job.discovered, job.changed, source.sync.completed."""

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import JobEvent

router = APIRouter(prefix="/v1/events", tags=["events"])
TYPES = ("job.discovered", "job.changed", "source.sync.completed")


@router.get("")
def list_events(
    type: str | None = Query(None, description="job.discovered | job.changed | source.sync.completed"),
    source: str | None = None,
    company: str | None = None,
    since_hours: int = Query(24, ge=1, le=24 * 30),
    after_id: int | None = Query(None, description="only events with a higher id (for readers that poll)"),
    limit: int = Query(100, ge=1, le=1000),
    db: Session = Depends(get_db),
) -> dict:
    since = datetime.now(timezone.utc) - timedelta(hours=since_hours)
    q = select(JobEvent).where(JobEvent.created_at >= since)
    if type:
        q = q.where(JobEvent.event_type == type)
    if source:
        q = q.where(JobEvent.source == source)
    if company:
        q = q.where(JobEvent.company.ilike(f"%{company.strip()}%"))
    if after_id is not None:
        q = q.where(JobEvent.id > after_id)
    rows = db.scalars(q.order_by(JobEvent.id.asc() if after_id is not None else JobEvent.id.desc()).limit(limit)).all()
    counts = dict(db.execute(select(JobEvent.event_type, func.count()).where(JobEvent.created_at >= since)
                             .group_by(JobEvent.event_type)).all())
    return {
        "counts": {t: counts.get(t, 0) for t in TYPES},
        "events": [{
            "id": e.id, "event_type": e.event_type, "source": e.source, "source_job_id": e.source_job_id,
            "job_id": e.job_id, "company": e.company, "payload": e.payload, "run_id": e.run_id,
            "idempotency_key": e.idempotency_key, "producer_version": e.producer_version,
            "created_at": e.created_at.isoformat() if e.created_at else None,
        } for e in rows],
    }
