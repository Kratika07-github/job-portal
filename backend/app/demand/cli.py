"""
Agent 4 (Project Trigger Detective) from the command line. Uses DATABASE_URL from backend/.env.

  python -m app.demand.cli stats             # read only: coverage, ledger, companies, snapshot days
  python -m app.demand.cli record            # save today's unique tech openings + rebuild the last 5 days of snapshots
  python -m app.demand.cli record --force    # even when Agent 2 coverage is under MIN_COVERAGE_PCT (tests only)

On the shared DB, record runs from the fetch (before cleanup) and once a day, wired by Kratika after K1 is live.
"""

from __future__ import annotations

import argparse
import json
from datetime import date


def main(argv: list[str] | None = None) -> int:
    from app.db import SessionLocal
    from app.demand import store

    parser = argparse.ArgumentParser(description="Agent 4: opening ledger and daily demand snapshots.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("stats", help="coverage, ledger and snapshot counts (read only)")
    rec = sub.add_parser("record", help="save unique openings and rebuild recent snapshots")
    rec.add_argument("--force", action="store_true", help="record even when Agent 2 coverage is too low")
    rec.add_argument("--today", type=date.fromisoformat, help="pretend today is this day (YYYY-MM-DD; tests)")
    args = parser.parse_args(argv)

    with SessionLocal() as db:
        if args.command == "stats":
            print(json.dumps(store.stats(db), indent=2))
            return 0
        counts = store.record_openings(db, today=args.today, force=args.force)
        print(json.dumps(counts, indent=2, default=str))
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
