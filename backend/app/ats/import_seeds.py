"""
Check the boards in the seed lists (data/seeds/) and register the live ones. No jobs are fetched here.

  python -m app.ats.import_seeds --dry-run               # count boards per list and provider (no requests)
  python -m app.ats.import_seeds                         # check every new board, several at a time
  python -m app.ats.import_seeds --provider ashby        # one provider only
  python -m app.ats.import_seeds --limit 500             # only the first 500 new boards
  python -m app.ats.import_seeds --workers 4             # fewer requests at the same time

Each board costs one request (two for live Greenhouse boards, to get the company name).
Results are saved as it goes; Ctrl+C is safe and the next run continues with the boards not yet checked.

  live board (open jobs > 0)  -> status verified, enabled  (fetched by: python -m app.ingest.cli greenhouse lever ashby)
  board with 0 open jobs      -> status empty, disabled
  no board (404)              -> status not_found, disabled
  network / server errors     -> not saved, retried next run
"""

from __future__ import annotations

import argparse
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

from sqlalchemy import select

from app.ats.providers import PROVIDERS, greenhouse_board_name, probe
from app.ats.seeds import SeedBoard, company_from_slug, interleave, read_seed_dir, slug_key
from app.config import get_settings
from app.db import SessionLocal
from app.ingest.connectors import make_session
from app.models import AtsBoard


def _check(board: SeedBoard, user_agent: str, delay: float, local: threading.local):
    if not hasattr(local, "session"):
        local.session = make_session(user_agent)
    try:
        result = probe(local.session, board.provider, board.slug, with_name=False)
        name = None
        if result.found and result.job_count > 0 and board.provider == "greenhouse":
            name = greenhouse_board_name(local.session, board.slug)
        return result, name
    finally:
        time.sleep(delay)


def main() -> int:
    parser = argparse.ArgumentParser(description="Check seed-list boards and register the live ones.")
    parser.add_argument("--dry-run", action="store_true", help="only count, no requests")
    parser.add_argument("--provider", choices=PROVIDERS)
    parser.add_argument("--limit", type=int, default=0, help="check at most N new boards (0 = all)")
    parser.add_argument("--workers", type=int, default=6)
    args = parser.parse_args()

    settings = get_settings()
    print(f"Reading seed lists from {settings.seeds_path}")
    boards = read_seed_dir(settings.seeds_path)
    if args.provider:
        boards = [b for b in boards if b.provider == args.provider]

    with SessionLocal() as db:
        known = {slug_key(p, s) for p, s in db.execute(select(AtsBoard.provider, AtsBoard.slug)).all()}
        todo = [b for b in boards if slug_key(b.provider, b.slug) not in known]
        todo = interleave(todo)
        if args.limit > 0:
            todo = todo[: args.limit]

        by = Counter((b.provider, b.list_name) for b in boards)
        print(f"\nBoards in seed lists: {len(boards)}")
        for (provider, list_name), n in sorted(by.items()):
            print(f"  {provider:<11} {list_name:<8} {n}")
        print(f"Already in the database: {len(boards) - len([b for b in boards if slug_key(b.provider, b.slug) not in known])}")
        print(f"To check now: {len(todo)}  ({dict(Counter(b.provider for b in todo))})")
        if args.dry_run or not todo:
            return 0

        workers = max(1, args.workers)
        print(f"\nChecking with {workers} workers. Ctrl+C is safe; the next run continues.\n")
        local = threading.local()
        stats: Counter = Counter()
        live_jobs: Counter = Counter()
        started = time.time()
        pool = ThreadPoolExecutor(max_workers=workers)
        futures = {pool.submit(_check, b, settings.user_agent, settings.ats_delay_seconds, local): b for b in todo}
        try:
            for done, future in enumerate(as_completed(futures), start=1):
                board = futures.pop(future)
                now = datetime.now(timezone.utc)
                try:
                    result, gh_name = future.result()
                except Exception:
                    stats["error"] += 1
                    continue
                if not result.found and result.status_code not in (404, 200):
                    stats["error"] += 1  # 429/5xx/network: try again next run
                    continue

                if result.found and result.job_count > 0:
                    status, enabled = "verified", True
                    stats["live"] += 1
                    live_jobs[board.provider] += result.job_count
                elif result.found:
                    status, enabled = "empty", False
                    stats["empty"] += 1
                else:
                    status, enabled = "not_found", False
                    stats["not_found"] += 1

                db.add(AtsBoard(
                    provider=board.provider,
                    slug=board.slug,
                    company_name=gh_name or board.company or company_from_slug(board.slug),
                    board_name=gh_name,
                    status=status,
                    verify_reason=f"from seed list ({board.list_name})",
                    discovered_via=f"seed:{board.list_name}",
                    enabled=enabled,
                    open_jobs=result.job_count if result.found else None,
                    last_checked_at=now,
                ))
                if done % 200 == 0 or done == len(todo):
                    db.commit()
                    rate = done / max(1, time.time() - started)
                    left = (len(todo) - done) / rate if rate else 0
                    print(f"  {done}/{len(todo)} checked | live {stats['live']}, empty {stats['empty']}, "
                          f"not found {stats['not_found']}, errors {stats['error']} | ~{left / 60:.0f} min left")
        except KeyboardInterrupt:
            print("\nStopping ... saving what was checked so far")
            for f in list(futures):
                f.cancel()
        finally:
            pool.shutdown(wait=True, cancel_futures=True)
            db.commit()

        print("\nDone")
        print(f"  live boards: {stats['live']}  (open jobs: {dict(live_jobs)}, total {sum(live_jobs.values())})")
        print(f"  empty: {stats['empty']}, not found: {stats['not_found']}, errors (retry next run): {stats['error']}")
        print("Next: python -m app.ingest.cli greenhouse lever ashby")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
