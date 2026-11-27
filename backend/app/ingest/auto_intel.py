"""
K1: after every fetch run, Agent 2 (job intelligence) and Agent 3 (offshore feasibility) run on the jobs that need it.

    from app.ingest.auto_intel import after_fetch
    after_fetch(log)          # called by service.run_sync, before the cleanup

Which jobs: jobs with no job_intel yet (newest first) plus jobs with a job.changed event newer than their intel
(Agent 2's changed_by_events). At most AUTO_INTEL_MAX_JOBS per run; the rest are picked up by the next run.
Then Agent 3 assesses the same jobs (it skips jobs whose inputs did not change).

It uses its own database session, never raises (a failure is logged and the fetch result stays as it is), and is
switched off with AUTO_INTEL_ENABLED=false. A full rebuild after a rules change stays a manual command:
    python -m app.intel.cli run --refresh      then      python -m app.eligibility.cli run --all
"""

from __future__ import annotations

import time
from typing import Callable

from sqlalchemy import inspect, select


def pending_ids(db, limit: int) -> list[int]:
    """Jobs without job_intel (newest first) + jobs changed since their intel was built; at most `limit`."""
    from app.intel.store import JobIntel, changed_by_events
    from app.models import Job

    if not inspect(db.get_bind()).has_table("job_intel"):
        return []
    q = (select(Job.id).outerjoin(JobIntel, JobIntel.job_id == Job.id)
         .where(JobIntel.job_id.is_(None)).order_by(Job.id.desc()))
    if limit > 0:
        q = q.limit(limit)
    ids = list(db.scalars(q))
    room = (limit - len(ids)) if limit > 0 else None
    if room is None or room > 0:
        changed = sorted(changed_by_events(db) - set(ids), reverse=True)
        ids += changed if room is None else changed[:room]
    return ids


def after_fetch(log: Callable[[str], None] = print, session_factory=None, settings=None) -> dict:
    """Agent 2 then Agent 3 on the jobs that need it. Returns counts; never raises."""
    from app.config import get_settings

    s = settings or get_settings()
    if not getattr(s, "auto_intel_enabled", True):
        return {"skipped": "AUTO_INTEL_ENABLED=false"}
    if session_factory is None:
        from app.db import SessionLocal as session_factory
    started = time.perf_counter()
    out: dict = {}
    try:
        with session_factory() as db:
            ids = pending_ids(db, int(getattr(s, "auto_intel_max_jobs", 5000)))
            out["jobs"] = len(ids)
            if not ids:
                log("[auto-intel] nothing new for Agent 2 / 3")
                return out
            from app.intel.store import process_ids

            intel = process_ids(db, ids, log=lambda m: None)
            out["intel"] = {k: intel.get(k) for k in ("new", "updated", "unchanged", "skipped") if k in intel}
    except Exception as exc:  # never break the fetch
        log(f"[auto-intel] Agent 2 failed: {type(exc).__name__}: {exc}")
        out["error"] = f"intel: {exc}"
        return out
    try:
        with session_factory() as db:
            from app.eligibility.store import assess_ids

            offshore = assess_ids(db, ids, log=lambda m: None)
            out["offshore"] = {k: offshore.get(k) for k in ("new", "updated", "unchanged", "no_intel",
                                                            "classification_changed") if k in offshore}
    except Exception as exc:
        log(f"[auto-intel] Agent 3 failed: {type(exc).__name__}: {exc}")
        out["error"] = f"offshore: {exc}"
    out["seconds"] = round(time.perf_counter() - started, 1)
    log(f"[auto-intel] {out}")
    return out
