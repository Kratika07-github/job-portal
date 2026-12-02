"""
Agent 5 v1: next 4 weeks of new tech openings per skill area (design doc, "Methods" and "How we measure accuracy").

Built on 1 Dec, before there is data, so that it switches itself on: every Monday the scheduler calls run_if_due();
it saves one `forecasts` document per week (history collection) and says what state the forecast is in:

    collecting   fewer than READY_WEEKS complete weeks in a row (trends.py decides which weeks are complete)
    held_back    enough weeks, but on past data the forecast is not better than the plain guess
                 "next 4 weeks = last 4 weeks", or the backtest has fewer than MIN_BACKTEST_POINTS points
    live         enough weeks AND it beats the plain guess on past data: the page shows it

The day it turns live (and if it later falls back) the admins get a bell notification.

Method per skill area (needs the last 8 weeks complete):
    last4, prev4   new openings of the last 4 weeks and of the 4 before
    trend          (last4 + 1) / (prev4 + 1), capped to 0.67 .. 1.5, then halved towards 1 (damped)
    total          next 4 weeks = last4 x trend
    range          total +- 1.28 x 2 x the spread (standard deviation) of the last 8 weekly counts: about 8 in 10
Backtest: at every past week with 8 complete weeks before it and 4 after, the same method vs what happened,
next to the plain guess. Mean absolute error of both, and how often the real total fell inside the range.

    predict(counts) / backtest(counts) / state(...)     pure: tests share them
    build(today) -> dict                                reads Agent 4's snapshots through trends.weekly_trends
    run_weekly(today) -> dict                           build + save (once per week) + bell
    run_if_due(log)                                     called by the scheduler; FORECAST_ENABLED=false turns it off
    latest() / accuracy(today)                          for the API
"""

from __future__ import annotations

import math
import threading
from datetime import date, datetime, timedelta, timezone

from app.forecast import trends

COLLECTION = "forecasts"
HORIZON = 4  # weeks ahead
NEEDED = 2 * trends.WINDOW_WEEKS  # 8 complete weeks for one forecast
READY_WEEKS = 12  # complete weeks in a row before the forecast may go live
MIN_BACKTEST_POINTS = 10  # backtest points (all skill areas together) before it may go live
HISTORY_WEEKS = 26  # weeks read for the backtest
TREND_CAP = (0.67, 1.5)
Z80 = 1.28  # about 8 in 10 inside the range

_lock = threading.Lock()


def predict(counts: list[int | None]) -> dict | None:
    """Next HORIZON weeks from weekly counts (oldest first). None unless the last NEEDED weeks are complete."""
    last = counts[-NEEDED:]
    if len(last) < NEEDED or any(c is None for c in last):
        return None
    prev4, last4 = sum(last[:4]), sum(last[4:])
    ratio = min(max((last4 + 1) / (prev4 + 1), TREND_CAP[0]), TREND_CAP[1])
    trend = 1 + 0.5 * (ratio - 1)
    total = last4 * trend
    mean = sum(last) / NEEDED
    sd = math.sqrt(sum((c - mean) ** 2 for c in last) / (NEEDED - 1))
    spread = Z80 * 2 * sd  # 4 weeks ahead: sqrt(4) x the weekly spread
    return {"total": round(total, 1), "low": round(max(0.0, total - spread), 1), "high": round(total + spread, 1),
            "weekly": round(total / HORIZON, 1), "last4": last4, "prev4": prev4, "trend": round(trend, 3)}


def backtest(counts: list[int | None]) -> list[dict]:
    """Every past point with NEEDED complete weeks before it and HORIZON complete weeks after it."""
    points = []
    for t in range(NEEDED, len(counts) - HORIZON + 1):
        after = counts[t:t + HORIZON]
        p = predict(counts[:t])
        if p is None or any(c is None for c in after):
            continue
        actual = sum(after)
        plain = sum(counts[t - 4:t])
        points.append({"actual": actual, "forecast": p["total"], "plain": plain,
                       "inside": p["low"] <= actual <= p["high"]})
    return points


def score(points: list[dict]) -> dict:
    n = len(points)
    if not n:
        return {"points": 0, "mae_forecast": None, "mae_plain": None, "inside_pct": None}
    return {"points": n,
            "mae_forecast": round(sum(abs(p["forecast"] - p["actual"]) for p in points) / n, 2),
            "mae_plain": round(sum(abs(p["plain"] - p["actual"]) for p in points) / n, 2),
            "inside_pct": round(100.0 * sum(p["inside"] for p in points) / n, 1)}


def complete_run(weeks: list[dict]) -> int:
    """Complete weeks in a row, counted back from the last full week."""
    n = 0
    for w in reversed(weeks):
        if not w["ok"]:
            break
        n += 1
    return n


def state(ready_weeks: int, bt: dict) -> tuple[str, str]:
    if ready_weeks < READY_WEEKS:
        return "collecting", f"Forecast: collecting data ({ready_weeks} of {READY_WEEKS} complete weeks)"
    if bt["points"] < MIN_BACKTEST_POINTS:
        return "held_back", f"Forecast held back: {bt['points']} of {MIN_BACKTEST_POINTS} past checks so far"
    if bt["mae_forecast"] > bt["mae_plain"]:
        return "held_back", ("Forecast held back: on past data it is not yet better than "
                             "\"next 4 weeks = last 4 weeks\"")
    return "live", None


def build_from(t: dict, today: date) -> dict:
    """The forecast document from trends.weekly_trends output (pure)."""
    ready = complete_run(t["weeks"])
    families, points = [], []
    for f in t["families"]:
        counts = [w["new_openings"] for w in f["weeks"]]
        points += backtest(counts)
        p = predict(counts)
        if p is not None:
            families.append({"role_family": f["role_family"], "label": f["label"], **p})
    families.sort(key=lambda x: -x["total"])
    bt = score(points)
    status, note = state(ready, bt)
    week = trends.week_start(today)
    return {"_id": week.isoformat(), "week": week.isoformat(), "status": status, "note": note,
            "ready_weeks": ready, "needed_weeks": READY_WEEKS, "backtest": bt, "families": families,
            "horizon_weeks": HORIZON, "covers": [(week + timedelta(days=7 * i)).isoformat() for i in range(HORIZON)]}


def _read_trends(today: date) -> dict:
    from app.demand.store import D, _mdb

    lo = trends.week_start(today) - timedelta(days=7 * HISTORY_WEEKS + 1)
    mdb = _mdb()
    snaps = mdb["demand_snapshots"].find({"day": {"$gte": D(lo)}}, {"day": 1, "role_family": 1, "new_openings": 1})
    runs = mdb["demand_runs"].find({"day": {"$gte": D(lo)}}, {"day": 1, "coverage_pct": 1, "rules_version": 1})
    return trends.weekly_trends(list(snaps), list(runs), today, HISTORY_WEEKS)


def build(today: date | None = None) -> dict:
    today = today or datetime.now(timezone.utc).date()
    return build_from(_read_trends(today), today)


def _cols():
    from app.mongo import router

    return router.collections_for_read(COLLECTION)


def _find_week(week: str) -> dict | None:
    for col in _cols():
        d = col.find_one({"_id": week})
        if d is not None:
            return d
    return None


def latest() -> dict | None:
    docs = [d for col in _cols() for d in col.find({}).sort("week", -1).limit(1)]
    return max(docs, key=lambda d: d["week"]) if docs else None


def run_weekly(today: date | None = None, log=print) -> dict:
    """Build this week's forecast and save it once (a second run in the same week changes nothing)."""
    from app.mongo import router

    today = today or datetime.now(timezone.utc).date()
    week = trends.week_start(today).isoformat()
    have = _find_week(week)
    if have is not None:
        return have
    before = latest()
    doc = {**build(today), "created_at": datetime.now(timezone.utc)}
    try:
        router.collection_for_write(COLLECTION).insert_one(doc)
    except Exception as exc:  # another worker saved it first
        log(f"[forecast] not saved: {exc.__class__.__name__}")
        return _find_week(week) or doc
    log(f"[forecast] week {week}: {doc['status']} ({doc['ready_weeks']} complete weeks, "
        f"backtest {doc['backtest']['points']} points)")
    try:  # plan section 7: forecast.updated (one per week)
        from app.mongo import radar

        radar.write_events([{
            "event_type": "forecast.updated", "source": "agent5", "source_job_id": None, "job_id": None, "company": None,
            "payload": {"week": week, "status": doc["status"], "ready_weeks": doc["ready_weeks"],
                        "families": len(doc.get("families") or []),
                        "next_4_weeks": round(sum((f.get("total") or 0) for f in (doc.get("families") or [])), 1)
                                        if doc["status"] == "live" else None},
            "run_id": None, "correlation_id": f"forecast:{week}", "idempotency_key": f"forecast.updated:{week}",
            "producer_version": "agent5/forecast-v1"}], log=log)
    except Exception as exc:
        log(f"[forecast] event not written: {exc}")
    _bell(before, doc, log)
    return doc


def _bell(before: dict | None, doc: dict, log) -> None:
    from app.notify import notify

    was_live = bool(before and before.get("status") == "live")
    if doc["status"] == "live" and not was_live:
        bt = doc["backtest"]
        notify("agent5.forecast", "Agent 5: demand forecast is live",
               f"{len(doc['families'])} skill areas. On past data: off by {bt['mae_forecast']} openings on average "
               f"(plain guess {bt['mae_plain']}), real total inside the range {bt['inside_pct']}% of the time.",
               level="info", link="/outlook", key=f"agent5.forecast.live.{doc['week']}", log=log)
    elif was_live and doc["status"] != "live":
        notify("agent5.forecast", "Agent 5: forecast held back again", doc.get("note") or "",
               level="warning", link="/outlook", key=f"agent5.forecast.back.{doc['week']}", log=log)


def run_if_due(log=print) -> bool:
    """Called by the scheduler's maintenance thread: on Monday or later in a week without a saved forecast, run."""
    from app.config import get_settings

    if not get_settings().forecast_enabled or not _lock.acquire(blocking=False):
        return False
    try:
        week = trends.week_start(datetime.now(timezone.utc).date()).isoformat()
        if _find_week(week) is not None:
            return False
        run_weekly(log=log)
        return True
    finally:
        _lock.release()


def public(doc: dict | None) -> dict:
    """What the page gets: the numbers only while live; otherwise the state and why."""
    if doc is None:
        return {"status": "collecting", "note": f"Forecast: collecting data (0 of {READY_WEEKS} complete weeks)",
                "week": None, "families": [], "ready_weeks": 0, "needed_weeks": READY_WEEKS}
    out = {k: doc.get(k) for k in ("status", "note", "week", "ready_weeks", "needed_weeks", "horizon_weeks", "covers")}
    out["families"] = doc.get("families", []) if doc.get("status") == "live" else []
    out["backtest"] = doc.get("backtest")
    return out


def accuracy(today: date | None = None, limit: int = 12) -> list[dict]:
    """Saved forecasts whose 4 weeks are over, against what happened (complete weeks only). Admin page / API."""
    today = today or datetime.now(timezone.utc).date()
    t = _read_trends(today)
    actual: dict[tuple[str, str], int | None] = {}
    for f in t["families"]:
        for w in f["weeks"]:
            actual[(f["role_family"], w["week"])] = w["new_openings"]
    last_full = (trends.week_start(today) - timedelta(days=7)).isoformat()
    docs = sorted((d for col in _cols() for d in col.find({})), key=lambda d: d["week"], reverse=True)
    out = []
    for d in docs:
        covers = d.get("covers") or []
        if not covers or covers[-1] > last_full:
            continue  # its 4 weeks are not over yet
        rows = []
        for f in d.get("families", []):
            got = [actual.get((f["role_family"], w)) for w in covers]
            if any(g is None for g in got):
                continue
            real = sum(got)
            rows.append({"role_family": f["role_family"], "label": f["label"], "forecast": f["total"],
                         "low": f["low"], "high": f["high"], "actual": real, "inside": f["low"] <= real <= f["high"]})
        out.append({"week": d["week"], "status": d.get("status"), "rows": rows,
                    "mae": round(sum(abs(r["forecast"] - r["actual"]) for r in rows) / len(rows), 2) if rows else None,
                    "inside_pct": round(100.0 * sum(r["inside"] for r in rows) / len(rows), 1) if rows else None})
        if len(out) >= limit:
            break
    return out
