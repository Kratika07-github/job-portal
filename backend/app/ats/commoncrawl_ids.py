"""
Collect ATS company IDs from the Common Crawl URL index (a public web archive; no site is scraped).

  python -m app.ats.commoncrawl_ids smartrecruiters               # last 6 monthly crawls
  python -m app.ats.commoncrawl_ids smartrecruiters --crawls 12
  python -m app.ats.commoncrawl_ids smartrecruiters --crawl CC-MAIN-2026-39
  python -m app.ats.commoncrawl_ids recruitee
  python -m app.ats.commoncrawl_ids personio
  python -m app.ats.commoncrawl_ids teamtailor
  python -m app.ats.commoncrawl_ids breezy
  python -m app.ats.commoncrawl_ids bamboohr
  python -m app.ats.commoncrawl_ids rippling

Only the list of archived URLs is read (index.commoncrawl.org); company IDs are taken from the URL path.
The index server is shared and strictly rate-limited, so requests go one at a time with a pause, and
504/503/429 answers are retried after a wait. Results are saved after every crawl to
data/seeds/cc_<ats>_ids.json (merged with earlier runs).

Then register the IDs, e.g.: python -m app.ats.smartrecruiters_discover --from-file ../data/seeds/cc_smartrecruiters_ids.json
"""

from __future__ import annotations

import argparse
import json
import re
import time
from collections import Counter
from pathlib import Path

import requests

INDEX = "https://index.commoncrawl.org"
PAUSE_SECONDS = 3  # between requests
RETRY_WAITS = (20, 40, 60, 90, 120)  # after 503/504/429 or a timeout
TIMEOUT = (15, 180)

# ATS -> (URL patterns to ask for, regex that takes the company ID from a URL, path words that are not companies)
ATS = {
    "smartrecruiters": (
        ["jobs.smartrecruiters.com/*", "careers.smartrecruiters.com/*"],
        re.compile(r"^https?://(?:jobs|careers)\.smartrecruiters\.com/([A-Za-z0-9][A-Za-z0-9_-]{1,80})(?:[/?#]|$)"),
        {"oneclick-ui", "sr-jobs", "ui", "assets", "static", "embed", "widget", "api", "robots.txt", "sitemap.xml",
         "favicon.ico", "jobs", "careers", "company", "search", "privacy-policy", "cookie-policy"},
    ),
    "personio": (
        ["*.jobs.personio.de", "*.jobs.personio.com"],
        re.compile(r"^https?://([A-Za-z0-9][A-Za-z0-9-]{0,62})\.jobs\.personio\.(?:de|com)(?::\d+)?(?:[/?#]|$)"),
        {"www", "api", "app", "help", "support", "status", "developer", "docs", "static", "assets", "personio"},
    ),
    "teamtailor": (
        ["*.teamtailor.com"],
        re.compile(r"^https?://([A-Za-z0-9][A-Za-z0-9-]{0,62})\.teamtailor\.com(?::\d+)?(?:[/?#]|$)"),
        {"www", "api", "app", "apidocs", "docs", "support", "help", "blog", "status", "marketplace", "partners",
         "static", "assets", "cdn", "images", "media", "go", "info", "community", "academy", "teamtailor", "tt"},
    ),
    "breezy": (
        ["*.breezy.hr"],
        re.compile(r"^https?://([A-Za-z0-9][A-Za-z0-9-]{0,62})\.breezy\.hr(?::\d+)?(?:[/?#]|$)"),
        {"www", "api", "app", "help", "support", "status", "blog", "developer", "docs", "assets", "static", "cdn",
         "marketing", "attract", "breezy", "go", "info", "careers"},
    ),
    "bamboohr": (
        ["*.bamboohr.com"],
        re.compile(r"^https?://([A-Za-z0-9][A-Za-z0-9-]{0,62})\.bamboohr\.com(?::\d+)?/(?:careers|jobs)(?:[/?#]|$)"),
        {"www", "api", "app", "help", "support", "status", "blog", "partners", "marketplace", "documentation",
         "developers", "assets", "static", "cdn", "resources", "go", "info", "careers", "login", "bamboohr"},
    ),
    "rippling": (
        ["ats.rippling.com/*"],
        re.compile(r"^https?://ats\.rippling\.com/(?:[a-z]{2}-[A-Z]{2}/)?([A-Za-z0-9][A-Za-z0-9_-]{0,99})(?:[/?#]|$)"),
        {"api", "static", "assets", "_next", "favicon.ico", "robots.txt", "sitemap.xml", "jobs", "careers",
         "embed", "widget", "health", "login"},
    ),
    "recruitee": (
        ["*.recruitee.com"],
        re.compile(r"^https?://([A-Za-z0-9][A-Za-z0-9-]{1,62})\.recruitee\.com(?::\d+)?(?:[/?#]|$)"),
        {"www", "api", "app", "apidocs", "docs", "support", "help", "blog", "status", "careers", "marketing",
         "static", "assets", "recruitee"},
    ),
}


def _get(session: requests.Session, url: str, log) -> requests.Response | None:
    for attempt, wait in enumerate((0, *RETRY_WAITS)):
        if wait:
            log(f"    index busy, waiting {wait}s (try {attempt + 1}/{len(RETRY_WAITS) + 1}) ...")
            time.sleep(wait)
        try:
            resp = session.get(url, timeout=TIMEOUT)
        except requests.RequestException:  # timeouts, dropped connections, broken replies
            continue
        if resp.status_code in (429, 500, 502, 503, 504):
            continue
        return resp
    return None


def latest_crawls(session: requests.Session, n: int, log) -> list[str]:
    resp = _get(session, f"{INDEX}/collinfo.json", log)
    if resp is None or resp.status_code != 200:
        raise RuntimeError("Common Crawl index list is not reachable right now; try again later")
    return [c["id"] for c in resp.json()[:n]]


def ids_from_lines(text: str, pattern: re.Pattern, skip: set[str]) -> Counter:
    found: Counter = Counter()
    for line in text.splitlines():
        try:
            url = json.loads(line).get("url", "")
        except ValueError:
            continue
        m = pattern.match(url)
        ident = next((g for g in m.groups() if g), None) if m else None
        if ident and ident.lower() not in skip:
            found[ident] += 1
    return found


def crawl_ids(session: requests.Session, crawl: str, ats: str, log) -> Counter | None:
    """Company IDs (with URL counts) in one crawl, or None when the index did not answer."""
    patterns, regex, skip = ATS[ats]
    found: Counter = Counter()
    for pattern in patterns:
        base = f"{INDEX}/{crawl}-index?url={pattern}"
        resp = _get(session, f"{base}&showNumPages=true", log)
        if resp is None:
            return None
        if resp.status_code == 404 or "No Captures" in resp.text:
            continue
        try:
            pages = int(resp.json().get("pages") or 0)
        except ValueError:
            return None
        for page in range(pages):
            time.sleep(PAUSE_SECONDS)
            resp = _get(session, f"{base}&output=json&fl=url&page={page}", log)
            if resp is None:
                return None
            if resp.status_code == 200:
                found.update(ids_from_lines(resp.text, regex, skip))
        time.sleep(PAUSE_SECONDS)
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description="Collect ATS company IDs from Common Crawl.")
    parser.add_argument("ats", choices=sorted(ATS))
    parser.add_argument("--crawls", type=int, default=6, help="how many recent monthly crawls")
    parser.add_argument("--crawl", action="append", default=[], help="a specific crawl ID (repeatable)")
    args = parser.parse_args()

    from app.config import get_settings

    settings = get_settings()
    out: Path = settings.seeds_path / f"cc_{args.ats}_ids.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    ids: set[str] = set(json.loads(out.read_text())) if out.exists() else set()
    print(f"Saved so far in {out.name}: {len(ids)} IDs")

    session = requests.Session()
    session.headers["User-Agent"] = settings.user_agent
    crawls = args.crawl or latest_crawls(session, args.crawls, print)
    print(f"Crawls: {', '.join(crawls)}")
    skipped = []
    for crawl in crawls:
        print(f"  {crawl} ...")
        found = crawl_ids(session, crawl, args.ats, print)
        if found is None:
            print(f"  {crawl}: index did not answer, skipped (run again later for this crawl)")
            skipped.append(crawl)
            continue
        new = {i for i in found if i not in ids}
        ids |= set(found)
        out.write_text(json.dumps(sorted(ids), indent=0))
        print(f"  {crawl}: {len(found)} IDs, {len(new)} new, total {len(ids)}")
        time.sleep(PAUSE_SECONDS)

    print(f"\nDone: {len(ids)} {args.ats} IDs in {out}")
    if skipped:
        print(f"Skipped (index busy): {' '.join('--crawl ' + c for c in skipped)}")
    if args.ats == "smartrecruiters":
        print(f"Next: python -m app.ats.smartrecruiters_discover --from-file {out}")
    else:
        print(f"Next: python -m app.ats.feed_discover {args.ats} --from-file {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
