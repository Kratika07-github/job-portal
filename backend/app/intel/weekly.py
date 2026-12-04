"""
Agent 2 weekly reports: the six read-only reports, once a week, saved for the admin "Intel reports" page.

    python -m app.intel.weekly            # run all six now (same as "Run now" on the page)

- When: INTEL_REPORTS_AT (default "fri 17:30", India time; was "sun 23:00") by the scheduler (app/scheduler.py), or "Run now".
- Reports: eval-auto (accuracy), coverage (stats), unknown-skills, unparsed-money, unknown-titles, gaps. They only read
  jobs / job_intel; their usual CSV is written to a temp folder and read back.
- Saved in MongoDB `intel_reports` (cluster 1): per report its summary and up to ROWS_KEPT rows; the last KEEP_WEEKS
  runs are kept (about 1 MB in all).
- Bell: "Weekly Agent 2 report ready"; a warning when an accuracy falls by DROP_ALERT points or more since last time.
"""

from __future__ import annotations

import csv
import os
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone

ROWS_KEPT = 100
KEEP_WEEKS = 12
DROP_ALERT = 3.0  # accuracy points
IST = timezone(timedelta(hours=5, minutes=30))
DAYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}

REPORTS = {  # key -> label (page order)
    "accuracy": "Accuracy (eval-auto)",
    "coverage": "Coverage",
    "unknown_skills": "New skill candidates",
    "unparsed_money": "Pay text without a rate",
    "unknown_titles": "Titles without a role family",
    "gaps": "Why fields are empty",
}

_lock = threading.Lock()


def _db():
    from app.mongo.client import main_db

    return main_db()


def _rows(path: str) -> tuple[list[dict], int]:
    """First ROWS_KEPT rows of a report CSV + how many it had."""
    if not os.path.exists(path):
        return [], 0
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    return rows[:ROWS_KEPT], len(rows)


def coverage() -> dict:
    """What `python -m app.intel.cli stats` prints, as numbers: jobs, intel, fields filled, rules versions."""
    from app.intel.rules import RULES_VERSION

    db = _db()
    jobs = db["jobs"].count_documents({})
    intel = db["job_intel"]
    n = intel.count_documents({})
    filled = {f: (round(100 * intel.count_documents({f: {"$ne": None}}) / n, 1) if n else None)
              for f in ("role_family", "is_tech", "seniority", "work_model", "engagement")}
    versions = {r["_id"] or "?": r["n"] for r in intel.aggregate([{"$group": {"_id": "$rules_version", "n": {"$sum": 1}}}])}
    return {"jobs": jobs, "with_intel": n, "with_intel_pct": round(100 * n / jobs, 1) if jobs else None,
            "filled_pct": filled, "rules_version": RULES_VERSION, "rules_versions": versions,
            "older_rules": sum(v for k, v in versions.items() if k != RULES_VERSION),
            "tech": intel.count_documents({"is_tech": True}),
            "restricted": intel.count_documents({"has_restriction": True})}


def headline(doc: dict) -> dict:
    """The few numbers shown in the week list and compared week to week."""
    rep = doc.get("reports", {})
    fields = (rep.get("accuracy", {}).get("summary") or {}).get("fields_vs_ats") or {}
    dedup = (rep.get("accuracy", {}).get("summary") or {}).get("dedup_vs_requisition_id") or {}
    return {"work_model": (fields.get("work_model") or {}).get("accuracy_pct"),
            "engagement": (fields.get("engagement") or {}).get("accuracy_pct"),
            "is_tech": (fields.get("is_tech") or {}).get("accuracy_pct"),
            "dedup_precision": dedup.get("precision_pct"),
            "new_skills": rep.get("unknown_skills", {}).get("total"),
            "pay_formats": rep.get("unparsed_money", {}).get("total"),
            "unknown_titles": rep.get("unknown_titles", {}).get("total")}


def _run_one(key: str, tmp: str, log) -> dict:
    from app.intel import autoeval, golden, reports

    path = os.path.join(tmp, f"{key}.csv")
    quiet = lambda m: None  # noqa: E731
    started = time.perf_counter()
    if key == "accuracy":
        summary = autoeval.run(None, sample=3000, out=path, log=quiet)
    elif key == "coverage":
        summary = coverage()
    elif key == "unknown_skills":
        summary = {"written": reports.unknown_skills(None, path, sample=3000, top=150, log=quiet)}
    elif key == "unparsed_money":
        summary = {"written": reports.unparsed_money(None, path, sample=5000, top=200, log=quiet)}
    elif key == "unknown_titles":
        summary = {"written": golden.unknown_titles(None, path, limit=300, log=quiet)}
    else:  # gaps
        summary = reports.gaps(None, path, sample=2000, log=quiet)
    rows, total = _rows(path)
    return {"summary": summary, "rows": rows, "total": total, "seconds": round(time.perf_counter() - started, 1)}


def running() -> bool:
    return _lock.locked()


def run_weekly(trigger: str = "schedule", log=print, now: datetime | None = None) -> dict | None:
    """Run the six reports and save them. None when a run is already going on. Never raises."""
    from app.intel.rules import RULES_VERSION
    from app.mongo import ids

    if not _lock.acquire(blocking=False):
        log("[intel-reports] already running")
        return None
    try:
        now = now or datetime.now(timezone.utc)
        started = time.perf_counter()
        doc = {"at": now, "week": now.astimezone(IST).strftime("%G-W%V"), "trigger": trigger,
               "rules_version": RULES_VERSION, "reports": {}, "errors": {}}
        with tempfile.TemporaryDirectory(prefix="intel-reports-") as tmp:
            for key in REPORTS:
                try:
                    doc["reports"][key] = _run_one(key, tmp, log)
                except Exception as exc:  # one report failing does not stop the others
                    doc["errors"][key] = f"{type(exc).__name__}: {str(exc)[:300]}"
                    log(f"[intel-reports] {key} failed: {exc}")
        doc["seconds"] = round(time.perf_counter() - started, 1)
        doc["ok"] = not doc["errors"]
        doc["headline"] = headline(doc)
        db = _db()
        previous = next(iter(db["intel_reports"].find({}, {"headline": 1}).sort("at", -1).limit(1)), None)
        rid = ids.next_id(db, "intel_reports")
        db["intel_reports"].insert_one({"_id": rid, "id": rid, **_clean(doc)})
        old = [d["_id"] for d in db["intel_reports"].find({}, {"_id": 1}).sort("at", -1).skip(KEEP_WEEKS)]
        if old:
            db["intel_reports"].delete_many({"_id": {"$in": old}})
        _bell(doc["headline"], (previous or {}).get("headline") or {}, doc["errors"], log)
        log(f"[intel-reports] done in {doc['seconds']} s: {doc['headline']}")
        return {"id": rid, **doc["headline"], "errors": doc["errors"]}
    except Exception as exc:
        log(f"[intel-reports] failed: {type(exc).__name__}: {exc}")
        return {"error": str(exc)}
    finally:
        _lock.release()


def _clean(v):
    """MongoDB keys cannot hold dots or start with $; tuples become lists."""
    if isinstance(v, dict):
        return {str(k).replace(".", "·").lstrip("$"): _clean(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_clean(x) for x in v]
    return v


def _bell(now: dict, before: dict, errors: dict, log) -> None:
    from app.notify import notify

    def pct(v):
        return "?" if v is None else f"{v:g}%"

    title = (f"Weekly Agent 2 report ready: work model {pct(now.get('work_model'))}, engagement "
             f"{pct(now.get('engagement'))}, tech {pct(now.get('is_tech'))}")
    msg = f"{now.get('new_skills') or 0} new skill candidates, {now.get('pay_formats') or 0} pay formats without a rate"
    if errors:
        msg += f"; failed: {', '.join(errors)}"
    notify("agent2.report", title, msg, level="warning" if errors else "info", link="/admin/reports?tab=developer", log=log)
    drops = [f"{k} {before[k]:g}% → {now[k]:g}%" for k in ("work_model", "engagement", "is_tech", "dedup_precision")
             if now.get(k) is not None and before.get(k) is not None and before[k] - now[k] >= DROP_ALERT]
    if drops:
        notify("agent2.report", "Agent 2 accuracy dropped since last week", "; ".join(drops), level="warning",
               link="/admin/reports?tab=developer", log=log)


# ---------------------------------------------------------------- when (scheduler)

def last_slot(now: datetime, at: str = "sun 23:00") -> datetime:
    """The most recent scheduled time (India time) at or before now, in UTC."""
    day, hhmm = at.strip().lower().split()
    hour, minute = (int(x) for x in hhmm.split(":"))
    local = now.astimezone(IST)
    slot = local.replace(hour=hour, minute=minute, second=0, microsecond=0) - timedelta(days=(local.weekday() - DAYS[day[:3]]) % 7)
    if slot > local:
        slot -= timedelta(days=7)
    return slot.astimezone(timezone.utc)


def due(now: datetime | None = None, at: str = "sun 23:00") -> bool:
    """True when no report was made since the last scheduled time."""
    now = now or datetime.now(timezone.utc)
    last = next(iter(_db()["intel_reports"].find({}, {"at": 1}).sort("at", -1).limit(1)), None)
    if last is None:
        return True
    at_ = last["at"] if last["at"].tzinfo else last["at"].replace(tzinfo=timezone.utc)
    return at_ < last_slot(now, at)


def run_if_due(log=print) -> bool:
    """Called by the scheduler every minute: start the weekly run in its own thread when due (fetching goes on)."""
    from app.config import get_settings

    s = get_settings()
    if not s.intel_reports_enabled or running() or not due(at=s.intel_reports_at):
        return False
    threading.Thread(target=run_weekly, kwargs={"trigger": "schedule", "log": log}, name="intel-reports",
                     daemon=True).start()
    return True


if __name__ == "__main__":
    print(run_weekly(trigger="cli"))
