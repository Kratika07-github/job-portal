"""
Test: can we read jobs straight from the careers pages of targets that have no board?

For every target without a live board it reads the same pages as the detector (careers page, website,
/careers, /jobs, careers./jobs. subdomains, careers links on the home page; job-search pages first for
staffing firms) and counts the links that look like single jobs ("/job/...", "/jobs/12345", "?jobId=").
Nothing is saved in the database: it prints a summary and writes a CSV report.

  python -m app.targets.job_links                    # all targets without a live board
  python -m app.targets.job_links --name Apex        # only targets whose name contains this
  python -m app.targets.job_links --staffing         # only staffing firms

What the result means per company:
  html      5+ job links on one page: the jobs are in the page itself -> a generic reader can take them
  few       1-4 job links: maybe a short list, maybe not jobs at all -> look at the samples
  js        the page answers but shows no job links and is built in the browser (React, Angular, ...)
            -> the jobs come from an API: find it in the browser's Network tab, or use a real browser
  empty     the page answers, no job links, no sign of a browser-built page
  blocked   403/429/503, or no answer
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
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlparse

from app.targets.ats_detect import (CAREER_LINK, CORPORATE, JOB_SEARCH, JSONLD, _careers_site, _get, _site,
                                    candidate_pages)

MAX_PAGES = 10
COMPANY_DEADLINE = 120

_ANCHOR = re.compile(r"<a\b([^>]*)>(.*?)</a>", re.I | re.S)
_HREF = re.compile(r"""href\s*=\s*["']([^"'#]+)["']""", re.I)
# paths of one job: /job/..., /jobs/123..., /job-details/..., /careers/job/..., ?jobId=..., /requisition/...
JOB_PATH = re.compile(
    r"(/jobs?/[^/?#]*\d[^?#]*$|/jobs?/[a-z0-9]+(?:-[a-z0-9]+){2,}/?$|/job[-_]?details?/|/jobdetail|/job-description/|"
    r"/job/[^/?#]+|/position[s]?/[^/?#]*\d|/opening[s]?/[^/?#]*\d|/vacanc(?:y|ies)/[^/?#]+|/requisition[s]?/[^/?#]+|"
    r"/posting[s]?/[^/?#]*\d|[?&](?:job_?id|jobid|reqid|req_id|jid|id)=\w+)",
    re.I)
NOT_JOB = re.compile(r"(/jobs?/?$|/jobs?/(search|all|alerts?|categor|location|saved|login|apply/?$|faq|benefits)|"
                     r"/(blog|news|press|events?|about|privacy|cookie|terms|login|signin|register)(/|$)|\.(pdf|jpg|png)$)", re.I)
GENERIC_TEXT = re.compile(r"^(apply( now)?|learn more|read more|view( all)?( jobs| openings| details)?|see (all )?jobs|"
                          r"search( all)? jobs|jobs|careers|more|details|click here|next|previous|\d+)$", re.I)
JS_MARKERS = re.compile(r"(__NEXT_DATA__|data-reactroot|id=\"root\"\s*>\s*</div>|id=\"app\"\s*>\s*</div>|ng-app|ng-version|"
                        r"window\.__INITIAL_STATE__|window\.__NUXT__|data-v-app|<app-root|vue\.(?:min\.)?js|"
                        r"react(?:-dom)?(?:\.production)?\.min\.js|angular(?:\.min)?\.js)", re.I)


def _text(fragment: str) -> str:
    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", fragment))).strip()


def job_links(page_html: str, page_url: str) -> list[tuple[str, str]]:
    """[(title, url)] of links on the page that look like single job postings (unique by url)."""
    out: dict[str, str] = {}
    for attrs, inner in _ANCHOR.findall(page_html):
        m = _HREF.search(attrs)
        if not m:
            continue
        href = html_lib.unescape(m.group(1)).strip()
        if href.startswith(("mailto:", "tel:", "javascript:")):
            continue
        url = urljoin(page_url, href)
        path = urlparse(url)
        tail = path.path + (f"?{path.query}" if path.query else "")
        if not JOB_PATH.search(tail) or NOT_JOB.search(path.path):
            continue
        title = _text(inner)
        if not (4 <= len(title) <= 140) or GENERIC_TEXT.match(title):
            continue
        out.setdefault(url.split("#")[0], title)
    return [(t, u) for u, t in out.items()]


@dataclass
class Result:
    kind: str = "empty"
    links: int = 0
    page: str | None = None
    samples: list[str] = field(default_factory=list)
    jsonld: int = 0
    js: bool = False
    pages_read: int = 0
    error: str | None = None


def check(session, career_url: str | None, website: str | None, staffing: bool) -> Result:
    res = Result()
    queue = candidate_pages(career_url, website, staffing)
    home = _site(website)
    base = urlparse(home).netloc.lower().removeprefix("www.") if home else ""
    visited: set[str] = set()
    started = time.monotonic()
    answered = 0
    best: list[tuple[str, str]] = []
    while queue and res.pages_read < MAX_PAGES and time.monotonic() - started < COMPANY_DEADLINE:
        url = queue.pop(0)
        key = url.rstrip("/").lower()
        if key in visited:
            continue
        visited.add(key)
        resp = _get(session, url)
        if resp is not None and resp.status_code in (404, 410):
            continue
        res.pages_read += 1
        if resp is None:
            res.error = res.error or "no answer"
            continue
        if resp.status_code in (401, 403, 429, 503):
            res.error = res.error or f"blocked ({resp.status_code})"
            continue
        if resp.status_code >= 400:
            continue
        answered += 1
        try:
            text = resp.text or ""
        except Exception:
            text = ""
        links = [(t, u) for t, u in job_links(text, resp.url) if not (staffing and CORPORATE.search(u))]
        if len(links) > len(best):
            best, res.page = links, resp.url
        res.jsonld = max(res.jsonld, len(JSONLD.findall(text)))
        res.js = res.js or bool(JS_MARKERS.search(text))
        # follow careers / job-search links found on any page we read (same site or a careers site), job search first
        found = []
        for href in CAREER_LINK.findall(text)[:40]:
            link = urljoin(resp.url, html_lib.unescape(href))
            host = urlparse(link).netloc.lower()
            if link.rstrip("/").lower() in visited or link in queue or link in found:
                continue
            if (base and host.endswith(base)) or _careers_site(host):
                found.append(link)
        found.sort(key=lambda u: (not JOB_SEARCH.search(u), bool(CORPORATE.search(u))))
        for link in reversed(found[:6]):
            queue.insert(0, link)
    res.links = len(best)
    res.samples = [t for t, _ in best[:3]]
    if res.links >= 5 or res.jsonld >= 3:
        res.kind = "html"
    elif res.links:
        res.kind = "few"
    elif not answered:
        res.kind = "blocked"
    elif res.js:
        res.kind = "js"
    else:
        res.kind = "empty"
    return res


def main() -> int:
    from sqlalchemy import or_, select

    from app.config import get_settings
    from app.db import SessionLocal
    from app.ingest.connectors import make_session
    from app.models import TargetCompany

    parser = argparse.ArgumentParser(description="Count job links on the careers pages of targets without a board.")
    parser.add_argument("--name", help="only targets whose name contains this text")
    parser.add_argument("--staffing", action="store_true", help="only staffing firms")
    parser.add_argument("--all", action="store_true", help="also targets that have a board")
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--out", default="job_links_report.csv", help="CSV report (default: job_links_report.csv)")
    args = parser.parse_args()
    settings = get_settings()

    with SessionLocal() as db:
        q = select(TargetCompany)
        if not args.all:
            q = q.where(TargetCompany.ats_match == "none")
        if args.name:
            q = q.where(TargetCompany.name.ilike(f"%{args.name}%"))
        if args.staffing:
            q = q.where(or_(TargetCompany.company_type.ilike("%staff%"), TargetCompany.company_type.ilike("%recruit%")))
        targets = db.scalars(q.order_by(TargetCompany.company_type, TargetCompany.name)).all()
        work = [(t.name, t.company_type or "", t.career_url, t.website, "staff" in (t.company_type or "").lower(), t.career_ats)
                for t in targets if (t.career_url or t.website)]
    print(f"Targets to check: {len(work)}  (nothing is saved; report: {args.out})")

    local = threading.local()

    def run(item):
        if not hasattr(local, "session"):
            local.session = make_session(settings.user_agent)
        name, kind, career, site, staffing, ats = item
        return item, check(local.session, career, site, staffing)

    results = []
    pool = ThreadPoolExecutor(max_workers=max(1, args.workers))
    futures = {pool.submit(run, w): w[0] for w in work}
    pending = set(futures)
    try:
        i = 0
        while pending:
            done, pending = wait(pending, timeout=30, return_when=FIRST_COMPLETED)
            if not done:
                busy = [futures[f] for f in pending if f.running()][:6]
                print(f"  ... still reading: {', '.join(busy)}", flush=True)
                continue
            for f in done:
                i += 1
                item, res = f.result()
                results.append((item, res))
                extra = f"  e.g. {' | '.join(res.samples)}" if res.samples else (f"  ({res.error})" if res.error else "")
                print(f"  {i:>3}/{len(work)} {item[0][:30]:<30} {res.kind:<8} {res.links:>4} links{extra}"[:170], flush=True)
    except KeyboardInterrupt:
        print("\nStopped (Ctrl+C).", flush=True)
        pool.shutdown(wait=False, cancel_futures=True)
        os._exit(130)
    pool.shutdown(wait=True)

    with open(args.out, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["name", "company_type", "result", "job_links", "jsonld_jobs", "browser_built", "page", "samples",
                    "known_system", "error"])
        for item, res in sorted(results, key=lambda r: (r[1].kind, -r[1].links, r[0][0])):
            w.writerow([item[0], item[1], res.kind, res.links, res.jsonld, "yes" if res.js else "", res.page or "",
                        " | ".join(res.samples), item[5] or "", res.error or ""])

    print("\nResult by company type:")
    kinds = ("html", "few", "js", "empty", "blocked")
    by_type: dict[str, Counter] = {}
    for item, res in results:
        by_type.setdefault(item[1] or "Unknown", Counter())[res.kind] += 1
    print(f"  {'':<24}" + "".join(f"{k:>9}" for k in kinds))
    total = Counter()
    for t, c in sorted(by_type.items()):
        total.update(c)
        print(f"  {t:<24}" + "".join(f"{c[k]:>9}" for k in kinds))
    print(f"  {'All':<24}" + "".join(f"{total[k]:>9}" for k in kinds))
    print(f"\nReport written to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
