"""
Find SmartRecruiters companies and register them as boards (provider "smartrecruiters").

  python -m app.ats.smartrecruiters_discover --from-jobs        # IDs from smartrecruiters.com links in stored jobs
  python -m app.ats.smartrecruiters_discover --targets          # guess IDs for target companies without a board
  python -m app.ats.smartrecruiters_discover --add BoschGroup Visa   # add known company IDs
  python -m app.ats.smartrecruiters_discover --from-file ../data/seeds/cc_smartrecruiters_ids.json
                                                     # IDs collected by: python -m app.ats.commoncrawl_ids smartrecruiters
  python -m app.ats.smartrecruiters_discover --targets --dry-run     # show the IDs that would be tried

Each try is one small request. A company counts as found only when it has open jobs.
Then fetch with: python -m app.ingest.cli smartrecruiters
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

from sqlalchemy import or_, select

from app.ats.slugs import name_similarity, normalize_name
from app.ats.smartrecruiters import id_candidates, probe_company
from app.config import get_settings
from app.db import SessionLocal
from app.ingest.connectors import make_session
from app.models import AtsBoard, Job, TargetCompany
from app.targets.keys import MIN_CONFIRM, compact

LINK = re.compile(r"(?:jobs|careers)\.smartrecruiters\.com/([A-Za-z0-9][A-Za-z0-9_-]{1,80})", re.I)
NOT_COMPANIES = {"oneclick-ui", "sr-jobs", "api", "company", "jobs", "careers"}


def ids_from_jobs(db) -> set[str]:
    found: set[str] = set()
    rows = db.execute(
        select(Job.description, Job.apply_url, Job.job_url).where(or_(
            Job.description.ilike("%smartrecruiters.com/%"),
            Job.apply_url.ilike("%smartrecruiters.com/%"),
            Job.job_url.ilike("%smartrecruiters.com/%"),
        ))
    ).all()
    for row in rows:
        for text in row:
            for m in LINK.finditer(text or ""):
                if m.group(1).lower() not in NOT_COMPANIES:
                    found.add(m.group(1))
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description="Find SmartRecruiters companies and register them.")
    parser.add_argument("--from-jobs", action="store_true")
    parser.add_argument("--targets", action="store_true")
    parser.add_argument("--add", nargs="*", default=[], metavar="ID")
    parser.add_argument("--from-file", metavar="PATH", help="JSON list of company IDs (e.g. from Common Crawl)")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    if not (args.from_jobs or args.targets or args.add or args.from_file):
        parser.error("choose --from-jobs, --targets, --from-file PATH and/or --add ID ...")

    settings = get_settings()
    with SessionLocal() as db:
        existing = db.execute(select(AtsBoard.slug, AtsBoard.board_name, AtsBoard.open_jobs)
                              .where(AtsBoard.provider == "smartrecruiters")).all()
        known = {s.lower() for s, _, _ in existing}
        # the same company can answer under several spellings of its ID: register it once
        companies_seen = {((n or "").lower(), o) for _, n, o in existing if n}
        # (identifier, target or None, how it was found)
        tries: list[tuple[str, TargetCompany | None, str]] = []
        queued: set[str] = set()

        def queue(ident: str, target, via: str) -> None:
            if ident.lower() in known or ident.lower() in queued:
                return
            queued.add(ident.lower())
            tries.append((ident, target, via))

        for ident in args.add:
            queue(ident.strip(), None, "manual")
        if args.from_file:
            listed = json.loads(Path(args.from_file).read_text(encoding="utf-8"))
            print(f"Company IDs in {Path(args.from_file).name}: {len(listed)}")
            for ident in listed:
                if isinstance(ident, str) and ident.strip():
                    queue(ident.strip(), None, "common crawl")
        if args.from_jobs:
            ids = ids_from_jobs(db)
            print(f"Company IDs found in stored jobs: {len(ids)}")
            for ident in sorted(ids):
                queue(ident, None, "job link")
        if args.targets:
            targets = db.scalars(select(TargetCompany).where(
                TargetCompany.ats_match.notin_(("confirmed", "likely")))).all()
            for t in targets:
                for ident in id_candidates(t.name, t.website):
                    queue(ident, t, "target name")
            print(f"Targets without a board: {len(targets)}")
        print(f"IDs to try: {len(tries)}")
        if args.dry_run:
            for ident, t, via in tries[:80]:
                print(f"  {ident:<30} {via:<12} {t.name if t else ''}")
            return 0

        local = threading.local()

        def check(ident: str):
            if not hasattr(local, "session"):
                local.session = make_session(settings.user_agent)
            try:
                return probe_company(local.session, ident)
            finally:
                time.sleep(settings.ats_delay_seconds)

        now = datetime.now(timezone.utc)
        added = errors = 0
        found_targets: set[int] = set()
        with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
            futures = {pool.submit(check, ident): (ident, t, via) for ident, t, via in tries}
            for done, future in enumerate(as_completed(futures), start=1):
                ident, target, via = futures.pop(future)
                result = future.result()
                if done % 200 == 0:
                    print(f"  {done}/{len(tries)} tried, {added} found so far")
                if result is None:
                    errors += 1
                    continue
                count, api_name = result
                if count <= 0:
                    continue
                if api_name and (api_name.lower(), count) in companies_seen:
                    continue  # same company under another spelling of the ID
                if api_name:
                    companies_seen.add((api_name.lower(), count))
                if target is not None:
                    if target.id in found_targets:
                        continue  # another ID of the same company already matched
                    confirmed = (bool(api_name) and name_similarity(target.name, api_name) >= 0.85
                                 and len(compact(normalize_name(target.name))) >= MIN_CONFIRM)  # GTT, TCS: never by name alone
                    status = "verified" if confirmed else "unverified"
                    reason = (f"target list: SmartRecruiters company name '{api_name}' "
                              + ("matches" if confirmed else "differs: check by hand"))
                    company = target.name
                    if confirmed:
                        found_targets.add(target.id)
                else:
                    status, reason, company = "verified", f"SmartRecruiters ID from {via}", api_name or ident
                db.add(AtsBoard(
                    provider="smartrecruiters", slug=ident, company_name=company, board_name=api_name,
                    status=status, verify_reason=reason, discovered_via=f"smartrecruiters:{via}",
                    enabled=(status == "verified"), open_jobs=count, last_checked_at=now,
                ))
                known.add(ident.lower())
                added += 1
                print(f"  FOUND {ident:<28} {count:>5} open jobs  {api_name or ''}  [{status}]  ({via})")
                if done % 50 == 0:
                    db.commit()
        db.commit()
        if added:
            from app.targets.match import refresh_targets
            refresh_targets(db)
        print(f"\nRegistered {added} SmartRecruiters companies ({errors} requests failed).")
        print("Next: python -m app.ingest.cli smartrecruiters")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
