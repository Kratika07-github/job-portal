"""
Agent 3 (Offshore Feasibility) from the command line. Reads only; writes nothing.

  python -m app.eligibility.cli sample              # built-in example JDs (no database)
  python -m app.eligibility.cli show JOB_ID         # one job: classification, reasons, question, evidence
  python -m app.eligibility.cli scan --limit 500    # newest N jobs: counts per classification + examples
  python -m app.eligibility.cli scan --tech         # only jobs that Agent 2 marked is_tech
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter

from app.intel.cli import SAMPLES as INTEL_SAMPLES

SAMPLES = [{"title": t, "company": c, "description": d} for t, c, d in INTEL_SAMPLES] + [
    {"title": "Java Developer", "company": "Initech", "description": "Contract role. Remote. HIPAA and PHI handling required."},
    {"title": "Data Engineer", "company": "Hooli", "description": "Remote. Full-time. Python, Spark, Airflow."},
]


def _print(obj) -> None:
    print(json.dumps(obj, indent=2, default=str, ensure_ascii=False))


def _short(r: dict) -> str:
    return f"{r['classification'] + (' (India)' if r.get('india_based') else ''):<20} {'; '.join(r['reasons'])[:150]}" + (f"\n{'':<21}ask: {r['next_question']}" if r["next_question"] else "")


def cmd_sample(_args) -> int:
    from app.eligibility.assess import assess

    for job in SAMPLES:
        print(f"\n===== {job['title']} @ {job['company']}")
        print(_short(assess(job)))
    return 0


def _row_dict(row) -> dict:
    return {k: getattr(row, k, None) for k in ("title", "company", "description", "location_raw", "countries_allowed", "country",
                                               "workplace_type", "job_type", "employment_type", "seniority", "salary_min",
                                               "salary_max", "currency", "salary_period", "tags", "posted_at")}


def cmd_show(args) -> int:
    from sqlalchemy import select

    from app.db import SessionLocal
    from app.eligibility.assess import assess
    from app.intel.store import _FIELDS, JobIntel
    from app.models import Job

    with SessionLocal() as db:
        row = db.execute(select(*_FIELDS).where(Job.id == args.job_id)).first()
        if row is None:
            print(f"No job with id {args.job_id}")
            return 1
        intel = db.scalar(select(JobIntel.data).where(JobIntel.job_id == args.job_id))
        print(f"{row.title} @ {row.company}   (intel: {'job_intel' if intel else 'computed now'})")
        _print(assess(_row_dict(row), intel=intel))
    return 0


def cmd_scan(args) -> int:
    from sqlalchemy import select

    from app.db import SessionLocal
    from app.eligibility.assess import assess
    from app.intel.store import _FIELDS, JobIntel
    from app.models import Job

    counts, examples = Counter(), {}
    with SessionLocal() as db:
        q = select(*_FIELDS, JobIntel.data).outerjoin(JobIntel, JobIntel.job_id == Job.id)
        if args.tech:
            q = q.where(JobIntel.is_tech.is_(True))
        if args.source:
            q = q.where(Job.source == args.source)
        q = q.order_by(Job.id.desc()).limit(args.limit)
        for row in db.execute(q):
            r = assess(_row_dict(row), intel=row.data)
            counts[r["classification"]] += 1
            examples.setdefault(r["classification"], []).append((row.id, row.title, row.company, r))
    total = sum(counts.values())
    print(f"jobs assessed: {total}")
    for label in ("Eligible", "Review", "Unconfirmed", "Restricted"):
        print(f"  {label:<12} {counts[label]:>6}  ({100 * counts[label] / total:.0f}%)" if total else f"  {label}: 0")
    for label in ("Eligible", "Review", "Unconfirmed", "Restricted"):
        rows = examples.get(label, [])[: args.examples]
        if rows:
            print(f"\n--- {label} (examples)")
            for jid, title, company, r in rows:
                print(f"  #{jid} {title} @ {company}\n    {_short(r)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.eligibility.cli", description="Agent 3: Offshore Feasibility")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("sample", help="built-in example JDs (no database)")
    show = sub.add_parser("show", help="assessment of one job")
    show.add_argument("job_id", type=int)
    scan = sub.add_parser("scan", help="assess the newest jobs, write nothing, print counts")
    scan.add_argument("--limit", type=int, default=500)
    scan.add_argument("--tech", action="store_true", help="only is_tech jobs (needs job_intel)")
    scan.add_argument("--source", help="only one source, e.g. greenhouse")
    scan.add_argument("--examples", type=int, default=3)
    args = parser.parse_args(argv)
    return {"sample": cmd_sample, "show": cmd_show, "scan": cmd_scan}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
