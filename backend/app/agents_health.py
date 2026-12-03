"""
Agents health (System 1 plan, sections 8 and 10: GET /v1/agents/health; 2 Dec). One read-only view of the five agents,
so an agent that stops quietly is seen (e.g. Agent 4 records nothing while Agent 2's coverage is under 90%).

    check(now) -> {"status", "agents": [{"agent", "name", "status", "summary", "checks": [...]}], "checked_at"}

Each check: {"label", "value", "level": ok | warning | critical | info | off, "note"}; an agent's status is its worst
check (info and off do not count). After every fetch the admins get a bell for an agent that is warning or critical
(once a day per agent and level, kind "agents").

    Agent 1  Market Radar        last finished fetch, scheduler, source problems (app/ingest/health.py), new jobs 24h,
                                 Database space (the storage guard, app/mongo/guard.py)
    Agent 2  Job Intelligence    coverage on the current rules (Agent 4 needs 90%), backlog, last processed
    Agent 3  Offshore            share of processed jobs with a label, last assessed, memory answers expiring
    Agent 4  Trigger Detective   last recorded day (daily), why it may be waiting, signals, open triggers, news (EDGAR)
    Agent 5  Forecast            weekly forecast state and age, tuning report, offers pipeline calibration

Every agent also gets "Runs (7 days)" and its newest runs (app/agent_runs.py, 2 Dec): warning while the newest run
of one of its steps failed. Agent 1 also shows "Source format changes" (app/ingest/health.py), and each such source
gets its own bell.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

ORDER = {"critical": 0, "warning": 1, "ok": 2, "info": 3, "off": 4}
FETCH_WARN_HOURS, FETCH_CRIT_HOURS = 3, 12  # the scheduler fetches every 1-2 hours
COVERAGE_WARN, COVERAGE_CRIT = 90.0, 70.0  # Agent 4 records only at 90%+ (demand settings.MIN_COVERAGE_PCT)
ASSESSED_WARN = 90.0
RUNS_SHOWN = 15


def _aware(dt):
    return dt.replace(tzinfo=timezone.utc) if isinstance(dt, datetime) and dt.tzinfo is None else dt


def _ago(dt, now) -> str:
    dt = _aware(dt)
    if not isinstance(dt, datetime):
        return "never"
    mins = int((now - dt).total_seconds() // 60)
    if mins < 60:
        return f"{mins} min ago"
    if mins < 48 * 60:
        return f"{mins // 60} h ago"
    return f"{mins // 1440} days ago"


def _c(label, value, level="ok", note=None) -> dict:
    return {"label": label, "value": value, "level": level, "note": note}


def worst(checks: list[dict]) -> str:
    levels = [c["level"] for c in checks if c["level"] in ("ok", "warning", "critical")]
    if levels:
        return min(levels, key=lambda lv: ORDER[lv])
    return "off" if checks and all(c["level"] == "off" for c in checks) else "ok"  # only info: nothing wrong


def _mdb():
    from app.mongo.client import main_db

    return main_db()


def _max(col, field, flt=None):
    doc = next(iter(col.find(flt or {}, {field: 1}).sort(field, -1).limit(1)), None)
    return _aware(doc.get(field)) if doc else None


# ---------------------------------------------------------------- the five agents

def agent1(now: datetime) -> list[dict]:
    from app.config import get_settings
    from app.ingest.health import check as source_check
    from app.mongo import router as storage
    from app.scheduler import get_schedule, scheduler_running

    last = None
    new_24h = 0
    for col in storage.collections_for_read("sync_runs"):
        at = _max(col, "finished_at", {"status": "ok"})
        last = at if last is None or (at and at > last) else last
        new_24h += sum(r.get("jobs_new") or 0 for r in col.find({"status": "ok", "started_at": {"$gte": now - timedelta(days=1)}},
                                                                  {"jobs_new": 1}))
    hours = (now - last).total_seconds() / 3600 if last else None
    auto = get_settings().scheduler_enabled
    level = ("critical" if hours is None or hours > FETCH_CRIT_HOURS else "warning" if hours > FETCH_WARN_HOURS else "ok")
    checks = [_c("Last finished fetch", _ago(last, now), level if auto else "info",
                 None if auto else "Automatic fetching is off (SCHEDULER_ENABLED=false): fetch by hand")]
    running = scheduler_running()
    checks.append(_c("Scheduler", "running" if running else "not running",
                     "ok" if running else "critical" if auto else "off",
                     None if running or not auto else "The backend's fetch thread is not running: restart the backend"))
    problems = source_check(None, get_schedule(), now)
    crit = sum(p["level"] == "critical" for p in problems)
    warn = sum(p["level"] == "warning" for p in problems)
    checks.append(_c("Source problems", f"{crit} failing, {warn} warnings",
                     "critical" if crit >= 3 else "warning" if crit or warn else "ok",
                     ", ".join(p["display_name"] for p in problems if p["level"] == "critical")[:200] or None))
    fmt = [p for p in problems if p.get("kind") == "format"]
    checks.append(_c("Source format changes", str(len(fmt)),
                     "critical" if any(p["level"] == "critical" for p in fmt) else "warning" if fmt else "ok",
                     "; ".join(f"{p['display_name']}: {p['message']}" for p in fmt)[:300] or None))
    checks.append(_c("New jobs (24 h)", f"{new_24h:,}", "info"))
    checks.append(_database_space())
    return checks


def _database_space() -> dict:
    """The storage guard's view (app/mongo/guard.py): usage per cluster and what it is doing about it."""
    from app.mongo import guard

    st = guard.status()
    value = ", ".join(f"cluster {i}: {p:.0f}%" for i, p in st["usage"].items())
    steps = {"bell": None, "events_1_day": "events kept 1 day", "jobs_3_days": "jobs kept 3 days",
             "fetch_paused": "fetching paused"}
    doing = [steps[s] for s in st["steps"] if steps.get(s)]
    if st["paused"] and "fetching paused" not in doing:
        doing.append(f"fetching paused until under {guard.RESUME_PCT:.0f}%")
    top = st["top"]
    level = ("critical" if st["paused"] or top >= guard.JOBS_PCT else "warning" if top >= guard.BELL_PCT else "ok")
    note = ("Guard: " + ", ".join(doing)) if doing else None
    if not st["enabled"]:
        note = "STORAGE_GUARD=false: only shown, nothing done"
    return _c("Database space", value, level, note)


def agent2(now: datetime) -> list[dict]:
    from app.demand import store
    from app.intel.rules import RULES_VERSION

    live, done, pct = store.coverage()
    level = "critical" if pct < COVERAGE_CRIT else "warning" if pct < COVERAGE_WARN else "ok"
    last = _max(_mdb()["job_intel"], "processed_at")
    return [_c("Coverage (current rules)", f"{pct}%", level if live else "info",
               f"{live - done:,} of {live:,} jobs not processed on {RULES_VERSION} yet; Agent 4 records only at 90%+"
               if live and level != "ok" else None),
            _c("Rules version", RULES_VERSION, "info"),
            _c("Last processed", _ago(last, now),
               "warning" if live and (last is None or (now - last) > timedelta(hours=FETCH_CRIT_HOURS)) else "ok")]


def agent3(now: datetime) -> list[dict]:
    from app.eligibility import memory
    from app.eligibility.assess import ASSESS_VERSION

    mdb = _mdb()
    intel = mdb["job_intel"].count_documents({})
    from app.mongo import assessments

    assessed = assessments.count()
    pct = round(100.0 * min(assessed, intel) / intel, 1) if intel else 0.0
    newest = assessments.newest({}, {"assessed_at": 1}, "assessed_at", limit=1)
    last = _aware(newest[0].get("assessed_at")) if newest else None
    soon = 0
    for doc in mdb[memory.COLLECTION].find({"answers.expires_on": {"$lte": now + timedelta(days=memory.NOTICE_DAYS)}}):
        soon += sum(1 for a in memory.answers_of(doc)
                    if a.get("expires_on") and now <= _aware(a["expires_on"]) <= now + timedelta(days=memory.NOTICE_DAYS))
    return [_c("Processed jobs with a label", f"{pct}%", ("warning" if pct < ASSESSED_WARN else "ok") if intel else "info",
               f"{max(intel - assessed, 0):,} jobs waiting for Agent 3" if intel and pct < ASSESSED_WARN else None),
            _c("Rules version", ASSESS_VERSION, "info"),
            _c("Last assessed", _ago(last, now),
               "warning" if intel and (last is None or (now - last) > timedelta(hours=FETCH_CRIT_HOURS)) else "ok"),
            _c("Company answers expiring (14 days)", str(soon), "info",
               "Ask these companies again (bell sent)" if soon else None)]


def agent4(now: datetime) -> list[dict]:
    from app.config import get_settings
    from app.demand import settings, store

    st = store.stats()
    today = now.date()
    last = st["last_recorded_day"]
    days_behind = (today - datetime.fromisoformat(last).date()).days if last else None
    level = ("critical" if days_behind is None or days_behind > 3 else "warning" if days_behind > 1 else "ok")
    why = None
    if level != "ok":
        why = (f"Waiting for Agent 2 coverage ({st['coverage_pct']}% of {settings.MIN_COVERAGE_PCT}% needed)"
               if st["coverage_pct"] < settings.MIN_COVERAGE_PCT
               else "The daily record runs after a fetch: check Agent 1" if get_settings().demand_daily_enabled
               else "DEMAND_DAILY_ENABLED is off")
    mdb = _mdb()
    sig = _max(mdb["demand_signals"], "observed_on")
    open_t = mdb["demand_triggers"].count_documents({"status": {"$in": list(settings.OPEN_STATUSES)}})
    return [_c("Last recorded day", last or "never", level, why),
            _c("Days of history", str(st["snapshot_days"]), "info",
               "Scores show volume, not acceleration, for the first 28 days" if st["snapshot_days"] < 28 else None),
            _c("Last signal", sig.date().isoformat() if sig else "none", "info"),
            _c("Open opportunities", f"{open_t:,}", "info"),
            _c("News signals (SEC EDGAR)", "on" if get_settings().edgar_store_enabled else "off", "off"
               if not get_settings().edgar_store_enabled else "ok",
               None if get_settings().edgar_store_enabled else "Off until approved"),
            _c("News signals (USAspending contracts)", "on" if get_settings().usaspending_enabled else "off",
               "ok" if get_settings().usaspending_enabled else "off",
               None if get_settings().usaspending_enabled else "USASPENDING_ENABLED=false")]


def agent5(now: datetime) -> list[dict]:
    from app.config import get_settings
    from app.demand import tuning
    from app.forecast import forecast

    checks = []
    if not get_settings().forecast_enabled:
        checks.append(_c("Weekly forecast", "off", "off", "FORECAST_ENABLED=false"))
    else:
        doc = forecast.latest()
        if doc is None:
            checks.append(_c("Weekly forecast", "not run yet", "info", "Runs on Mondays from the scheduler"))
        else:
            age = (now.date() - datetime.fromisoformat(doc["week"]).date()).days
            checks.append(_c("Weekly forecast", f"{doc.get('status')} (week of {doc['week']})",
                             "warning" if age > 8 else "ok",
                             "No forecast saved this week" if age > 8 else doc.get("note")))
    tdoc = tuning.latest()
    checks.append(_c("Agent 4 tuning report", (tdoc or {}).get("status") or "not run yet", "info"))
    try:
        from app.forecast import offers

        items, probs = offers.pipeline(now.date())
        cal = probs["confirmed"]["resolved"]
        checks.append(_c("Offers pipeline", f"{len(items)} open requirements", "info",
                         f"Chances learn from finished requirements: {cal} so far"))
    except Exception as exc:  # the requirements collection may not exist yet
        checks.append(_c("Offers pipeline", "not available", "warning", str(exc)[:120]))
    return checks


AGENTS = (("1", "Market Radar", "agent1"), ("2", "Job Intelligence", "agent2"), ("3", "Offshore Feasibility", "agent3"),
          ("4", "Project Trigger Detective", "agent4"), ("5", "Demand Forecast", "agent5"))


def check(now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    out = []
    for num, name, fn_name in AGENTS:
        try:
            checks = globals()[fn_name](now)  # looked up at call time (tests replace one agent's check)
        except Exception as exc:  # one agent's check failing never hides the others
            checks = [_c("Health check", "failed", "critical", f"{exc.__class__.__name__}: {str(exc)[:160]}")]
        runs = []
        try:  # Agent Run trace (app/agent_runs.py): the last week, and the newest runs for the page
            from app import agent_runs

            st = agent_runs.stats(num, now)
            checks.append(_c("Runs (7 days)", f"{st['runs']} runs, {st['failed']} failed",
                             "warning" if st["failing_steps"] else "info",
                             "; ".join(f"last '{s}' failed: {e}" for s, e in st["errors"].items())[:300] or None))
            runs = agent_runs.recent(num, RUNS_SHOWN)
        except Exception as exc:
            checks.append(_c("Runs (7 days)", "not readable", "info", str(exc)[:120]))
        status = worst(checks)
        bad = [c for c in checks if c["level"] == status and status in ("warning", "critical")]
        summary = "; ".join(f"{c['label']}: {c['value']}" for c in bad) or "All checks OK"
        out.append({"agent": num, "name": name, "status": status, "summary": summary, "checks": checks, "runs": runs})
    overall = worst([{"level": a["status"]} for a in out])
    return {"status": overall, "agents": out, "checked_at": now.isoformat()}


def notify_problems(now: datetime | None = None, log=print) -> int:
    """After a fetch: a bell per agent that is warning / critical (once a day per agent and level)."""
    from app import notify

    report = check(now)
    sent = 0
    try:  # a source whose format changed: its own bell (the agent's summary only counts problems)
        from app.ingest.health import check as source_check
        from app.scheduler import get_schedule

        for p in source_check(None, get_schedule(), now):
            if p.get("kind") == "format" and notify.notify(
                    "agents", f"Source format changed? {p['display_name']}", p["message"], level=p["level"],
                    link="/admin/agents", key=f"source-format:{p['source']}", dedupe_hours=24, now=now, log=log):
                sent += 1
    except Exception as exc:
        log(f"[agents] source format check not run: {exc}")
    for a in report["agents"]:
        if a["status"] in ("warning", "critical"):
            if notify.notify("agents", f"Agent {a['agent']} ({a['name']}): {a['status']}", a["summary"],
                             level=a["status"], link="/admin/agents", key=f"agents:{a['agent']}:{a['status']}",
                             dedupe_hours=24, now=now, log=log):
                sent += 1
    return sent
