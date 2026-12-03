"""
Fetch jobs from the terminal and store them in the database.

  python -m app.ingest.cli                                  # all enabled sources
  python -m app.ingest.cli jobicy remoteok                  # only some sources
  python -m app.ingest.cli greenhouse lever ashby           # company ATS boards (settings from .env)
  python -m app.ingest.cli ashby --max-boards 200           # only 200 boards this run
  python -m app.ingest.cli greenhouse --posted-within 0     # keep every open job, not only recent ones
  python -m app.ingest.cli lever --workers 4                # fewer boards at the same time
  python -m app.ingest.cli workable                         # jobs.workable.com search (WORKABLE_LOCATIONS)
  python -m app.ingest.cli recruitee                        # one request per Recruitee company
  python -m app.ingest.cli weworkremotely                   # We Work Remotely RSS feed
  python -m app.ingest.cli workingnomads                    # Working Nomads public API
  python -m app.ingest.cli hnhiring                         # HN "Who is hiring?" threads

Without options the ATS settings in backend/.env apply
(ATS_POSTED_WITHIN_DAYS, ATS_MAX_BOARDS, ATS_FETCH_WORKERS).
"""

import argparse
import sys

from app.ingest.service import run_sync


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch jobs into the database.")
    parser.add_argument("sources", nargs="*", help="source names (default: all enabled)")
    parser.add_argument("--posted-within", type=int, metavar="DAYS",
                        help="ATS only: keep jobs posted in the last DAYS days (0 = all open jobs)")
    parser.add_argument("--max-boards", type=int, metavar="N", help="ATS only: fetch at most N boards (0 = all)")
    parser.add_argument("--workers", type=int, metavar="N", help="ATS only: boards fetched at the same time")
    args = parser.parse_args()

    overrides = {
        "ats_posted_within_days": args.posted_within,
        "ats_max_boards": args.max_boards,
        "ats_workers": args.workers,
        "smartrecruiters_workers": args.workers,  # --workers applies to every ATS
    }
    try:
        results = run_sync(args.sources or None, overrides=overrides)
    except RuntimeError as exc:  # another fetch is running, or the storage guard paused fetching
        print(f"Not started: {exc}")
        return 1
    print("\nSummary")
    for r in results:
        line = f"  {r['source']:<10} {r['status']:<7} kept={r['jobs_fetched']} new={r['jobs_new']} updated={r['jobs_updated']}"
        if r["error"]:
            line += f"  error={r['error']}"
        print(line)
    return 0 if all(r["status"] == "ok" for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
