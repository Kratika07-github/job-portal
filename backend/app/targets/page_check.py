"""
Look at a target's careers site before writing a connector for it. Nothing is saved; everything is printed.

For each address it shows: whether robots.txt allows it, the answer (status, final address, size), job links on
the page (with samples), schema.org JobPosting blocks and datePosted values, RSS items, and the API addresses the
page's own code mentions (what a browser-built page loads its jobs from).

  python -m app.targets.page_check                       # Avature and Dayforce targets (Goldman Sachs, Epic, ...)
  python -m app.targets.page_check --name "Goldman"
  python -m app.targets.page_check --url https://example.com/careers/SearchJobs
"""

from __future__ import annotations

import argparse
import html as html_lib
import re
from urllib.parse import urlparse

TIMEOUT = (10, 30)
ACCEPT = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
_API = re.compile(r"""["'`]((?:https?://[a-z0-9.-]+)?/(?:[a-z0-9_.-]+/)*?(?:api|services|graphql|rest|feed|ajax)[a-z0-9_./-]*(?:\?[^"'`\s]{0,80})?)["'`]""", re.I)
_RSS_ITEM = re.compile(r"<item\b", re.I)
_DATE = re.compile(r'"datePosted"\s*:\s*"([^"]+)"|itemprop="datePosted"[^>]*content="([^"]+)"', re.I)
_SCRIPTS = re.compile(r'<script[^>]+src="([^"]+)"', re.I)


def host_of(ref: str | None, page: str | None, system: str = "") -> str | None:
    if system == "avature" and ref and "." not in ref and "|" not in ref:
        return f"{ref.lower()}.avature.net"  # the detector saves the subdomain of {name}.avature.net
    for x in (ref, page):
        if not x:
            continue
        h = urlparse(x if "://" in x else f"https://{x.split('|')[0]}").hostname
        if h and "." in h:
            return h.lower()
    return None


def candidates(system: str, ref: str | None, page: str | None) -> list[str]:
    host = host_of(ref, page, system)
    out: list[str] = []
    if page:
        out.append(page)
    if system == "avature" and host:
        out += [f"https://{host}/careers", f"https://{host}/careers/SearchJobs",
                f"https://{host}/careers/SearchJobs/?jobRecordsPerPage=50&jobOffset=0",
                f"https://{host}/careers/SearchJobs/feed/", f"https://{host}/careers/sitemap.xml",
                f"https://{host}/sitemap.xml"]
    return list(dict.fromkeys(out))


_DAYFORCE = re.compile(r"https?://jobs\.dayforcehcm\.com/[^\"'<>\s]+", re.I)


def dayforce_links(session, page: str | None) -> list[str]:
    """The jobs.dayforcehcm.com addresses the company's careers page links to."""
    if not page:
        return []
    try:
        text = session.get(page, timeout=TIMEOUT, headers={"Accept": ACCEPT}).text or ""
    except Exception:
        return []
    return list(dict.fromkeys(html_lib.unescape(u).rstrip("/.,);") for u in _DAYFORCE.findall(text)))[:3]


def look(session, url: str, follow_scripts: bool = True) -> None:
    from app.ats.radancy import _job_posting
    from app.ingest.robots import DEFAULT
    from app.targets.job_links import job_links

    rules = DEFAULT.rules(session, urlparse(url).netloc.lower())
    allowed = rules.state != "no answer" and rules.allows(url)
    print(f"\n  {url}")
    print(f"     robots.txt: {'allowed' if allowed else 'NOT allowed'} ({rules.state})"
          + (f", crawl-delay {rules.crawl_delay}" if rules.crawl_delay else ""))
    if not allowed:
        return
    try:
        resp = session.get(url, timeout=TIMEOUT, headers={"Accept": ACCEPT})
    except Exception as exc:
        print(f"     no answer: {exc.__class__.__name__}")
        return
    text = resp.text or ""
    kind = resp.headers.get("Content-Type", "")
    print(f"     answer: {resp.status_code}, {len(text):,} chars, {kind[:40]}" + (f", now at {resp.url}" if resp.url != url else ""))
    if resp.status_code != 200:
        if re.search(r"(cloudflare|cf-chl|captcha|turnstile|akamai|incapsula|perimeterx)", text, re.I):
            print("     looks like bot protection: not used")
        return
    links = [(t, u) for t, u in job_links(text, resp.url)]
    print(f"     job links: {len(links)}" + "".join(f"\n        - {t[:60]} | {u[:100]}" for t, u in links[:4]))
    posting = _job_posting(text)
    dates = [a or b for a, b in _DATE.findall(text)][:3]
    if posting or dates:
        print(f"     JobPosting on the page: {'yes' if posting else 'no'}; datePosted: {', '.join(dates) or '-'}")
    if _RSS_ITEM.search(text):
        items = len(_RSS_ITEM.findall(text))
        pub = re.findall(r"<pubDate>([^<]+)</pubDate>", text)[:2]
        print(f"     RSS items: {items}; pubDate: {', '.join(pub) or '-'}")
    if "<urlset" in text or "<sitemapindex" in text:
        print(f"     sitemap: {len(re.findall(r'<loc>', text))} addresses")
    apis = list(dict.fromkeys(m for m in _API.findall(text) if not m.endswith((".js", ".css", ".png", ".svg"))))
    if follow_scripts and not links:  # a browser-built page: the API addresses are often in its scripts
        for src in _SCRIPTS.findall(text)[:6]:
            full = src if src.startswith("http") else f"{urlparse(resp.url).scheme}://{urlparse(resp.url).netloc}{src if src.startswith('/') else '/' + src}"
            if urlparse(full).netloc != urlparse(resp.url).netloc:
                continue
            try:
                js = session.get(full, timeout=TIMEOUT).text or ""
            except Exception:
                continue
            apis += [m for m in _API.findall(js) if m not in apis and not m.endswith((".js", ".css"))]
    if apis:
        print(f"     API addresses in the page/scripts: " + ", ".join(html_lib.unescape(a)[:90] for a in apis[:10]))


def main() -> int:
    from sqlalchemy import select

    from app.config import get_settings
    from app.db import SessionLocal
    from app.ingest.connectors import make_session
    from app.models import TargetCompany

    parser = argparse.ArgumentParser(description="Look at careers sites before writing a connector (nothing saved).")
    parser.add_argument("--name", help="only targets whose name contains this text")
    parser.add_argument("--system", action="append", help="systems to look at (default: avature, dayforce)")
    parser.add_argument("--url", action="append", help="look at this address only (can be given more than once)")
    args = parser.parse_args()
    session = make_session(get_settings().user_agent)
    if args.url:
        for u in args.url:
            look(session, u)
        return 0
    systems = [s.lower() for s in (args.system or ["avature", "dayforce"])]
    with SessionLocal() as db:
        q = select(TargetCompany).where(TargetCompany.career_ats.in_(systems))
        if args.name:
            q = select(TargetCompany).where(TargetCompany.name.ilike(f"%{args.name}%"))
        targets = [(t.name, t.career_ats or "", t.career_ats_ref, t.career_page, t.career_url, t.website)
                   for t in db.scalars(q.order_by(TargetCompany.career_ats, TargetCompany.name)).all()]
    for name, system, ref, page, career_url, website in targets:
        print(f"\n=== {name}  (system: {system or '-'}, saved ref: {ref or '-'})")
        print(f"    careers page seen: {page or career_url or website or '-'}")
        urls = candidates(system, ref, page or career_url) or [page or career_url or website]
        if system == "dayforce":
            found = dayforce_links(session, page or career_url or website)
            print(f"    Dayforce addresses linked from it: {', '.join(found) or 'none'}")
            urls += found
        for url in dict.fromkeys(urls):
            if url:
                look(session, url)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
