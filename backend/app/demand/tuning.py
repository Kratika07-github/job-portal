"""
Agent 4 tuning report (PR 4 foundation, 1 Dec). Built before there is data so that it switches itself on: the
scheduler's maintenance thread calls run_if_due() and every week (Monday on) one `demand_tuning` document is saved.

    collecting   fewer than READY_DAYS recorded Agent 4 days (demand_runs): nothing to tune yet
    ready        enough days: the report has the numbers below. The first time it is ready the admins get a bell.

What the report has (all from Agent 4's own tables, replayed day by day with score.py, nothing is changed):
    weeks        per week: velocity signals, how many were only volume (low history), would-be prioritized
    spread       score / F percentiles of the signals of the last READY_DAYS days, and their Agent 3 label mix
    what_if      one setting at a time (the others as now): signals per day and companies prioritized per week
                 for ACCELERATION_V, MIN_RECENT and PRIORITIZED_SCORE options
    feedback     triggers people judged: good = buyer_qualification / confirmed status or a reply (or further) in
                 the sales steps; bad = rejected, or lost for no_offshore / not_a_fit. Per threshold option:
                 how many good and bad are above it
    suggestion   only with MIN_JUDGED+ judged triggers (MIN_GOOD good): the threshold with the best share of good
                 ones that still keeps KEEP_GOOD of the good ones. Otherwise "not enough sales feedback (n of 20)"

The suggestion is never applied by itself: the numbers in settings.py decide the sales queue, so a person reads the
report and changes them (one line each). DEMAND_TUNING_ENABLED=false turns the weekly report off.

    replay(...) / fires(...) / what_if(...) / judge(...) / suggest(...) / state(...)   pure: tests share them
    build(today) -> dict           reads the tables
    run_weekly(today) / run_if_due(log) / latest()
"""

from __future__ import annotations

import threading
from datetime import date, datetime, timedelta, timezone

from app.demand import ledger, score, settings

COLLECTION = "demand_tuning"
READY_DAYS = 28  # recorded days before the report means anything (= MIN_HISTORY_DAYS: before that it is all volume)
MIN_JUDGED = 20  # judged triggers before a threshold is suggested
MIN_GOOD = 5
KEEP_GOOD = 0.7  # a suggested threshold keeps at least 70% of the good triggers above it
OPTIONS = {"acceleration_v": (1.5, 2.0, 2.5, 3.0), "min_recent": (3, 4, 5), "prioritized_score": (25.0, 30.0, 35.0, 40.0)}
GOOD_STATUSES = ("buyer_qualification", "confirmed")
BAD_STATUSES = ("rejected",)
GOOD_FROM_STAGE = "reply"  # a reply or any later sales step
BAD_LOST = ("no_offshore", "not_a_fit")

_lock = threading.Lock()


def current() -> dict:
    return {"acceleration_v": settings.ACCELERATION_V, "min_recent": settings.MIN_RECENT,
            "prioritized_score": settings.PRIORITIZED_SCORE}


def state(recorded_days: int) -> tuple[str, str]:
    if recorded_days < READY_DAYS:
        return "collecting", f"Tuning report: collecting data ({recorded_days} of {READY_DAYS} recorded days)"
    return "ready", f"Tuning report ready ({recorded_days} recorded days)"


# ---------------------------------------------------------------------------------------------------- pure parts
def replay(new_rows: dict, run_days: list[date], starts: dict, credibility: dict, days: list[date]) -> list[dict]:
    """
    Every company x role family that had at least the lowest MIN_RECENT option of new openings in the 14 days up to
    each day in `days`, scored as Agent 4 would have scored it that day.

    new_rows      {(company_key, family): {day: (new_openings, {label: n})}}   (snapshot days with new openings)
    run_days      recorded days (demand_runs), sorted
    starts        {company_key: history_start}
    credibility   {company_key: C credibility points}
    """
    lowest = min(OPTIONS["min_recent"])
    out = []
    for day in days:
        recent_lo = day - timedelta(days=settings.RECENT_DAYS - 1)
        base_lo = recent_lo - timedelta(days=settings.BASELINE_DAYS)
        for (key, family), by_day in new_rows.items():
            if score.excluded_from_triggers(key, family):
                continue
            r = b = 0
            classes: dict[str, int] = {}
            newest = None
            for d, (n, cls) in by_day.items():
                if recent_lo <= d <= day:
                    r += n
                    newest = d if newest is None or d > newest else newest
                    for label, k in cls.items():
                        classes[label] = classes.get(label, 0) + k
                elif base_lo <= d < recent_lo:
                    b += n
            if r < lowest:
                continue
            start = starts.get(key)
            history = (day - start).days + 1 if start and start <= day else 0
            baseline_days = sum(1 for d in run_days if base_lo <= d < recent_lo and (start is None or d >= start))
            ev = score.evaluate(r, b, history, baseline_days, min_recent=lowest)
            h = score.h_score(ev["velocity"], r, ev["low_history"])
            f = score.f_score(r, classes)
            c = score.c_score(credibility.get(key, settings.CREDIBILITY_BOARD),
                              score.freshness((day - (newest or recent_lo)).days))
            out.append({"day": day, "company_key": key, "role_family": family, "recent": r, "baseline": b,
                        "velocity": ev["velocity"], "low_history": ev["low_history"], "classes": classes,
                        "h": h, "f": f, "c": c, "score": score.total(h, f, c),
                        "excluded": score.excluded_reason(r, classes.get("Restricted", 0)) is not None})
    return out


def fires(row: dict, min_recent: float, acceleration_v: float) -> bool:
    """Trigger C with other thresholds (the same rule as score.evaluate)."""
    if row["recent"] < min_recent:
        return False
    if row["low_history"]:
        return row["recent"] >= settings.LOW_HISTORY_MIN_RECENT
    return row["velocity"] >= acceleration_v


def _counts(rows: list[dict], days: int, params: dict) -> dict:
    fired = [r for r in rows if fires(r, params["min_recent"], params["acceleration_v"])]
    prio = {(r["company_key"], r["role_family"]) for r in fired
            if not r["excluded"] and r["score"] >= params["prioritized_score"]}
    weeks = max(days / 7.0, 1.0)
    return {"signals_per_day": round(len(fired) / max(days, 1), 1),
            "prioritized_per_week": round(len(prio) / weeks, 1),
            "companies_prioritized": len({k for k, _ in prio})}


def what_if(rows: list[dict], days: int) -> dict:
    """One setting at a time, the others as now."""
    now = current()
    out = {"now": {**now, **_counts(rows, days, now)}}
    for name, values in OPTIONS.items():
        out[name] = [{"value": v, "is_now": v == now[name], **_counts(rows, days, {**now, name: v})} for v in values]
    return out


def _pct(values: list[float], q: float) -> float | None:
    if not values:
        return None
    values = sorted(values)
    i = min(len(values) - 1, max(0, round(q * (len(values) - 1))))
    return values[i]


def spread(rows: list[dict]) -> dict:
    now = current()
    fired = [r for r in rows if fires(r, now["min_recent"], now["acceleration_v"])]
    labels: dict[str, int] = {}
    for r in fired:
        for k, v in r["classes"].items():
            labels[k] = labels.get(k, 0) + v
    return {"signals": len(fired),
            "score": {f"p{q}": _pct([r["score"] for r in fired], q / 100) for q in (25, 50, 75, 90)},
            "f": {f"p{q}": _pct([r["f"] for r in fired], q / 100) for q in (25, 50, 75, 90)},
            "low_history_pct": round(100.0 * sum(r["low_history"] for r in fired) / len(fired), 1) if fired else None,
            "labels": labels}


def weekly(rows: list[dict], week_start) -> list[dict]:
    now = current()
    weeks: dict[str, dict] = {}
    for r in rows:
        if not fires(r, now["min_recent"], now["acceleration_v"]):
            continue
        w = weeks.setdefault(week_start(r["day"]).isoformat(), {"signals": 0, "volume_only": 0, "prio": set()})
        w["signals"] += 1
        w["volume_only"] += int(r["low_history"])
        if not r["excluded"] and r["score"] >= now["prioritized_score"]:
            w["prio"].add((r["company_key"], r["role_family"]))
    return [{"week": k, "signals": v["signals"], "volume_only": v["volume_only"], "would_prioritize": len(v["prio"])}
            for k, v in sorted(weeks.items())]


def judge(trigger: dict, stages: list[str], lost_reasons: list[str]) -> str | None:
    """good / bad / None (not judged) for one trigger, from its status and its sales steps."""
    from app.demand import outcomes

    order = outcomes.STAGES
    reached = [s for s in stages if s in order and s != "lost"]
    if trigger.get("status") in GOOD_STATUSES or any(order.index(s) >= order.index(GOOD_FROM_STAGE) for s in reached):
        return "good"
    if trigger.get("status") in BAD_STATUSES or any(r in BAD_LOST for r in lost_reasons):
        return "bad"
    return None


def feedback(judged: list[dict]) -> dict:
    """judged: [{"verdict": good|bad, "score": x, "velocity": v, "low_history": bool}] -> per option counts."""
    accel = [j for j in judged if not j.get("low_history")]
    return {"judged": len(judged), "good": sum(j["verdict"] == "good" for j in judged),
            "prioritized_score": feedback_table(judged, "score", OPTIONS["prioritized_score"]),
            "acceleration_v": feedback_table(accel, "velocity", OPTIONS["acceleration_v"])}


def feedback_table(judged: list[dict], field: str, values) -> list[dict]:
    rows = []
    for v in values:
        above = [j for j in judged if (j.get(field) or 0) >= v]
        good = sum(j["verdict"] == "good" for j in above)
        rows.append({"value": v, "good": good, "bad": len(above) - good,
                     "good_share": round(100.0 * good / len(above), 1) if above else None})
    return rows


def suggest(fb: dict) -> dict:
    """A threshold per setting from the sales feedback, or why not yet. Never applied by itself."""
    if fb["judged"] < MIN_JUDGED or fb["good"] < MIN_GOOD:
        return {"ready": False, "note": f"Not enough sales feedback yet ({fb['judged']} of {MIN_JUDGED} judged "
                                        f"opportunities, {fb['good']} of {MIN_GOOD} good)"}
    now = current()
    out: dict = {"ready": True, "changes": {}}
    for name in ("prioritized_score", "acceleration_v"):
        table = fb[name]
        total_good = max((r["good"] for r in table), default=0)
        ok = [r for r in table if r["good_share"] is not None and total_good and r["good"] >= KEEP_GOOD * total_good]
        if not ok:
            continue
        top = max(r["good_share"] for r in ok)
        tied = [r for r in ok if r["good_share"] == top]  # equal share: stay as now, else the nearest change
        best = min(tied, key=lambda r: abs(r["value"] - now[name]))
        if best["value"] != now[name]:
            out["changes"][name] = {"now": now[name], "suggested": best["value"], "good_share": best["good_share"],
                                    "keeps_good": f"{best['good']} of {total_good}"}
    out["note"] = ("Suggested changes: " + ", ".join(f"{k} {v['now']} -> {v['suggested']}" for k, v in
                                                     out["changes"].items())) if out["changes"] else \
        "The sales feedback agrees with the current settings"
    return out


# ------------------------------------------------------------------------------------------------------- database
def _mdb():
    from app.mongo.client import main_db

    return main_db()


def _read(today: date) -> dict:
    from app.demand import outcomes, store

    mdb = _mdb()
    run_days = sorted(store.day_of(r["day"]) for r in mdb["demand_runs"].find({}, {"day": 1}))
    days = [d for d in run_days if d > today - timedelta(days=READY_DAYS)]
    lo = (days[0] if days else today) - timedelta(days=settings.RECENT_DAYS + settings.BASELINE_DAYS)
    new_rows: dict = {}
    columns = {v: k for k, v in ledger.CLASSES.items()}
    for r in mdb["demand_snapshots"].find({"day": {"$gte": store.D(lo)}, "new_openings": {"$gt": 0}}):
        cls = {columns[c]: r.get(c) or 0 for c in ledger.CLASS_COLUMNS if r.get(c)}
        new_rows.setdefault((r["company_key"], r["role_family"]), {})[store.day_of(r["day"])] = (r["new_openings"], cls)
    starts = {c["_id"]: store.day_of(c.get("history_start")) for c in mdb["demand_companies"].find({}, {"history_start": 1})}
    sources: dict[str, set] = {}
    for row in mdb["opening_ledger"].find({}, {"company_key": 1, "sources": 1}):
        sources.setdefault(row["company_key"], set()).update(s for s in (row.get("sources") or "").split(",") if s)
    cred = {k: score.credibility(v) for k, v in sources.items()}

    judged = []
    steps: dict[int, tuple[list, list]] = {}
    from app.mongo import router

    for col in router.collections_for_read(outcomes.COLLECTION):
        for o in col.find({"trigger_id": {"$ne": None}}, {"trigger_id": 1, "stage": 1, "lost_reason": 1}):
            st, lost = steps.setdefault(o["trigger_id"], ([], []))
            st.append(o.get("stage"))
            if o.get("lost_reason"):
                lost.append(o["lost_reason"])
    for t in mdb["demand_triggers"].find({}, {"status": 1, "score": 1, "metrics": 1}):
        st, lost = steps.get(t["_id"], ([], []))
        verdict = judge(t, st, lost)
        if verdict:
            m = t.get("metrics") or {}
            judged.append({"verdict": verdict, "score": t.get("score"), "velocity": m.get("velocity"),
                           "low_history": bool(m.get("low_history"))})
    return {"run_days": run_days, "days": days, "new_rows": new_rows, "starts": starts, "cred": cred, "judged": judged}


def build_from(data: dict, today: date) -> dict:
    from app.forecast import trends

    status, note = state(len(data["run_days"]))
    week = trends.week_start(today).isoformat()
    doc = {"_id": week, "week": week, "status": status, "note": note, "recorded_days": len(data["run_days"]),
           "needed_days": READY_DAYS, "settings_now": current(), "version": settings.VERSION}
    if status != "ready":
        return doc
    rows = replay(data["new_rows"], data["run_days"], data["starts"], data["cred"], data["days"])
    fb = feedback(data["judged"])
    doc.update({"days": [d.isoformat() for d in (data["days"][0], data["days"][-1])],
                "weeks": weekly(rows, trends.week_start), "spread": spread(rows),
                "what_if": what_if(rows, len(data["days"])), "feedback": fb, "suggestion": suggest(fb)})
    return doc


def build(today: date | None = None) -> dict:
    today = today or datetime.now(timezone.utc).date()
    return build_from(_read(today), today)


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


def _bell(before: dict | None, doc: dict, log) -> None:
    from app.notify import notify

    if doc["status"] != "ready":
        return
    if not before or before.get("status") != "ready":
        notify("agent4.tuning", "Agent 4: tuning report is ready",
               f"{doc['recorded_days']} recorded days. See how many opportunities other thresholds would give.",
               level="info", link="/opportunities", key=f"agent4.tuning.ready.{doc['week']}", log=log)
    sug = doc.get("suggestion") or {}
    had = ((before or {}).get("suggestion") or {}).get("changes")
    if sug.get("changes") and sug["changes"] != had:
        notify("agent4.tuning", "Agent 4: sales feedback suggests new thresholds", sug["note"],
               level="info", link="/opportunities", key=f"agent4.tuning.suggest.{doc['week']}", log=log)


def run_weekly(today: date | None = None, log=print) -> dict:
    """Build this week's report and save it once (a second run in the same week changes nothing)."""
    from app.forecast import trends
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
        log(f"[tuning] not saved: {exc.__class__.__name__}")
        return _find_week(week) or doc
    log(f"[tuning] week {week}: {doc['note']}")
    _bell(before, doc, log)
    return doc


def run_if_due(log=print) -> bool:
    """Called by the scheduler's maintenance thread: once per week (Monday on)."""
    from app.config import get_settings
    from app.forecast import trends

    if not get_settings().demand_tuning_enabled or not _lock.acquire(blocking=False):
        return False
    try:
        if _find_week(trends.week_start(datetime.now(timezone.utc).date()).isoformat()) is not None:
            return False
        run_weekly(log=log)
        return True
    finally:
        _lock.release()


def public(doc: dict | None) -> dict:
    if doc is None:
        return {"status": "collecting", "note": f"Tuning report: collecting data (0 of {READY_DAYS} recorded days)",
                "recorded_days": 0, "needed_days": READY_DAYS, "settings_now": current()}
    return {k: v for k, v in doc.items() if k not in ("_id", "created_at")}
