"""
Agent Run trace (System 1 plan, entity "Agent Run"; 2 Dec): one record per real run of an agent's step, so the
Agents Health page shows what each agent did, when, and when it started failing.

    traced(agent, step, fn, *args, **kwargs)   run fn, record it, return its result (an exception is recorded, then
                                               raised again so the caller's own handling stays as it was)
    record(agent, step, status, started, finished, summary=None, error=None)
    recent(agent, limit) / stats(agent, days)

Quiet runs are NOT recorded: a step that returns None, False or {"skipped": ...} (not due today, switched off) did nothing.
A result {"error": ...} is recorded as failed. The summary keeps the result's numbers and short texts (one level of
nesting flattened, at most 20 values), never documents or personal data.

Collection agent_runs (history: written to the active cluster), kept KEEP_DAYS (30) days; pruned once a day.
Agents: "1" Market Radar, "2" Job Intelligence, "3" Offshore, "4" Trigger Detective, "5" Forecast.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

COLLECTION = "agent_runs"
KEEP_DAYS = 30
SUMMARY_MAX = 20
_pruned = {"day": None}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def summarize(result) -> dict:
    """Numbers, booleans and short texts of a step's result (one level of nesting flattened as 'a.b')."""
    out: dict = {}

    def put(key, value):
        if len(out) >= SUMMARY_MAX:
            return
        if isinstance(value, bool) or isinstance(value, (int, float)):
            out[key] = value
        elif isinstance(value, str) and value:
            out[key] = value[:120]

    if isinstance(result, dict):
        for k, v in result.items():
            if isinstance(v, dict):
                for k2, v2 in v.items():
                    put(f"{k}.{k2}", v2)
            elif isinstance(v, (list, tuple)):
                put(k, len(v))
            else:
                put(k, v)
    elif isinstance(result, (list, tuple)):
        put("items", len(result))
    elif result is not None:
        put("result", result if isinstance(result, (int, float, bool)) else str(result))
    return out


def record(agent: str, step: str, status: str, started: datetime, finished: datetime | None = None,
           summary: dict | None = None, error: str | None = None) -> None:
    """Never raises: tracing must not break the work it traces."""
    try:
        from app.mongo import router

        finished = finished or _now()
        router.collection_for_write(COLLECTION).insert_one({
            "agent": str(agent), "step": step, "status": status, "started_at": started, "finished_at": finished,
            "seconds": round((finished - started).total_seconds(), 1), "summary": summary or {},
            "error": (error or None) and error[:300]})
        _prune(finished)
    except Exception:
        pass


def _prune(now: datetime) -> None:
    if _pruned["day"] == now.date():
        return
    _pruned["day"] = now.date()
    from app.mongo import router

    for col in router.collections_for_read(COLLECTION):
        col.delete_many({"started_at": {"$lt": now - timedelta(days=KEEP_DAYS)}})


def _quiet(result) -> bool:
    return result is None or result is False or (isinstance(result, dict) and "skipped" in result and "error" not in result)


def traced(agent: str, step: str, fn, *args, **kwargs):
    started = _now()
    try:
        result = fn(*args, **kwargs)
    except Exception as exc:
        record(agent, step, "failed", started, error=f"{exc.__class__.__name__}: {exc}")
        raise
    if not _quiet(result):
        err = result.get("error") if isinstance(result, dict) else None
        record(agent, step, "failed" if err else "ok", started, summary=summarize(result),
               error=str(err) if err else None)
    return result


def _aware(dt):
    return dt.replace(tzinfo=timezone.utc) if isinstance(dt, datetime) and dt.tzinfo is None else dt


def recent(agent: str | None = None, limit: int = 20, step: str | None = None) -> list[dict]:
    """Newest first, from every cluster."""
    from app.mongo import router

    flt = {}
    if agent:
        flt["agent"] = str(agent)
    if step:
        flt["step"] = step
    rows = []
    for col in router.collections_for_read(COLLECTION):
        rows += list(col.find(flt).sort([("started_at", -1), ("_id", -1)]).limit(limit))
    # newest first; runs in the same millisecond keep their insert order (_id), as stats() does
    rows.sort(key=lambda r: (_aware(r["started_at"]), r["_id"]), reverse=True)
    out = []
    for r in rows[:limit]:
        r = {k: v for k, v in r.items() if k != "_id"}
        out.append({**r, "started_at": _aware(r["started_at"]).isoformat(),
                    "finished_at": _aware(r["finished_at"]).isoformat() if r.get("finished_at") else None})
    return out


def stats(agent: str, now: datetime | None = None, days: int = 7) -> dict:
    """{runs, failed, last_failed: the newest run of some step failed (and no newer ok run of that step)}."""
    from app.mongo import router

    now = now or _now()
    runs, failed, last_by_step = 0, 0, {}
    for col in router.collections_for_read(COLLECTION):
        for r in col.find({"agent": str(agent), "started_at": {"$gte": now - timedelta(days=days)}},
                          {"step": 1, "status": 1, "started_at": 1, "error": 1}):
            runs += 1
            failed += r["status"] == "failed"
            prev = last_by_step.get(r["step"])
            if prev is None or (_aware(r["started_at"]), r["_id"]) > (_aware(prev["started_at"]), prev["_id"]):
                last_by_step[r["step"]] = r
    failing = sorted(s for s, r in last_by_step.items() if r["status"] == "failed")
    return {"runs": runs, "failed": failed, "failing_steps": failing,
            "errors": {s: last_by_step[s].get("error") for s in failing}}
