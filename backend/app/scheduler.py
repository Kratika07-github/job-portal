"""
Automatic fetching. Runs inside the backend (a background thread started with the app), so jobs
keep coming in while the backend is running; no button needed.

Every source has its own interval in hours (SCHEDULE in backend/.env), by default:
  every hour:    workable, weworkremotely, remoteok, jobicy, himalayas, greenhouse, ashby,
                 smartrecruiters, recruitee
  every 2 hours: lever, workday (they have blocked or may block frequent requests), workingnomads
  every 4 hours: hnhiring

Once a minute the scheduler checks which sources are due (last run started at least their interval
ago, from sync_runs in MongoDB, so a restart or a sleeping Mac catches up at once) and fetches them together in
one run. Only one fetch runs at a time: if the Fetch button (or another run) is busy, it waits.
After every run the usual cleanup (JOBS_KEEP_DAYS) and target refresh happen. A source can have a time limit per run
(FETCH_MAX_MINUTES, default smartrecruiters=20): the boards left go first next run. If no run has finished its
after-steps (K1, Agent 4 daily, cleanup + S3 archive ...) for MAINTENANCE_AFTER_MINUTES (default 120: a very long
fetch, or restarts), a second thread runs them on its own.
A source whose last 3 runs failed waits twice its interval before the next try.

  SCHEDULER_ENABLED=false                    # switch off (Fetch button only)
  SCHEDULE=workable=1,greenhouse=1,lever=2   # change intervals; sources not listed are not fetched automatically

By hand:
  python -m app.scheduler --status           # what is due when
  python -m app.scheduler --once             # fetch whatever is due now, then exit
"""

from __future__ import annotations

import argparse
import threading
import time
from datetime import datetime, timedelta, timezone


DEFAULT_SCHEDULE = (
    "workable=1,weworkremotely=1,workingnomads=2,hnhiring=4,remoteok=1,jobicy=1,himalayas=1,"
    "greenhouse=1,ashby=1,smartrecruiters=1,recruitee=1,"
    "lever=2,workday=2,oracle=2,eightfold=2,jibe=2,phenom=2,successfactors=2,radancy=2,careerpage=1,sitemap=2,workable_board=1,dayforce=2,cybercoders=2,healthcaresupport=24,adeccogroup=2,judge=2,avionte=2,amazon=6,gem=2,kpmg=6,techmahindra=6,gdkn=6,haley=2,apple=2,paylocity=2,atlassian=6,collabera=1,personio=2,teamtailor=2,breezy=2,bamboohr=2,rippling=2"
)
CHECK_SECONDS = 60
STUCK_CHECK_SECONDS = 3600  # once an hour: mark runs stuck in "running" for 3+ hours as interrupted
MAINTENANCE_CHECK_SECONDS = 300  # own thread: after-steps when no run finished them for MAINTENANCE_AFTER_MINUTES
START_DELAY_SECONDS = 60  # let the backend start before the first fetch
SLACK = timedelta(minutes=5)  # a source started 55+ minutes ago counts as due for a 1-hour interval
FAILS_FOR_BACKOFF = 3


def parse_schedule(text: str | None) -> dict[str, float]:
    """'workable=1, lever=2' -> {'workable': 1.0, 'lever': 2.0} (order kept; bad parts ignored)."""
    out: dict[str, float] = {}
    for part in (text or "").split(","):
        name, sep, hours = part.partition("=")
        name = name.strip().lower()
        try:
            value = float(hours) if sep else 0.0
        except ValueError:
            continue
        if name and value > 0:
            out[name] = value
    return out


def _now() -> datetime:
    return datetime.now(timezone.utc)


def timing(runs: list, hours: float, anchor: datetime | None, now: datetime):
    """
    runs: [(started_at, status)] newest first (up to 3). Returns (last run, backoff?, next run, due now?).
    Pure function (no database) so it can be tested.
    """
    last = runs[0][0] if runs else None
    if last is not None and last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    backoff = len(runs) >= FAILS_FOR_BACKOFF and all(status == "failed" for _, status in runs[:FAILS_FOR_BACKOFF])
    every = timedelta(hours=hours * (2 if backoff else 1))
    if anchor is not None and last is not None and anchor <= last < anchor + every:
        last = anchor  # fetched in that scheduler run
    next_at = (last + every) if last else now
    return last, backoff, next_at, (last is None or now >= next_at - SLACK)


def plan(db, schedule: dict[str, float], now: datetime | None = None,
         anchors: dict[str, datetime] | None = None) -> list[dict]:
    """
    One row per scheduled source: interval, last run, next run, due now?
    anchors: source -> start of the scheduler run it was last fetched in. Sources of one run start a
    few minutes apart; timing them from the run's start keeps them together in the next run.
    """
    from app.mongo import radar

    now = now or _now()
    enabled = set(radar.enabled_source_names())
    rows = []
    for name, hours in schedule.items():
        runs = [(r["started_at"], r["status"]) for r in radar.recent_runs(name, FAILS_FOR_BACKOFF)]
        last, backoff, next_at, due = timing(runs, hours, (anchors or {}).get(name), now)
        rows.append({
            "source": name,
            "every_hours": hours,
            "enabled": name in enabled,
            "last_run_at": last,
            "last_status": runs[0][1] if runs else None,
            "backoff": backoff,
            "next_run_at": next_at,
            "due": name in enabled and due,
        })
    return rows


_anchors: dict[str, datetime] = {}  # source -> start of the scheduler run that last fetched it


def due_sources(db, schedule: dict[str, float]) -> list[str]:
    return [r["source"] for r in plan(db, schedule, anchors=_anchors) if r["due"]]


def _log(message: str) -> None:
    stamp = datetime.now().strftime("%H:%M:%S")
    print(f"{stamp} {message}", flush=True)


def run_due(schedule: dict[str, float], log=_log) -> list[dict] | None:
    """Fetch every due source in one run. None when nothing was due or another fetch is running."""
    from app.ingest.service import is_sync_running, run_sync

    if is_sync_running():
        return None
    due = due_sources(None, schedule)
    if not due:
        return None
    log(f"[scheduler] fetching: {', '.join(due)}")
    started = _now()
    try:
        results = run_sync(due, log=log)
    except RuntimeError as exc:  # the Fetch button started a run at the same moment
        log(f"[scheduler] not started: {exc}")
        return None
    for name in {r["source"] for r in results}:  # a source a Stop skipped stays due
        _anchors[name] = started
    bad = [r["source"] for r in results if r["status"] != "ok"]
    new = sum(r["jobs_new"] or 0 for r in results)
    log(f"[scheduler] done: {new} new jobs" + (f"; failed: {', '.join(bad)}" if bad else ""))
    from app import audit

    audit.record("fetch.auto", None, "sources", ",".join(due)[:200], email="System (automatic)",
                 note=f"{len(due)} source{'s' if len(due) != 1 else ''}, {new} new jobs"
                      + (f"; failed: {', '.join(bad)}" if bad else ""), log=log)
    return results


class Scheduler:
    def __init__(self, schedule: dict[str, float]):
        self.schedule = schedule
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._maintenance: threading.Thread | None = None

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self.running or not self.schedule:
            return
        self._thread = threading.Thread(target=self._loop, name="job-scheduler", daemon=True)
        self._thread.start()
        # own thread: the fetch loop above is busy for the whole run, a long run must not hold up the after-steps
        self._maintenance = threading.Thread(target=self._maintenance_loop, name="job-maintenance", daemon=True)
        self._maintenance.start()
        _log(f"[scheduler] on: {', '.join(f'{k} every {v:g}h' for k, v in self.schedule.items())}")

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        if self._stop.wait(START_DELAY_SECONDS):
            return
        last_stuck_check = time.monotonic()
        while not self._stop.is_set():
            try:
                run_due(self.schedule)
            except Exception as exc:  # never let the thread die
                _log(f"[scheduler] error: {exc.__class__.__name__}: {exc}")
            try:  # Agent 2 weekly reports (own thread, read only): INTEL_REPORTS_AT, India time
                from app.intel.weekly import run_if_due

                run_if_due(log=_log)
            except Exception as exc:
                _log(f"[scheduler] intel reports: {exc.__class__.__name__}: {exc}")
            if time.monotonic() - last_stuck_check >= STUCK_CHECK_SECONDS:  # runs "running" for 3+ hours
                last_stuck_check = time.monotonic()
                from app.ingest.service import mark_interrupted_runs

                mark_interrupted_runs(log=_log)
            self._stop.wait(CHECK_SECONDS)


    def _maintenance_loop(self) -> None:
        """K1, Agent 4 daily, cleanup + S3 archive ... when no fetch run finished them for MAINTENANCE_AFTER_MINUTES
        (app/ingest/service.py run_maintenance). Normally they run at the end of every fetch and this does nothing."""
        while not self._stop.wait(MAINTENANCE_CHECK_SECONDS):
            try:
                from app.ingest.service import run_maintenance

                run_maintenance(log=_log)
            except Exception as exc:  # never let the thread die
                _log(f"[maintenance] error: {exc.__class__.__name__}: {exc}")
            try:  # storage guard every 5 minutes: frees room even while fetching is paused (app/mongo/guard.py)
                from app.mongo import guard

                guard.check(log=_log)
            except Exception as exc:
                _log(f"[guard] error: {exc.__class__.__name__}: {exc}")
            try:  # Agent 5 v1: this week's forecast once (Monday on; it waits for enough data by itself)
                from app.forecast.forecast import run_if_due as forecast_if_due

                from app.agent_runs import traced

                traced("5", "weekly forecast", forecast_if_due, log=_log)
            except Exception as exc:
                _log(f"[forecast] error: {exc.__class__.__name__}: {exc}")
            try:  # Reports page (app/reports.py): yesterday's report at 09:00, the weekly one on Friday 18:00 (IST)
                from app import reports

                reports.run_if_due(log=_log)
            except Exception as exc:
                _log(f"[reports] error: {exc.__class__.__name__}: {exc}")
            try:  # Agent 4 PR 4: this week's tuning report once (it waits for 28 recorded days by itself)
                from app.demand.tuning import run_if_due as tuning_if_due

                from app.agent_runs import traced

                traced("4", "weekly tuning report", tuning_if_due, log=_log)
            except Exception as exc:
                _log(f"[tuning] error: {exc.__class__.__name__}: {exc}")


_scheduler: Scheduler | None = None


def get_schedule() -> dict[str, float]:
    from app.config import get_settings

    return parse_schedule(get_settings().schedule)


def start_scheduler() -> None:
    global _scheduler
    from app.config import get_settings

    if not get_settings().scheduler_enabled:
        _log("[scheduler] off (SCHEDULER_ENABLED=false): fetch with the button or the CLI")
        return
    if _scheduler is None:
        _scheduler = Scheduler(get_schedule())
    _scheduler.start()


def stop_scheduler() -> None:
    if _scheduler is not None:
        _scheduler.stop()


def scheduler_running() -> bool:
    return _scheduler is not None and _scheduler.running


def main() -> int:
    parser = argparse.ArgumentParser(description="Automatic fetching: status, or run what is due now.")
    parser.add_argument("--status", action="store_true", help="show interval, last and next run per source")
    parser.add_argument("--once", action="store_true", help="fetch the sources that are due now, then exit")
    args = parser.parse_args()
    schedule = get_schedule()
    if args.once:
        if run_due(schedule) is None:
            print("Nothing due (or another fetch is running).")
        return 0
    rows = plan(None, schedule, anchors=_anchors)
    fmt = lambda d: d.astimezone().strftime("%d %b %H:%M") if d else "never"
    print(f"{'source':<16} {'every':>6}  {'last run':<13} {'status':<8} {'next run':<13}")
    for r in rows:
        note = "  (off in sources table)" if not r["enabled"] else ("  (waiting longer: 3 failures)" if r["backoff"] else "")
        nxt = "now" if r["due"] else fmt(r["next_run_at"])
        print(f"{r['source']:<16} {r['every_hours']:>5g}h  {fmt(r['last_run_at']):<13} {r['last_status'] or '-':<8} {nxt:<13}{note}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
