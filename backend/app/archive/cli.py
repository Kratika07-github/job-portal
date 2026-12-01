"""
S3 jobs archive by hand (from backend/, venv active). Keys and bucket come from backend/.env and are never printed.

  python -m app.archive.cli check            # can we write and read the bucket? (uploads one small _check/ file)
  python -m app.archive.cli status           # last archive runs (time, jobs, files, errors)
  python -m app.archive.cli run --dry-run    # which posting days / how many jobs would go now (nothing written)
  python -m app.archive.cli run              # archive + delete now (same as the cleanup after a fetch)
  python -m app.archive.cli days             # posting-day folders in the bucket
  python -m app.archive.cli show 2026-11-29  # jobs of one posting day: count per source + a few titles
"""

from __future__ import annotations

import argparse
import gzip
import json
import sys
from collections import Counter
from datetime import datetime, timezone


def _prefix() -> str:
    from app.archive.s3 import _s

    return _s().archive_prefix.strip("/")


def check() -> int:
    from app.archive import s3

    problem = s3.configured()
    if problem:
        print(f"Not ready: {problem}")
        return 1
    s = s3._s()
    key = f"_check/{datetime.now(timezone.utc):%Y-%m-%d-%H%M%S}.txt"
    body = b"ziventra archive check"
    try:
        s3.client().put_object(Bucket=s.aws_s3_bucket_name, Key=key, Body=body)
        back = s3.client().get_object(Bucket=s.aws_s3_bucket_name, Key=key)["Body"].read()
        s3.client().list_objects_v2(Bucket=s.aws_s3_bucket_name, Prefix="_check/", MaxKeys=1)
    except Exception as exc:
        print(f"S3 check FAILED: {type(exc).__name__}: {exc}")
        print("Check the region, the keys and the IAM policy (PutObject, GetObject, ListBucket on this bucket).")
        return 1
    print("S3 check OK: write, read and list work." if back == body else "S3 check: read back differs!")
    print(f"(left a tiny test file {key}; you can delete the _check/ folder in the AWS console)")
    return 0 if back == body else 1


def status() -> int:
    from app.archive.s3 import health, last_runs

    runs = last_runs(10)
    if not runs:
        print("No archive runs yet.")
    for r in runs:
        print(f"  {r['at']:%Y-%m-%d %H:%M} UTC  {'ok    ' if r.get('ok') else 'FAILED'}  {r.get('jobs', 0):>6} jobs  "
              f"{len(r.get('files') or []):>3} file(s)  {(r.get('bytes') or 0) / 1024:>8.0f} KB"
              + (f"  {r['error'][:120]}" if r.get("error") else ""))
    problem = health()
    print(f"Health: {problem['level']}: {problem['message']}" if problem else "Health: OK")
    return 0


def run(dry_run: bool) -> int:
    from app.archive.s3 import archive_and_delete
    from app.config import get_settings

    days = get_settings().jobs_keep_days
    out = archive_and_delete(days, dry_run=dry_run)
    print(f"Jobs older than {days} days: {out['old']}; " + ("dry run, nothing uploaded or deleted" if dry_run else
          f"archived {out['archived']}, deleted {out['deleted']}, failed days {out['failed_days']}"))
    return 0 if not out["failed_days"] else 1


def days() -> int:
    from app.archive import s3

    s = s3._s()
    pages = s3.client().get_paginator("list_objects_v2").paginate(
        Bucket=s.aws_s3_bucket_name, Prefix=_prefix() + "/", Delimiter="/")
    found = [p["Prefix"].rstrip("/").rsplit("/", 1)[-1] for page in pages for p in page.get("CommonPrefixes", [])]
    print("\n".join(sorted(found)) or "No folders yet.")
    return 0


def show(day: str, limit: int) -> int:
    from app.archive import s3

    s = s3._s()
    pages = s3.client().get_paginator("list_objects_v2").paginate(Bucket=s.aws_s3_bucket_name,
                                                                   Prefix=f"{_prefix()}/{day}/")
    keys = [o["Key"] for page in pages for o in page.get("Contents", [])]
    if not keys:
        print(f"No files for {day}.")
        return 1
    per_source, shown, total = Counter(), 0, 0
    for key in sorted(keys):
        body = s3.client().get_object(Bucket=s.aws_s3_bucket_name, Key=key)["Body"].read()
        lines = gzip.decompress(body).decode("utf-8").splitlines()
        print(f"{key}: {len(lines)} jobs")
        for line in lines:
            rec = json.loads(line)
            job = rec.get("job") or {}
            per_source[job.get("source")] += 1
            total += 1
            if shown < limit:  # id, source, title, company only (no description, no contact data)
                print(f"    {job.get('id')}  {job.get('source')}  {(job.get('title') or '')[:60]}  |  {job.get('company')}")
                shown += 1
    print(f"\n{day}: {total} jobs in {len(keys)} file(s). Per source: "
          + ", ".join(f"{k} {n}" for k, n in per_source.most_common()))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(prog="python -m app.archive.cli", description="S3 jobs archive")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check")
    sub.add_parser("status")
    r = sub.add_parser("run")
    r.add_argument("--dry-run", action="store_true")
    sub.add_parser("days")
    sh = sub.add_parser("show")
    sh.add_argument("day", help="posting day, e.g. 2026-11-29")
    sh.add_argument("--limit", type=int, default=10)
    a = ap.parse_args()
    if a.cmd == "check":
        return check()
    if a.cmd == "status":
        return status()
    if a.cmd == "run":
        return run(a.dry_run)
    if a.cmd == "days":
        return days()
    return show(a.day, a.limit)


if __name__ == "__main__":
    sys.exit(main())
