"""
Source health, shown on the Sources page and at GET /v1/sources/health (no messages are sent anywhere).

Checks for every source in the registry:
  failing   critical  FAILS_CRITICAL (3) or more failed runs in a row (the scheduler waits longer then too)
  failed    warning   the last run failed (1-2 in a row)
  stale     warning   scheduled, but no successful run for 3x its interval (at least 6 hours); or never run
  quiet     warning   0 new jobs in the last 24 hours, while the 7 days before brought QUIET_MIN_PER_DAY (5)
                      or more a day (sources that post in bursts, like the monthly HN thread, are not checked)
  paused / blocked    info      switched off in the Source Registry (access_status)
A source that is switched off (enabled = false) is not checked.

  python -m app.ingest.health
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Source, SyncRun

FAILS_CRITICAL = 3
STALE_FACTOR = 3
STALE_MIN_HOURS = 6
QUIET_MIN_PER_DAY = 5
QUIET_EXEMPT = {"hnhiring"}  # a monthly thread: most days bring nothing by design
LEVELS = {"critical": 0, "warning": 1, "info": 2}


def _hours(delta: timedelta) -> int:
    return int(delta.total_seconds() // 3600)


def check(db: Session, schedule: dict[str, float], now: datetime | None = None) -> list[dict]:
    """One entry per problem: {source, display_name, level, kind, message, since}. Worst first."""
    now = now or datetime.now(timezone.utc)
    day_ago, week_ago = now - timedelta(days=1), now - timedelta(days=8)
    new_by_day = {}
    for name, recent, before in db.execute(
        select(SyncRun.source,
               func.sum(func.coalesce(SyncRun.jobs_new, 0)).filter(SyncRun.started_at >= day_ago),
               func.sum(func.coalesce(SyncRun.jobs_new, 0)).filter(SyncRun.started_at < day_ago))
        .where(SyncRun.status == "ok", SyncRun.started_at >= week_ago).group_by(SyncRun.source)
    ).all():
        new_by_day[name] = (int(recent or 0), int(before or 0))
    ok_runs_24h = dict(db.execute(
        select(SyncRun.source, func.count()).where(SyncRun.status == "ok", SyncRun.started_at >= day_ago)
        .group_by(SyncRun.source)).all())
    last_ok = dict(db.execute(
        select(SyncRun.source, func.max(SyncRun.finished_at)).where(SyncRun.status == "ok")
        .group_by(SyncRun.source)).all())

    out: list[dict] = []

    def add(src: Source, level: str, kind: str, message: str, since=None) -> None:
        out.append({"source": src.name, "display_name": src.display_name, "level": level, "kind": kind,
                    "message": message, "since": since.isoformat() if isinstance(since, datetime) else None})

    for src in db.scalars(select(Source).order_by(Source.id)).all():
        if not src.enabled:
            continue
        access = src.access_status or "approved"
        if access != "approved":
            add(src, "info", access, f"{access} in the Source Registry: not fetched")
            continue
        fails = src.failure_count or 0
        error = (src.last_error or "")[:200]
        if fails >= FAILS_CRITICAL:
            add(src, "critical", "failing", f"{fails} failed runs in a row. Last error: {error}", last_ok.get(src.name))
        elif src.status == "failed":
            add(src, "warning", "failed", f"last run failed. {error}")
        every = schedule.get(src.name)
        if every and src.status != "running":
            ok_at = last_ok.get(src.name)
            limit = timedelta(hours=max(STALE_FACTOR * every, STALE_MIN_HOURS))
            if ok_at is None:
                if fails < FAILS_CRITICAL:
                    add(src, "warning", "stale", "never fetched successfully")
            elif now - ok_at > limit and fails < FAILS_CRITICAL:
                add(src, "warning", "stale",
                    f"no successful fetch for {_hours(now - ok_at)} hours (scheduled every {every:g} h)", ok_at)
        if src.name not in QUIET_EXEMPT and ok_runs_24h.get(src.name):
            recent, before = new_by_day.get(src.name, (0, 0))
            per_day = before / 7
            if recent == 0 and per_day >= QUIET_MIN_PER_DAY:
                add(src, "warning", "quiet", f"0 new jobs in the last 24 hours (usually ~{round(per_day)} a day)")
    out.sort(key=lambda p: (LEVELS[p["level"]], p["display_name"]))
    return out


def main() -> int:
    from app.db import SessionLocal
    from app.scheduler import get_schedule

    with SessionLocal() as db:
        problems = check(db, get_schedule())
    if not problems:
        print("All sources healthy.")
    for p in problems:
        print(f"  {p['level']:<8} {p['display_name']:<28} {p['kind']:<8} {p['message']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
