"""
Agent 5 v0: weekly hiring trend per skill area (design doc, "Methods": no prediction, counts and direction only).

Reads Agent 4's collections, writes nothing:
    demand_snapshots   new openings per day x company x skill area (only non-zero rows are stored)
    demand_runs        one row per recorded day: coverage_pct (+ rules_version from 1 Dec)

A week (Monday-Sunday, UTC) counts only when it is healthy (design doc, "Data health first"): at least
MIN_RECORDED_DAYS recorded days, every one at MIN_COVERAGE_PCT+ Agent 2 coverage, and no Agent 2 rules change
inside it. Other weeks are shown, marked, and never used in an average or a direction, so a broken fetch is never
read as a hiring drop. The week that is still running is left out.

    4-week average   mean of the last 4 weeks, only when all 4 are healthy
    direction        last 4 healthy-in-a-row weeks vs the 4 before; needs 8 healthy weeks (56 days), else
                     "Not enough history yet (N of 56 days)"

    weekly_trends(snapshots, runs, today, weeks=12) -> dict       pure: tests and the API share it
    trends(today=None, weeks=12) -> dict                          reads MongoDB, then weekly_trends
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from app.demand import projects, settings as demand_settings

MIN_RECORDED_DAYS = 6
MIN_COVERAGE_PCT = demand_settings.MIN_COVERAGE_PCT  # 90: Agent 4 records nothing below it anyway
WINDOW_WEEKS = 4
NEEDED_DAYS = 2 * WINDOW_WEEKS * 7  # 56
FLAT_PCT = 10.0  # a change within +-10% is "flat"


def week_start(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _day(value) -> date:
    return value.date() if isinstance(value, datetime) else value


def week_health(runs: dict[date, dict], week: date) -> dict:
    """Recorded days, lowest coverage and whether the Agent 2 rules changed inside the week (vs the day before it)."""
    days = [week + timedelta(days=i) for i in range(7)]
    rec = [runs[d] for d in days if d in runs]
    covs = [r.get("coverage_pct") for r in rec if r.get("coverage_pct") is not None]
    versions = [runs[d].get("rules_version") for d in [week - timedelta(days=1)] + days
                if d in runs and runs[d].get("rules_version")]
    changed = len(set(versions)) > 1
    reasons = []
    if len(rec) < MIN_RECORDED_DAYS:
        reasons.append(f"{len(rec)} of 7 days recorded")
    if covs and min(covs) < MIN_COVERAGE_PCT:
        reasons.append(f"coverage down to {min(covs):.0f}%")
    if changed:
        reasons.append("Agent 2 rules changed")
    return {"recorded_days": len(rec), "min_coverage": min(covs) if covs else None, "rules_changed": changed,
            "ok": not reasons, "note": "; ".join(reasons) or None}


def _direction(counts: list[int | None]) -> dict | None:
    """Last WINDOW_WEEKS healthy weeks vs the WINDOW_WEEKS before them (all 8 healthy and in a row)."""
    if len(counts) < 2 * WINDOW_WEEKS:
        return None
    recent, before = counts[-WINDOW_WEEKS:], counts[-2 * WINDOW_WEEKS:-WINDOW_WEEKS]
    if any(c is None for c in recent + before):
        return None
    r, b = sum(recent), sum(before)
    if b == 0:
        pct = None if r == 0 else 100.0
    else:
        pct = round(100.0 * (r - b) / b, 1)
    label = "flat" if pct is None or abs(pct) < FLAT_PCT else ("up" if pct > 0 else "down")
    return {"recent": r, "before": b, "change_pct": pct, "label": label}


def weekly_trends(snapshots, runs, today: date, weeks: int = 12) -> dict:
    """snapshots: rows with day, role_family, new_openings; runs: rows with day, coverage_pct, rules_version."""
    run_by_day = {_day(r["day"]): r for r in runs}
    last_full = week_start(today) - timedelta(days=7)  # the running week is left out
    starts = [last_full - timedelta(days=7 * i) for i in range(weeks - 1, -1, -1)]
    first = starts[0]
    health = {w: week_health(run_by_day, w) for w in starts}

    counts: dict[str, dict[date, int]] = {}
    for s in snapshots:
        fam = s.get("role_family")
        if not fam or fam in demand_settings.EXCLUDED_FAMILIES:
            continue
        d = _day(s["day"])
        w = week_start(d)
        if first <= w <= last_full:
            counts.setdefault(fam, {}).setdefault(w, 0)
            counts[fam][w] += s.get("new_openings") or 0

    recorded = sorted(d for d in run_by_day if d <= last_full + timedelta(days=6))
    history_days = len(recorded)
    families = []
    for fam in sorted(counts):
        series, healthy = [], []
        for w in starts:
            h = health[w]
            n = counts[fam].get(w, 0)
            healthy.append(n if h["ok"] else None)
            window = healthy[-WINDOW_WEEKS:]
            avg = (round(sum(window) / WINDOW_WEEKS, 1)
                   if len(window) == WINDOW_WEEKS and all(c is not None for c in window) else None)
            series.append({"week": w.isoformat(), "new_openings": n if h["ok"] else None, "raw_new_openings": n,
                           "ok": h["ok"], "avg4": avg})
        families.append({"role_family": fam, "label": projects.label(fam), "weeks": series,
                         "direction": _direction(healthy)})
    families.sort(key=lambda f: (f["direction"] is None,
                                 -((f["direction"] or {}).get("change_pct") or 0),
                                 -sum(c["raw_new_openings"] for c in f["weeks"])))
    enough = any(f["direction"] for f in families)
    return {
        "weeks": [{"week": w.isoformat(), **health[w]} for w in starts],
        "families": families,
        "history_days": history_days,
        "needed_days": NEEDED_DAYS,
        "enough_history": enough,
        "note": None if enough else f"Not enough history yet ({min(history_days, NEEDED_DAYS)} of {NEEDED_DAYS} days)",
    }


def trends(today: date | None = None, weeks: int = 12) -> dict:
    """Read Agent 4's snapshots and runs for the window, then weekly_trends (read only)."""
    from app.demand.store import D, _mdb

    today = today or datetime.now(timezone.utc).date()
    lo = week_start(today) - timedelta(days=7 * weeks + 1)
    mdb = _mdb()
    snaps = mdb["demand_snapshots"].find({"day": {"$gte": D(lo)}}, {"day": 1, "role_family": 1, "new_openings": 1})
    runs = mdb["demand_runs"].find({"day": {"$gte": D(lo)}}, {"day": 1, "coverage_pct": 1, "rules_version": 1})
    return weekly_trends(list(snaps), list(runs), today, weeks)
