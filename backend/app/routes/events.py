"""Job events (outbox) for the next agents: job.discovered, job.changed, source.sync.completed."""

from datetime import datetime, timedelta, timezone

import heapq
import re

from fastapi import APIRouter, Query

from app.mongo import router as storage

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
) -> dict:
    since = datetime.now(timezone.utc) - timedelta(hours=since_hours)
    match: dict = {"created_at": {"$gte": since}}
    if type:
        match["event_type"] = type
    if source:
        match["source"] = source
    if company:
        match["company"] = {"$regex": re.escape(company.strip()), "$options": "i"}
    if after_id is not None:
        match["_id"] = {"$gt": after_id}
    oldest_first = after_id is not None
    rows, counts = [], {}
    for col in storage.collections_for_read("job_events"):  # history: may be spread over both clusters
        rows.extend(col.find(match).sort("_id", 1 if oldest_first else -1).limit(limit))
        for r in col.aggregate([{"$match": {"created_at": {"$gte": since}}},
                                {"$group": {"_id": "$event_type", "n": {"$sum": 1}}}]):
            counts[r["_id"]] = counts.get(r["_id"], 0) + r["n"]
    pick = heapq.nsmallest if oldest_first else heapq.nlargest
    rows = pick(limit, rows, key=lambda e: e["_id"])
    return {
        "counts": {t: counts.get(t, 0) for t in TYPES},
        "events": [{
            "id": e.get("id", e["_id"]), "event_type": e.get("event_type"), "source": e.get("source"),
            "source_job_id": e.get("source_job_id"), "job_id": e.get("job_id"), "company": e.get("company"),
            "payload": e.get("payload"), "run_id": e.get("run_id"), "idempotency_key": e.get("idempotency_key"),
            "producer_version": e.get("producer_version"),
            "created_at": e["created_at"].isoformat() if e.get("created_at") else None,
        } for e in rows],
    }
