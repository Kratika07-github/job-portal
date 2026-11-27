"""
Agent 2 (Job Intelligence) from the command line. Reads jobs, writes only the job_intel table.

  python -m app.intel.cli sample                     # run the rules on built-in example JDs (no database)
  python -m app.intel.cli run --dry-run --limit 200  # extract for 200 jobs, write nothing, print counts
  python -m app.intel.cli run --limit 500            # write job_intel for 500 jobs that have none yet
  python -m app.intel.cli run                        # every job without job_intel
  python -m app.intel.cli run --refresh              # also re-run jobs whose text or rules version changed
  python -m app.intel.cli show JOB_ID                # the Job Intelligence Object of one job (computed now)
  python -m app.intel.cli dedup                      # re-group duplicate postings of every company (a run does only the changed ones)
  python -m app.intel.cli stats                      # role families, tech share, engagement, restrictions, duplicates
  python -m app.intel.cli golden-export --out golden.csv   # ~150 jobs to label (reads jobs, writes only the CSV)
  python -m app.intel.cli golden-eval golden_filled.csv    # accuracy per field + dedup from the filled CSV (file only)
  python -m app.intel.cli unknown-titles --out unknown_titles.csv  # most common titles with no role_family (read only)
  python -m app.intel.cli gaps --sample 2000 --out gaps.csv  # why fields stay empty: rule miss or JD silent (read only)
  python -m app.intel.cli unknown-skills --out unknown_skills.csv  # tech words not in the ontology yet (read only)
  python -m app.intel.cli unparsed-money --out unparsed_money.csv  # pay text the rules did not read (read only)
  python -m app.intel.cli process-ids 101 102 103            # what the fetch will call: these jobs only (writes job_intel)
  python -m app.intel.cli process-ids --last 200             # the newest 200 jobs, to time it
"""

from __future__ import annotations

import argparse
import json
import sys

SAMPLES = [
    ("Senior ServiceNow ITOM Developer", "Acme Partners",
     "<p>6 month contract, C2C ok.</p><h3>Requirements:</h3><ul><li>7+ years of IT experience, 4+ years of ServiceNow "
     "Discovery and Service Mapping</li><li>Strong knowledge of CMDB</li><li>Must be authorized to work in the US. No sponsorship.</li></ul>"
     "<h3>Nice to have</h3><ul><li>CIS-Discovery certification is a plus</li></ul><p>$70-$80/hr. Remote (US only). Hiring 3 developers.</p>"),
    ("Salesforce Developer (Remote, India)", "Globex",
     "Remote anywhere, including India. Independent contractors worldwide welcome.\nRequirements:\n- 5 years Apex and LWC\n"
     "- Sales Cloud and Service Cloud\nPreferred:\n- Platform Developer II\n- MuleSoft is a plus"),
    ("Registered Nurse - ICU", "City Hospital", "Full-time. Must hold an active RN license. Day shift, on-site."),
]


def _print(obj) -> None:
    print(json.dumps(obj, indent=2, default=str, ensure_ascii=False))


def cmd_sample(_args) -> int:
    from app.intel.rules import JobInput, extract

    for title, company, jd in SAMPLES:
        print(f"\n===== {title} @ {company}")
        _print(extract(JobInput(title=title, company=company, description=jd)))
    return 0


def cmd_run(args) -> int:
    from app.db import SessionLocal
    from app.intel.store import process

    with SessionLocal() as db:
        counts = process(db, limit=args.limit, refresh=args.refresh, dry_run=args.dry_run, source=args.source)
    print(f"[intel] done: {counts}")
    return 0


def cmd_show(args) -> int:
    from sqlalchemy import select

    from app.db import SessionLocal
    from app.intel.rules import extract
    from app.intel.store import _FIELDS, to_input
    from app.models import Job

    with SessionLocal() as db:
        row = db.execute(select(*_FIELDS).where(Job.id == args.job_id)).first()
        if row is None:
            print(f"No job with id {args.job_id}")
            return 1
        print(f"{row.title} @ {row.company}")
        _print(extract(to_input(row)))
    return 0


def cmd_dedup(_args) -> int:
    from app.db import SessionLocal
    from app.intel.store import recluster

    with SessionLocal() as db:
        recluster(db, companies=None)
    return 0


def cmd_stats(_args) -> int:
    from sqlalchemy import func, select

    from app.db import SessionLocal
    from app.intel.store import JobIntel
    from app.models import Job

    with SessionLocal() as db:
        total_jobs = db.scalar(select(func.count()).select_from(Job))
        done = db.scalar(select(func.count()).select_from(JobIntel))
        print(f"jobs: {total_jobs}   with job_intel: {done}")
        for col in (JobIntel.lifecycle_state, JobIntel.role_family, JobIntel.is_tech, JobIntel.engagement, JobIntel.work_model,
                    JobIntel.seniority):
            rows = db.execute(select(col, func.count()).group_by(col).order_by(func.count().desc())).all()
            print(f"\n{col.key}:")
            for value, n in rows:
                print(f"  {str(value):<28} {n}")
        restricted = db.scalar(select(func.count()).select_from(JobIntel).where(JobIntel.has_restriction.is_(True)))
        postings = db.scalar(select(func.count()).select_from(JobIntel).where(JobIntel.cluster_key.is_not(None)))
        openings = db.scalar(select(func.count(func.distinct(JobIntel.cluster_key))))
        print(f"\nwith a restriction (citizenship, clearance, W2 only, no agencies ...): {restricted}")
        print(f"postings with company + title: {postings}   unique openings (after dedup): {openings}")
        top = db.execute(select(JobIntel.cluster_key, func.count()).where(JobIntel.cluster_key.is_not(None))
                         .group_by(JobIntel.cluster_key).having(func.count() > 1).order_by(func.count().desc()).limit(10)).all()
        if top:
            print("\nmost repeated openings (postings per opening):")
            for key, n in top:
                print(f"  {n:>4}  {key}")
    return 0


def cmd_golden_export(args) -> int:
    from app.db import SessionLocal
    from app.intel.golden import export

    with SessionLocal() as db:
        export(db, args.out, n_tech=args.tech, n_other=args.other, n_dup_groups=args.groups, seed=args.seed)
        db.rollback()  # read only
    return 0


def cmd_golden_eval(args) -> int:
    from app.intel.golden import evaluate, print_report, read_csv, write_mismatches

    report = evaluate(read_csv(args.path))
    print_report(report)
    if args.mismatches:
        write_mismatches(args.mismatches, report)
        print(f"mismatches written to {args.mismatches}")
    return 0


def cmd_unknown_titles(args) -> int:
    from app.db import SessionLocal
    from app.intel.golden import unknown_titles

    with SessionLocal() as db:
        unknown_titles(db, args.out, limit=args.limit)
        db.rollback()  # read only
    return 0


def cmd_gaps(args) -> int:
    from app.db import SessionLocal
    from app.intel.reports import gaps

    with SessionLocal() as db:
        gaps(db, args.out, sample=args.sample, per_field=args.per_field)
        db.rollback()  # read only
    return 0


def cmd_unknown_skills(args) -> int:
    from app.db import SessionLocal
    from app.intel.reports import unknown_skills

    with SessionLocal() as db:
        unknown_skills(db, args.out, sample=args.sample, top=args.top)
        db.rollback()  # read only
    return 0


def cmd_unparsed_money(args) -> int:
    from app.db import SessionLocal
    from app.intel.reports import unparsed_money

    with SessionLocal() as db:
        unparsed_money(db, args.out, sample=args.sample, top=args.top)
        db.rollback()  # read only
    return 0


def cmd_process_ids(args) -> int:
    from sqlalchemy import select

    from app.db import SessionLocal
    from app.intel.store import process_ids
    from app.models import Job

    with SessionLocal() as db:
        ids = list(args.ids)
        if args.last:
            ids += list(db.scalars(select(Job.id).order_by(Job.id.desc()).limit(args.last)))
        process_ids(db, ids)
    return 0


def cmd_ontology_export(args) -> int:
    import csv

    from app.intel.ontology import REVIEW_COLUMNS, REVIEW_PLATFORMS, review_rows

    platforms = tuple(args.platforms.split(",")) if args.platforms else REVIEW_PLATFORMS
    rows = review_rows(platforms)
    with open(args.out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=REVIEW_COLUMNS)
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows)} rows -> {args.out}")
    return 0


def cmd_eval_auto(args) -> int:
    from app.db import SessionLocal
    from app.intel.autoeval import run

    with SessionLocal() as db:  # read only: nothing is written to the database
        run(db, sample=args.sample, out=args.out, dedup_companies=args.dedup_companies, per_company=args.per_company,
            seed=args.seed)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.intel.cli", description="Agent 2: Job Intelligence")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("sample", help="run on built-in example JDs (no database)")
    run = sub.add_parser("run", help="fill job_intel")
    run.add_argument("--limit", type=int, default=0, help="at most N jobs (newest first); 0 = all")
    run.add_argument("--refresh", action="store_true", help="also re-run jobs whose text or rules version changed")
    run.add_argument("--dry-run", action="store_true", help="extract and count, write nothing")
    run.add_argument("--source", help="only one source, e.g. greenhouse")
    show = sub.add_parser("show", help="Job Intelligence Object of one job")
    show.add_argument("job_id", type=int)
    sub.add_parser("dedup", help="re-group duplicate postings")
    ge = sub.add_parser("golden-export", help="sample jobs into a CSV for the sales expert (no database writes)")
    ge.add_argument("--out", default="golden.csv")
    ge.add_argument("--tech", type=int, default=100, help="tech jobs (default 100)")
    ge.add_argument("--other", type=int, default=25, help="non-tech / unknown jobs (default 25)")
    ge.add_argument("--groups", type=int, default=10, help="duplicate groups of 2-4 postings (default 10)")
    ge.add_argument("--seed", type=int, default=7, help="same seed = same sample")
    ut = sub.add_parser("unknown-titles", help="most common titles with no role_family, to a CSV (read only)")
    ut.add_argument("--out", default="unknown_titles.csv")
    ut.add_argument("--limit", type=int, default=300)
    gp = sub.add_parser("gaps", help="why fields stay empty, on a random sample (read only)")
    gp.add_argument("--sample", type=int, default=2000)
    gp.add_argument("--per-field", type=int, default=40, help="examples per field in the CSV")
    gp.add_argument("--out", default="gaps.csv")
    us = sub.add_parser("unknown-skills", help="tech words frequent in tech JDs but not in the ontology (read only)")
    us.add_argument("--sample", type=int, default=3000, help="newest N tech and N non-tech JDs")
    us.add_argument("--top", type=int, default=150)
    us.add_argument("--out", default="unknown_skills.csv")
    um = sub.add_parser("unparsed-money", help="pay-like text in jobs with no rate, grouped by format (read only)")
    um.add_argument("--sample", type=int, default=5000, help="newest N jobs without a source salary")
    um.add_argument("--top", type=int, default=200)
    um.add_argument("--out", default="unparsed_money.csv")
    pi = sub.add_parser("process-ids", help="build / update job_intel for these job ids (what the fetch will call)")
    pi.add_argument("ids", type=int, nargs="*")
    pi.add_argument("--last", type=int, default=0, help="also the newest N job ids")
    gv = sub.add_parser("golden-eval", help="accuracy from a filled golden CSV (file only)")
    gv.add_argument("path")
    gv.add_argument("--mismatches", help="also write the mismatches to this CSV")
    sub.add_parser("stats", help="summary of job_intel")
    ea = sub.add_parser("eval-auto", help="accuracy against the sources' own fields + dedup vs requisition IDs (read only)")
    ea.add_argument("--sample", type=int, default=3000)
    ea.add_argument("--out", default="eval.csv")
    ea.add_argument("--dedup-companies", type=int, default=25, help="whole companies loaded for the dedup check")
    ea.add_argument("--per-company", type=int, default=400, help="newest jobs per company for the dedup check")
    ea.add_argument("--seed", type=int, default=7)
    oe = sub.add_parser("ontology-export", help="skills + certifications per platform to a CSV for team review (no database)")
    oe.add_argument("--out", default="ontology_review.csv")
    oe.add_argument("--platforms", default="", help="comma list; default servicenow,salesforce,sap,workday,oracle,microsoft")
    args = parser.parse_args(argv)
    return {"sample": cmd_sample, "run": cmd_run, "show": cmd_show, "dedup": cmd_dedup, "stats": cmd_stats,
            "golden-export": cmd_golden_export, "golden-eval": cmd_golden_eval, "unknown-titles": cmd_unknown_titles,
            "gaps": cmd_gaps, "unknown-skills": cmd_unknown_skills, "unparsed-money": cmd_unparsed_money,
            "process-ids": cmd_process_ids, "ontology-export": cmd_ontology_export, "eval-auto": cmd_eval_auto}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
