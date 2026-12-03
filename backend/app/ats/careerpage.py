"""
Generic careers-page reader: companies whose careers page lists its jobs in plain HTML (no known job system).

A board is one job list page; slug = its address without "https://", e.g. "jobs.brooksource.com/jobs/".

  list     GET the list page (and its next pages: rel="next" or a "Next" link, at most MAX_PAGES)
           -> links that look like single jobs (app.targets.job_links.job_links: /job/..., /jobs/123, ?jobId=...)
  job page GET each NEW job's page -> schema.org JobPosting (JSON-LD) when the site has it: title, datePosted,
           description, place; else the page title and its meta description

robots.txt is checked for the list page and for every job page (RFC 9309 rules, app.ingest.robots).
Requests are at least 1 second apart, longer if the site asks for a Crawl-delay.

Dates: many of these sites show none. A job without a date gets the time we first saw it, except on the first
run of a board: the jobs already listed then are old, so they are stored as open jobs without a posting date
(not counted as "posted today"). Every job ID the list shows is remembered on the board (ats_boards.seen_ids),
so a job removed by the 7-day cleanup that is still listed is not taken for a new one.
"""

from __future__ import annotations

import argparse
import hashlib
import html as html_lib
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse

import requests

from app.ingest.connectors import clean_str, html_to_text

MAX_PAGES = 10
TIMEOUT = (10, 30)
MIN_DELAY = 1.0
BROWSER_ACCEPT = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
TRACKING = re.compile(r"^(utm_|_ga|_gl|gclid|fbclid|mc_|ref$|source$)", re.I)
TEMPLATE = re.compile(r"(\$\{|\{\{|\}\})")
# links that are not jobs: paging, apply buttons, API/search addresses
NOT_A_JOB_TEXT = re.compile(r"^(«|»|‹|›|<|>|\s)*(previous|prev|next|first|last|page \d+|\d+)?(\s|«|»|‹|›|<|>)*$|^apply (to|for|now)\b", re.I)
NOT_A_JOB_URL = re.compile(r"(/api/|[?&](page|pg|p|offset|start)=\d+$|/search\?|/apply/?(\?|$))", re.I)
GENERIC_LIST_TEXT = re.compile(r"^(view job( details)?|apply( now)?|details|learn more|read more)$", re.I)

LAST_LISTED: dict[str, list[str]] = {}  # slug -> job IDs on the list in the last run (for ats_boards.seen_ids)
_lock = threading.Lock()


class SiteNotFound(RuntimeError):
    """The list page is gone (404/410)."""


class RobotsDisallowed(RuntimeError):
    """robots.txt does not allow the list page (the board is skipped this run, not switched off)."""


def url_of(slug: str) -> str:
    return slug if slug.startswith("http") else f"https://{slug}"


def slug_of(url: str) -> str:
    """'https://jobs.vaco.com:443/home?utm_x=1' -> 'jobs.vaco.com/home'."""
    p = urlparse(url if "://" in url else f"https://{url}")
    host = p.netloc.lower().split(":")[0]
    query = urlencode([(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if not TRACKING.match(k)])
    return f"{host}{p.path or '/'}" + (f"?{query}" if query else "")


def job_key(url: str) -> str:
    """A stable ID for a job page: its number when the address has one, else a short hash of the address."""
    p = urlparse(url)
    q = dict(parse_qsl(p.query))
    for k, v in q.items():
        if k.lower() in ("jobid", "job_id", "jid", "reqid", "req_id", "id") and v:
            return re.sub(r"[^\w-]", "", v)[:60]
    # a path part that is only a number (not a year): /job/12345/senior-java, /jobs/130565
    numbers = [seg for seg in p.path.split("/") if seg.isdigit() and len(seg) >= 4 and not (len(seg) == 4 and 1990 <= int(seg) <= 2099)]
    if numbers:
        return numbers[-1]
    query = urlencode(sorted((k, v) for k, v in parse_qsl(p.query) if not TRACKING.match(k)))
    norm = f"{p.netloc.lower()}{p.path.rstrip('/')}?{query}"
    return "h" + hashlib.sha1(norm.encode()).hexdigest()[:15]


def _get(session: requests.Session, url: str, retries: int = 2) -> requests.Response | None:
    for attempt in range(1, retries + 1):
        try:
            resp = session.get(url, timeout=TIMEOUT, headers={"Accept": BROWSER_ACCEPT})
        except (requests.Timeout, requests.ConnectionError):
            if attempt == retries:
                return None
            time.sleep(3 * attempt)
            continue
        if resp.status_code == 429 or resp.status_code >= 500:
            if attempt == retries:
                return resp
            time.sleep(10 * attempt)
            continue
        return resp
    return None


_NEXT_LINK = re.compile(r'<(?:a|link)\b[^>]*rel="next"[^>]*href="([^"]+)"|<(?:a|link)\b[^>]*href="([^"]+)"[^>]*rel="next"', re.I)
_ANCHOR = re.compile(r"<a\b([^>]*)>(.*?)</a>", re.I | re.S)
_HREF = re.compile(r'href="([^"#]+)"', re.I)
_NEXT_TEXT = re.compile(r"^(next|next page|next ›|next »|›|»|>|older|more jobs)$", re.I)


def next_page(page_html: str, page_url: str) -> str | None:
    m = _NEXT_LINK.search(page_html)
    if m:
        return urljoin(page_url, html_lib.unescape(m.group(1) or m.group(2)))
    for attrs, inner in _ANCHOR.findall(page_html):
        text = re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", inner))).strip()
        h = _HREF.search(attrs)
        if h and _NEXT_TEXT.match(text):
            return urljoin(page_url, html_lib.unescape(h.group(1)))
    return None


def list_jobs(session: requests.Session, slug: str, rules, delay: float) -> dict[str, dict]:
    """{job id: {"url", "list_title"}} from the list page and its next pages."""
    from app.targets.job_links import job_links

    url = url_of(slug)
    host = urlparse(url).netloc.lower()
    jobs: dict[str, dict] = {}
    visited: set[str] = set()
    for n in range(MAX_PAGES):
        if url in visited or urlparse(url).netloc.lower() != host or not rules.allows(url):
            break
        visited.add(url)
        if n:
            time.sleep(delay)
        resp = _get(session, url)
        if resp is None:
            if n == 0:
                raise RuntimeError(f"careerpage/{slug}: no answer")
            break
        if resp.status_code in (404, 410) and n == 0:
            raise SiteNotFound(f"careerpage/{slug}: list page gone ({resp.status_code})")
        if resp.status_code != 200:
            if n == 0:
                raise RuntimeError(f"careerpage/{slug}: list page answered {resp.status_code}")
            break
        before = len(jobs)
        for title, link in job_links(resp.text or "", resp.url):
            if TEMPLATE.search(title) or TEMPLATE.search(link) or NOT_A_JOB_TEXT.search(title.strip()) \
                    or NOT_A_JOB_URL.search(link):
                continue
            key = job_key(link)
            jobs.setdefault(key, {"url": link.split("#")[0], "list_title": title})
        if len(jobs) == before and n:
            break  # a next page with nothing new
        nxt = next_page(resp.text or "", resp.url)
        if not nxt:
            break
        url = nxt
    return jobs


def job_page(session: requests.Session, url: str) -> dict:
    """Title, date, place and description from a job's page (JSON-LD JobPosting first)."""
    resp = _get(session, url)
    if resp is None or resp.status_code != 200:
        return {}
    return parse_job_page(resp.text or "")


_JSON_SCRIPT = re.compile(r'<script[^>]*type=["\']application/json["\'][^>]*>(.*?)</script>', re.I | re.S)
# window.__ROUTE_DATA__ = {...};  followed by the next window.__ line or the end of the script (Randstad)
_WINDOW_STATE = re.compile(r'window\.__[A-Za-z0-9_]+__\s*=\s*(\{.*?\})\s*;?\s*(?=window\.|</script>)', re.S)
_DESC_KEYS = {"description", "jobdescription", "job_description", "descriptionhtml", "jobdescriptionhtml",
              "externaldescription", "fulldescription", "longdescription",
              "jobpostingdescription"}  # Walmart: the full text; its "description" is only the skills list
MIN_EMBEDDED = 200  # shorter is a meta / teaser text, not the job's description


def embedded_description(t: str) -> str | None:
    """The job's description from the page's own JSON (3 Dec: Walmart's __NEXT_DATA__, Randstad's window.__ state):
    a JobPosting there, else the longest text under a description key (at least MIN_EMBEDDED characters)."""
    import json

    from app.ats.radancy import _is_posting

    best = ""
    for block in [*_JSON_SCRIPT.findall(t), *_WINDOW_STATE.findall(t)]:
        try:
            data = json.loads(html_lib.unescape(block.strip()) if block.lstrip().startswith("&") else block.strip())
        except ValueError:
            continue
        stack = [data]
        seen = 0
        while stack and seen < 200_000:
            node = stack.pop()
            seen += 1
            if isinstance(node, dict):
                if _is_posting(node) and isinstance(node.get("description"), str):
                    return _plain(node["description"])
                for k, v in node.items():
                    if isinstance(v, str):
                        if k.lower() in _DESC_KEYS and len(v) > len(best):
                            best = v
                    elif isinstance(v, (dict, list)):
                        stack.append(v)
            elif isinstance(node, list):
                stack.extend(x for x in node if isinstance(x, (dict, list)))
    text = _plain(best) if best else None
    return text if text and len(text) >= MIN_EMBEDDED else None


def _plain(desc: str) -> str | None:
    if "&lt;" in desc:
        desc = html_lib.unescape(desc)
    return html_to_text(desc)


def parse_job_page(t: str) -> dict:
    """job_page's reading of a page already downloaded."""
    from app.ats.radancy import _job_posting
    from app.ingest.countries import ISO2

    out: dict = {}
    posting = _job_posting(t)
    if posting:
        out["title"] = html_lib.unescape(clean_str(posting.get("title")) or "") or None
        out["posted"] = clean_str(posting.get("datePosted"))
        desc = posting.get("description") or ""
        if "&lt;" in desc:  # html sent escaped: "&lt;div&gt;&lt;p&gt;..."
            desc = html_lib.unescape(desc)
        out["description"] = html_to_text(desc)
        kind = posting.get("employmentType")
        out["employment_type"] = ", ".join(map(str, kind)) if isinstance(kind, list) else clean_str(kind)
        if str(posting.get("jobLocationType", "")).upper() == "TELECOMMUTE":
            out["remote"] = True
        places = posting.get("jobLocation")
        places = places if isinstance(places, list) else [places] if places else []
        for p in places:
            addr = p.get("address") if isinstance(p, dict) else None
            if isinstance(addr, dict):
                country = addr.get("addressCountry")
                country = clean_str(country.get("name") if isinstance(country, dict) else country)
                if country and len(country) == 2 and country.isalpha():
                    country = ISO2.get(country.upper(), country)
                parts = [clean_str(addr.get("addressLocality")), clean_str(addr.get("addressRegion")), country]
                out["location"] = ", ".join(x for x in parts if x) or None
                out["country"] = country
                break
    if not out.get("title"):
        m = re.search(r"<h1[^>]*>(.*?)</h1>", t, re.I | re.S) or re.search(r'<meta property="og:title" content="([^"]*)"', t, re.I)
        if m:
            out["title"] = clean_str(re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", m.group(1)))))
    if not out.get("description"):  # sites that build the page with JavaScript keep it in the page's own JSON
        out["description"] = embedded_description(t)
    if not out.get("description"):
        m = re.search(r'<meta (?:name="description"|property="og:description") content="([^"]*)"', t, re.I)
        if m:
            out["description"] = clean_str(html_lib.unescape(m.group(1)))
    return out


def _parse_date(text: str | None) -> datetime | None:
    t = clean_str(text)
    if not t:
        return None
    try:
        dt = datetime.fromisoformat(t.replace("Z", "+00:00"))
    except ValueError:
        m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", t)
        if not m:
            return None
        dt = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def posted_at(job: dict) -> datetime | None:
    return _parse_date(job.get("posted")) or _parse_date(job.get("first_seen"))


def fetch_site(session: requests.Session, slug: str, max_age_days: int | None = None,
               known_ids: set[str] | None = None, max_new: int | None = None, remembered: set[str] | None = None,
               **_) -> tuple[list[dict], int, list[str]]:
    """(new jobs, jobs on the list, IDs of stored jobs listed again). See the module notes for dates."""
    from app.ingest.robots import DEFAULT

    host = urlparse(url_of(slug)).netloc.lower()
    rules = DEFAULT.rules(session, host)
    if rules.state == "no answer":
        raise RobotsDisallowed(f"careerpage/{slug}: robots.txt did not answer")
    if not rules.allows(url_of(slug)):
        raise RobotsDisallowed(f"careerpage/{slug}: robots.txt does not allow the list page")
    delay = max(MIN_DELAY, rules.crawl_delay or 0)
    known_ids = known_ids or set()
    remembered = remembered or set()
    first_run = not known_ids and not remembered
    cutoff_day = (datetime.now(timezone.utc) - timedelta(days=max_age_days)).date() if max_age_days else None

    listed = list_jobs(session, slug, rules, delay)
    seen = [k for k in listed if k in known_ids]
    now = datetime.now(timezone.utc)
    jobs: list[dict] = []
    done: set[str] = set()  # IDs decided this run (stored, kept, or too old)
    for key, item in listed.items():
        if key in known_ids or key in remembered:
            done.add(key)
            continue  # stored, or seen before (and removed by the cleanup since): not new
        if max_new is not None and len(jobs) >= max_new:
            break  # the rest is read next run (not remembered yet)
        done.add(key)
        if not rules.allows(item["url"]):
            continue
        time.sleep(delay)
        job = {"id": key, "url": item["url"], "list_title": item["list_title"], **job_page(session, item["url"])}
        when = _parse_date(job.get("posted"))
        if when is None and not first_run:
            job["first_seen"] = now.isoformat()  # no date on the page: the time we first saw it
        if cutoff_day is not None and when is not None and when.date() < cutoff_day:
            continue  # dated and too old
        jobs.append(job)
    with _lock:
        LAST_LISTED[slug] = [k for k in listed if k in done]
    return jobs, len(listed), seen


def norm_careerpage(job: dict, company: str, slug: str = "") -> dict:
    title = clean_str(job.get("title"))
    list_title = clean_str(job.get("list_title"))
    if not title and list_title and not GENERIC_LIST_TEXT.match(list_title):
        title = list_title
    location = clean_str(job.get("location"))
    text = f"{location or ''} {title or ''}"
    return {
        "source_job_id": clean_str(job.get("id")),
        "title": title or list_title,
        "company": company,
        "location_raw": location,
        "countries_allowed": clean_str(job.get("country")),
        "timezones": None,
        "employment_type": clean_str(job.get("employment_type")),
        "seniority": None,
        "salary_min": None,
        "salary_max": None,
        "currency": None,
        "salary_period": None,
        "workplace_type": "remote" if job.get("remote") or re.search(r"\bremote\b", text, re.I) else None,
        "tags": None,
        "description": clean_str(job.get("description")),
        "job_url": clean_str(job.get("url")),
        "apply_url": clean_str(job.get("url")),
        "posted_at": posted_at(job),
    }


# ---------------------------------------------------------------- adding boards

def site_total(session: requests.Session, slug: str) -> int | None:
    from app.ingest.robots import DEFAULT

    try:
        rules = DEFAULT.rules(session, urlparse(url_of(slug)).netloc)
        if rules.state == "no answer" or not rules.allows(url_of(slug)):
            return None
        return len(list_jobs(session, slug, rules, MIN_DELAY))
    except Exception:
        return None


def main() -> int:
    import csv

    from app.config import get_settings
    from app.ingest.connectors import make_session
    from app.mongo import registry
    from app.mongo.docs import save
    from app.targets.match import refresh_targets

    parser = argparse.ArgumentParser(description="Add careers pages (job lists in plain HTML) as boards.")
    parser.add_argument("--from-report", metavar="CSV", help="job_links_report.csv from python -m app.targets.job_links")
    parser.add_argument("--names", help="comma-separated company names to take from the report")
    parser.add_argument("--add", nargs=2, metavar=("COMPANY", "URL"), help="add one company's job list page")
    parser.add_argument("--dry-run", action="store_true", help="check only, add nothing")
    args = parser.parse_args()
    session = make_session(get_settings().user_agent)

    wanted: list[tuple[str, str]] = []
    if args.add:
        wanted.append((args.add[0], args.add[1]))
    if args.from_report:
        names = {n.strip().lower() for n in (args.names or "").split(",") if n.strip()}
        for row in csv.DictReader(open(args.from_report, encoding="utf-8")):
            if row.get("page") and (not names or row["name"].strip().lower() in names):
                wanted.append((row["name"].strip(), row["page"]))
        missing = names - {n.lower() for n, _ in wanted}
        if missing:
            print(f"Not in the report (or no page): {', '.join(sorted(missing))}")
    if not wanted:
        parser.print_help()
        return 1

    added = 0
    now = datetime.now(timezone.utc)
    db = None  # MongoDB
    targets = {t.name.lower(): t.name for t in registry.targets() if t.name}
    for name, page in wanted:
        slug = slug_of(page)
        company = targets.get(name.lower(), name)
        total = site_total(session, slug)
        sample = ""
        if total:
            from app.ingest.robots import DEFAULT

            listed = list_jobs(session, slug, DEFAULT.rules(session, urlparse(url_of(slug)).netloc), MIN_DELAY)
            sample = " | ".join(v["list_title"] for v in list(listed.values())[:3])
        print(f"  {company[:30]:<30} {slug[:60]:<60} {('not allowed / no jobs' if not total else f'{total} jobs'):>14}  {sample[:80]}")
        if not total:
            continue
        if args.dry_run:
            added += 1
            continue
        found = registry.boards({"provider": "careerpage", "slug": slug})
        board = found[0] if found else None
        if board:
            board.enabled, board.status, board.company_name = True, "verified", company
            save(board)
        else:
            registry.add_board(provider="careerpage", slug=slug, company_name=company, board_name=None, status="verified",
                            verify_reason="careers page with jobs in plain HTML (allowed by robots.txt)",
                            discovered_via="career_page", enabled=True, open_jobs=total, last_checked_at=now)
        added += 1
    if not args.dry_run:
        refresh_targets(db)
    print(f"{'Would add' if args.dry_run else 'Added'} {added} careers pages." +
          ("" if args.dry_run else " They are fetched every hour by the scheduler (source: careerpage)."))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
