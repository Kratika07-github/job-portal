"""
Find the Workday careers site of each target company and register it as a board (provider "workday").

  python -m app.targets.workday_sites --dry-run    # which targets are in the Workday list (no requests)
  python -m app.targets.workday_sites              # check their sites (1 small request each) and register the best
  python -m app.targets.workday_sites --all-sites  # also register every other external site of a matched company

Needs the Workday list from the Riley-Dorrington job-board-aggregator repo in data/seeds/workday_companies.json
(entries like "nvidia|wd5|NVIDIAExternalCareerSite"). Then fetch with: python -m app.ingest.cli workday
"""

from __future__ import annotations

import argparse
import json
import time
from collections import defaultdict
from datetime import datetime, timezone

from sqlalchemy import select

from app.ats.workday import site_total
from app.config import get_settings
from app.db import SessionLocal
from app.ingest.connectors import make_session
from app.models import AtsBoard, TargetCompany
from app.targets.keys import MIN_SITE_KEY, compact, target_keys, tenant_fits, workday_site_key
from app.targets.match import refresh_targets

# Sites with these words are for students, events, internal or contractor hiring, not the main careers site
SKIP_SITE_WORDS = ("intern", "campus", "early", "event", "student", "university", "college", "graduate",
                   "alumni", "internal", "restricted", "contractor", "employee", "referral", "test", "sandbox",
                   "redeploy", "agency")
MIN_TENANT_KEY = 4  # 'us', 'gtt', 'ge' are too short to match a company by name


def site_score_ok(site: str) -> bool:
    s = site.lower()
    return not any(w in s for w in SKIP_SITE_WORDS)


def read_workday_list(path) -> dict[str, list[str]]:
    """tenant key -> ['tenant|wdN|site', ...]"""
    items = json.loads(path.read_text(encoding="utf-8"))
    by_tenant: dict[str, list[str]] = defaultdict(list)
    for it in items:
        parts = str(it).strip().split("|")
        if len(parts) == 3 and all(parts) and not parts[0].lower().startswith("wd"):  # "wd5|wd1|x": broken entries
            by_tenant[compact(parts[0])].append("|".join(parts))
    return by_tenant


def sites_by_name(by_tenant: dict[str, list[str]]) -> dict[str, list[str]]:
    """company key taken from the site name -> sites. 'cat|wd5|caterpillarcareers' -> 'caterpillar'."""
    out: dict[str, list[str]] = defaultdict(list)
    for sites in by_tenant.values():
        for slug in sites:
            key = workday_site_key(slug)
            if key:
                out[key].append(slug)
    return out


def find_sites(name: str, names: set[str], dom: str | None, by_tenant: dict[str, list[str]],
               by_site: dict[str, list[str]]) -> tuple[list[str], str] | None:
    """(sites, how) for a target: by tenant name first, then by a site named after the company."""
    keys = [k for k in (dom, *sorted(names, key=len, reverse=True)) if k and len(k) >= MIN_TENANT_KEY]
    for k in keys:
        if k in by_tenant:
            return by_tenant[k], "tenant"
    for k in keys:
        if len(k) >= MIN_SITE_KEY and k in by_site:
            sites = [x for x in by_site[k] if tenant_fits(x.split("|")[0], k, name)]
            if sites:
                return sites, "site name"
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description="Register Workday careers sites for target companies.")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--all-sites", action="store_true", help="register every external site, not only the biggest")
    args = parser.parse_args()

    settings = get_settings()
    path = settings.seeds_path / "workday_companies.json"
    if not path.exists():
        print(f"Not found: {path}\nCopy it from the Riley-Dorrington repo: data/workday_companies.json")
        return 1
    by_tenant = read_workday_list(path)
    by_site = sites_by_name(by_tenant)
    print(f"Workday list: {sum(len(v) for v in by_tenant.values())} sites, {len(by_tenant)} companies")

    with SessionLocal() as db:
        targets = db.scalars(select(TargetCompany)).all()
        known = {s for (s,) in db.execute(select(AtsBoard.slug).where(AtsBoard.provider == "workday")).all()}
        matches: list[tuple[TargetCompany, list[str]]] = []
        for t in targets:
            if t.ats_match in ("confirmed", "likely"):
                continue  # already has a good Greenhouse/Lever/Ashby board
            names, dom = target_keys(t.name, t.website)
            found = find_sites(t.name, names, dom, by_tenant, by_site)
            if found:
                matches.append((t, found[0], found[1]))
        print(f"Targets found in the Workday list: {len(matches)}")
        for t, sites, how in sorted(matches, key=lambda m: (m[0].priority or "P9", m[0].name)):
            shown = ", ".join("|".join(s.split("|")[::2]) if how == "site name" else s.split("|")[2] for s in sites)
            print(f"  {t.priority or '':<3} {t.name:<28} {len(sites)} site(s) by {how}: {shown[:90]}")
        if args.dry_run or not matches:
            return 0

        print("\nChecking sites (1 request each) ...")
        session = make_session(settings.user_agent)
        now = datetime.now(timezone.utc)
        added = 0
        for t, sites, how in matches:
            candidates = [s for s in sites if site_score_ok(s.split("|")[2])] or sites
            sized = []
            for slug in candidates:
                total = site_total(session, slug)
                time.sleep(settings.ats_delay_seconds)
                if total is not None:
                    sized.append((total, slug))
            sized.sort(reverse=True)
            if not sized or sized[0][0] == 0:
                print(f"  {t.name:<28} no live site")
                continue
            chosen = sized if args.all_sites else sized[:1]
            for total, slug in chosen:
                if total == 0 or slug in known:
                    continue
                db.add(AtsBoard(
                    provider="workday", slug=slug, company_name=t.name, board_name=None, status="verified",
                    verify_reason=f"Workday list (matched by {how}): site with {total} open jobs", discovered_via="target_list:workday",
                    enabled=True, open_jobs=total, last_checked_at=now,
                ))
                known.add(slug)
                added += 1
                print(f"  {t.name:<28} {slug}  ({total} open jobs)")
            db.commit()

        refresh_targets(db)
        print(f"\nRegistered {added} Workday sites. Next: python -m app.ingest.cli workday")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
