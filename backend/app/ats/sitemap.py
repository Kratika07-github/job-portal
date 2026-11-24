"""
Careers sites that list every open job in a sitemap (sitemap.xml): the file a site publishes for search engines.

A board is one sitemap; slug = its address without "https://", e.g. "careers.epam.com/sitemap.xml.gz".
ats_boards.url_pattern holds the shape of the site's job page addresses (a regular expression, made from a sample
job address when the board is added), so the site's other pages in the same sitemap are left out.

  list     GET the sitemap (.xml or .xml.gz; a sitemap index is followed into its job sitemaps)
           -> job page addresses (+ <lastmod> when the site gives it)
  job page GET each NEW job's page -> schema.org JobPosting (JSON-LD): title, datePosted, description, place;
           or a microdata datePosted; else the page title and meta description (no date)

robots.txt is checked for the sitemap and for every job page (RFC 9309 rules, app.ingest.robots); a site that
stops allowing them is skipped (RobotsDisallowed), not switched off. Pages are at least 1 second apart, longer if
the site asks for a Crawl-delay. At most MAX_PAGES_PER_RUN job pages are opened per site and run; the rest next run.

Which pages are opened:
  - only jobs not stored yet and not decided in an earlier run (ats_boards.seen_ids, like the careers-page reader)
  - when the sitemap gives real <lastmod> dates: only pages changed within the age limit, newest first
    (a page last changed before the limit cannot hold a job posted after it)
  - else newest job ID first; several jobs in a row older than the limit end the run (the rest is older)
Sites without dates on their pages: the first run opens a few pages to find that out, stores those without a
date and takes the rest of the list as already there (not new). From then on a new job gets the time we first saw it.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import html as html_lib
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlparse

import requests

from app.ingest.connectors import clean_str

TIMEOUT = (10, 60)
MIN_DELAY = 1.0
MAX_CHILD_SITEMAPS = 40
MAX_PAGES_PER_RUN = 400
FIRST_RUN_SAMPLE = 5
OLD_IN_A_ROW = 8
MAX_COUNTER_DIGITS = 12  # longer numeric IDs are not counters (no "newest ID first")
XML_ACCEPT = "application/xml,text/xml,application/gzip,*/*;q=0.8"
HTML_ACCEPT = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"

JOBBY_SITEMAP = re.compile(r"(job|career|position|opening|vacanc|listing|requisition|posting)", re.I)
JOB_SEGMENT = re.compile(r"^(jobs?|vacanc(?:y|ies)|job-?details?|jobdetail|positions?|openings?|requisitions?|"
                         r"details|job-?listings?|job-?posting)$", re.I)
NOT_JOB_PAGE = re.compile(r"(/(category|categories|tag|tags|location|locations|industry|page|author|feed|search|"
                          r"alerts?|saved-jobs|apply)(/|$)|\.(xml|xml\.gz|pdf|jpg|png)$)", re.I)
ANY_JOB_PAGE = r"^https?://[^/]+/(.*/)?(jobs?|vacanc(y|ies)|job-?details?|jobdetail|positions?|openings?)/[^?#]+"
ENGLISH = re.compile(r"/(en|en[-_](us|gb)|us[-_]en|global/en)(/|$)", re.I)

LAST_LISTED: dict[str, list[str]] = {}  # slug -> job IDs decided so far (stored, old, or there before the first run)
_lock = threading.Lock()


class SiteNotFound(RuntimeError):
    """The sitemap is gone (404/410)."""


class RobotsDisallowed(RuntimeError):
    """robots.txt does not allow the sitemap (the board is skipped this run, not switched off)."""


def url_of(slug: str) -> str:
    return slug if slug.startswith("http") else f"https://{slug}"


def slug_of(url: str) -> str:
    """'https://careers.epam.com/sitemap.xml.gz' -> 'careers.epam.com/sitemap.xml.gz' (no ':' in a slug)."""
    p = urlparse(url if "://" in url else f"https://{url}")
    return f"{p.netloc.lower().split(':')[0]}{p.path or '/'}" + (f"?{p.query}" if p.query else "")


def default_pattern(sample_url: str) -> str:
    """
    The job address shape from one sample job address: the path up to its job part (/job/, /jobs/, /vacancy/,
    /job-details/, /JobDetail/ ...) and anything after it; when the sample has a job number, a number is required.
      https://www.experis.com/en/job/414420/microbiology-technician -> ^https?://www\\.experis\\.com/en/job/.*\\d{4,}
    """
    p = urlparse(sample_url)
    segs = p.path.split("/")
    prefix = None
    for i, seg in enumerate(segs):
        if JOB_SEGMENT.match(seg) and any(segs[i + 1:]):
            prefix = "/".join(segs[:i + 1]) + "/"
            break
    if prefix is None:
        prefix = p.path.rstrip("/").rsplit("/", 1)[0] + "/"
    tail = p.path[len(prefix):]
    body = r".*\d{4,}" if re.search(r"\d{4,}", tail) else r"[^?#]+"
    return "^https?://" + re.escape(p.netloc.lower()) + re.escape(prefix) + body


def job_key(url: str) -> str:
    """A stable ID for a job page: its job number when the address has one, else a short hash of the address."""
    p = urlparse(url)
    for k, v in parse_qsl(p.query):
        if k.lower() in ("jobid", "job_id", "jid", "reqid", "req_id", "id", "position_id", "pid") and v:
            return re.sub(r"[^\w-]", "", v)[:60]
    segs = [s for s in p.path.split("/") if s]
    numbers = [s for s in segs if s.isdigit() and len(s) >= 4 and not (len(s) == 4 and 1990 <= int(s) <= 2099)]
    if numbers:
        return numbers[-1]
    for seg in reversed(segs):
        m = re.search(r"(?:^|[-_])([A-Za-z]{0,2}-?\d{5,})(?:\.html?)?$", seg) or re.match(r"^(\d{5,})[-_]", seg)
        if m:
            return m.group(1)[:60]
    return "h" + hashlib.sha1(f"{p.netloc.lower()}{p.path.rstrip('/').lower()}".encode()).hexdigest()[:15]


_MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}


def parse_date(text: str | None) -> datetime | None:
    """2026-11-19, 2026-11-19T10:00:00.3391090Z, 20261102T053123, 18-Nov-2026, Nov 18, 2026, 11/18/2026."""
    t = clean_str(text)
    if not t:
        return None
    t = t.strip()
    dt = None
    try:
        dt = datetime.fromisoformat(t.replace("Z", "+00:00"))
    except ValueError:
        pass
    if dt is None:
        m = re.match(r"^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2}))?)?", t)
        m2 = re.match(r"^(\d{4})(\d{2})(\d{2})(?:T(\d{2})(\d{2})(\d{2})?)?", t) if not m else None
        if m or m2:
            g = (m or m2).groups()
            try:
                dt = datetime(int(g[0]), int(g[1]), int(g[2]), int(g[3] or 0), int(g[4] or 0), int(g[5] or 0))
            except ValueError:
                return None
    if dt is None:
        m = re.match(r"^(\d{1,2})[-\s]([A-Za-z]{3})[a-z]*\.?[-\s,]+(\d{4})", t)
        if m and m.group(2).lower() in _MONTHS:
            dt = datetime(int(m.group(3)), _MONTHS[m.group(2).lower()], int(m.group(1)))
    if dt is None:
        m = re.match(r"^([A-Za-z]{3})[a-z]*\.?\s+(\d{1,2}),?\s+(\d{4})", t)
        if m and m.group(1).lower() in _MONTHS:
            dt = datetime(int(m.group(3)), _MONTHS[m.group(1).lower()], int(m.group(2)))
    if dt is None:
        m = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})", t)
        if m:
            try:
                dt = datetime(int(m.group(3)), int(m.group(1)), int(m.group(2)))
            except ValueError:
                return None
    if dt is None:
        return None
    return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _get(session: requests.Session, url: str, accept: str, retries: int = 2) -> requests.Response | None:
    for attempt in range(1, retries + 1):
        try:
            resp = session.get(url, timeout=TIMEOUT, headers={"Accept": accept})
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


def _xml_text(resp: requests.Response) -> str:
    data = getattr(resp, "content", None)
    if isinstance(data, (bytes, bytearray)) and data[:2] == b"\x1f\x8b":  # .xml.gz served as a file
        try:
            return gzip.decompress(data).decode("utf-8", "replace")
        except (OSError, EOFError):
            return ""
    return resp.text or ""


_URL_BLOCK = re.compile(r"<(url|sitemap)\b[^>]*>(.*?)</\1>", re.I | re.S)
_LOC = re.compile(r"<loc>\s*(?:<!\[CDATA\[)?\s*([^<\s\]]+)", re.I)
_LASTMOD = re.compile(r"<lastmod>\s*(?:<!\[CDATA\[)?\s*([^<\s\]]+)", re.I)  # Hays: <lastmod><![CDATA[ 2026-11-20T20:23+00:00 ]]>


def parse_entries(xml: str) -> list[tuple[str, str | None]]:
    """[(address, lastmod)] of a <urlset> or a <sitemapindex>."""
    out = []
    for _, block in _URL_BLOCK.findall(xml):
        loc = _LOC.search(block)
        if loc:
            mod = _LASTMOD.search(block)
            out.append((html_lib.unescape(loc.group(1).strip()), mod.group(1) if mod else None))
    return out


class _Rules:
    """robots.txt rules per host (kept in app.ingest.robots.DEFAULT)."""

    def __init__(self, session):
        from app.ingest.robots import DEFAULT

        self.session, self.cache = session, DEFAULT

    def of(self, url: str):
        return self.cache.rules(self.session, urlparse(url).netloc.lower())

    def allows(self, url: str) -> bool:
        r = self.of(url)
        return r.state != "no answer" and r.allows(url)


def read_sitemap(session: requests.Session, slug: str, rules: _Rules, delay: float) -> list[tuple[str, str | None]]:
    """Every (address, lastmod) in the sitemap; a sitemap index is followed into its job-like child sitemaps."""
    root = url_of(slug)
    resp = _get(session, root, XML_ACCEPT)
    if resp is None:
        raise RuntimeError(f"sitemap/{slug}: no answer")
    if resp.status_code in (404, 410):
        raise SiteNotFound(f"sitemap/{slug}: sitemap gone ({resp.status_code})")
    if resp.status_code != 200:
        raise RuntimeError(f"sitemap/{slug}: sitemap answered {resp.status_code}")
    text = _xml_text(resp)
    if "<sitemapindex" not in text:
        if "<urlset" not in text:
            raise RuntimeError(f"sitemap/{slug}: not a sitemap")
        return parse_entries(text)
    children = [loc for loc, _ in parse_entries(text)]
    jobby = [c for c in children if JOBBY_SITEMAP.search(urlparse(c).path)]
    entries: list[tuple[str, str | None]] = []
    for child in (jobby or children)[:MAX_CHILD_SITEMAPS]:
        if not rules.allows(child):
            continue
        time.sleep(delay)
        r = _get(session, child, XML_ACCEPT)
        if r is not None and r.status_code == 200:
            entries.extend(parse_entries(_xml_text(r)))
    return entries


def list_jobs(session: requests.Session, slug: str, pattern: str | None, rules: _Rules, delay: float) -> dict[str, dict]:
    """{job id: {"url", "lastmod"}}: sitemap addresses of the job page shape, one per job (English page preferred)."""
    shape = re.compile(pattern or ANY_JOB_PAGE, re.I)
    jobs: dict[str, dict] = {}
    for url, mod in read_sitemap(session, slug, rules, delay):
        if not shape.match(url) or NOT_JOB_PAGE.search(urlparse(url).path):
            continue
        key = job_key(url)
        if key not in jobs or (ENGLISH.search(url) and not ENGLISH.search(jobs[key]["url"])):
            jobs[key] = {"url": url, "lastmod": mod}
    return jobs


_MICRO_DATE = re.compile(r'itemprop="datePosted"[^>]*content="([^"]+)"|content="([^"]+)"[^>]*itemprop="datePosted"', re.I)


def job_page(session: requests.Session, url: str) -> dict:
    """Title, date, place and description from a job's page (JSON-LD JobPosting, microdata date, page title)."""
    from app.ats.careerpage import parse_job_page

    resp = _get(session, url, HTML_ACCEPT)
    if resp is None or resp.status_code != 200:
        return {}
    text = resp.text or ""
    out = parse_job_page(text)
    if not out.get("posted"):
        m = _MICRO_DATE.search(text)
        if m:
            out["posted"] = m.group(1) or m.group(2)
    return out


def fetch_site(session: requests.Session, slug: str, max_age_days: int | None = None,
               known_ids: set[str] | None = None, max_new: int | None = None, remembered: set[str] | None = None,
               pattern: str | None = None, **_) -> tuple[list[dict], int, list[str]]:
    """(new jobs, jobs in the sitemap, IDs of stored jobs listed again). See the module notes."""
    rules = _Rules(session)
    root = url_of(slug)
    root_rules = rules.of(root)
    if root_rules.state == "no answer":
        raise RobotsDisallowed(f"sitemap/{slug}: robots.txt did not answer")
    if not root_rules.allows(root):
        raise RobotsDisallowed(f"sitemap/{slug}: robots.txt does not allow the sitemap")
    delay = max(MIN_DELAY, root_rules.crawl_delay or 0)
    known_ids = known_ids or set()
    remembered = remembered or set()
    first_run = not known_ids and not remembered
    cutoff_day = (datetime.now(timezone.utc) - timedelta(days=max_age_days)).date() if max_age_days else None

    listed = list_jobs(session, slug, pattern, rules, delay)
    if not listed:
        return [], 0, []  # nothing of the job shape (memory kept as it is)
    seen = [k for k in listed if k in known_ids]
    decided = {k for k in listed if k in known_ids or k in remembered}
    candidates = [k for k in listed if k not in decided]

    mods = {k: parse_date(listed[k]["lastmod"]) for k in candidates}
    real_lastmod = len({d.date() for d in mods.values() if d}) > 1  # one date for all = when the file was built
    if real_lastmod:
        if cutoff_day is not None:
            candidates = [k for k in candidates if not (mods[k] and mods[k].date() < cutoff_day)]
        candidates.sort(key=lambda k: mods[k] or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    # job IDs that count up (1234567) are newest first when sorted; long IDs (Meta's 16-digit object IDs) are not
    numeric = bool(candidates) and all(k.isdigit() and len(k) <= MAX_COUNTER_DIGITS for k in candidates)
    if not real_lastmod and numeric:
        candidates.sort(key=int, reverse=True)
    newest_first = real_lastmod or numeric

    now = datetime.now(timezone.utc)
    jobs: list[dict] = []
    opened = dated = undated = empty = old_in_a_row = 0
    oldest_so_far: datetime | None = None
    for i, key in enumerate(candidates):
        if max_new is not None and len(jobs) >= max_new:
            break
        if opened >= MAX_PAGES_PER_RUN:
            break  # the rest next run (not decided yet)
        if opened >= FIRST_RUN_SAMPLE and dated == 0:
            if empty == opened:
                raise RuntimeError(f"sitemap/{slug}: {opened} job pages gave nothing (blocked or not job pages)")
            if first_run and undated:  # the site has no dates: what is listed now was there before us
                decided.update(candidates[i:])
                break
        url = listed[key]["url"]
        if not rules.allows(url):
            decided.add(key)
            continue
        if opened:
            time.sleep(delay)
        opened += 1
        page = job_page(session, url)
        if not page.get("title"):
            empty += 1
            continue  # tried again next run
        decided.add(key)
        job = {"id": key, "url": url, **page}
        when = parse_date(page.get("posted"))
        if when is None:
            undated += 1
            if not first_run:
                job["first_seen"] = now.isoformat()
            jobs.append(job)
            continue
        dated += 1
        if newest_first and not real_lastmod and oldest_so_far is not None and when - oldest_so_far > timedelta(days=1):
            newest_first = False  # a newer job after an older one: the IDs are not in date order, read on
        oldest_so_far = when if oldest_so_far is None else min(oldest_so_far, when)
        if cutoff_day is not None and when.date() < cutoff_day:
            old_in_a_row += 1
            if newest_first and not real_lastmod and old_in_a_row >= OLD_IN_A_ROW:
                decided.update(candidates[i + 1:])  # newest ID first: the rest is older still
                break
            continue
        old_in_a_row = 0
        jobs.append(job)
    with _lock:
        LAST_LISTED[slug] = [k for k in listed if k in decided]
    return jobs, len(listed), seen


def posted_at(job: dict) -> datetime | None:
    return parse_date(job.get("posted")) or parse_date(job.get("first_seen"))


def norm_sitemap(job: dict, company: str, slug: str = "") -> dict:
    from app.ats.careerpage import norm_careerpage

    row = norm_careerpage(job, company, slug)
    row["posted_at"] = posted_at(job)
    return row


def site_total(session: requests.Session, slug: str, pattern: str | None = None) -> int | None:
    try:
        rules = _Rules(session)
        if not rules.allows(url_of(slug)):
            return None
        return len(list_jobs(session, slug, pattern, rules, MIN_DELAY))
    except Exception:
        return None


# ---------------------------------------------------------------- adding boards

def main() -> int:
    import csv

    from sqlalchemy import select

    from app.config import get_settings
    from app.db import SessionLocal
    from app.ingest.connectors import make_session
    from app.models import AtsBoard, TargetCompany
    from app.targets.match import refresh_targets

    parser = argparse.ArgumentParser(description="Add careers sites that list their jobs in a sitemap as boards.")
    parser.add_argument("--from-report", metavar="CSV", help="sitemap_report.csv from python -m app.targets.sitemap_probe")
    parser.add_argument("--names", help="comma-separated company names to take from the report")
    parser.add_argument("--add", nargs=2, metavar=("COMPANY", "SITEMAP_URL"), help="add one company's sitemap")
    parser.add_argument("--sample", help="with --add: one job page address of the site (gives the job address shape)")
    parser.add_argument("--pattern", help="with --add: the job address shape as a regular expression")
    parser.add_argument("--dry-run", action="store_true", help="check only, add nothing")
    args = parser.parse_args()
    session = make_session(get_settings().user_agent)

    wanted: list[tuple[str, str, str | None]] = []  # (company, sitemap, pattern)
    if args.add:
        pattern = args.pattern or (default_pattern(args.sample) if args.sample else None)
        wanted.append((args.add[0], args.add[1], pattern))
    if args.from_report:
        names = {n.strip().lower() for n in (args.names or "").split(",") if n.strip()}
        for row in csv.DictReader(open(args.from_report, encoding="utf-8")):
            if not row.get("sitemap") or not row.get("sample_job"):
                continue
            if (names and row["name"].strip().lower() in names) or (not names and row["result"] == "ready"):
                wanted.append((row["name"].strip(), row["sitemap"], default_pattern(row["sample_job"])))
        missing = names - {n.lower() for n, _, _ in wanted}
        if missing:
            print(f"Not in the report (or no sitemap): {', '.join(sorted(missing))}")
    if not wanted:
        parser.print_help()
        return 1

    added = 0
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        targets = {t.name.lower(): t.name for t in db.scalars(select(TargetCompany)).all()}
        for name, sitemap, pattern in wanted:
            slug = slug_of(sitemap)
            company = targets.get(name.lower(), name)
            rules = _Rules(session)
            try:
                if not rules.allows(url_of(slug)):
                    raise RobotsDisallowed("robots.txt does not allow the sitemap")
                listed = list_jobs(session, slug, pattern, rules, MIN_DELAY)
            except Exception as exc:
                print(f"  {company[:28]:<28} {slug[:55]:<55} not usable: {exc}")
                continue
            items = sorted(listed.items(), key=lambda kv: parse_date(kv[1]["lastmod"]) or datetime.min.replace(tzinfo=timezone.utc),
                           reverse=True)
            sample = ""
            if items:
                page = job_page(session, items[0][1]["url"])
                sample = f"newest: {page.get('title') or '(no title)'} | date: {page.get('posted') or 'none'}"
            print(f"  {company[:28]:<28} {slug[:55]:<55} {len(listed):>6} jobs  {sample[:90]}")
            print(f"  {'':<28} shape: {pattern}")
            for _, v in items[:2]:
                print(f"  {'':<28} e.g. {v['url'][:110]}")
            if not listed:
                continue
            if args.dry_run:
                added += 1
                continue
            board = db.scalars(select(AtsBoard).where(AtsBoard.provider == "sitemap", AtsBoard.slug == slug)).first()
            if board:
                board.enabled, board.status, board.company_name, board.url_pattern = True, "verified", company, pattern
            else:
                db.add(AtsBoard(provider="sitemap", slug=slug, company_name=company, board_name=None, status="verified",
                                verify_reason="jobs listed in the site's sitemap (allowed by robots.txt)",
                                discovered_via="sitemap_probe", enabled=True, open_jobs=len(listed),
                                last_checked_at=now, url_pattern=pattern))
            added += 1
        if not args.dry_run:
            db.commit()
            refresh_targets(db)
    print(f"{'Would add' if args.dry_run else 'Added'} {added} sitemaps." +
          ("" if args.dry_run else " They are fetched every 2 hours by the scheduler (source: sitemap)."))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
