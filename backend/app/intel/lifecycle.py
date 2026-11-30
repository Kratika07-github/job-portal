"""
Job lifecycle as seen by Agent 2 (job_intel.lifecycle_state), with a short history in job_intel.data["lifecycle"].

    normalized   Agent 2 built the Job Intelligence Object for the first time
    updated      the JD changed (input_hash differs, or Agent 1 wrote a job.changed event after our last run)
                 and the object was rebuilt; any earlier classification no longer holds
    classified   Agent 03 (offshore eligibility) assessed it: Agent 03 calls mark_classified()
    active       classified, and Agent 1 has seen the job again since then (jobs.last_seen_at is newer)

expired / archived are left out on purpose: jobs are deleted by the cleanup after a few days and the job_intel row
goes with them (the cleanup deletes it with the job, app/mongo/radar.py). They can be added if Agent 1 starts writing job.expired or retention grows.

All pure transitions are in next_state(); the database helpers only apply them.
"""

from __future__ import annotations

from datetime import datetime, timezone

STATES = ("normalized", "updated", "classified", "active")
HISTORY_MAX = 20

# event -> {from_state: to_state}; None = any state (also a new row)
TRANSITIONS: dict[str, dict] = {
    "extracted": {None: "normalized"},                      # first build
    "rebuilt": {s: "updated" for s in STATES},              # JD changed: back to "needs classification"
    "classified": {"normalized": "classified", "updated": "classified", "classified": "classified", "active": "classified"},
    "seen_again": {"classified": "active", "active": "active"},
}


def next_state(current: str | None, event: str) -> str | None:
    """The state after an event, or None when the event does not apply to the current state."""
    table = TRANSITIONS[event]
    if None in table:
        return table[None]
    return table.get(current)


def record(data: dict, state: str, reason: str, at: datetime | None = None) -> dict:
    """A copy of data with one more history entry (newest last, at most HISTORY_MAX kept)."""
    at = at or datetime.now(timezone.utc)
    history = list((data or {}).get("lifecycle") or [])
    history.append({"state": state, "at": at.isoformat(), "reason": reason})
    out = dict(data or {})
    out["lifecycle"] = history[-HISTORY_MAX:]
    return out


def last_time(data: dict, state: str) -> datetime | None:
    for entry in reversed((data or {}).get("lifecycle") or []):
        if entry.get("state") == state:
            try:
                return datetime.fromisoformat(entry["at"])
            except (KeyError, ValueError):
                return None
    return None


# ---------------------------------------------------------------- database helpers (MongoDB job_intel)

def _aware(dt: datetime | None) -> datetime | None:
    return dt.replace(tzinfo=timezone.utc) if dt is not None and dt.tzinfo is None else dt


def _apply(recs: list, state: str, reason: str, now: datetime) -> int:
    """Set state + history on these job_intel records and save them (only the changed fields)."""
    from pymongo import UpdateOne

    from app.mongo import codec
    from app.mongo.client import main_db

    ops = []
    for rec in recs:
        data = record(rec.data, state, reason, now)
        ops.append(UpdateOne({"_id": rec.job_id}, {"$set": {"lifecycle_state": state, "data_z": codec.pack_json(data)}}))
    col = main_db()["job_intel"]
    for i in range(0, len(ops), 1000):
        col.bulk_write(ops[i:i + 1000], ordered=False)
    return len(ops)


def mark_classified(db, job_ids: list[int], reason: str = "agent03") -> int:
    """For Agent 03: set these jobs to classified. Returns how many rows changed."""
    from app.mongo import jobsread

    now = datetime.now(timezone.utc)
    recs = [r for r in jobsread.intel_by_ids(sorted(set(job_ids))).values()
            if next_state(r.lifecycle_state, "classified") is not None]
    return _apply(recs, "classified", reason, now)


def refresh_active(db, job_ids: list[int] | None = None, log=print) -> int:
    """classified -> active when Agent 1 has seen the job again after the classification (jobs.last_seen_at).
    job_ids: only these jobs (process_ids); None = every classified job."""
    from app.mongo.client import main_db
    from app.mongo.web import intel_doc

    mdb = main_db()
    flt: dict = {"lifecycle_state": "classified"}
    if job_ids is not None:
        flt["_id"] = {"$in": list(job_ids)}
    recs = [intel_doc(d) for d in mdb["job_intel"].find(flt)]
    if not recs:
        return 0
    ids = [r.job_id for r in recs]
    seen = {}
    for i in range(0, len(ids), 1000):
        seen.update({d["_id"]: d.get("last_seen_at") for d in mdb["jobs"].find({"_id": {"$in": ids[i:i + 1000]}},
                                                                                {"last_seen_at": 1})})
    now = datetime.now(timezone.utc)
    move = []
    for rec in recs:
        since, last_seen = last_time(rec.data, "classified"), _aware(seen.get(rec.job_id))
        if since is not None and last_seen is not None and last_seen > since:
            move.append(rec)
    n = _apply(move, "active", "seen again by Agent 1", now)
    if n:
        log(f"[intel] lifecycle: {n} classified -> active")
    return n
