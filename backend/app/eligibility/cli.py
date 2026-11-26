"""
Agent 3 (Offshore Feasibility) from the command line.

  python -m app.eligibility.cli sample              # built-in example JDs (no database)
  python -m app.eligibility.cli show JOB_ID         # one job: classification, reasons, question, evidence (+ saved one)
  python -m app.eligibility.cli run --dry-run --limit 200   # assess jobs that have job_intel, write nothing
  python -m app.eligibility.cli run --limit 1000    # store in job_assessments (+ offshore.assessed events, lifecycle)
  python -m app.eligibility.cli run --refresh       # every job again (after a rules or settings change); no limit = all
  python -m app.eligibility.cli stats               # saved results: counts per classification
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
        try:
            from app.eligibility.store import JobAssessment

            saved = db.get(JobAssessment, args.job_id)
        except Exception:  # job_assessments not created yet
            db.rollback()
            saved = None
        if saved is None:
            print("saved: none yet (python -m app.eligibility.cli run)")
        else:
            print(f"saved: {saved.classification} (assessed {saved.assessed_at:%Y-%m-%d %H:%M}, version {saved.assess_version}, "
                  f"classification since {saved.changed_at:%Y-%m-%d %H:%M})")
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


def cmd_run(args) -> int:
    from app.db import SessionLocal
    from app.eligibility.store import run

    with SessionLocal() as db:
        counts = run(db, limit=None if args.all else args.limit, refresh=args.refresh, dry_run=args.dry_run,
                     tech_only=args.tech, source=args.source)
    return 1 if "skipped" in counts else 0


def cmd_stats(_args) -> int:
    from app.db import SessionLocal
    from app.eligibility.store import stats

    with SessionLocal() as db:
        s = stats(db)
    if "skipped" in s:
        print(s["skipped"])
        return 1
    print(f"assessed: {s['assessed']}   (jobs with job_intel: {s['with_job_intel']})   last: {s['last_assessed_at']}")
    for title, key in (("all jobs", "classification"), ("tech jobs", "classification_tech_jobs")):
        print(f"\n{title}:")
        total = sum(s[key].values())
        for label in ("Eligible", "Review", "Unconfirmed", "Restricted"):
            n = s[key].get(label, 0)
            print(f"  {label:<12} {n:>7}  ({100 * n / total:.0f}%)" if total else f"  {label:<12} {n:>7}")
    print(f"\nindia_based: {s['india_based']}")
    print(f"assess_version: {s['assess_version']}")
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
    rn = sub.add_parser("run", help="assess jobs with job_intel and store the results")
    rn.add_argument("--limit", type=int, default=1000, help="newest N jobs with job_intel (default 1000)")
    rn.add_argument("--all", action="store_true", help="every job with job_intel")
    rn.add_argument("--refresh", action="store_true", help="assess again even when nothing changed")
    rn.add_argument("--dry-run", action="store_true", help="write nothing, only count")
    rn.add_argument("--tech", action="store_true", help="only is_tech jobs")
    rn.add_argument("--source", help="only one source, e.g. greenhouse")
    sub.add_parser("stats", help="saved results: counts per classification")
    args = parser.parse_args(argv)
    return {"sample": cmd_sample, "show": cmd_show, "scan": cmd_scan, "run": cmd_run, "stats": cmd_stats}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
