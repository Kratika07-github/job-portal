"""
Read-only reports that show where the rules leave fields empty, and why (files only; nothing is written to the database).

    python -m app.intel.cli gaps --sample 2000 --out gaps.csv

For a random sample of jobs the current rules are run in memory. For each field (role_family, work_model, engagement,
seniority) the report prints how often it stays empty, and splits the empty ones into
  - "hint in the data": a telling word appears somewhere (title, location, employment type, tags or JD), so a rule
    may be missing: look at these examples first
  - "JD silent": no such word anywhere, so unknown is the right answer
The CSV lists examples of both kinds per field, with the structured fields and the text around the hint word.
It also prints the extraction speed (ms per job) on these real JDs.
"""

from __future__ import annotations

import csv
import re
import time
from collections import Counter

from app.intel.clean import clean_text
from app.intel.rules import JobInput, extract

FIELDS = ("role_family", "work_model", "engagement", "seniority")
HINTS = {  # words that really carry the answer (not "internal", "international", "regular basis", "lead the team")
    "work_model": re.compile(r"\b(?:remote|hybrid|on[- ]?site|in[- ]office|telework\w*|telecommut\w*|wfh|work from home|"
                             r"in[- ]person|flexible location|office[- ]based|days? (?:a|per) week)\b", re.I),
    "engagement": re.compile(r"\b(?:full[-_ ]?time|part[-_ ]?time|contract(?:or)?(?! (?:management|negotiation|administration|review|law))|"
                             r"contract[- ]to[- ]hire|temporary|temp|permanent (?:role|position|job|employee|contract)|internship|intern|"
                             r"freelance\w*|w-?2|c2c|1099|fixed[- ]term|seasonal|direct hire)\b", re.I),
    "seniority": re.compile(r"\b(?:junior|jr\.|entry[- ]level|mid[- ]level|new grads?|graduate (?:program|scheme)|trainee|"
                            r"early careers?|senior(?! (?:leadership|leaders|management|managers|executives|stakeholders|team members|"
                            r"technicians|services|living|care|citizens))|\d+\+?\s*(?:-\s*\d+\s*)?years? (?:of )?(?:\w+ ){0,3}experience)\b", re.I),
    "role_family": re.compile(r"\b(?:engineer|developer|software|data|cloud|devops|analyst|architect|administrator|"
                              r"consultant|programmer|technical|it|sap|salesforce|servicenow)\b", re.I),
}
COLUMNS = ["field", "kind", "job_id", "source", "title", "company", "location_raw", "employment_type", "tags",
           "hint_words", "context"]


def _context(text: str, m: re.Match | None, width: int = 120) -> str:
    if m is None:
        return text[:240].replace("\n", " | ")
    a, b = max(0, m.start() - width), min(len(text), m.end() + width)
    return ("…" if a else "") + text[a:b].replace("\n", " | ") + ("…" if b < len(text) else "")


def analyse(jobs: list[dict], per_field: int = 40) -> tuple[dict, list[dict]]:
    """jobs: dicts with the JobInput fields + id. Returns (summary, example rows). Pure: no database."""
    summary = {f: {"total": len(jobs), "empty": 0, "hint": 0, "silent": 0} for f in FIELDS}
    examples: list[dict] = []
    shown = Counter()
    unknown_titles = Counter()
    started = time.perf_counter()
    for job in jobs:
        obj = extract(JobInput(**{k: job.get(k) for k in JobInput.__dataclass_fields__}))
        text = clean_text(job.get("description"))
        haystack = "\n".join(str(job.get(k) or "") for k in ("title", "location_raw", "employment_type", "tags")) + "\n" + text
        for f in FIELDS:
            if obj[f]["value"] is not None:
                continue
            summary[f]["empty"] += 1
            if f == "role_family":
                unknown_titles[job.get("title") or ""] += 1
            hits = [m for m in HINTS[f].finditer(haystack)]
            kind = "hint in the data" if hits else "JD silent"
            summary[f]["hint" if hits else "silent"] += 1
            if shown[(f, kind)] < per_field // 2 or (kind == "hint in the data" and shown[(f, kind)] < per_field):
                shown[(f, kind)] += 1
                examples.append({
                    "field": f, "kind": kind, "job_id": job.get("id"), "source": job.get("source"),
                    "title": job.get("title"), "company": job.get("company"), "location_raw": job.get("location_raw"),
                    "employment_type": job.get("employment_type"), "tags": job.get("tags"),
                    "hint_words": ", ".join(sorted({m.group(0).lower() for m in hits})[:8]),
                    "context": _context(haystack, hits[0] if hits else None),
                })
    elapsed = time.perf_counter() - started
    summary["_speed_ms_per_job"] = round(1000 * elapsed / max(1, len(jobs)), 1)
    summary["_top_unknown_titles"] = unknown_titles.most_common(30)
    return summary, examples


def print_summary(summary: dict, out=print) -> None:
    out(f"{'field':<13} {'empty':>14} {'hint in data':>14} {'JD silent':>11}")
    for f in FIELDS:
        s = summary[f]
        pct = lambda n: f"{n} ({n / s['total']:.0%})" if s["total"] else "0"
        out(f"{f:<13} {pct(s['empty']):>14} {pct(s['hint']):>14} {pct(s['silent']):>11}")
    out(f"\nextraction speed on these jobs: {summary['_speed_ms_per_job']} ms per job (rules only, no database time)")
    if summary["_top_unknown_titles"]:
        out("\nmost common titles with unknown role_family in the sample:")
        for t, n in summary["_top_unknown_titles"]:
            out(f"  {n:>4}  {t}")


def gaps(db, out: str, sample: int = 2000, per_field: int = 40, log=print) -> dict:
    """Random sample of jobs (read only) -> summary printed + examples CSV."""
    from sqlalchemy import func, select

    from app.models import Job

    fields = [Job.id] + [getattr(Job, f) for f in JobInput.__dataclass_fields__]
    jobs = [dict(r._mapping) for r in db.execute(select(*fields).order_by(func.random()).limit(sample))]
    summary, examples = analyse(jobs, per_field)
    with open(out, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(examples)
    print_summary(summary, log)
    log(f"\n{len(examples)} examples written to {out}")
    return summary
