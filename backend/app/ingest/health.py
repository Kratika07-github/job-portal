"""
Source health, shown on the Sources page and at GET /v1/sources/health (no messages are sent anywhere).

Checks for every source in the registry:
  failing   critical  FAILS_CRITICAL (3) or more failed runs in a row (the scheduler waits longer then too)
  failed    warning   the last run failed (1-2 in a row)
  stale     warning   scheduled, but no successful run for 3x its interval (at least 6 hours); or never run
  quiet     warning   0 new jobs in the last 24 hours, while the 7 days before brought QUIET_MIN_PER_DAY (5)
                      or more a day (sources that post in bursts, like the monthly HN thread, are not checked)
  format    critical  the newest run could not read most of the jobs (FORMAT_BAD_SHARE of them failed to parse)
            warning   a main field (title, company, location, description, link, date) is suddenly empty: under
                      FIELD_LOW in the newest run, while the runs of the last week had it in FIELD_USUAL or more
                      (2 Dec: the site probably changed its format; the jobs still come, so "quiet" does not see it)
            warning   a job board (not an ATS) answered 0 jobs, while it usually gives EMPTY_USUAL or more
  paused / blocked    info      switched off in the Source Registry (access_status)
A source that is switched off (enabled = false) is not checked.

  python -m app.ingest.health
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.mongo.docs import Doc

FAILS_CRITICAL = 3
STALE_FACTOR = 3
STALE_MIN_HOURS = 6
QUIET_MIN_PER_DAY = 5
QUIET_EXEMPT = {"hnhiring"}  # a monthly thread: most days bring nothing by design
LEVELS = {"critical": 0, "warning": 1, "info": 2}
FORMAT_MIN_RUNS = 3  # earlier good runs needed to know what is usual
FORMAT_MIN_JOBS = 10  # a run with fewer jobs says little about the fields
FIELD_USUAL, FIELD_LOW = 0.8, 0.3
FORMAT_BAD_SHARE, FORMAT_BAD_MIN = 0.5, 5
EMPTY_USUAL = 20
FIELD_NAMES = {"title": "title", "company": "company", "location_raw": "location", "description": "description",
               "job_url": "link", "posted_at": "date posted"}


def _median(values):
    v = sorted(values)
    return v[len(v) // 2] if v else 0


def format_problems(runs: list[dict], is_ats: bool) -> list[tuple[str, str]]:
    """runs: this source's good runs of the last week, newest first ({jobs_fetched, field_fill, normalise_errors}).
    [(level, message)]. Pure."""
    if not runs:
        return []
    last, before = runs[0], runs[1:]
    out = []
    fetched, errors = last.get("jobs_fetched") or 0, last.get("normalise_errors") or 0
    if errors >= FORMAT_BAD_MIN and errors >= FORMAT_BAD_SHARE * (errors + fetched):
        out.append(("critical", f"{errors} of {errors + fetched} jobs could not be read in the last run: the site's "
                                f"format has probably changed"))
    if not is_ats and fetched == 0 and len(before) >= FORMAT_MIN_RUNS:
        usual = _median([r.get("jobs_fetched") or 0 for r in before])
        if usual >= EMPTY_USUAL:
            out.append(("warning", f"the last run got 0 jobs (usually ~{usual}): the site may have changed its format"))
    full = [r for r in runs if (r.get("jobs_fetched") or 0) >= FORMAT_MIN_JOBS and r.get("field_fill")]
    if full and full[0] is last and len(full) > FORMAT_MIN_RUNS:
        dropped = []
        for f, label in FIELD_NAMES.items():
            usual = _median([r["field_fill"].get(f, 0) for r in full[1:]])
            now = last["field_fill"].get(f, 0)
            if usual >= FIELD_USUAL and now < FIELD_LOW:
                dropped.append(f"{label} {round(now * 100)}% (usually {round(usual * 100)}%)")
        if dropped:
            out.append(("warning", "fields suddenly empty in the last run: " + ", ".join(dropped)
                        + ". The site has probably changed its format"))
    return out


def _hours(delta: timedelta) -> int:
    return int(delta.total_seconds() // 3600)


def _aware(dt):
    return dt.replace(tzinfo=timezone.utc) if dt is not None and dt.tzinfo is None else dt


def check(db, schedule: dict[str, float], now: datetime | None = None) -> list[dict]:
    """One entry per problem: {source, display_name, level, kind, message, since}. Worst first. (MongoDB)"""
    from app.mongo import router as storage
    from app.mongo.client import main_db

    now = now or datetime.now(timezone.utc)
    day_ago, week_ago = now - timedelta(days=1), now - timedelta(days=8)
    new_by_day: dict[str, tuple[int, int]] = {}
    ok_runs_24h: dict[str, int] = {}
    last_ok: dict[str, datetime] = {}
    for col in storage.collections_for_read("sync_runs"):  # history: may be spread over both clusters
        for r in col.find({"status": "ok", "started_at": {"$gte": week_ago}}, {"source": 1, "started_at": 1, "jobs_new": 1}):
            recent, before = new_by_day.get(r["source"], (0, 0))
            if _aware(r["started_at"]) >= day_ago:
                recent += r.get("jobs_new") or 0
                ok_runs_24h[r["source"]] = ok_runs_24h.get(r["source"], 0) + 1
            else:
                before += r.get("jobs_new") or 0
            new_by_day[r["source"]] = (recent, before)
        for r in col.aggregate([{"$match": {"status": "ok"}}, {"$group": {"_id": "$source", "at": {"$max": "$finished_at"}}}]):
            at = _aware(r["at"])
            if at is not None and (r["_id"] not in last_ok or at > last_ok[r["_id"]]):
                last_ok[r["_id"]] = at
    sources = [Doc(d) for d in main_db()["sources"].find().sort("id", 1)]
    recent_runs: dict[str, list[dict]] = {}
    for col in storage.collections_for_read("sync_runs"):
        for r in col.find({"status": "ok", "started_at": {"$gte": week_ago}},
                          {"source": 1, "started_at": 1, "jobs_fetched": 1, "field_fill": 1, "normalise_errors": 1}):
            recent_runs.setdefault(r["source"], []).append(r)
    try:
        from app.ingest.service import ALL_ATS
    except Exception:
        ALL_ATS = ()

    out: list[dict] = []

    def add(src: Doc, level: str, kind: str, message: str, since=None) -> None:
        out.append({"source": src.name, "display_name": src.display_name, "level": level, "kind": kind,
                    "message": message, "since": since.isoformat() if isinstance(since, datetime) else None})

    for src in sources:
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
        runs = sorted(recent_runs.get(src.name, []), key=lambda r: _aware(r["started_at"]), reverse=True)
        for level, message in format_problems(runs, src.name in ALL_ATS):
            add(src, level, "format", message, _aware(runs[0]["started_at"]))
        if src.name not in QUIET_EXEMPT and ok_runs_24h.get(src.name):
            recent, before = new_by_day.get(src.name, (0, 0))
            per_day = before / 7
            if recent == 0 and per_day >= QUIET_MIN_PER_DAY:
                add(src, "warning", "quiet", f"0 new jobs in the last 24 hours (usually ~{round(per_day)} a day)")
    try:  # S3 archive of old jobs (app/archive/s3.py)
        from app.archive.s3 import health as archive_health

        problem = archive_health()
    except Exception as exc:
        problem = {"level": "warning", "message": f"archive status not readable: {exc}", "since": None}
    if problem:
        since = problem["since"]
        out.append({"source": "s3_archive", "display_name": "S3 jobs archive", "level": problem["level"],
                    "kind": "archive", "message": problem["message"],
                    "since": since.isoformat() if isinstance(since, datetime) else None})
    out.sort(key=lambda p: (LEVELS[p["level"]], p["display_name"]))
    return out


def main() -> int:
    from app.scheduler import get_schedule

    problems = check(None, get_schedule())
    if not problems:
        print("All sources healthy.")
    for p in problems:
        print(f"  {p['level']:<8} {p['display_name']:<28} {p['kind']:<8} {p['message']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
