"""
K1: after every fetch run, Agent 2 (job intelligence) and Agent 3 (offshore feasibility) run on the jobs that need it.

    from app.ingest.auto_intel import after_fetch
    after_fetch(log)          # called by service.run_sync, before the cleanup

Which jobs: jobs with no job_intel yet (newest first) plus jobs with a job.changed event newer than their intel
(Agent 2's changed_by_events). At most AUTO_INTEL_MAX_JOBS per run; the rest are picked up by the next run.
Then, if there is room, up to AUTO_INTEL_REFRESH_PER_RUN jobs whose intel was built by older rules (rules_version !=
RULES_VERSION, newest first): after a rules update every job reaches the new rules in a few fetches, with no manual
`run --refresh` (0 switches this off). When none is left, the admin bell says so once.
Then Agent 3 assesses the same jobs (it skips jobs whose inputs did not change).

It reads and writes MongoDB (no session to open), never raises (a failure is logged and the fetch result stays as it is), and is
switched off with AUTO_INTEL_ENABLED=false. A full rebuild at once is still possible by hand:
    python -m app.intel.cli run --refresh      then      python -m app.eligibility.cli run --all
"""

from __future__ import annotations

import time
from typing import Callable

from contextlib import nullcontext


def pending_ids(db, limit: int) -> list[int]:
    """Jobs without job_intel (newest first) + jobs changed since their intel was built; at most `limit`. (MongoDB)"""
    from app.intel.store import changed_by_events
    from app.mongo.client import main_db

    mdb = main_db()
    have = {d["_id"] for d in mdb["job_intel"].find({}, {"_id": 1})}
    ids = [i for i in sorted((d["_id"] for d in mdb["jobs"].find({}, {"_id": 1})), reverse=True) if i not in have]
    if limit > 0:
        ids = ids[:limit]
    room = (limit - len(ids)) if limit > 0 else None
    if room is None or room > 0:
        changed = sorted(changed_by_events(db) - set(ids), reverse=True)
        ids += changed if room is None else changed[:room]
    return ids


def stale_ids(limit: int, skip=()) -> list[int]:
    """Jobs whose job_intel was built by older rules (newest first), at most `limit`, not in `skip`. (MongoDB)"""
    from app.intel.rules import RULES_VERSION
    from app.mongo.client import main_db

    if limit <= 0:
        return []
    skip = set(skip)
    cur = main_db()["job_intel"].find({"rules_version": {"$ne": RULES_VERSION}}, {"_id": 1}).sort("_id", -1)
    out = []
    for d in cur.limit(limit + len(skip)):
        if d["_id"] not in skip:
            out.append(d["_id"])
            if len(out) >= limit:
                break
    return out


def stale_left() -> int:
    from app.intel.rules import RULES_VERSION
    from app.mongo.client import main_db

    return main_db()["job_intel"].count_documents({"rules_version": {"$ne": RULES_VERSION}})


def _all_on_new_rules(log) -> None:
    """Once per rules version: tell the admins that every job is on the new rules."""
    from app.intel.rules import RULES_VERSION
    from app.notify import notify

    notify("agent2.rules", f"Agent 2: all jobs now on {RULES_VERSION}",
           "Every job's intel was rebuilt with the new rules (Agent 3 re-assessed them too).",
           key=f"rules:{RULES_VERSION}", dedupe_hours=24 * 365, log=log)


def after_fetch(log: Callable[[str], None] = print, session_factory=None, settings=None) -> dict:
    """Agent 2 then Agent 3 on the jobs that need it. Returns counts; never raises."""
    from app.config import get_settings

    s = settings or get_settings()
    if not getattr(s, "auto_intel_enabled", True):
        return {"skipped": "AUTO_INTEL_ENABLED=false"}
    if session_factory is None:
        session_factory = nullcontext  # MongoDB: no session to open (db is None)
    started = time.perf_counter()
    out: dict = {}
    try:
        with session_factory() as db:
            max_jobs = int(getattr(s, "auto_intel_max_jobs", 5000))
            ids = pending_ids(db, max_jobs)
            per_run = int(getattr(s, "auto_intel_refresh_per_run", 2000))
            room = per_run if max_jobs <= 0 else min(per_run, max_jobs - len(ids))
            old = stale_ids(room, skip=ids) if room > 0 else []  # new / changed jobs first, then older rules
            out["jobs"] = len(ids) + len(old)
            if old:
                out["older_rules"] = len(old)
            ids = ids + old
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
    if out.get("older_rules") and "error" not in out:
        try:
            left = stale_left()
            out["older_rules_left"] = left
            if left == 0:
                _all_on_new_rules(log)
        except Exception as exc:
            log(f"[auto-intel] older-rules count failed: {exc}")
    out["seconds"] = round(time.perf_counter() - started, 1)
    log(f"[auto-intel] {out}")
    return out
