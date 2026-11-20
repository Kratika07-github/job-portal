"""
Test: for targets still without jobs, open the careers page in a real (headless) Chrome and see where its jobs
come from. Nothing is saved in the database; it prints one line per company and writes a CSV report.

What it records per company:
  - the JSON requests the page itself makes that carry a list of jobs (address, GET/POST, the body it sends,
    how many jobs, sample titles, the field names, which fields look like dates)  -> a light connector can
    send the same request later, without a browser
  - job links visible on the page after it has been built in the browser
  - if the careers page has no jobs, one "Search jobs" / "Open positions" link is followed (same company's site)

Rules: robots.txt is checked (RFC 9309, our own rules module) before each page is opened; a disallowed page is
not opened. A challenge page (Cloudflare "Just a moment", captcha, 403/429) is reported as blocked and left alone.
At most 3 sites are open at once.

Needs Playwright once:   pip install playwright && playwright install chromium

  python -m app.targets.browser_probe                     # targets without jobs in 7 days and without a board
  python -m app.targets.browser_probe --name Kforce
  python -m app.targets.browser_probe --url https://www.kforce.com/find-work/search-jobs/
  python -m app.targets.browser_probe --all-without-jobs  # also targets that have a board but no recent jobs

Result per company:
  api        a JSON request with a job list was found (best candidate for a connector)
  rendered   no job API seen, but job links appear on the built page
  embedded   no jobs seen, but the page loads a known job system (iframe / script): see systems_seen
  blocked    challenge page / 403 / 429
  disallowed robots.txt does not allow the careers page
  nothing    page opened, no jobs found
  error      the page did not open (timeout, no such site)
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import re
from collections import Counter
from urllib.parse import urljoin, urlparse

PAGE_TIMEOUT_MS = 30000
SETTLE_MS = 6000
MAX_JSON_BYTES = 3_000_000
CONCURRENCY = 3
TITLE_KEYS = ("title", "jobtitle", "job_title", "name", "postingtitle", "positiontitle", "displayjobtitle", "requisitiontitle")
# answers that are never job lists: cookie banners, forms, chat, analytics, menus, site search indexes
NOISE_URL = re.compile(r"(cookielaw|onetrust|cookiebot|securiti\.ai|/consent/|hsforms|hubspot|/_hcms/forms|qualtrics|"
                       r"perfalytics|google|doubleclick|sensehqchat|digitalassistant|launchdarkly|segment\.(io|com)|"
                       r"vidyard|s81c\.com|assets\.ibm|/a/flags|posthog|intercom|drift\.com|zendesk|optimizely|"
                       r"newrelic|datadog|query-index|page-data|countrylist|flyout|navigation|/menu|header|footer|"
                       r"/surveys|tts/voices|scriptregistry|recaptcha)", re.I)
# a job item has a title and at least two of these kinds of fields
JOB_FIELD_KINDS = {
    "place": re.compile(r"(location|city|state|country|region|address|remote|workplace)", re.I),
    "date": re.compile(r"(posted|post_?date|date_?posted|created|published|open_?date|start_?date|updated|timestamp)", re.I),
    "text": re.compile(r"(description|summary|requirement|qualification|responsibilit|teaser)", re.I),
    "id": re.compile(r"(job_?id|jobid|req|requisition|posting_?id|reference|ref_?no|job_?code|shortcode)", re.I),
    "kind": re.compile(r"(employment|job_?type|position_?type|category|department|function|salary|pay_?rate)", re.I),
}
# job systems recognised from iframes and scripts on the page
SYSTEMS = re.compile(r"(jobdiva|ceipal|bullhorn|avionte|myavionte|icims|taleo|jobvite|greenhouse|lever\.co|"
                     r"myworkdayjobs|workday|smartrecruiters|paycor|paylocity|ultipro|ukg|adp\.com|dayforce|recruitee|"
                     r"zohorecruit|crelate|jazzhr|applytojob|breezy|bamboohr|applicantpro|hirebridge|isolved|"
                     r"jobsoid|jobscore|catsone|recruiterbox|hireology|clearcompany|njoyn|salesforce|force\.com|"
                     r"phenom|eightfold|avature|radancy|talentbrew|successfactors|oraclecloud)", re.I)
DATE_HINT = re.compile(r"(date|posted|created|updated|published|timestamp|_at$|time)", re.I)
CHALLENGE = re.compile(r"(just a moment|cf-chl|challenge-platform|captcha|are you a robot|access denied|"
                       r"attention required|verify you are human|turnstile|px-captcha|incapsula)", re.I)
SEARCH_LINK = re.compile(r"^\s*(search (all )?jobs|view (all )?(jobs|openings|positions)|see (all )?(jobs|openings)|"
                         r"find (a )?jobs?|job (search|openings|opportunities)|open (positions|roles|jobs)|current openings|"
                         r"explore (jobs|roles|opportunities|careers)|browse jobs|all jobs|job listings|career opportunities|"
                         r"search (open )?(roles|positions|opportunities)|current opportunities|see open roles|view open roles|"
                         r"open jobs|job board|find your next (job|role)|search openings)\s*$", re.I)


def _title_of(item: dict) -> str | None:
    for k, v in item.items():
        if k.replace("_", "").lower() in {t.replace("_", "") for t in TITLE_KEYS} and isinstance(v, str) and 2 < len(v) < 200:
            return v.strip()
    return None


def _inner(item: dict) -> dict:
    """Some lists wrap each job: [{"data": {...job...}}] (Jibe)."""
    return item["data"] if isinstance(item.get("data"), dict) else {}


def looks_like_job(item: dict) -> bool:
    """A title plus at least two kinds of job fields (place, date, text, id, kind)."""
    inner = _inner(item)
    if not (_title_of(item) or _title_of(inner)):
        return False
    keys = list(item.keys()) + list(inner.keys())
    kinds = {kind for kind, rx in JOB_FIELD_KINDS.items() if any(rx.search(k) for k in keys)}
    return len(kinds) >= 2


def find_job_list(data, depth: int = 0) -> list[dict] | None:
    """The largest list of dicts in a JSON answer that looks like jobs (3+ items with a title-like field)."""
    best: list[dict] | None = None
    if depth > 6:
        return None
    if isinstance(data, list):
        dicts = [x for x in data if isinstance(x, dict)]
        if len(dicts) >= 2 and sum(1 for d in dicts if looks_like_job(d)) >= 0.6 * len(dicts):
            best = dicts
        for x in data[:50]:
            sub = find_job_list(x, depth + 1)
            if sub and (best is None or len(sub) > len(best)):
                best = sub
    elif isinstance(data, dict):
        for v in data.values():
            sub = find_job_list(v, depth + 1)
            if sub and (best is None or len(sub) > len(best)):
                best = sub
    return best


def describe_jobs(items: list[dict]) -> tuple[list[str], list[str], list[str]]:
    """(sample titles, field names, date-like field names) of a job list."""
    first = items[0]
    if isinstance(first.get("data"), dict) and not _title_of(first):
        items = [i.get("data") or {} for i in items]
        first = items[0]
    titles = [t for t in (_title_of(i) for i in items[:5]) if t][:3]
    keys = list(first.keys())[:25]
    dates = [k for k in keys if DATE_HINT.search(k)]
    return titles, keys, dates


def robots_ok(session, url: str) -> bool:
    from app.ingest.robots import DEFAULT

    rules = DEFAULT.rules(session, urlparse(url).netloc.lower())
    return rules.state != "no answer" and rules.allows(url)


async def probe_one(browser, session, name: str, url: str, user_agent: str) -> dict:
    from app.targets.job_links import job_links

    out = {"name": name, "page": url, "result": "nothing", "apis": [], "links": [], "note": "", "systems": [],
           "iframes": [], "api_robots": ""}
    if not robots_ok(session, url):
        out["result"] = "disallowed"
        return out
    context = await browser.new_context(user_agent=user_agent, locale="en-US", viewport={"width": 1366, "height": 900})
    page = await context.new_page()
    found: list[dict] = []
    seen_urls: set[str] = set()

    async def on_response(resp):
        try:
            req = resp.request
            if req.resource_type not in ("xhr", "fetch") or resp.status != 200:
                return
            if "json" not in (resp.headers.get("content-type") or "") or resp.url in seen_urls:
                return
            if NOISE_URL.search(resp.url):
                return
            seen_urls.add(resp.url)
            body = await resp.body()
            if len(body) > MAX_JSON_BYTES:
                return
            items = find_job_list(json.loads(body))
            if not items:
                return
            titles, keys, dates = describe_jobs(items)
            found.append({"url": resp.url, "method": req.method, "post": (req.post_data or "")[:400],
                          "count": len(items), "titles": titles, "keys": keys, "dates": dates})
        except Exception:
            return

    page.on("response", lambda r: asyncio.ensure_future(on_response(r)))
    try:
        for step in range(2):
            try:
                resp = await page.goto(url, wait_until="domcontentloaded", timeout=PAGE_TIMEOUT_MS)
            except Exception as exc:
                out["result"], out["note"] = "error", f"{exc.__class__.__name__}: {str(exc)[:80]}"
                return out
            try:
                await page.wait_for_load_state("networkidle", timeout=SETTLE_MS * 2)
            except Exception:
                pass
            try:
                await page.mouse.wheel(0, 4000)  # lists that load when scrolled to
            except Exception:
                pass
            await page.wait_for_timeout(SETTLE_MS // 2)
            html = await page.content()
            for fr in page.frames[1:]:
                if fr.url and fr.url.startswith("http") and fr.url not in out["iframes"]:
                    out["iframes"].append(fr.url)
            addresses = " ".join(re.findall(r'(?:src|href|action)="(https?://[^"]+)"', html)) + " " + " ".join(out["iframes"])
            for m in SYSTEMS.findall(addresses):  # only in addresses (iframes, scripts, links), not in job text
                if m.lower() not in out["systems"]:
                    out["systems"].append(m.lower())
            title = await page.title()
            status = resp.status if resp else 0
            if status in (403, 429) or CHALLENGE.search(title or "") or (len(html) < 20000 and CHALLENGE.search(html)):
                out["result"], out["note"] = "blocked", f"status {status}, title {title[:60]!r}"
                out["page"] = page.url
                return out
            links = [(t, u) for t, u in job_links(html, page.url)]
            out["page"], out["links"] = page.url, links
            if found or len(links) >= 5 or step == 1:
                break
            # no jobs on this page: follow one "Search jobs" link on the company's own site
            nxt = None
            for a in await page.query_selector_all("a[href]"):
                text = (await a.inner_text() or "").strip()
                href = await a.get_attribute("href") or ""
                if SEARCH_LINK.match(text) and not href.startswith(("mailto:", "javascript:", "#")):
                    nxt = urljoin(page.url, href)
                    break
            if not nxt or nxt == page.url:
                break
            if not robots_ok(session, nxt):
                out["note"] = f"jobs page {nxt[:80]} is disallowed by robots.txt"
                break
            out["note"] = f"followed '{text[:30]}'"
            url = nxt
    finally:
        await context.close()
    if found:
        found.sort(key=lambda f: -f["count"])
        out["apis"] = found
        out["result"] = "api"
        out["api_robots"] = "allowed" if robots_ok(session, found[0]["url"]) else "NOT allowed"
    elif len(out["links"]) >= 3:
        out["result"] = "rendered"
    elif out["systems"]:
        out["result"] = "embedded"  # no jobs seen, but the page loads a known job system
    return out


async def run_all(work: list[tuple[str, str]], user_agent: str, on_result) -> list[dict]:
    from playwright.async_api import async_playwright

    from app.ingest.connectors import make_session

    session = make_session(user_agent)
    results: list[dict] = []
    sem = asyncio.Semaphore(CONCURRENCY)
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)

        async def one(name, url):
            async with sem:
                try:
                    r = await asyncio.wait_for(probe_one(browser, session, name, url, user_agent), timeout=90)
                except Exception as exc:
                    r = {"name": name, "page": url, "result": "error", "apis": [], "links": [],
                         "note": f"{exc.__class__.__name__}"}
                results.append(r)
                on_result(r, len(results), len(work))

        await asyncio.gather(*(one(n, u) for n, u in work))
        await browser.close()
    return results


def main() -> int:
    from sqlalchemy import select

    from app.config import get_settings
    from app.db import SessionLocal
    from app.models import TargetCompany

    try:
        import playwright  # noqa: F401
    except ImportError:
        print("Playwright is not installed. Run once:\n  pip install playwright\n  playwright install chromium")
        return 1
    parser = argparse.ArgumentParser(description="Open careers pages in a headless browser and find their job APIs (nothing saved).")
    parser.add_argument("--name", help="only targets whose name contains this text")
    parser.add_argument("--url", action="append", help="probe this address only (can be given more than once)")
    parser.add_argument("--all-without-jobs", action="store_true", help="also targets with a board but no jobs in 7 days")
    parser.add_argument("--out", default="browser_probe_report.csv")
    args = parser.parse_args()
    settings = get_settings()

    if args.url:
        work = [(urlparse(u).netloc, u) for u in args.url]
        meta = {}
    else:
        with SessionLocal() as db:
            q = select(TargetCompany).where(TargetCompany.jobs_7d == 0)
            if not args.all_without_jobs:
                q = q.where(TargetCompany.ats_match.in_(("none", "possible")))
            if args.name:
                q = select(TargetCompany).where(TargetCompany.name.ilike(f"%{args.name}%"))
            rows = db.scalars(q.order_by(TargetCompany.priority, TargetCompany.name)).all()
            meta = {t.name: (t.company_type or "", t.priority or "") for t in rows}
            work = []
            for t in rows:
                url = t.career_url or t.career_page or t.website
                if url:
                    work.append((t.name, url if "://" in url else f"https://{url}"))
    print(f"Companies to probe: {len(work)} ({CONCURRENCY} at a time; nothing is saved; report: {args.out})", flush=True)

    def show(r, i, n):
        extra = ""
        if r["apis"]:
            a = r["apis"][0]
            extra = f" {a['method']} {a['url'][:90]} ({a['count']} jobs: {', '.join(a['titles'][:2])[:70]})"
        elif r["links"]:
            extra = f" {len(r['links'])} job links, e.g. {r['links'][0][0][:50]}"
        if r.get("api_robots"):
            extra += f" robots: {r['api_robots']}"
        if r.get("systems"):
            extra += f"  systems: {', '.join(r['systems'][:4])}"
        if r["note"]:
            extra += f"  [{r['note'][:70]}]"
        print(f"  {i:>3}/{n} {r['name'][:28]:<28} {r['result']:<10}{extra}"[:260], flush=True)

    try:
        results = asyncio.run(run_all(work, settings.user_agent, show))
    except KeyboardInterrupt:
        print("\nStopped (Ctrl+C).")
        return 130

    with open(args.out, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["name", "company_type", "priority", "result", "page", "api_url", "method", "post_body", "jobs_in_answer",
                    "sample_titles", "fields", "date_fields", "other_apis", "job_links", "link_samples", "note",
                    "api_robots", "systems_seen", "iframes"])
        order = {"api": 0, "rendered": 1, "embedded": 2, "nothing": 3, "blocked": 4, "disallowed": 5, "error": 6}
        for r in sorted(results, key=lambda r: (order.get(r["result"], 9), r["name"])):
            a = r["apis"][0] if r["apis"] else {}
            ct, pr = meta.get(r["name"], ("", ""))
            w.writerow([r["name"], ct, pr, r["result"], r["page"], a.get("url", ""), a.get("method", ""), a.get("post", ""),
                        a.get("count", ""), " | ".join(a.get("titles", [])), " ".join(a.get("keys", [])),
                        " ".join(a.get("dates", [])), " ; ".join(x["url"][:150] for x in r["apis"][1:4]),
                        len(r["links"]), " | ".join(t for t, _ in r["links"][:3]), r["note"],
                        r.get("api_robots", ""), " ".join(r.get("systems", [])), " ; ".join(r.get("iframes", [])[:3])])
    counts = Counter(r["result"] for r in results)
    print("\nResult: " + ", ".join(f"{k} {counts[k]}" for k in ("api", "rendered", "embedded", "nothing", "blocked", "disallowed", "error")))
    hosts = Counter(urlparse(r["apis"][0]["url"]).netloc for r in results if r["apis"])
    shared = [(h, n) for h, n in hosts.most_common() if n > 1]
    if shared:
        print("Job APIs used by more than one company: " + ", ".join(f"{h} ({n})" for h, n in shared))
    systems = Counter(s_ for r in results if r["result"] in ("embedded", "nothing") for s_ in r.get("systems", []))
    if systems:
        print("Job systems seen on pages without jobs: " + ", ".join(f"{k} ({n})" for k, n in systems.most_common(12)))
    print(f"Report: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
