"""
Job lifecycle as seen by Agent 2 (job_intel.lifecycle_state), with a short history in job_intel.data["lifecycle"].

    normalized   Agent 2 built the Job Intelligence Object for the first time
    updated      the JD changed (input_hash differs, or Agent 1 wrote a job.changed event after our last run)
                 and the object was rebuilt; any earlier classification no longer holds
    classified   Agent 03 (offshore eligibility) assessed it: Agent 03 calls mark_classified()
    active       classified, and Agent 1 has seen the job again since then (jobs.last_seen_at is newer)

expired / archived are left out on purpose: jobs are deleted by the cleanup after a few days and the job_intel row
goes with them (FK ON DELETE CASCADE). They can be added if Agent 1 starts writing job.expired or retention grows.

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


# ---------------------------------------------------------------- database helpers

def mark_classified(db, job_ids: list[int], reason: str = "agent03") -> int:
    """For Agent 03: set these jobs to classified. Returns how many rows changed."""
    from sqlalchemy import select

    from app.intel.store import JobIntel

    n = 0
    now = datetime.now(timezone.utc)
    for rec in db.scalars(select(JobIntel).where(JobIntel.job_id.in_(job_ids))):
        new = next_state(rec.lifecycle_state, "classified")
        if new is None:
            continue
        rec.lifecycle_state = new
        rec.data = record(rec.data, new, reason, now)
        n += 1
    db.commit()
    return n


def refresh_active(db, job_ids: list[int] | None = None, log=print) -> int:
    """classified -> active when Agent 1 has seen the job again after the classification (jobs.last_seen_at).
    job_ids: only these jobs (process_ids); None = every classified job."""
    from sqlalchemy import select

    from app.intel.store import JobIntel
    from app.models import Job

    n = 0
    now = datetime.now(timezone.utc)
    q = (select(JobIntel, Job.last_seen_at).join(Job, Job.id == JobIntel.job_id)
         .where(JobIntel.lifecycle_state == "classified"))
    if job_ids is not None:
        q = q.where(JobIntel.job_id.in_(job_ids))
    rows = db.execute(q).all()
    for rec, last_seen in rows:
        since = last_time(rec.data, "classified")
        if since is not None and last_seen is not None and last_seen > since:
            rec.lifecycle_state = "active"
            rec.data = record(rec.data, "active", "seen again by Agent 1", now)
            n += 1
    if n:
        db.commit()
        log(f"[intel] lifecycle: {n} classified -> active")
    return n
