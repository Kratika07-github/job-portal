"""
Storage guard (3 Dec, after cluster 1 hit its 512 MB quota and the whole site answered 500). Keeps every cluster under
its quota by itself, from the lightest step to the heaviest; each step only runs while a cluster is that full:

    75%  cluster 1 holds old history, or job_assessments written before 3 Dec (router.MOVING): move up to
         HISTORY_STEP documents of it per check (history: the cluster with most room; job_assessments: the last)
    85%  bell to the admins (once a day per cluster)
    90%  events kept 1 day instead of EVENTS_KEEP_DAYS
    93%  jobs deleted 3 days after posting instead of JOBS_KEEP_DAYS (S3 archive first, as always)
    97%  fetching paused (scheduler, Fetch button, CLI); pages, sign-in and saving keep working
    under 90% again: fetching resumes (bell), and the normal keep days apply again (they always did below a step)

Nothing a person entered is ever deleted: only events (read for 24 hours) and jobs already past their days (their
full record is in the S3 archive; Agent 4 / 5 read the ledger and snapshots, not jobs).

    check(now, log) -> {"usage": {1: 69.0, 2: 74.0}, "top", "paused", "actions": {...}}   runs the steps
    status() -> the same without acting (Agents Health, "Database space")
    fetch_paused() -> bool                                                                  read before a fetch

Runs after every fetch (app/notify.py, at the end of the after-steps) and every 5 minutes from the scheduler's
maintenance thread, so a paused fetch does not stop the cleanup that frees room. STORAGE_GUARD=false: status only.
The pause is stored in cluster 1 (`router` collection, _id "guard") so every worker agrees.
"""

from __future__ import annotations

import threading
from datetime import datetime, timezone

HISTORY_PCT = 75.0
BELL_PCT = 85.0
EVENTS_PCT = 90.0
JOBS_PCT = 93.0
PAUSE_PCT = 97.0
RESUME_PCT = 90.0
EVENTS_DAYS_TIGHT = 1
JOBS_DAYS_TIGHT = 3
HISTORY_STEP = 50_000  # documents per check: a few minutes at most, the next check goes on
HISTORY_TARGET_MAX = 85.0  # never fill the receiving cluster past this
STATE_ID = "guard"

_lock = threading.Lock()
_paused_mem = {"value": False}  # when cluster 1 cannot even store the state


def _dbs():
    from app.mongo import client

    return client.cluster_dbs()


def _usage(dbs, usage=None) -> dict[int, float]:
    from app.mongo import router

    usage = usage or router.usage_pct
    return {i: round(usage(db), 1) for i, db in enumerate(dbs, 1)}


def _state(dbs) -> dict:
    try:
        return dbs[0]["router"].find_one({"_id": STATE_ID}) or {}
    except Exception:
        return {"paused": _paused_mem["value"]}


def _save_state(dbs, **values) -> None:
    _paused_mem["value"] = bool(values.get("paused", _paused_mem["value"]))
    try:
        dbs[0]["router"].update_one({"_id": STATE_ID}, {"$set": values}, upsert=True)
    except Exception:
        pass  # the in-process value still holds for this worker


def enabled() -> bool:
    from app.config import get_settings

    return bool(get_settings().storage_guard)


def fetch_paused() -> bool:
    if not enabled():
        return False
    try:
        return bool(_state(_dbs()).get("paused"))
    except Exception:
        return _paused_mem["value"]


def _bell(title: str, message: str, level: str, key: str, now, log, dedupe_hours: int = 24) -> None:
    try:
        from app import notify

        notify.notify("storage", title, message, level=level, link="/admin/agents", key=key,
                      dedupe_hours=dedupe_hours, now=now, log=log)
    except Exception as exc:
        log(f"[guard] bell not sent: {exc}")


def _steps(top: float) -> list[str]:
    return [name for name, pct in (("bell", BELL_PCT), ("events_1_day", EVENTS_PCT), ("jobs_3_days", JOBS_PCT),
                                   ("fetch_paused", PAUSE_PCT)) if top >= pct]


def status(dbs=None, usage=None) -> dict:
    """Read only: usage per cluster, the steps that apply, and whether fetching is paused."""
    dbs = dbs or _dbs()
    use = _usage(dbs, usage)
    top = max(use.values()) if use else 0.0
    return {"usage": use, "top": top, "steps": _steps(top), "paused": enabled() and bool(_state(dbs).get("paused")),
            "enabled": enabled()}


def check(now: datetime | None = None, log=print, dbs=None, usage=None) -> dict:
    """Run the steps that apply now. Never raises; one step failing does not stop the next."""
    if not _lock.acquire(blocking=False):  # the other thread is on it
        return {"skipped": "already running"}
    try:
        return _check(now or datetime.now(timezone.utc), log, dbs or _dbs(), usage)
    finally:
        _lock.release()


def _check(now: datetime, log, dbs, usage) -> dict:
    from app.mongo import router

    use = _usage(dbs, usage)
    out: dict = {"usage": use, "actions": {}}
    if not enabled():
        out.update(top=max(use.values()), paused=False, enabled=False)
        return out
    usage_fn = usage or router.usage_pct

    # 75%: old history out of cluster 1 (it is read from every cluster, so pages do not change)
    if len(dbs) > 1 and use[1] >= HISTORY_PCT:
        try:
            from app.mongo import move_history

            target = move_history.history_target(dbs, usage_fn)
            if usage_fn(dbs[target]) < HISTORY_TARGET_MAX:
                moved = move_history.move(dbs, max_pct=HISTORY_TARGET_MAX, usage=usage_fn, log=log,
                                          max_docs=HISTORY_STEP)
                n = sum(r["moved"] for r in moved.values())
                if n:
                    out["actions"]["history_moved"] = n
                    log(f"[guard] cluster 1 at {use[1]:.0f}%: moved {n:,} history documents to cluster {target + 1}")
        except Exception as exc:
            log(f"[guard] history move failed: {exc}")
        for name in sorted(router.MOVING):  # their new home is the last cluster (reads see both meanwhile)
            try:
                from app.mongo import move_history

                if dbs[0][name].estimated_document_count() and usage_fn(dbs[-1]) < HISTORY_TARGET_MAX:
                    r = move_history.move_to_last(dbs, name, max_pct=HISTORY_TARGET_MAX, usage=usage_fn, log=log,
                                                  max_docs=HISTORY_STEP)
                    if r.get("moved"):
                        out["actions"][f"{name}_moved"] = r["moved"]
            except Exception as exc:
                log(f"[guard] {name} move failed: {exc}")
        use = _usage(dbs, usage)

    top = max(use.values())
    full = max(use, key=lambda i: use[i])
    if top >= BELL_PCT:
        _bell(f"MongoDB cluster {full} is {top:.0f}% full",
              "The storage guard frees room by itself (events 1 day at 90%, jobs 3 days at 93%, fetching paused at "
              "97%). See Agents Health, Database space.", "critical" if top >= JOBS_PCT else "warning",
              f"storage:guard:{full}:{int(top // 5 * 5)}", now, log)
    if top >= EVENTS_PCT:
        try:
            from app.ingest.events import delete_old_events

            n = delete_old_events(None, EVENTS_DAYS_TIGHT, log=log)
            out["actions"]["events_deleted"] = n
            log(f"[guard] {top:.0f}% full: events kept {EVENTS_DAYS_TIGHT} day ({n:,} deleted)")
        except Exception as exc:
            log(f"[guard] events step failed: {exc}")
    if top >= JOBS_PCT:
        try:
            from app.ingest.cleanup import delete_old_jobs

            n = delete_old_jobs(None, JOBS_DAYS_TIGHT, log=log)
            out["actions"]["jobs_deleted"] = n
            log(f"[guard] {top:.0f}% full: jobs kept {JOBS_DAYS_TIGHT} days ({n:,} archived and deleted)")
        except Exception as exc:
            log(f"[guard] jobs step failed: {exc}")
    if out["actions"].get("events_deleted") or out["actions"].get("jobs_deleted"):
        use = _usage(dbs, usage)
        top = max(use.values())
        full = max(use, key=lambda i: use[i])

    was = bool(_state(dbs).get("paused"))
    paused = top >= PAUSE_PCT or (was and top >= RESUME_PCT)
    if paused != was:
        _save_state(dbs, paused=paused, changed_at=now, pct=top)
        if paused:
            log(f"[guard] cluster {full} at {top:.0f}%: fetching PAUSED until it is under {RESUME_PCT:.0f}%")
            _bell(f"Fetching paused: MongoDB cluster {full} is {top:.0f}% full",
                  f"New jobs wait until it is under {RESUME_PCT:.0f}%; the cleanup goes on and frees room. The site "
                  "keeps working.", "critical", f"storage:paused:{now:%Y-%m-%d}", now, log)
        else:
            log(f"[guard] {top:.0f}% full: fetching resumed")
            _bell("Fetching resumed", f"Every cluster is under {RESUME_PCT:.0f}% again.", "info",
                  f"storage:resumed:{now:%Y-%m-%d %H}", now, log)
    out.update(usage=use, top=top, paused=paused, enabled=True)
    return out
