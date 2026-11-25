"""
Find Recruitee, Personio, Teamtailor, Breezy HR, BambooHR and Rippling companies and register them as boards.
(Workable needs no company list: its jobs come from the jobs.workable.com search.)

  python -m app.ats.feed_discover recruitee --from-jobs        # subdomains from recruitee.com links in stored jobs
  python -m app.ats.feed_discover recruitee --targets          # guess subdomains for target companies without a board
  python -m app.ats.feed_discover recruitee --add vandebron bunq
  python -m app.ats.feed_discover recruitee --from-file ../data/seeds/cc_recruitee_ids.json
                                                    # collected by: python -m app.ats.commoncrawl_ids recruitee
  python -m app.ats.feed_discover recruitee --targets --dry-run   # show the subdomains that would be tried
  python -m app.ats.feed_discover personio --from-file ../data/seeds/cc_personio_ids.json
  python -m app.ats.feed_discover teamtailor --from-file ../data/seeds/cc_teamtailor_ids.json
  python -m app.ats.feed_discover breezy --from-file ../data/seeds/cc_breezy_ids.json     (also bamboohr, rippling)

Each try is one request. A company counts as found only when it has open jobs.
Then fetch with: python -m app.ingest.cli recruitee   (or personio / teamtailor / breezy / bamboohr / rippling)
"""

from __future__ import annotations

import argparse
import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import or_, select

from app.ats import bamboohr, breezy, personio, recruitee, rippling, teamtailor
from app.ats.slugs import name_similarity, normalize_name, slug_candidates
from app.config import get_settings
from app.db import SessionLocal
from app.ingest.connectors import make_session
from app.models import AtsBoard, Job, TargetCompany
from app.targets.keys import MIN_CONFIRM, compact, domain_key

_END = r"(?=[/?#\s\"'<>)]|$)"
# provider -> (module, label, URL fragment to look for in stored jobs, link patterns, words that are not companies)
PROVIDERS = {
    "recruitee": (
        recruitee, "Recruitee", "recruitee.com",
        [re.compile(r"\b([a-z0-9][a-z0-9-]{1,62})\.recruitee\.com", re.I)],
        {"www", "api", "app", "apidocs", "docs", "support", "help", "blog", "status", "careers", "marketing",
         "static", "assets", "recruitee"},
    ),
    "personio": (
        personio, "Personio", "jobs.personio.",
        [re.compile(r"\b([a-z0-9][a-z0-9-]{0,62})\.jobs\.personio\.(?:de|com)", re.I)],
        {"www", "api", "app", "help", "support", "status", "developer", "docs", "static", "assets", "personio"},
    ),
    "breezy": (
        breezy, "Breezy HR", "breezy.hr",
        [re.compile(r"\b([a-z0-9][a-z0-9-]{0,62})\.breezy\.hr", re.I)],
        {"www", "api", "app", "help", "support", "status", "blog", "developer", "docs", "assets", "static", "cdn",
         "marketing", "attract", "breezy", "go", "info", "careers"},
    ),
    "bamboohr": (
        bamboohr, "BambooHR", "bamboohr.com",
        [re.compile(r"\b([a-z0-9][a-z0-9-]{0,62})\.bamboohr\.com/(?:careers|jobs)", re.I)],
        {"www", "api", "app", "help", "support", "status", "blog", "partners", "marketplace", "documentation",
         "developers", "assets", "static", "cdn", "resources", "go", "info", "careers", "login", "bamboohr"},
    ),
    "rippling": (
        rippling, "Rippling", "ats.rippling.com",
        [re.compile(r"ats\.rippling\.com/(?:[a-z]{2}-[A-Z]{2}/)?([A-Za-z0-9][A-Za-z0-9_-]{0,99})", re.I)],
        {"api", "static", "assets", "_next", "favicon.ico", "robots.txt", "sitemap.xml", "jobs", "careers",
         "embed", "widget", "health", "login"},
    ),
    "teamtailor": (
        teamtailor, "Teamtailor", "teamtailor.com",
        [re.compile(r"\b([a-z0-9][a-z0-9-]{0,62})\.teamtailor\.com", re.I)],
        {"www", "api", "app", "apidocs", "docs", "support", "help", "blog", "status", "marketplace", "partners",
         "static", "assets", "cdn", "images", "media", "go", "info", "community", "academy", "teamtailor", "tt"},
    ),
}


def ids_from_jobs(db, fragment: str, patterns, skip: set[str]) -> set[str]:
    found: set[str] = set()
    rows = db.execute(
        select(Job.description, Job.apply_url, Job.job_url).where(or_(
            Job.description.ilike(f"%{fragment}%"), Job.apply_url.ilike(f"%{fragment}%"),
            Job.job_url.ilike(f"%{fragment}%"),
        ))
    ).all()
    for row in rows:
        for text in row:
            for pattern in patterns:
                for m in pattern.finditer(text or ""):
                    slug = m.group(1).lower()
                    if slug not in skip:
                        found.add(slug)
    return found


def target_slugs(name: str, website: str | None) -> list[str]:
    out = slug_candidates(name, max_candidates=4)
    dom = domain_key(website)
    if dom and dom not in out:
        out.append(dom)
    return [s for s in out if len(s) >= 3]


def main() -> int:
    parser = argparse.ArgumentParser(description="Find companies on a feed ATS (Recruitee, Personio, Teamtailor, Breezy, BambooHR, Rippling) and register them.")
    parser.add_argument("provider", choices=sorted(PROVIDERS))
    parser.add_argument("--from-jobs", action="store_true")
    parser.add_argument("--targets", action="store_true")
    parser.add_argument("--add", nargs="*", default=[], metavar="SLUG")
    parser.add_argument("--from-file", metavar="PATH", help="JSON list of slugs (e.g. from Common Crawl)")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    if not (args.from_jobs or args.targets or args.add or args.from_file):
        parser.error("choose --from-jobs, --targets, --from-file PATH and/or --add SLUG ...")

    provider = args.provider
    module, label, fragment, patterns, skip = PROVIDERS[provider]
    settings = get_settings()
    with SessionLocal() as db:
        existing = db.execute(select(AtsBoard.slug, AtsBoard.board_name, AtsBoard.open_jobs)
                              .where(AtsBoard.provider == provider)).all()
        known = {s.lower() for s, _, _ in existing}
        companies_seen = {((n or "").lower(), o) for _, n, o in existing if n}
        tries: list[tuple[str, TargetCompany | None, str]] = []
        queued: set[str] = set()

        to_board = getattr(module, "board_slug", None)  # Teamtailor boards are hosts: "acme" -> "acme.teamtailor.com"

        def queue(slug: str, target, via: str) -> None:
            slug = slug.strip().lower()
            if not slug or slug in skip:
                return
            slug = to_board(slug) if to_board else slug
            if not slug or slug in known or slug in queued:
                return
            queued.add(slug)
            tries.append((slug, target, via))

        for slug in args.add:
            queue(slug, None, "manual")
        if args.from_file:
            listed = json.loads(Path(args.from_file).read_text(encoding="utf-8"))
            print(f"Slugs in {Path(args.from_file).name}: {len(listed)}")
            for slug in listed:
                if isinstance(slug, str):
                    queue(slug, None, "common crawl")
        if args.from_jobs:
            found = ids_from_jobs(db, fragment, patterns, skip)
            print(f"{label} slugs found in stored jobs: {len(found)}")
            for slug in sorted(found):
                queue(slug, None, "job link")
        if args.targets:
            targets = db.scalars(select(TargetCompany).where(
                TargetCompany.ats_match.notin_(("confirmed", "likely")))).all()
            for t in targets:
                for slug in target_slugs(t.name, t.website):
                    queue(slug, t, "target name")
            print(f"Targets without a board: {len(targets)}")
        print(f"Slugs to try: {len(tries)}")
        if args.dry_run:
            for slug, t, via in tries[:80]:
                print(f"  {slug:<30} {via:<12} {t.name if t else ''}")
            return 0

        local = threading.local()

        def check(slug: str):
            if not hasattr(local, "session"):
                local.session = make_session(settings.user_agent)
            try:
                return module.probe(local.session, slug)
            finally:
                time.sleep(settings.ats_delay_seconds)

        now = datetime.now(timezone.utc)
        added = errors = 0
        found_targets: set[int] = set()
        workers = max(1, args.workers)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(check, slug): (slug, t, via) for slug, t, via in tries}
            for done, future in enumerate(as_completed(futures), start=1):
                slug, target, via = futures.pop(future)
                result = future.result()
                if done % 200 == 0:
                    print(f"  {done}/{len(tries)} tried, {added} found so far, {errors} failed")
                    db.commit()
                if result is None:
                    errors += 1
                    continue
                count, api_name = result
                if count <= 0:
                    continue
                if api_name and (api_name.lower(), count) in companies_seen:
                    continue  # same company under another slug
                if api_name:
                    companies_seen.add((api_name.lower(), count))
                if target is not None:
                    if target.id in found_targets:
                        continue
                    confirmed = (bool(api_name) and name_similarity(target.name, api_name) >= 0.85
                                 and len(compact(normalize_name(target.name))) >= MIN_CONFIRM)
                    status = "verified" if confirmed else "unverified"
                    reason = (f"target list: {label} company name '{api_name}' "
                              + ("matches" if confirmed else "differs or is too short: check by hand"))
                    company = target.name
                    if confirmed:
                        found_targets.add(target.id)
                else:
                    status, reason, company = "verified", f"{label} slug from {via}", api_name or slug
                db.add(AtsBoard(
                    provider=provider, slug=slug, company_name=company, board_name=api_name,
                    status=status, verify_reason=reason, discovered_via=f"{provider}:{via}",
                    enabled=(status == "verified"), open_jobs=count, last_checked_at=now,
                ))
                known.add(slug)
                added += 1
                print(f"  FOUND {slug:<28} {count:>5} open jobs  {api_name or ''}  [{status}]  ({via})")
        db.commit()
        if added:
            from app.targets.match import refresh_targets
            refresh_targets(db)
        print(f"\nRegistered {added} {label} companies ({errors} requests failed).")
        if errors > len(tries) // 2:
            print(f"Many {label} requests failed: the site may be limiting us. Try again later with --workers 2.")
        print(f"Next: python -m app.ingest.cli {provider}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
