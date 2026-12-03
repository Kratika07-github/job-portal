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
  python -m app.eligibility.cli compare --all --out compare.csv   # saved labels vs the current rules (read only)
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter

from app.eligibility.assess import LABELS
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
    from app.eligibility.assess import assess
    from app.eligibility.store import _mdb
    from app.mongo import jobsread

    rows = jobsread.by_ids([args.job_id])
    if not rows:
        print(f"No job with id {args.job_id}")
        return 1
    row = rows[0]
    rec = jobsread.intel_by_ids([args.job_id]).get(args.job_id)
    intel = rec.data if rec is not None else None
    print(f"{row.title} @ {row.company}   (intel: {'job_intel' if intel else 'computed now'})")
    _print(assess(_row_dict(row), intel=intel))
    from app.mongo import assessments

    saved = assessments.find_one(args.job_id)
    if saved is None:
        print("saved: none yet (python -m app.eligibility.cli run)")
    else:
        print(f"saved: {saved['classification']} (assessed {saved['assessed_at']:%Y-%m-%d %H:%M}, version "
              f"{saved['assess_version']}, classification since {saved['changed_at']:%Y-%m-%d %H:%M})")
    return 0


def cmd_scan(args) -> int:
    from app.eligibility.assess import assess
    from app.mongo import jobsread
    from app.mongo.client import main_db

    counts, examples = Counter(), {}
    if args.tech:
        ids = [d["_id"] for d in main_db()["job_intel"].find({"is_tech": True}, {"_id": 1}).sort("_id", -1)]
        flt = {"_id": {"$in": ids}}
    else:
        flt = {}
    if args.source:
        flt["source"] = args.source
    rows = jobsread.find(flt, sort=[("_id", -1)], limit=args.limit)
    intel = jobsread.intel_by_ids([r.id for r in rows])
    for row in rows:
        rec = intel.get(row.id)
        r = assess(_row_dict(row), intel=rec.data if rec is not None else None)
        counts[r["classification"]] += 1
        examples.setdefault(r["classification"], []).append((row.id, row.title, row.company, r))
    total = sum(counts.values())
    print(f"jobs assessed: {total}")
    for label in LABELS:
        print(f"  {label:<12} {counts[label]:>6}  ({100 * counts[label] / total:.0f}%)" if total else f"  {label}: 0")
    for label in LABELS:
        rows_ = examples.get(label, [])[: args.examples]
        if rows_:
            print(f"\n--- {label} (examples)")
            for jid, title, company, r in rows_:
                print(f"  #{jid} {title} @ {company}\n    {_short(r)}")
    return 0


def cmd_compare(args) -> int:
    """Saved labels vs what the current rules say now, in memory (writes nothing to the database). CSV: examples of
    every change (job, location fields, old and new label, new reasons, question) to check by eye."""
    import csv

    from app.eligibility.assess import ASSESS_VERSION, assess
    from app.eligibility.store import _mdb
    from app.mongo import jobsread

    from app.mongo import assessments

    saved = {d["_id"]: d["classification"] for d in
             assessments.newest({}, {"classification": 1}, "_id", limit=0 if args.all else args.limit)}
    ids = list(saved)
    moves, new_counts, examples = Counter(), Counter(), {}
    for i in range(0, len(ids), 1000):
        chunk = ids[i:i + 1000]
        intel = jobsread.intel_by_ids(chunk)
        for row in jobsread.by_ids(chunk):
            rec = intel.get(row.id)
            r = assess(_row_dict(row), intel=rec.data if rec is not None else None)
            old, new = saved[row.id], r["classification"]
            moves[(old, new)] += 1
            new_counts[new] += 1
            if old != new and len(examples.setdefault((old, new), [])) < args.per:
                examples[(old, new)].append({
                    "job_id": row.id, "source": row.source, "title": row.title, "company": row.company,
                    "location_raw": row.location_raw, "countries_allowed": row.countries_allowed,
                    "workplace_type": row.workplace_type, "old": old, "new": new,
                    "new_reasons": "; ".join(r["reasons"])[:400], "question": r["next_question"] or ""})
        print(f"  {min(i + 1000, len(ids))} of {len(ids)} compared", flush=True)
    total = sum(new_counts.values())
    old_counts = Counter()
    for (o, _), n in moves.items():
        old_counts[o] += n
    print(f"\n{total} saved assessments compared with rules {ASSESS_VERSION} (nothing written)")
    print(f"  {'label':<18} {'saved':>8} {'now':>8}")
    for label in LABELS:
        print(f"  {label:<18} {old_counts[label]:>8} {new_counts[label]:>8}")
    print("\nchanges (saved -> now):")
    for (o, n), k in sorted(moves.items(), key=lambda x: -x[1]):
        if o != n:
            print(f"  {k:>7}  {o} -> {n}")
    rows = [e for key in sorted(examples, key=lambda k: -moves[k]) for e in examples[key]]
    if rows:
        with open(args.out, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
        print(f"\n{len(rows)} examples (up to {args.per} per change) -> {args.out}")
    return 0


def cmd_run(args) -> int:
    from app.eligibility.store import run

    counts = run(None, limit=None if args.all else args.limit, refresh=args.refresh, dry_run=args.dry_run,
                 tech_only=args.tech, source=args.source)
    return 1 if "skipped" in counts else 0


def cmd_stats(_args) -> int:
    from app.eligibility.store import stats

    s = stats(None)
    if "skipped" in s:
        print(s["skipped"])
        return 1
    print(f"assessed: {s['assessed']}   (jobs with job_intel: {s['with_job_intel']})   last: {s['last_assessed_at']}")
    for title, key in (("all jobs", "classification"), ("tech jobs", "classification_tech_jobs")):
        print(f"\n{title}:")
        total = sum(s[key].values())
        for label in LABELS:
            n = s[key].get(label, 0)
            print(f"  {label:<12} {n:>7}  ({100 * n / total:.0f}%)" if total else f"  {label:<12} {n:>7}")
    print(f"\nindia_based: {s['india_based']}")
    print(f"assess_version: {s['assess_version']}")
    return 0


def cmd_eval_sample(args) -> int:
    from app.eligibility import evalset

    evalset.sample(per=args.per, seed=args.seed, out=args.out)
    print("Fill the column correct_label (E / L / R / U / LL / X or the full label), then: "
          f"python -m app.eligibility.cli eval-score {args.out}. Job data: keep the files out of git, delete when done.")
    return 0


def cmd_eval_score(args) -> int:
    from app.eligibility import evalset

    out = evalset.score_file(args.csv, rerun=args.rerun)
    if not out["checked"]:
        print("No row has correct_label filled in yet.")
        return 1
    print(f"{out['checked']} checked jobs, {out['rules']}")
    print(f"  accuracy: {out['accuracy_pct']}%   right sales decision (Eligible/Likely or not): {out['sales_decision_pct']}%")
    print(f"  {'label given':<18} {'given':>6} {'right':>6} {'precision':>10}")
    for label, p in out["per_label"].items():
        print(f"  {label:<18} {p['given']:>6} {p['right']:>6} {p['precision_pct']:>9}%")
    if out["mistakes"]:
        print("\nmistakes (given -> correct):")
        for m in out["mistakes"]:
            print(f"  {m['count']:>4}  {m['given']} -> {m['correct']}")
        print("\nexamples:")
        for e in out["examples"]:
            print(f"  #{e['job_id']} {e['title'][:60]}: {e['given']} -> {e['correct']}")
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
    es = sub.add_parser("eval-sample", help="evaluation set: a sample per label to check by hand (CSV, read only)")
    es.add_argument("--per", type=int, default=20, help="jobs per label (default 20)")
    es.add_argument("--seed", type=int, default=7)
    es.add_argument("--out", default="agent3_eval.csv")
    sc = sub.add_parser("eval-score", help="evaluation set: accuracy of the labels (or --rerun: of the current rules)")
    sc.add_argument("csv")
    sc.add_argument("--rerun", action="store_true", help="score the current rules on the saved jobs")
    cp = sub.add_parser("compare", help="saved labels vs the current rules, with examples (read only)")
    cp.add_argument("--limit", type=int, default=5000, help="newest N saved assessments (default 5000)")
    cp.add_argument("--all", action="store_true", help="every saved assessment")
    cp.add_argument("--per", type=int, default=20, help="examples per change in the CSV")
    cp.add_argument("--out", default="compare.csv")
    args = parser.parse_args(argv)
    return {"sample": cmd_sample, "show": cmd_show, "scan": cmd_scan, "run": cmd_run, "stats": cmd_stats,
            "compare": cmd_compare, "eval-sample": cmd_eval_sample, "eval-score": cmd_eval_score}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
