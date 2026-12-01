"""
Agent 3 evaluation set (Kratika, 1 Dec): how often the labels are right, measured on jobs a person checked by hand.

    python -m app.eligibility.cli eval-sample --per 20 --out agent3_eval.csv     # read only
        A random sample of the stored assessments, PER label (Eligible, Likely, Review, Unconfirmed, Location limited,
        Restricted). Writes the CSV to fill in (column correct_label, optional note) and, next to it,
        agent3_eval.jobs.jsonl.gz with each job's text and Agent 2 data, so the same set can be scored again with new
        rules after the cleanup has removed the jobs (4 days).
    python -m app.eligibility.cli eval-score agent3_eval.csv [--rerun]
        Compares the filled column with the label: accuracy, per label (of the jobs the rules gave label X, how many
        were right), a confusion table and the mistakes. --rerun scores the CURRENT rules on the saved jobs instead of
        the labels in the CSV (after a rule change: better or worse?).

The CSV and the jsonl hold job data (titles, companies, descriptions): keep them out of git (*.csv is ignored; never
commit the .jsonl.gz) and delete them when done. correct_label takes the label names, or short forms:
E / L / R / U / LL / X (= Eligible, Likely, Review, Unconfirmed, Location limited, Restricted).
"""

from __future__ import annotations

import csv
import gzip
import json
import random
from collections import Counter
from datetime import date, datetime

from app.eligibility.assess import LABELS

SHORT = {"e": "Eligible", "l": "Likely", "r": "Review", "u": "Unconfirmed", "ll": "Location limited",
         "x": "Restricted"}
COLUMNS = ("job_id", "label", "correct_label", "note", "title", "company", "location_raw", "countries_allowed",
           "workplace_type", "reasons", "question")


def normalise_label(value: str | None) -> str | None:
    v = (value or "").strip()
    if not v:
        return None
    if v.lower() in SHORT:
        return SHORT[v.lower()]
    for label in LABELS:
        if v.lower() == label.lower():
            return label
    raise ValueError(f"unknown label {value!r}: use {', '.join(LABELS)} or E / L / R / U / LL / X")


def _jsonable(v):
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    return v


def sample(per: int = 20, seed: int = 7, out: str = "agent3_eval.csv", log=print) -> dict:
    """Write the CSV + the saved jobs (read only on the database)."""
    from app.eligibility.store import JOB_FIELDS, _mdb, assessment_data
    from app.mongo import jobsread

    col = _mdb()["job_assessments"]
    rng = random.Random(seed)
    picked: list[dict] = []
    for label in LABELS:
        ids = [d["_id"] for d in col.find({"classification": label}, {"_id": 1})]
        rng.shuffle(ids)
        picked += [{"_id": i, "label": label} for i in ids[:per]]
    ids = [p["_id"] for p in picked]
    jobs = {r.id: r for r in jobsread.by_ids(ids)}
    intel = jobsread.intel_by_ids(ids)
    docs = {d["_id"]: d for d in col.find({"_id": {"$in": ids}})}
    rows, saved = [], []
    for p in picked:
        job, rec = jobs.get(p["_id"]), intel.get(p["_id"])
        if job is None or rec is None:
            continue
        result = assessment_data(docs.get(p["_id"])) or {}
        rows.append({"job_id": p["_id"], "label": p["label"], "correct_label": "", "note": "",
                     "title": job.get("title"), "company": job.get("company"), "location_raw": job.get("location_raw"),
                     "countries_allowed": job.get("countries_allowed"), "workplace_type": job.get("workplace_type"),
                     "reasons": "; ".join(result.get("reasons") or [])[:400], "question": result.get("next_question") or ""})
        saved.append({"job_id": p["_id"], "job": {f: _jsonable(job.get(f)) for f in JOB_FIELDS}, "intel": rec.data})
    with open(out, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(COLUMNS))
        w.writeheader()
        w.writerows(rows)
    side = jobs_file(out)
    with gzip.open(side, "wt", encoding="utf-8") as f:
        for s in saved:
            f.write(json.dumps(s, default=str) + "\n")
    counts = Counter(r["label"] for r in rows)
    log(f"[eval] {len(rows)} jobs -> {out} (+ {side}); per label: {dict(counts)}")
    return {"rows": len(rows), "per_label": dict(counts), "csv": out, "jobs": side}


def jobs_file(csv_path: str) -> str:
    return (csv_path[:-4] if csv_path.lower().endswith(".csv") else csv_path) + ".jobs.jsonl.gz"


def read(csv_path: str) -> list[dict]:
    with open(csv_path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def score(pairs: list[tuple[str, str]]) -> dict:
    """pairs = (label given, correct label). Pure."""
    n = len(pairs)
    right = sum(a == b for a, b in pairs)
    per_label = {}
    for label in LABELS:
        given = [b for a, b in pairs if a == label]
        if given:
            per_label[label] = {"given": len(given), "right": sum(b == label for b in given),
                                "precision_pct": round(100.0 * sum(b == label for b in given) / len(given), 1)}
    confusion = Counter((a, b) for a, b in pairs if a != b)
    # "would sales act on it?" = Eligible / Likely vs the rest
    act = {"Eligible", "Likely"}
    act_right = sum((a in act) == (b in act) for a, b in pairs)
    return {"checked": n, "accuracy_pct": round(100.0 * right / n, 1) if n else None,
            "sales_decision_pct": round(100.0 * act_right / n, 1) if n else None,
            "per_label": per_label, "mistakes": [{"given": a, "correct": b, "count": c}
                                                 for (a, b), c in confusion.most_common()]}


def score_file(csv_path: str, rerun: bool = False) -> dict:
    rows = [r for r in read(csv_path) if (r.get("correct_label") or "").strip()]
    truth = {int(r["job_id"]): normalise_label(r["correct_label"]) for r in rows}
    given = {int(r["job_id"]): r["label"] for r in rows}
    if rerun:
        from app.eligibility.assess import assess

        given = {}
        with gzip.open(jobs_file(csv_path), "rt", encoding="utf-8") as f:
            for line in f:
                s = json.loads(line)
                if s["job_id"] in truth:
                    given[s["job_id"]] = assess(s["job"], intel=s["intel"])["classification"]
    pairs = [(given[i], truth[i]) for i in truth if i in given]
    out = score(pairs)
    out["rules"] = "current rules (rerun)" if rerun else "labels in the CSV"
    out["examples"] = [{"job_id": i, "title": next((r["title"] for r in rows if int(r["job_id"]) == i), ""),
                        "given": given[i], "correct": truth[i]} for i in truth if i in given and given[i] != truth[i]][:30]
    return out
