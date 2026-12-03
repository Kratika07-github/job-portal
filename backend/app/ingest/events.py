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

Every event has an idempotency key (writing it twice is a no-op), a correlation ID (the fetch run, or the
trigger / requirement / forecast week it is about), the producer version, schema_version ("1.0") and a timestamp.

Other producers (plan section 7), same collection:
  job.expired               job index: a full-list board stopped listing the job (app/ingest/job_index.py)
  offshore.assessed         Agent 3: first label or a changed label (app/eligibility/record.py)
  opportunity.hypothesized  Agent 4: a new trigger (company x skill area) (app/demand/store.py)
  signal.detected           Agent 4: a signal kind new on a trigger: hiring_velocity, demand_recurrence (store.py)
  opportunity.prioritized   Agent 4: a trigger prioritized, once a day at most
  requirement.confirmed     an admin confirmed a buyer requirement (app/demand/requirements.py)
  forecast.updated          Agent 5: the weekly forecast saved (app/forecast/forecast.py)
signal.correlated is not written yet (no multi-signal correlation until news signals are approved). Events are kept EVENTS_KEEP_DAYS days (default 2; 3 Dec).
Stored in MongoDB (collection job_events, history: may spread over both clusters, app/mongo/router.py).

  python -m app.ingest.events                     # counts per type and source, last 24 hours
  python -m app.ingest.events --type job.changed --limit 20
"""

from __future__ import annotations

import argparse
import hashlib
import re
from datetime import datetime, timedelta, timezone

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


def snapshot(db, source: str, ids: list[str]) -> dict[str, dict]:
    """source_job_id -> comparable values of the stored job, for the IDs that are stored already (MongoDB)."""
    from app.mongo import radar

    return {sid: {k: v for k, v in snap.items() if k != "_id"} for sid, snap in radar.snapshot(source, ids).items()}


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


def write(db, events: list[dict], job_ids: dict[str, int] | None = None) -> int:
    """Insert events into MongoDB; an event already written (same idempotency key) is skipped."""
    from app.mongo import radar

    return radar.write_events(events, job_ids)


def write_safely(db, events: list[dict], ids: dict[str, int] | None = None, log=print) -> int:
    """Like write(); a problem with the events is logged and never undoes the jobs of the run."""
    from app.mongo import radar

    return radar.write_events(events, ids, log=log)


def delete_old_events(db, keep_days: int, log=print) -> int:
    from app.mongo import radar

    deleted = radar.delete_old_events(keep_days, datetime.now(timezone.utc))
    if deleted:
        log(f"[events] deleted {deleted} events older than {keep_days} days")
    return deleted


def main() -> int:
    from app.mongo import router

    parser = argparse.ArgumentParser(description="Show job events.")
    parser.add_argument("--type", help="job.discovered | job.changed | source.sync.completed")
    parser.add_argument("--source")
    parser.add_argument("--hours", type=int, default=24)
    parser.add_argument("--limit", type=int, default=0, help="list the newest N events")
    args = parser.parse_args()
    since = datetime.now(timezone.utc) - timedelta(hours=args.hours)
    match = {"created_at": {"$gte": since}}
    if args.type:
        match["event_type"] = args.type
    if args.source:
        match["source"] = args.source
    counts: dict[tuple, int] = {}
    newest = []
    for col in router.collections_for_read("job_events"):
        for r in col.aggregate([{"$match": match}, {"$group": {"_id": {"t": "$event_type", "s": "$source"}, "n": {"$sum": 1}}}]):
            key = (r["_id"]["t"], r["_id"]["s"])
            counts[key] = counts.get(key, 0) + r["n"]
        if args.limit:
            newest.extend(col.find(match).sort("_id", -1).limit(args.limit))
    print(f"Events in the last {args.hours} hours:")
    for (t, s_), n in sorted(counts.items(), key=lambda kv: -kv[1]):
        print(f"  {t:<24} {s_:<18} {n}")
    for e in sorted(newest, key=lambda e: -e["_id"])[:args.limit]:
        print(f"  {e['created_at']:%d %b %H:%M} {e['event_type']:<22} {e['source']:<14} {e.get('company') or '':<25} {e.get('payload')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
