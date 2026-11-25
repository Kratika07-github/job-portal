"""
robots.txt audit: are the pages and APIs we fetch allowed by each site's robots.txt?

For every enabled board (and the job-board sources: Workable, Himalayas, Jobicy, RemoteOK, We Work Remotely)
it builds the URLs the connector calls (job list, and job detail where there is one), reads robots.txt once per
host, and checks them with the RFC 9309 rules (longest match wins; robots.txt answering 4xx = no rules), for "User-agent: *".
Nothing is changed: it prints a summary per source and writes a CSV.

  python -m app.ingest.robots_audit                  # everything enabled
  python -m app.ingest.robots_audit --source workday # one source
  python -m app.ingest.robots_audit --out robots.csv

Result per URL:
  allowed      robots.txt allows it (or the site has no robots.txt: 404 = everything allowed)
  DISALLOWED   robots.txt disallows it for all bots ("User-agent: *")
  no answer    robots.txt did not answer (timeout, 5xx, 401/403): not known
"""

from __future__ import annotations

import argparse
import csv
import threading
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

import requests

AGENT = "*"
TIMEOUT = (8, 20)

# job-board sources that are not boards: the URLs their connectors call
JOB_BOARD_URLS = {
    "workable": ["https://jobs.workable.com/api/v1/jobs?location=United%20States&day_range=2"],
    "himalayas": ["https://himalayas.app/jobs/api?limit=20&offset=0"],
    "jobicy": ["https://jobicy.com/api/v2/remote-jobs?count=50"],
    "remoteok": ["https://remoteok.com/api"],
    "weworkremotely": ["https://weworkremotely.com/remote-jobs.rss"],
    "workingnomads": ["https://www.workingnomads.com/api/exposed_jobs/"],
    "hnhiring": ["https://hn.algolia.com/api/v1/search_by_date?tags=story,author_whoishiring&hitsPerPage=20"],
}


def board_urls(provider: str, slug: str) -> list[tuple[str, str]]:
    """[(what, url)] the connector calls for one board."""
    if provider == "greenhouse":
        return [("list", f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true")]
    if provider == "lever":
        return [("list", f"https://api.lever.co/v0/postings/{slug}?mode=json")]
    if provider == "ashby":
        return [("list", f"https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true")]
    if provider == "smartrecruiters":
        return [("list", f"https://api.smartrecruiters.com/v1/companies/{slug}/postings?limit=100"),
                ("detail", f"https://api.smartrecruiters.com/v1/companies/{slug}/postings/1")]
    if provider == "recruitee":
        return [("list", f"https://{slug}.recruitee.com/api/offers/")]
    if provider == "workday":
        from app.ats import workday

        return [("list", f"{workday.api_url(slug)}/jobs"), ("detail", f"{workday.api_url(slug)}/job/x/y_1")]
    if provider == "oracle":
        from app.ats import oracle

        return [("list", oracle.list_url(slug)), ("detail", oracle.detail_url(slug, "1"))]
    if provider == "eightfold":
        from app.ats import eightfold

        return [("list", eightfold.list_url(slug)), ("detail", eightfold.detail_url(slug, "1"))]
    if provider == "jibe":
        from app.ats import jibe

        return [("list", jibe.list_url(slug, 1))]
    if provider == "phenom":
        from app.ats import phenom

        return [("list", f"https://{phenom.host_of(slug)}/widgets")]
    if provider == "successfactors":
        from app.ats import successfactors

        host = successfactors.host_of(slug)
        mode = successfactors._mode.get(host)
        urls = [("list (JSON sites)", f"https://{host}/services/recruiting/v1/jobs"),
                ("list (classic sites)", f"https://{host}/search/?q=&sortColumn=referencedate&sortDirection=desc&startrow=0"),
                ("job page (classic sites)", f"https://{host}/job/x/1/")]
        return urls if mode is None else [u for u in urls if ("JSON" in u[0]) == (mode == "api")]
    if provider == "radancy":
        from app.ats import radancy

        host = radancy.host_of(slug)
        return [("list", f"https://{host}/sitemap.xml"), ("detail", f"https://{host}/job/x/y/1/1")]
    if provider == "dayforce":
        from app.ats import dayforce

        return [("list", dayforce.search_url(slug))]
    if provider == "cybercoders":
        from app.ats import cybercoders

        return [("list", cybercoders.search_url(slug))]
    if provider == "healthcaresupport":
        from app.ats import healthcaresupport

        return [("list", healthcaresupport.page_url(slug, 1))]
    if provider == "adeccogroup":
        from app.ats import adeccogroup

        return [("list", adeccogroup.list_url(slug)), ("detail", adeccogroup.detail_url(slug, "X"))]
    if provider == "judge":
        from app.ats import judge

        return [("list", judge.search_url(slug))]
    if provider == "avionte":
        from app.ats import avionte

        return [("list", avionte.board_url(slug))]
    if provider == "amazon":
        from app.ats import amazon

        return [("list", amazon.search_url(slug))]
    if provider == "collabera":
        from app.ats import collabera

        return [("list", collabera.list_url(slug)), ("job", collabera.job_url(1))]
    if provider == "atlassian":
        from app.ats import atlassian

        return [("list", atlassian.list_url(slug))]
    if provider == "paylocity":
        from app.ats import paylocity

        return [("list", paylocity.list_url(slug)), ("job", paylocity.detail_url(slug, 1))]
    if provider == "apple":
        from app.ats import apple

        return [("list", apple.search_url(slug))]
    if provider == "haley":
        from app.ats import haley

        return [("list", haley.feed_url(slug))]
    if provider == "personio":
        from app.ats import personio

        return [("list", personio.feed_url(slug))]
    if provider == "teamtailor":
        from app.ats import teamtailor

        return [("list", teamtailor.feed_url(slug))]
    if provider == "breezy":
        from app.ats import breezy

        return [("list", breezy.feed_url(slug))]
    if provider == "bamboohr":
        from app.ats import bamboohr

        return [("list", bamboohr.list_url(slug)), ("job", bamboohr.detail_url(slug, 1))]
    if provider == "rippling":
        from app.ats import rippling

        return [("list", rippling.list_url(slug)), ("job", rippling.detail_url(slug, "x"))]
    if provider == "gem":
        from app.ats import gem

        return [("list", gem.feed_url(slug))]
    if provider == "gdkn":
        from app.ats import gdkn

        return [("list", gdkn.list_url(slug)), ("job", gdkn.job_url("1"))]
    if provider == "techmahindra":
        from app.ats import techmahindra

        return [(kind, techmahindra.list_url(slug, kind)) for kind in techmahindra.LISTS]
    if provider == "kpmg":
        from app.ats import kpmg

        return [("list", kpmg.list_url(slug, 2)), ("job", kpmg.job_url("1"))]
    if provider == "workable_board":
        from app.ats import workable_board

        return [("list", workable_board.feed_url(slug))]
    if provider in ("careerpage", "sitemap"):  # the job pages are checked by the connector itself, page by page
        return [("list", f"https://{slug}")]
    return []


class Robots:
    """robots.txt per host (RFC 9309 rules, see app.ingest.robots), read once."""

    def __init__(self, user_agent: str):
        from app.ingest.robots import RobotsCache

        self.cache = RobotsCache(user_agent)
        self.local = threading.local()

    def _session(self) -> requests.Session:
        if not hasattr(self.local, "s"):
            self.local.s = requests.Session()
        return self.local.s

    def load(self, host: str):
        return self.cache.rules(self._session(), host)

    def check(self, url: str) -> tuple[str, str, str | None]:
        """(result, robots state, crawl delay)."""
        rules = self.load(urlparse(url).netloc)
        delay = f"{rules.crawl_delay:g}" if rules.crawl_delay else None
        if rules.state == "no answer":
            return "no answer", rules.state, delay
        return ("allowed" if rules.allows(url) else "DISALLOWED"), rules.state, delay


def main() -> int:
    from sqlalchemy import select

    from app.config import get_settings
    from app.db import SessionLocal
    from app.models import AtsBoard

    parser = argparse.ArgumentParser(description="Check the URLs we fetch against each site's robots.txt (nothing is changed).")
    parser.add_argument("--source", help="only this source (e.g. workday, successfactors, workable)")
    parser.add_argument("--out", default="robots_audit.csv")
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()
    settings = get_settings()

    work: list[tuple[str, str, str, str, str]] = []  # (source, board, company, what, url)
    with SessionLocal() as db:
        q = select(AtsBoard.provider, AtsBoard.slug, AtsBoard.company_name).where(AtsBoard.enabled.is_(True))
        if args.source:
            q = q.where(AtsBoard.provider == args.source)
        for provider, slug, company in db.execute(q).all():
            try:
                for what, url in board_urls(provider, slug):
                    work.append((provider, slug, company or "", what, url))
            except ValueError:
                continue
    for source, urls in JOB_BOARD_URLS.items():
        if not args.source or args.source == source:
            work += [(source, "-", "", "list", u) for u in urls]

    hosts = sorted({urlparse(w[4]).netloc.lower() for w in work})
    print(f"Checking {len(work)} URLs on {len(hosts)} sites (robots.txt is read once per site) ...", flush=True)
    robots = Robots(settings.user_agent)
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        list(pool.map(robots.load, hosts))
    results = [(w, *robots.check(w[4])) for w in work]

    with open(args.out, "w", newline="", encoding="utf-8") as fh:
        out = csv.writer(fh)
        out.writerow(["source", "board", "company", "what", "result", "robots", "crawl_delay", "url"])
        for (source, board, company, what, url), result, state, delay in sorted(
                results, key=lambda r: (r[1] != "DISALLOWED", r[0][0], r[0][1])):
            out.writerow([source, board, company, what, result, state, delay or "", url])

    by_source: dict[str, Counter] = defaultdict(Counter)
    bad: dict[str, list[str]] = defaultdict(list)
    for (source, board, company, what, url), result, state, delay in results:
        by_source[source][result] += 1
        if result == "DISALLOWED":
            label = f"{company or board} ({what}: {urlparse(url).path})"
            if label not in bad[source]:
                bad[source].append(label)
    print(f"\n  {'source':<16}{'urls':>7}{'allowed':>9}{'DISALLOWED':>12}{'no answer':>11}")
    for source in sorted(by_source):
        c = by_source[source]
        print(f"  {source:<16}{sum(c.values()):>7}{c['allowed']:>9}{c['DISALLOWED']:>12}{c['no answer']:>11}")
    if bad:
        print("\nDisallowed by robots.txt:")
        for source in sorted(bad):
            print(f"  {source}: {len(bad[source])}")
            for label in bad[source][:15]:
                print(f"    - {label}")
            if len(bad[source]) > 15:
                print(f"    ... and {len(bad[source]) - 15} more (see the CSV)")
    delays = sorted({(h, f"{r.crawl_delay:g}") for h, (_, r) in robots.cache._cache.items() if r.crawl_delay})
    if delays:
        print("\nSites asking for a crawl delay (seconds): " + ", ".join(f"{h}={d}" for h, d in delays[:20]))
    print(f"\nFull list: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
