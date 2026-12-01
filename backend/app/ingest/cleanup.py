"""
Delete jobs posted more than JOBS_KEEP_DAYS days ago (7 by default). Runs after every fetch;
it can also be run by hand:

  python -m app.ingest.cleanup --dry-run      # only count, per source
  python -m app.ingest.cleanup                # delete (JOBS_KEEP_DAYS from backend/.env)
  python -m app.ingest.cleanup --days 3       # another age limit, this time only

A job's age is its posting date (posted_at). A job without a posting date counts from the day we
first saw it (first_seen_at), so it cannot stay for ever.
MongoDB: the job's description (job_texts), Agent 2 intel and Agent 3 assessment are deleted with it.
With JOBS_ARCHIVE=s3 (default) the jobs are first uploaded to S3 (app/archive/s3.py, one folder per posting day);
only uploaded jobs are deleted. JOBS_ARCHIVE=off deletes without archiving.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone


def count_old_jobs(db, keep_days: int) -> dict[str, int]:
    from app.mongo import radar

    return radar.count_old_jobs(keep_days, datetime.now(timezone.utc))


def delete_old_jobs(db, keep_days: int, log=print) -> int:
    """Archive to S3 (JOBS_ARCHIVE=s3), then delete with description, intel and assessment; returns the deleted count."""
    from app.config import get_settings
    from app.mongo import radar

    if keep_days <= 0:
        return 0
    if get_settings().jobs_archive == "s3":
        from app.archive.s3 import archive_and_delete

        return archive_and_delete(keep_days, log=log)["deleted"]
    deleted = radar.delete_old_jobs(keep_days, datetime.now(timezone.utc))
    log(f"[cleanup] deleted {deleted} jobs posted more than {keep_days} days ago")
    return deleted


def main() -> int:
    from app.config import get_settings

    parser = argparse.ArgumentParser(description="Delete jobs posted more than N days ago.")
    parser.add_argument("--days", type=int, help="age limit in days (default: JOBS_KEEP_DAYS)")
    parser.add_argument("--dry-run", action="store_true", help="only count, delete nothing")
    args = parser.parse_args()
    days = args.days if args.days is not None else get_settings().jobs_keep_days
    if days <= 0:
        print("JOBS_KEEP_DAYS is 0: cleanup is off (or pass --days N).")
        return 0
    counts = count_old_jobs(None, days)
    total = sum(counts.values())
    print(f"Jobs posted more than {days} days ago: {total}")
    for source, n in sorted(counts.items(), key=lambda x: -x[1]):
        print(f"  {source:<16} {n}")
    if args.dry_run and get_settings().jobs_archive == "s3" and total:
        from app.archive.s3 import archive_and_delete

        archive_and_delete(days, dry_run=True)  # files per posting day, nothing uploaded or deleted
    if args.dry_run or not total:
        return 0
    delete_old_jobs(None, days)
    from app.targets.match import refresh_targets

    refresh_targets(None)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
