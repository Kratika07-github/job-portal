"""
Job events (outbox) written by the fetch, for the next agents (Job Intelligence, Offshore Feasibility):

  job.discovered         a job stored for the first time        payload: title, location, workplace, posted, url
  job.changed            a stored job came back different        payload: {"field": [before, after], ...}
  source.sync.completed  a fetch run finished                    payload: status, fetched, new, updated, changed

job.changed compares the fields below; the description is compared by a hash of its words (the text itself
is not copied into the event). A field that comes back empty is not counted as a change: that is usually a
page read without it, not a real edit. Only jobs the source sends again can change: Greenhouse, Lever, Ashby,
the feeds and the job boards resend every job; Workday, SmartRecruiters and the careers sites read only new
jobs, so changes to their stored jobs are not seen.

Every event has an idempotency key (writing it twice is a no-op), the fetch run as correlation ID,
the producer version and a timestamp. Events are kept EVENTS_KEEP_DAYS days (default 14).

  python -m app.ingest.events                     # counts per type and source, last 24 hours
  python -m app.ingest.events --type job.changed --limit 20
"""

from __future__ import annotations

import argparse
import hashlib
import re
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models import Job, JobEvent

PRODUCER = "market_radar/1.0"
TRACKED = ("title", "company", "location_raw", "countries_allowed", "workplace_type", "employment_type",
           "salary_min", "salary_max", "currency", "salary_period", "posted_at", "description")


def text_hash(text: str | None) -> str | None:
    words = re.sub(r"\s+", " ", (text or "")).strip().lower()
    return hashlib.sha1(words.encode("utf-8")).hexdigest()[:16] if words else None


def _comparable(field: str, value):
    if value is None:
        return None
    if field == "description":
        return text_hash(value)
    if field in ("salary_min", "salary_max"):
        try:
            return round(float(value), 2)
        except (TypeError, ValueError):
            return None
    if field == "posted_at":
        return value.astimezone(timezone.utc).replace(microsecond=0) if isinstance(value, datetime) else None
    text = re.sub(r"\s+", " ", str(value)).strip()
    return text or None


def snapshot(db: Session, source: str, ids: list[str]) -> dict[str, dict]:
    """source_job_id -> comparable values of the stored job, for the IDs that are stored already."""
    cols = [getattr(Job, f) for f in TRACKED]
    out: dict[str, dict] = {}
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        for row in db.execute(select(Job.source_job_id, *cols).where(Job.source == source,
                                                                     Job.source_job_id.in_(chunk))).all():
            out[row[0]] = {f: _comparable(f, v) for f, v in zip(TRACKED, row[1:])}
    return out


def changes(before: dict, row: dict) -> dict[str, list]:
    """{"field": [before, after]} for the tracked fields that changed (empty new values are ignored)."""
    out: dict[str, list] = {}
    for f in TRACKED:
        new = _comparable(f, row.get(f))
        if new is None or new == before.get(f):
            continue
        old = before.get(f)
        if f == "description":
            out[f] = ["changed", "changed"] if old else [None, "added"]
        elif f == "posted_at":
            if old is not None and abs((new - old).total_seconds()) <= 36 * 3600:
                continue  # "posted 2 days ago" style dates move by up to a day between runs: not a repost
            out[f] = [old.isoformat() if old else None, new.isoformat()]
        else:
            out[f] = [old, new]
    return out


def _iso(value) -> str | None:
    return value.isoformat() if isinstance(value, datetime) else None


def discovered(source: str, row: dict, run_id: int | None) -> dict:
    sid = row["source_job_id"]
    return {
        "event_type": "job.discovered", "source": source, "source_job_id": sid, "company": row.get("company"),
        "payload": {"title": row.get("title"), "location": row.get("location_raw"),
                    "workplace_type": row.get("workplace_type"), "employment_type": row.get("employment_type"),
                    "posted_at": _iso(row.get("posted_at")), "job_url": row.get("job_url")},
        "run_id": run_id, "idempotency_key": f"job.discovered:{source}:{sid}"[:300],
    }


def changed(source: str, row: dict, diff: dict, run_id: int | None) -> dict:
    sid = row["source_job_id"]
    digest = hashlib.sha1(repr(sorted((k, str(v[1])) for k, v in diff.items())).encode()).hexdigest()[:12]
    return {
        "event_type": "job.changed", "source": source, "source_job_id": sid, "company": row.get("company"),
        "payload": {"title": row.get("title"), "changes": diff},
        "run_id": run_id, "idempotency_key": f"job.changed:{source}:{sid}:{digest}"[:300],
    }


def sync_completed(source: str, run) -> dict:
    return {
        "event_type": "source.sync.completed", "source": source, "source_job_id": None, "company": None,
        "payload": {"status": run.status, "fetched": run.jobs_fetched, "new": run.jobs_new,
                    "updated": run.jobs_updated, "changed": getattr(run, "_changed", 0),
                    "error": run.error, "started_at": _iso(run.started_at), "finished_at": _iso(run.finished_at)},
        "run_id": run.id, "idempotency_key": f"source.sync.completed:{run.id}",
    }


def write(db: Session, events: list[dict], job_ids: dict[str, int] | None = None) -> int:
    """Insert events; an event already written (same idempotency key) is skipped. Not committed here."""
    if not events:
        return 0
    dialect = db.get_bind().dialect.name
    if dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.dialects.sqlite import insert
    now = datetime.now(timezone.utc)
    for i in range(0, len(events), 200):
        batch = [{**e, "job_id": (job_ids or {}).get(e.get("source_job_id") or ""), "producer_version": PRODUCER,
                  "created_at": now} for e in events[i:i + 200]]
        db.execute(insert(JobEvent).values(batch).on_conflict_do_nothing(index_elements=["idempotency_key"]))
    return len(events)


def write_safely(db: Session, events: list[dict], ids: dict[str, int] | None = None, log=print) -> int:
    """write() inside a savepoint: a problem with the events never undoes the jobs of the run."""
    if not events:
        return 0
    try:
        with db.begin_nested():
            return write(db, events, ids)
    except Exception as exc:
        log(f"[events] not written ({len(events)}): {exc.__class__.__name__}: {str(exc)[:200]}")
        return 0


def job_ids(db: Session, source: str, ids: list[str]) -> dict[str, int]:
    out: dict[str, int] = {}
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        out.update({sid: jid for jid, sid in db.execute(
            select(Job.id, Job.source_job_id).where(Job.source == source, Job.source_job_id.in_(chunk))).all()})
    return out


def delete_old_events(db: Session, keep_days: int, log=print) -> int:
    if keep_days <= 0:
        return 0
    cutoff = datetime.now(timezone.utc) - timedelta(days=keep_days)
    result = db.execute(delete(JobEvent).where(JobEvent.created_at < cutoff),
                        execution_options={"synchronize_session": False})
    db.commit()
    deleted = result.rowcount or 0
    if deleted:
        log(f"[events] deleted {deleted} events older than {keep_days} days")
    return deleted


def main() -> int:
    from app.db import SessionLocal

    parser = argparse.ArgumentParser(description="Show job events.")
    parser.add_argument("--type", help="job.discovered | job.changed | source.sync.completed")
    parser.add_argument("--source")
    parser.add_argument("--hours", type=int, default=24)
    parser.add_argument("--limit", type=int, default=0, help="list the newest N events")
    args = parser.parse_args()
    since = datetime.now(timezone.utc) - timedelta(hours=args.hours)
    with SessionLocal() as db:
        q = select(JobEvent.event_type, JobEvent.source, func.count()).where(JobEvent.created_at >= since)
        if args.type:
            q = q.where(JobEvent.event_type == args.type)
        if args.source:
            q = q.where(JobEvent.source == args.source)
        rows = db.execute(q.group_by(JobEvent.event_type, JobEvent.source).order_by(func.count().desc())).all()
        print(f"Events in the last {args.hours} hours:")
        for t, s, n in rows:
            print(f"  {t:<24} {s:<18} {n}")
        if args.limit:
            q = select(JobEvent).where(JobEvent.created_at >= since)
            if args.type:
                q = q.where(JobEvent.event_type == args.type)
            if args.source:
                q = q.where(JobEvent.source == args.source)
            for e in db.scalars(q.order_by(JobEvent.id.desc()).limit(args.limit)).all():
                print(f"  {e.created_at:%d %b %H:%M} {e.event_type:<22} {e.source:<14} {e.company or '':<25} {e.payload}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
