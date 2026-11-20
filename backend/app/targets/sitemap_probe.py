"""
Test: do targets without a board list their jobs in a sitemap? Nothing is saved; prints a table and writes a CSV.

For each target without a live board (website and careers address), it reads robots.txt (its "Sitemap:" lines and
rules), then the usual sitemap addresses (/sitemap.xml, /sitemap_index.xml, /wp-sitemap.xml, /job-sitemap.xml ...).
A sitemap index is followed into its job-like child sitemaps. It counts addresses that look like single job pages,
takes the newest <lastmod>, and opens one sample job page to see whether it has schema.org JobPosting data
(title, datePosted) - that is what a sitemap-based connector would read.

  python -m app.targets.sitemap_probe                 # all targets without a board
  python -m app.targets.sitemap_probe --staffing      # only staffing firms
  python -m app.targets.sitemap_probe --name Apex

Result per company:
  ready       job pages in a sitemap, allowed by robots.txt, sample page has JobPosting with a date
  no-date     job pages in a sitemap, allowed, but the sample page has no JobPosting date
  disallowed  job pages in a sitemap, but robots.txt disallows them
  none        no sitemap with job pages found
"""

from __future__ import annotations

import argparse
import csv
import html as html_lib
import os
import re
import threading
import time
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from urllib.parse import urlparse

import requests

TIMEOUT = (8, 20)
COMPANY_DEADLINE = 90
MAX_CHILD_SITEMAPS = 8
SITEMAP_PATHS = ("/sitemap.xml", "/sitemap_index.xml", "/wp-sitemap.xml", "/job-sitemap.xml", "/jobs-sitemap.xml",
                 "/job_listing-sitemap.xml", "/sitemap-jobs.xml", "/jobs/sitemap.xml", "/careers/sitemap.xml")
_LOC = re.compile(r"<loc>\s*([^<\s]+)\s*</loc>", re.I)
_LASTMOD = re.compile(r"<lastmod>\s*([^<\s]+)\s*</lastmod>", re.I)
JOBBY_SITEMAP = re.compile(r"(job|career|position|opening|vacanc|listing|requisition|posting)", re.I)
JOB_PAGE = re.compile(r"(/jobs?/[^/?#]+|/job-details?/|/jobdetail|/careers?/[^/?#]+/[^/?#]+|/positions?/[^/?#]+|"
                      r"/openings?/[^/?#]+|/vacanc(?:y|ies)/[^/?#]+|/job-listings?/[^/?#]+|/requisitions?/[^/?#]+|"
                      r"[?&](?:job_?id|jobid|reqid)=)", re.I)
NOT_JOB_PAGE = re.compile(r"(/jobs?/?$|/(category|categories|tag|location|locations|industry|page|author|feed)/|"
                          r"/jobs?/(search|all|alerts?|apply/?$)|\.(pdf|jpg|png)$)", re.I)
BROWSER_ACCEPT = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"


def _get(session: requests.Session, url: str) -> requests.Response | None:
    try:
        return session.get(url, timeout=TIMEOUT, headers={"Accept": BROWSER_ACCEPT})
    except (requests.RequestException, OSError):
        return None


def _site(url: str | None) -> str | None:
    if not url:
        return None
    p = urlparse(url if "://" in url else f"https://{url}")
    return p.netloc.lower().split(":")[0] or None


def robots_sitemaps(session: requests.Session, host: str) -> list[str]:
    r = _get(session, f"https://{host}/robots.txt")
    if r is None or r.status_code != 200:
        return []
    return [m.strip() for m in re.findall(r"(?im)^\s*sitemap\s*:\s*(\S+)", r.text or "")]


def job_urls_in(session: requests.Session, url: str, deadline: float, depth: int = 0) -> tuple[list[str], list[str], str]:
    """(job page addresses, lastmod values, the sitemap they came from) from a sitemap or sitemap index."""
    if time.monotonic() > deadline:
        return [], [], url
    r = _get(session, url)
    if r is None or r.status_code != 200:
        return [], [], url
    text = r.text or ""
    if "<urlset" not in text and "<sitemapindex" not in text:
        return [], [], url
    locs = [html_lib.unescape(x) for x in _LOC.findall(text)]
    if "<sitemapindex" in text and depth == 0:
        children = sorted(locs, key=lambda u: not JOBBY_SITEMAP.search(urlparse(u).path))
        jobby = [u for u in children if JOBBY_SITEMAP.search(urlparse(u).path)]
        best: tuple[list[str], list[str], str] = ([], [], url)
        for child in (jobby or children)[:MAX_CHILD_SITEMAPS]:
            jobs, mods, src = job_urls_in(session, child, deadline, depth + 1)
            if len(jobs) > len(best[0]):
                best = (jobs, mods, src)
        return best
    jobs = [u for u in locs if JOB_PAGE.search(urlparse(u).path + ("?" + urlparse(u).query if urlparse(u).query else ""))
            and not NOT_JOB_PAGE.search(urlparse(u).path)]
    return jobs, _LASTMOD.findall(text), url


def sample_page(session: requests.Session, url: str) -> dict:
    from app.ats.radancy import _job_posting

    r = _get(session, url)
    if r is None or r.status_code != 200:
        return {"status": r.status_code if r is not None else "no answer"}
    posting = _job_posting(r.text or "")
    out = {"status": 200, "jsonld": bool(posting)}
    if posting:
        out["title"] = html_lib.unescape(str(posting.get("title") or ""))[:80]
        out["date"] = str(posting.get("datePosted") or "")
    else:
        m = re.search(r'itemprop="datePosted"[^>]*content="([^"]+)"', r.text or "", re.I)
        out["date"] = m.group(1) if m else ""
        m = re.search(r"<h1[^>]*>(.*?)</h1>", r.text or "", re.I | re.S)
        out["title"] = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", m.group(1))).strip()[:80] if m else ""
    return out


def probe(session: requests.Session, website: str | None, career_url: str | None) -> dict:
    from app.ingest.robots import DEFAULT

    deadline = time.monotonic() + COMPANY_DEADLINE
    hosts = []
    for h in (_site(career_url), _site(website)):
        if h and h not in hosts:
            hosts.append(h)
            bare = h.removeprefix("www.")
            for extra in (f"careers.{bare}", f"jobs.{bare}"):
                if extra not in hosts:
                    hosts.append(extra)
    best = {"result": "none", "jobs": 0}
    for host in hosts:
        if time.monotonic() > deadline:
            break
        candidates = robots_sitemaps(session, host) + [f"https://{host}{p}" for p in SITEMAP_PATHS]
        seen = set()
        for sm in candidates:
            if sm in seen or time.monotonic() > deadline:
                continue
            seen.add(sm)
            jobs, mods, src = job_urls_in(session, sm, deadline)
            if len(jobs) <= best["jobs"]:
                continue
            rules = DEFAULT.rules(session, urlparse(jobs[0]).netloc)
            allowed = rules.state != "no answer" and rules.allows(jobs[0]) and rules.allows(src)
            best = {"result": "disallowed" if not allowed else "found", "jobs": len(jobs), "sitemap": src,
                    "newest": max(mods) if mods else "", "sample": jobs[0],
                    "delay": rules.crawl_delay or ""}
            if len(jobs) >= 20:
                break
        if best["jobs"] >= 20:
            break
    if best["result"] == "found":
        page = sample_page(session, best["sample"])
        best.update({f"page_{k}": v for k, v in page.items()})
        best["result"] = "ready" if page.get("date") else "no-date"
    return best


def main() -> int:
    from sqlalchemy import or_, select

    from app.config import get_settings
    from app.db import SessionLocal
    from app.ingest.connectors import make_session
    from app.models import TargetCompany

    parser = argparse.ArgumentParser(description="Do targets without a board list their jobs in a sitemap? (nothing saved)")
    parser.add_argument("--name")
    parser.add_argument("--staffing", action="store_true")
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--out", default="sitemap_report.csv")
    args = parser.parse_args()
    settings = get_settings()
    with SessionLocal() as db:
        q = select(TargetCompany).where(TargetCompany.ats_match == "none")
        if args.name:
            q = q.where(TargetCompany.name.ilike(f"%{args.name}%"))
        if args.staffing:
            q = q.where(or_(TargetCompany.company_type.ilike("%staff%"), TargetCompany.company_type.ilike("%recruit%")))
        work = [(t.name, t.company_type or "", t.website, t.career_url) for t in db.scalars(q.order_by(TargetCompany.name)).all()
                if t.website or t.career_url]
    print(f"Targets to check: {len(work)} (nothing is saved; report: {args.out})", flush=True)
    local = threading.local()

    def run(item):
        if not hasattr(local, "s"):
            local.s = make_session(settings.user_agent)
        return item, probe(local.s, item[2], item[3])

    results = []
    pool = ThreadPoolExecutor(max_workers=max(1, args.workers))
    futures = {pool.submit(run, w): w[0] for w in work}
    pending = set(futures)
    i = 0
    try:
        while pending:
            done, pending = wait(pending, timeout=30, return_when=FIRST_COMPLETED)
            if not done:
                print(f"  ... still reading: {', '.join(futures[f] for f in pending if f.running())}", flush=True)
                continue
            for f in done:
                i += 1
                item, r = f.result()
                results.append((item, r))
                extra = ""
                if r["jobs"]:
                    extra = f" {r['jobs']} job pages, newest {r.get('newest', '')[:10]}, sample: {r.get('page_title') or r['sample'][:60]}"
                    if r.get("page_date"):
                        extra += f" (posted {r['page_date'][:10]})"
                print(f"  {i:>3}/{len(work)} {item[0][:28]:<28} {r['result']:<10}{extra}"[:200], flush=True)
    except KeyboardInterrupt:
        print("\nStopped (Ctrl+C).", flush=True)
        pool.shutdown(wait=False, cancel_futures=True)
        os._exit(130)
    pool.shutdown(wait=True)

    order = {"ready": 0, "no-date": 1, "disallowed": 2, "none": 3}
    with open(args.out, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["name", "company_type", "result", "job_pages", "newest_lastmod", "sitemap", "sample_job", "page_title",
                    "page_date", "jsonld", "crawl_delay"])
        for item, r in sorted(results, key=lambda x: (order.get(x[1]["result"], 9), -x[1]["jobs"])):
            w.writerow([item[0], item[1], r["result"], r["jobs"], r.get("newest", ""), r.get("sitemap", ""), r.get("sample", ""),
                        r.get("page_title", ""), r.get("page_date", ""), r.get("page_jsonld", ""), r.get("delay", "")])
    by_type: dict[str, Counter] = {}
    for item, r in results:
        by_type.setdefault(item[1] or "Unknown", Counter())[r["result"]] += 1
    kinds = ("ready", "no-date", "disallowed", "none")
    print(f"\n  {'':<24}" + "".join(f"{k:>12}" for k in kinds))
    total = Counter()
    for t, c in sorted(by_type.items()):
        total.update(c)
        print(f"  {t:<24}" + "".join(f"{c[k]:>12}" for k in kinds))
    print(f"  {'All':<24}" + "".join(f"{total[k]:>12}" for k in kinds))
    print(f"\nReport: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
