"""
Find which of our companies have a public Greenhouse, Lever or Ashby board.

  python -m app.ats.discover --dry-run            # show the next 100 companies that would be checked
  python -m app.ats.discover                      # check them (about 3-5 minutes)
  python -m app.ats.discover --limit 50           # a different batch size
  python -m app.ats.discover --company "Samsara"  # check one company

Companies are taken from the jobs table (most jobs first). Each company is checked once;
the result is saved, so the next run continues with the next companies (checkpoint).
"""

from __future__ import annotations

import argparse
import time
from collections import Counter

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ats.providers import PROVIDERS, probe
from app.ats.slugs import slug_candidates, verify_board
from app.config import get_settings
from app.db import SessionLocal
from app.ingest.connectors import make_session
from app.models import AtsBoard, AtsCompanyCheck, Job

REMOTE_BOARD_SOURCES = ("himalayas", "jobicy", "remoteok")


def next_companies(db: Session, limit: int) -> list[tuple[str, int]]:
    """Companies with the most jobs that have not been checked yet."""
    checked = select(AtsCompanyCheck.company_name)
    rows = db.execute(
        select(Job.company, func.count().label("n"))
        .where(Job.company.is_not(None), Job.company != "", Job.source.in_(REMOTE_BOARD_SOURCES))
        .where(Job.company.not_in(checked))
        .group_by(Job.company)
        .order_by(func.count().desc(), Job.company)
        .limit(limit)
    ).all()
    return [(c, n) for c, n in rows]


def check_company(db: Session, session, company: str, delay: float, log=print) -> AtsBoard | None:
    candidates = slug_candidates(company, max_candidates=2)
    our_titles = list(db.scalars(select(Job.title).where(Job.company == company, Job.title.is_not(None))).all())
    tried: list[str] = []
    board: AtsBoard | None = None

    for provider in PROVIDERS:
        for slug in candidates:
            existing = db.scalar(select(AtsBoard).where(AtsBoard.provider == provider, AtsBoard.slug == slug))
            if existing is not None:
                tried.append(f"{provider}:{slug}(already registered)")
                if existing.company_name == company:
                    board = existing
                break
            tried.append(f"{provider}:{slug}")
            result = probe(session, provider, slug)
            time.sleep(delay)
            if result.found and result.job_count == 0:
                # A board with no open jobs can't be verified and gives us nothing; don't register it.
                tried[-1] += "(empty board)"
                continue
            if result.found:
                status, reason = verify_board(company, our_titles, result.board_name, result.titles)
                board = AtsBoard(
                    provider=provider,
                    slug=slug,
                    company_name=company,
                    board_name=result.board_name,
                    status=status,
                    verify_reason=reason,
                    discovered_via="our_jobs",
                    open_jobs=result.job_count,
                )
                db.add(board)
                log(f"  FOUND {provider}/{slug}  [{status}] {result.job_count} open jobs  - {reason}")
                break
        if board is not None:
            break

    db.add(AtsCompanyCheck(company_name=company, result="found" if board else "not_found", slugs_tried=", ".join(tried) or None))
    db.commit()  # checkpoint after every company
    return board


def run(limit: int = 100, dry_run: bool = False, company: str | None = None, log=print) -> dict:
    settings = get_settings()
    with SessionLocal() as db:
        if company:
            companies = [(company, db.scalar(select(func.count()).select_from(Job).where(Job.company == company)) or 0)]
            db.query(AtsCompanyCheck).filter(AtsCompanyCheck.company_name == company).delete()
            db.commit()
        else:
            companies = next_companies(db, limit)

        if not companies:
            log("No unchecked companies left.")
            return {"checked": 0, "found": 0}

        if dry_run:
            log(f"Next {len(companies)} companies to check (most jobs first):")
            for i, (name, n) in enumerate(companies, 1):
                slugs = ", ".join(slug_candidates(name, max_candidates=2)) or "(no usable slug)"
                log(f"  {i:>3}. {name}  ({n} jobs)  -> tries: {slugs}")
            return {"checked": 0, "found": 0}

        session = make_session(settings.user_agent)
        found: list[AtsBoard] = []
        started = time.time()
        for i, (name, n) in enumerate(companies, 1):
            log(f"[{i}/{len(companies)}] {name} ({n} jobs)")
            board = check_company(db, session, name, settings.ats_delay_seconds, log)
            if board is not None:
                found.append(board)

        minutes = (time.time() - started) / 60
        by_provider = Counter(b.provider for b in found)
        by_status = Counter(b.status for b in found)
        rate = 100 * len(found) / len(companies)
        log("\n" + "=" * 70)
        log(f"Checked {len(companies)} companies in {minutes:.1f} min")
        log(f"Found a board for {len(found)} ({rate:.0f}% hit rate)")
        for p in PROVIDERS:
            log(f"  {p:<11} {by_provider.get(p, 0)}")
        log(f"Verified: {by_status.get('verified', 0)}   Unverified: {by_status.get('unverified', 0)}")
        if found:
            log("\nBoards found:")
            for b in found:
                log(f"  {b.provider:<11} {b.slug:<30} {b.status:<11} {b.open_jobs or 0:>4} jobs  ({b.company_name})")
        log("\nNext: fetch their jobs with  python -m app.ingest.cli greenhouse lever ashby")
        return {"checked": len(companies), "found": len(found), "by_provider": dict(by_provider), "by_status": dict(by_status)}


def main() -> None:
    parser = argparse.ArgumentParser(description="Discover Greenhouse/Lever/Ashby boards for our companies.")
    parser.add_argument("--limit", type=int, default=100, help="How many companies to check (default 100)")
    parser.add_argument("--dry-run", action="store_true", help="Only list the companies, make no requests")
    parser.add_argument("--company", help="Check one company by its exact name")
    args = parser.parse_args()
    run(limit=args.limit, dry_run=args.dry_run, company=args.company)


if __name__ == "__main__":
    main()
