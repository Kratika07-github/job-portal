"""
Quality gates (System 1 plan, section 10: "These are proposed quality thresholds. They must be measured, not assumed";
2 Dec). The gates that need no person are measured here; the three that need people to label samples are listed with
their targets and wait for that (team decision pending).

    run(now, sample) -> report      measure, save one quality_reports document (history), return it
    latest() -> the last report     weekly_if_due(log): once an ISO week after a fetch

Measured automatically:
    structured_output     Agent 2 / Agent 3 records have the agreed shape (fields, types, allowed values)   >= 99%
    evidence              every critical fact Agent 2 found carries its source and the line it came from;
                          every Restricted / Eligible label carries its reason                               = 100%
    external_actions      the code only writes outside our database where allowed (password-reset email,
                          our own S3 archive); job APIs that search with POST are reads. A new one fails.    = 0 unknown
    connector_recovery    failed source runs (timeouts, 429, errors) followed by a good run within 24 h      >= 90%
    forecast_accuracy     Agent 5 past forecasts vs what happened (once it has data)                         tracked
Need team labels (not measured yet): duplicate detection >= 95%, offshore precision >= 98%, restricted recall >= 95%,
and the 500-record golden dataset.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

COLLECTION = "quality_reports"
SAMPLE = 2000
TARGETS = {"structured_output": 99.0, "evidence": 100.0, "connector_recovery": 90.0}

FACTS = ("role_family", "seniority", "work_model", "engagement", "commercial", "duration", "positions_explicit",
         "experience_years", "start", "requisition_id")
CRITICAL = ("role_family", "work_model", "engagement", "commercial", "positions_explicit")  # + restrictions, countries, skills
SOURCES = (None, "api", "rule", "llm")
LABELS = ("Eligible", "Likely", "Review", "Unconfirmed", "Location limited", "Restricted")
DIM_STATUS = ("confirmed_yes", "confirmed_no", "unknown", "conflicting_evidence", "review", "noted")

# code that reaches outside our database: (pattern, what it is)
OUTBOUND = [(re.compile(r"\b(?:session|requests|http|s)\.(?:post|put|patch)\("), "HTTP write method"),
            (re.compile(r"""(?:method\s*=\s*|_request\([^)]*?)["'](?:POST|PUT|PATCH|DELETE)["']"""), "HTTP write method"),
            (re.compile(r"\bsmtplib\b|\.send_message\(|\.sendmail\("), "email"),
            (re.compile(r"\.put_object\(|\.upload_file\(|\.upload_fileobj\("), "file upload")]
# file -> why it is allowed (a read that uses POST, or an authorized write)
ALLOWED_OUTBOUND = {
    "mailer.py": "authorized write: password-reset emails to the user who asked",
    "archive/s3.py": "authorized write: old jobs archived to our own S3 bucket",
    "archive/cli.py": "authorized write: our own S3 bucket (archive tool)",
    "ats/workday.py": "read: Workday job search API takes POST",
    "ats/successfactors.py": "read: SuccessFactors job search API takes POST",
    "ats/phenom.py": "read: Phenom job widget API takes POST",
    "ats/dayforce.py": "read: Dayforce job search API takes POST",
    "ats/judge.py": "read: Judge job search API takes POST",
    "ats/adeccogroup.py": "read: Adecco job search API takes POST",
    "ats/gdkn.py": "read: GDKN job search form takes POST",
    "ats/techmahindra.py": "read: Tech Mahindra job search form takes POST",
    "targets/ats_detect.py": "read: one Workday search to detect a careers site",
    "demand/usaspending.py": "read: USAspending.gov award search API takes POST (public, no account)",
}


def _aware(dt):
    return dt.replace(tzinfo=timezone.utc) if isinstance(dt, datetime) and dt.tzinfo is None else dt


def _pct(ok: int, n: int) -> float | None:
    return round(100.0 * ok / n, 2) if n else None


# ---------------------------------------------------------------- pure checks (tests feed them dicts)

def intel_problems(data: dict) -> list[str]:
    """Shape problems of one Agent 2 object (empty = valid)."""
    out = []
    if not isinstance(data, dict):
        return ["not an object"]
    if not isinstance(data.get("rules_version"), str):
        out.append("rules_version missing")
    for f in FACTS:
        v = data.get(f)
        if not isinstance(v, dict) or not {"value", "source", "evidence"} <= set(v):
            out.append(f"{f}: not a fact")
        elif v.get("source") not in SOURCES:
            out.append(f"{f}: unknown source {v.get('source')!r}")
        elif (v.get("value") is None) != (v.get("source") is None):
            out.append(f"{f}: value and source disagree")
    skills = data.get("skills")
    if not isinstance(skills, dict) or not all(isinstance(skills.get(k, []), list) for k in ("mandatory", "preferred", "mentioned")):
        out.append("skills: not lists")
    if not isinstance(data.get("restrictions", {}), dict):
        out.append("restrictions: not an object")
    if not isinstance(data.get("eligible_countries", []), list):
        out.append("eligible_countries: not a list")
    if data.get("is_tech") not in (True, False, None):
        out.append("is_tech: not true / false")
    return out


def _has_evidence(fact) -> bool:
    if not isinstance(fact, dict) or fact.get("value") in (None, False, [], {}):
        return True  # nothing claimed: nothing to prove
    if fact.get("source") == "api":
        return True  # the job site's own field (salary, job type...): that field is the evidence
    return fact.get("source") in ("rule", "llm") and bool(str(fact.get("evidence") or "").strip())


def evidence_problems(data: dict) -> list[str]:
    """Critical facts claimed without their source line."""
    out = [f for f in CRITICAL if not _has_evidence(data.get(f))]
    out += [f"restriction {k}" for k, v in (data.get("restrictions") or {}).items() if not _has_evidence(v)]
    out += ["eligible_countries" for v in (data.get("eligible_countries") or []) if not _has_evidence(v)][:1]
    out += ["mandatory skill" for s in ((data.get("skills") or {}).get("mandatory") or [])
            if not str((s or {}).get("evidence") or "").strip()][:1]
    return out


def assessment_problems(data: dict) -> tuple[list[str], list[str]]:
    """(shape problems, evidence problems) of one Agent 3 result."""
    shape, ev = [], []
    if data.get("classification") not in LABELS:
        shape.append("classification not a label")
    dims = data.get("dimensions") or {}
    for d in ("geography", "engagement", "legal"):
        if (dims.get(d) or {}).get("status") not in DIM_STATUS:
            shape.append(f"{d}: unknown status")
    label = data.get("classification")
    if label in ("Restricted", "Eligible") and not [r for r in data.get("reasons") or [] if str(r).strip()]:
        ev.append(f"{label} without a reason")
    if label == "Restricted":
        lines = [x for d in dims.values() if isinstance(d, dict) for x in (d.get("no") or []) + (d.get("review") or [])]
        if not lines and not data.get("memory"):
            ev.append("Restricted without the restricting line")
    return shape, ev


def scan_outbound(root: Path) -> dict:
    """Every place the code reaches outside our database, allowed or not (pure: reads the source files)."""
    found, unknown = [], []
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        if rel == "quality.py":  # this file holds the patterns themselves
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for pattern, kind in OUTBOUND:
            for m in pattern.finditer(text):
                line = text.count("\n", 0, m.start()) + 1
                item = {"file": rel, "line": line, "kind": kind, "why": ALLOWED_OUTBOUND.get(rel)}
                found.append(item)
                if rel not in ALLOWED_OUTBOUND:
                    unknown.append(item)
    files = sorted({f["file"] for f in found})
    return {"places": len(found), "files": [{"file": f, "why": ALLOWED_OUTBOUND.get(f) or "NOT ALLOWED: check it"}
                                            for f in files], "unknown": unknown}


def recovery(runs: list[dict], now: datetime, paused: set[str]) -> dict:
    """runs: sync_runs {source, status, started_at}. A failed run counts as recovered when the same source has a good
    run within 24 hours after it. Failures in the last 24 hours, and paused sources, are not judged yet."""
    by_source: dict[str, list] = {}
    for r in runs:
        by_source.setdefault(r["source"], []).append(r)
    judged = recovered = 0
    open_failures = []
    for src, rs in by_source.items():
        if src in paused:
            continue
        rs.sort(key=lambda r: _aware(r["started_at"]))
        for i, r in enumerate(rs):
            if r["status"] == "ok":
                continue
            at = _aware(r["started_at"])
            if now - at < timedelta(hours=24):
                continue
            judged += 1
            if any(x["status"] == "ok" and at < _aware(x["started_at"]) <= at + timedelta(hours=24) for x in rs[i + 1:]):
                recovered += 1
            else:
                open_failures.append(src)
    return {"failed_runs": judged, "recovered": recovered, "rate": _pct(recovered, judged),
            "not_recovered_sources": sorted(set(open_failures))[:20]}


# ---------------------------------------------------------------- measuring

def _mdb():
    from app.mongo.client import main_db

    return main_db()


def _gate(key, title, value, target, unit, passed, detail, sample=None, how=None):
    return {"key": key, "title": title, "value": value, "target": target, "unit": unit,
            "status": "pass" if passed is True else "fail" if passed is False else "info",
            "detail": detail, "sample": sample, "how": how}


def run(now: datetime | None = None, sample: int = SAMPLE, save: bool = True, log=print) -> dict:
    from app.mongo import codec
    from app.mongo import router as storage

    now = now or datetime.now(timezone.utc)
    mdb = _mdb()
    gates = []

    # Agent 2 + Agent 3 records, newest first
    intel = list(mdb["job_intel"].find({}, {"data_z": 1, "data": 1}).sort("processed_at", -1).limit(sample))
    shape_bad, ev_bad, examples = 0, 0, {"shape": [], "evidence": []}
    for d in intel:
        data = (codec.unpack_json(d["data_z"]) if d.get("data_z") is not None else d.get("data")) or {}
        p, e = intel_problems(data), evidence_problems(data)
        if p:
            shape_bad += 1
            examples["shape"].append({"job_id": d["_id"], "problems": p[:3]})
        if e:
            ev_bad += 1
            examples["evidence"].append({"job_id": d["_id"], "missing": e[:3]})
    from app.mongo import assessments

    ass = assessments.newest({}, {"data_z": 1, "assessed_at": 1}, "assessed_at", limit=sample)
    a_shape_bad, a_ev_bad = 0, 0
    for d in ass:
        data = (codec.unpack_json(d["data_z"]) if d.get("data_z") is not None else {}) or {}
        s, e = assessment_problems(data)
        if s:
            a_shape_bad += 1
            examples["shape"].append({"job_id": d["_id"], "problems": s[:3], "agent": 3})
        if e:
            a_ev_bad += 1
            examples["evidence"].append({"job_id": d["_id"], "missing": e[:3], "agent": 3})
    n = len(intel) + len(ass)
    valid = _pct(n - shape_bad - a_shape_bad, n)
    gates.append(_gate("structured_output", "Structured output validity", valid, TARGETS["structured_output"], "%",
                       None if valid is None else valid >= TARGETS["structured_output"],
                       {"agent2_invalid": shape_bad, "agent3_invalid": a_shape_bad, "examples": examples["shape"][:10]},
                       n, "The newest Agent 2 and Agent 3 records checked against the agreed fields and values"))
    traced = _pct(n - ev_bad - a_ev_bad, n)
    gates.append(_gate("evidence", "Critical facts with traceable evidence", traced, TARGETS["evidence"], "%",
                       None if traced is None else traced >= TARGETS["evidence"],
                       {"agent2_missing": ev_bad, "agent3_missing": a_ev_bad, "examples": examples["evidence"][:10]},
                       n, "Restrictions, countries, work model, engagement, rate, positions, mandatory skills and every "
                          "Restricted / Eligible label must carry the line they come from"))

    scan = scan_outbound(Path(__file__).resolve().parent)
    gates.append(_gate("external_actions", "Unauthorized external actions", len(scan["unknown"]), 0, "not allowed",
                       not scan["unknown"], scan, None,
                       "The code is scanned for anything that writes outside our database (HTTP write methods, email, "
                       "uploads); each must be an authorized write or a read that uses POST"))

    since = now - timedelta(days=14)
    runs = [r for col in storage.collections_for_read("sync_runs")
            for r in col.find({"started_at": {"$gte": since}}, {"source": 1, "status": 1, "started_at": 1})]
    paused = {s["name"] for s in mdb["sources"].find({"$or": [{"enabled": False},
                                                               {"access_status": {"$in": ["paused", "blocked"]}}]},
                                                      {"name": 1})}
    rec = recovery(runs, now, paused)
    gates.append(_gate("connector_recovery", "Source connector recovery", rec["rate"], TARGETS["connector_recovery"],
                       "%", None if rec["rate"] is None else rec["rate"] >= TARGETS["connector_recovery"], rec,
                       rec["failed_runs"], "Failed fetch runs of the last 14 days (timeouts, 429, errors) that had a "
                                           "good run of the same source within 24 hours"))

    try:
        from app.forecast import forecast

        acc = forecast.accuracy(now.date())
        doc = forecast.latest() or {}
        gates.append(_gate("forecast_accuracy", "Forecast accuracy", len(acc), None, "weeks compared", None,
                           {"forecast_status": doc.get("status") or "not run yet", "weeks": acc[:8]}, None,
                           "Tracked, not a pass / fail: past weekly forecasts against what happened"))
    except Exception as exc:
        gates.append(_gate("forecast_accuracy", "Forecast accuracy", None, None, "", None, {"error": str(exc)[:200]}))

    for key, title, target in (("duplicates", "Duplicate detection", 95.0),
                               ("offshore_precision", "Confirmed-offshore classification precision", 98.0),
                               ("restricted_recall", "Restricted job recall", 95.0)):
        gates.append({"key": key, "title": title, "value": None, "target": target, "unit": "%", "status": "needs_labels",
                      "detail": {}, "sample": None,
                      "how": "Needs a team-labelled sample (golden dataset of 500+ records): waiting for the team's decision"})

    report = {"at": now, "sample": sample, "gates": gates,
              "passed": sum(g["status"] == "pass" for g in gates), "failed": sum(g["status"] == "fail" for g in gates),
              "needs_labels": sum(g["status"] == "needs_labels" for g in gates)}
    if save:
        from app.mongo import ids

        rid = ids.next_id(mdb, COLLECTION)
        storage.collection_for_write(COLLECTION).insert_one({"_id": rid, "id": rid, **report})
        report["id"] = rid
    log(f"[quality] {report['passed']} pass, {report['failed']} fail, {report['needs_labels']} need labels")
    return report


def latest() -> dict | None:
    from app.mongo import router as storage

    docs = [d for col in storage.collections_for_read(COLLECTION) for d in col.find().sort("at", -1).limit(1)]
    return max(docs, key=lambda d: _aware(d["at"])) if docs else None


def weekly_if_due(log=print) -> dict | None:
    """After a fetch: one report per ISO week."""
    now = datetime.now(timezone.utc)
    last = latest()
    if last and _aware(last["at"]).isocalendar()[:2] == now.isocalendar()[:2]:
        return None
    return run(now, log=log)
