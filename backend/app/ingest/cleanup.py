"""
Delete jobs posted more than JOBS_KEEP_DAYS days ago (7 by default). Runs after every fetch;
it can also be run by hand:

  python -m app.ingest.cleanup --dry-run      # only count, per source
  python -m app.ingest.cleanup                # delete (JOBS_KEEP_DAYS from backend/.env)
  python -m app.ingest.cleanup --days 3       # another age limit, this time only

A job's age is its posting date (posted_at). A job without a posting date counts from the day we
first saw it (first_seen_at), so it cannot stay for ever.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.orm import Session

from app.models import Job


def _too_old(cutoff: datetime):
    return or_(Job.posted_at < cutoff, and_(Job.posted_at.is_(None), Job.first_seen_at < cutoff))


def count_old_jobs(db: Session, keep_days: int) -> dict[str, int]:
    cutoff = datetime.now(timezone.utc) - timedelta(days=keep_days)
    rows = db.execute(select(Job.source, func.count()).where(_too_old(cutoff)).group_by(Job.source)).all()
    return {source: n for source, n in rows}


def delete_old_jobs(db: Session, keep_days: int, log=print) -> int:
    """Delete and commit; returns how many jobs were deleted."""
    if keep_days <= 0:
        return 0
    cutoff = datetime.now(timezone.utc) - timedelta(days=keep_days)
    result = db.execute(delete(Job).where(_too_old(cutoff)), execution_options={"synchronize_session": False})
    db.commit()
    deleted = result.rowcount or 0
    log(f"[cleanup] deleted {deleted} jobs posted more than {keep_days} days ago")
    return deleted


def main() -> int:
    from app.config import get_settings
    from app.db import SessionLocal

    parser = argparse.ArgumentParser(description="Delete jobs posted more than N days ago.")
    parser.add_argument("--days", type=int, help="age limit in days (default: JOBS_KEEP_DAYS)")
    parser.add_argument("--dry-run", action="store_true", help="only count, delete nothing")
    args = parser.parse_args()
    days = args.days if args.days is not None else get_settings().jobs_keep_days
    if days <= 0:
        print("JOBS_KEEP_DAYS is 0: cleanup is off (or pass --days N).")
        return 0
    with SessionLocal() as db:
        counts = count_old_jobs(db, days)
        total = sum(counts.values())
        print(f"Jobs posted more than {days} days ago: {total}")
        for source, n in sorted(counts.items(), key=lambda x: -x[1]):
            print(f"  {source:<16} {n}")
        if args.dry_run or not total:
            return 0
        delete_old_jobs(db, days)
        from app.targets.match import refresh_targets

        refresh_targets(db)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
