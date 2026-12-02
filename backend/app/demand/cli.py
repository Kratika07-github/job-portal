"""
Agent 4 (Project Trigger Detective) from the command line. Uses MongoDB (MONGODB_URI_MAIN in backend/.env).

  python -m app.demand.cli stats             # read only: coverage, ledger, companies, snapshot days
  python -m app.demand.cli record            # save today's unique tech openings + rebuild the last 5 days of snapshots
  python -m app.demand.cli record --force    # even when Agent 2 coverage is under MIN_COVERAGE_PCT (tests only)
  python -m app.demand.cli run               # the daily job: record, then velocity signals and triggers
  python -m app.demand.cli run --dry-run     # score the existing snapshots in memory, print the queue, write nothing
  python -m app.demand.cli queue [--limit N] [--all]   # read only: open triggers, highest score first
  python -m app.demand.cli tuning [--save]   # the tuning report (PR 4) now; --save stores this week's like the scheduler

On the shared DB, record runs from the fetch (before cleanup) and once a day, wired by Kratika after K1 is live.
"""

from __future__ import annotations

import argparse
import json
from datetime import date


def main(argv: list[str] | None = None) -> int:
    from app.demand import store

    parser = argparse.ArgumentParser(description="Agent 4: opening ledger and daily demand snapshots.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("stats", help="coverage, ledger and snapshot counts (read only)")
    rec = sub.add_parser("record", help="save unique openings and rebuild recent snapshots")
    rec.add_argument("--force", action="store_true", help="record even when Agent 2 coverage is too low")
    rec.add_argument("--today", type=date.fromisoformat, help="pretend today is this day (YYYY-MM-DD; tests)")
    run = sub.add_parser("run", help="record, then velocity signals and triggers")
    run.add_argument("--force", action="store_true", help="record even when Agent 2 coverage is too low")
    run.add_argument("--today", type=date.fromisoformat, help="pretend today is this day (YYYY-MM-DD; tests)")
    run.add_argument("--dry-run", action="store_true", help="score the existing snapshots and roll back")
    que = sub.add_parser("queue", help="open triggers, highest score first (read only)")
    que.add_argument("--limit", type=int, default=20)
    que.add_argument("--all", action="store_true", help="include excluded triggers")
    tun = sub.add_parser("tuning", help="tuning report: what other thresholds would give (read only unless --save)")
    tun.add_argument("--save", action="store_true", help="save this week's report (once per week, as the scheduler)")
    args = parser.parse_args(argv)

    db = None  # MongoDB (backend/.env MONGODB_URI_MAIN)
    if args.command == "stats":
        print(json.dumps(store.stats(db), indent=2))
        return 0
    if args.command == "queue":
        print(json.dumps(store.queue(db, limit=args.limit, include_excluded=args.all), indent=2, default=str))
        return 0
    if args.command == "tuning":
        from app.demand import tuning

        doc = tuning.run_weekly() if args.save else tuning.build()
        print(json.dumps(tuning.public(doc), indent=2, default=str))
        return 0
    if args.command == "run":
        counts = store.run_daily(db, today=args.today, force=args.force, dry_run=args.dry_run)
    else:
        counts = store.record_openings(db, today=args.today, force=args.force)
    print(json.dumps(counts, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
