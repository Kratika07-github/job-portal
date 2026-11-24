"""
Collabera: the job list on www.collabera.com/job-search/ (a WordPress page that shows the 10 newest jobs).

A board is the whole site: slug "www.collabera.com".

  GET https://www.collabera.com/job-search/
      -> the 10 newest jobs as cards: <a href=".../job-description/?post=373023"> industry, <h5> title,
         "<job type>:<span> City , State, US</span>"
  GET https://www.collabera.com/job-description/?post=<id>
      -> the job: "Salary Range: 30.00 - 35.00 Per Hour", "Job Code: 373023", "End Date: 2026-12-24" and the
         description

The page lists only the newest 10 and has no posting date, so the board runs every hour and (like Tech Mahindra)
a job's time is when we first saw it: the first run only remembers the listed IDs and stores nothing; after that a
new ID is a new job (ats_boards.seen_ids). A job page is opened only for a new ID. The search filters on the page
are ignored by the site and are not used; IDs are never guessed. robots.txt allows everything today and is checked
every run. A 403/429 stops the run (Blocked); it is never worked around.
"""

from __future__ import annotations

import html as html_lib
import re
import threading
import time
from datetime import datetime, timezone

import requests

from app.ats.feed_boards import Blocked as _FeedBlocked
from app.ingest.connectors import clean_str

HOST = "www.collabera.com"
BOARDS = (HOST, "collabera.com")
LIST_URL = f"https://{HOST}/job-search/"
TIMEOUT = (15, 60)
DELAY = 1.5
MAX_DETAILS = 25
BROWSER_ACCEPT = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"

LAST_LISTED: dict[str, list[str]] = {}  # slug -> job IDs decided this run (for ats_boards.seen_ids)
_lock = threading.Lock()

_CARD = re.compile(r'<a\s+href="(?:https?://(?:www\.)?collabera\.com)?/job-description/\?post=(\d+)"\s*>(.*?)</a>', re.I | re.S)
# the description ends before the recruiter's contact card (names, emails, phones are never stored) or the page footer
_DESC_END = re.compile(r"(reach out to a recruiter|recruiter\s*\n|apply now|apply for this job|share this job|similar jobs|"
                       r"related jobs|recent jobs|find amazing talent|subscribe|copyright|©|all rights reserved|follow us)", re.I)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE = re.compile(r"\+?\d[\d\s().-]{8,}\d")


class SiteNotFound(RuntimeError):
    """Not the Collabera board, or its job list is gone."""


class RobotsDisallowed(RuntimeError):
    """robots.txt does not allow the job list (skipped this run, not switched off)."""


class Blocked(_FeedBlocked):
    """The site refused us: not worked around."""


def _check_slug(slug: str) -> None:
    if (slug or "").strip().lower() not in BOARDS:
        raise SiteNotFound(f"collabera/{slug}: unknown board (only {HOST})")


def list_url(slug: str = HOST) -> str:
    _check_slug(slug)
    return LIST_URL


def job_url(job_id) -> str:
    return f"https://{HOST}/job-description/?post={job_id}"


def _rules(session: requests.Session, slug: str):
    from app.ingest.robots import DEFAULT

    rules = DEFAULT.rules(session, HOST)
    if rules.state == "no answer":
        raise RobotsDisallowed(f"collabera/{slug}: robots.txt did not answer")
    if not rules.allows(list_url(slug)):
        raise RobotsDisallowed(f"collabera/{slug}: robots.txt does not allow the job list")
    return rules


def _text(fragment: str) -> str:
    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", fragment or ""))).strip()


def parse_cards(page_html: str) -> list[dict]:
    """The job cards on the list page (each ID once, in the order shown)."""
    jobs: dict[str, dict] = {}
    for jid, body in _CARD.findall(page_html or ""):
        title = re.search(r"<h5[^>]*>(.*?)</h5>", body, re.S)
        if not title:
            continue
        industry = re.search(r'<p[^>]*class="[^"]*card-text[^"]*"[^>]*>(.*?)</p>', body, re.S)
        kind_place = re.search(r'<p[^>]*class="[^"]*p-secondary[^"]*"[^>]*>(.*?)<span[^>]*>(.*?)</span>', body, re.S)
        jobs.setdefault(jid, {
            "id": jid,
            "title": clean_str(_text(title.group(1))),
            "industry": clean_str(_text(industry.group(1))) if industry else None,
            "job_type": clean_str(_text(kind_place.group(1)).rstrip(":")) if kind_place else None,
            "location": clean_str(re.sub(r"\s+,", ",", _text(kind_place.group(2)))) if kind_place else None,
        })
    return list(jobs.values())


def _lines(page_html: str) -> str:
    body = re.sub(r"<(script|style|noscript)\b.*?</\1>|<!--.*?-->", " ", page_html or "", flags=re.I | re.S)
    body = re.sub(r"<br\s*/?>|</(p|div|li|h\d|ul|ol|tr)>", "\n", body, flags=re.I)
    body = re.sub(r"<li\b[^>]*>", "\n• ", body, flags=re.I)
    text = html_lib.unescape(re.sub(r"<[^>]+>", " ", body)).replace("\xa0", " ")
    out: list[str] = []
    for ln in (re.sub(r"[ \t]+", " ", x).strip() for x in text.split("\n")):
        if ln or (out and out[-1]):
            out.append(ln)
    return "\n".join(out).strip()


def parse_job_page(page_html: str) -> dict:
    """Salary, end date and description from a job page."""
    text = _lines(page_html)
    flat = re.sub(r"\s+", " ", text)
    job: dict = {}
    m = re.search(r"Salary Range\s*:?\s*([\d.,]+\s*(?:-\s*[\d.,]+)?)(?:[^\dA-Za-z]{0,12}(Per\s+\w+))?", flat, re.I)
    job["salary"] = clean_str(" ".join(p for p in (m.group(1), m.group(2)) if p)) if m else None
    m = re.search(r"End Date\s*:?\s*(\d{4}-\d{2}-\d{2})", flat, re.I)
    job["end_date"] = m.group(1) if m else None
    start = None
    for marker in ("Days Left", "End Date", "Job Code"):
        i = text.find(marker)
        if i >= 0:
            nl = text.find("\n", i)
            start = nl if nl >= 0 else i
            break
    desc = None
    if start is not None:
        rest = text[start:]
        rest = re.sub(r"^\s*(?::?\s*-?\d+\s*)?", "", rest)  # the days-left number
        rest = re.sub(r"^\s*apply\s*\n", "", rest, flags=re.I)  # the Apply button
        end = _DESC_END.search(rest)
        rest = rest[:end.start()] if end else rest
        rest = re.sub(r"•\s*\n+\s*", "• ", rest)  # a bullet and its text on one line
        rest = _PHONE.sub("", _EMAIL.sub("", rest))
        rest = re.sub(r"\n{3,}", "\n\n", rest)
        desc = rest.strip()[:12000] or None
    job["description"] = desc
    return job


def _get(session: requests.Session, url: str) -> requests.Response:
    try:
        resp = session.get(url, timeout=TIMEOUT, headers={"Accept": BROWSER_ACCEPT})
    except (requests.Timeout, requests.ConnectionError) as e:
        raise RuntimeError(f"collabera: {url} did not answer ({type(e).__name__})")
    if resp.status_code in (401, 403, 429):
        raise Blocked(f"collabera: {url} refused ({resp.status_code})")
    return resp


def list_jobs(session: requests.Session, slug: str) -> list[dict]:
    resp = _get(session, list_url(slug))
    if resp.status_code in (404, 410):
        raise SiteNotFound(f"collabera: job list gone ({resp.status_code})")
    if resp.status_code != 200:
        raise RuntimeError(f"collabera: job list answered {resp.status_code}")
    jobs = parse_cards(resp.text or "")
    if not jobs:
        raise Blocked("collabera: no job cards on the page")
    return jobs


def site_total(session: requests.Session, slug: str) -> int | None:
    try:
        _rules(session, slug)
        return len(list_jobs(session, slug))
    except Exception:
        return None


def fetch_site(session: requests.Session, slug: str, max_age_days: int | None = None,
               known_ids: set[str] | None = None, max_new: int | None = None, remembered: set[str] | None = None,
               **_) -> tuple[list[dict], int, list[str]]:
    """(new jobs, jobs on the list, IDs of stored jobs listed again). See the module notes for dates."""
    _check_slug(slug)
    rules = _rules(session, slug)
    delay = max(DELAY, rules.crawl_delay or 0)
    known_ids = known_ids or set()
    remembered = remembered or set()
    listed = list_jobs(session, slug)
    ids = [j["id"] for j in listed]
    seen = [i for i in ids if i in known_ids]
    if not known_ids and not remembered:  # first run: what is listed now was posted before we started
        with _lock:
            LAST_LISTED[slug] = ids
        return [], len(listed), seen
    now = datetime.now(timezone.utc).isoformat()
    jobs: list[dict] = []
    done: list[str] = []
    opened = 0
    for row in listed:
        jid = row["id"]
        if jid in known_ids or jid in remembered:
            done.append(jid)
            continue
        if opened >= MAX_DETAILS or (max_new is not None and len(jobs) >= max_new):
            break
        job = {**row, "first_seen": now, "url": job_url(jid)}
        if rules.allows(job["url"]):
            time.sleep(delay)
            opened += 1
            resp = _get(session, job["url"])
            if resp.status_code == 200:
                job.update(parse_job_page(resp.text or ""))
        done.append(jid)
        jobs.append(job)
    with _lock:
        LAST_LISTED[slug] = done
    return jobs, len(listed), seen


def posted_at(job: dict) -> datetime | None:
    try:
        return datetime.fromisoformat(job.get("first_seen"))
    except (TypeError, ValueError):
        return None


def _pay(value: str | None) -> tuple[float | None, float | None, str | None, str | None]:
    text = clean_str(value)
    if not text:
        return None, None, None, None
    nums = [float(n.replace(",", "")) for n in re.findall(r"\d[\d,]*(?:\.\d+)?", text)]
    nums = [n for n in nums if n > 0]
    if not nums:
        return None, None, None, None
    low = text.lower()
    period = "hour" if "hour" in low else "year" if ("year" in low or "annum" in low) else "month" if "month" in low else None
    return min(nums), max(nums), "USD", period


def norm_collabera(job: dict, company: str = "Collabera", slug: str = HOST) -> dict:
    from app.ingest.countries import country_of

    location = clean_str(job.get("location"))
    low, high, currency, period = _pay(job.get("salary"))
    lines = [f"Job code: {job.get('id')}"]
    for label, key in (("Job type", "job_type"), ("Pay", "salary"), ("Industry", "industry"), ("Apply by", "end_date")):
        if clean_str(job.get(key)):
            lines.append(f"{label}: {clean_str(job.get(key))}")
    description = "\n".join(lines)
    if clean_str(job.get("description")):
        description += "\n\n" + job["description"].strip()
    country = "United States" if location and re.search(r",\s*US$", location) else (country_of(location) if location else None)
    url = clean_str(job.get("url")) or job_url(job.get("id"))
    kind = (job.get("job_type") or "").lower()
    return {
        "source_job_id": clean_str(job.get("id")),
        "title": clean_str(job.get("title")),
        "company": company or "Collabera",
        "location_raw": location,
        "countries_allowed": country,
        "timezones": None,
        "employment_type": "Contract" if "contract" in kind else ("Full-time" if "full" in kind or "direct" in kind else None),
        "seniority": None,
        "salary_min": low,
        "salary_max": high,
        "currency": currency,
        "salary_period": period,
        "workplace_type": "remote" if re.search(r"\bremote\b", f"{location or ''} {job.get('title') or ''}", re.I) else None,
        "tags": clean_str(job.get("industry")),
        "description": description,
        "job_url": url,
        "apply_url": url,
        "posted_at": posted_at(job),
    }
