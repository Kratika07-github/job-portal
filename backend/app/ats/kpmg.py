"""
KPMG US (KPMG LLP): the job search on www.kpmguscareers.com (the firm's own careers site; applying goes on to
Avature). KPMG in India's Global Services jobs are a separate Oracle board (app/ats/oracle.py,
ejgk.fa.em2.oraclecloud.com|CX_3R); KPMG in India's own portal (TalentRecruit) answers 403 and is not read.

A board is the whole site: slug "www.kpmguscareers.com".

  list     GET https://www.kpmguscareers.com/job-search/?spage=1, 2, ... (12 jobs a page, no total shown)
           -> job IDs from the links /jobdetail/?jobId=139507 ; paging stops at the first page with no new ID
  job page GET https://www.kpmguscareers.com/jobdetail/?jobId=139507 for each NEW job
           -> schema.org JobPosting: title, description, place (city, state)

Dates: datePosted is not the posting day. On 24 Nov 2026 every job showed "Nov 1, 2026" (validThrough Nov 30):
the site resets it each month. So a job's time is when we first saw its ID on the list. The first run of the
board (nothing stored, nothing remembered) only remembers every listed ID and stores nothing: those jobs were
posted before we started. After that, an ID not seen before is a new job.

The list is not ordered by date, so every run reads all of it (about 70 pages) and runs every 6 hours. The IDs a
run has seen are remembered on the board (ats_boards.seen_ids), so a job page is opened once, for new jobs only
(at most MAX_DETAILS a run; the rest wait for the next run).
robots.txt is checked for the list and the job pages. Requests are at least DELAY seconds apart. A 403/429 or a
bot challenge stops the run (Blocked); it is never worked around.
"""

from __future__ import annotations

import re
import threading
import time
from datetime import datetime, timedelta, timezone

import requests

from app.ats.careerpage import _get, _parse_date, parse_job_page
from app.ats.feed_boards import Blocked as _FeedBlocked
from app.ingest.connectors import clean_str

HOST = "www.kpmguscareers.com"
BOARDS = (HOST,)
LIST = f"https://{HOST}/job-search/?spage={{page}}"
DETAIL = f"https://{HOST}/jobdetail/?jobId={{id}}"
MAX_PAGES = 150
MAX_DETAILS = 250  # job pages opened per run
DELAY = 1.0
COUNTRY = "United States"
_JOB_ID = re.compile(r"jobdetail/?\?jobId=(\d+)", re.I)

LAST_LISTED: dict[str, list[str]] = {}  # slug -> job IDs decided this run (for ats_boards.seen_ids)
_lock = threading.Lock()


class SiteNotFound(RuntimeError):
    """Not the KPMG US board."""


class RobotsDisallowed(RuntimeError):
    """robots.txt does not allow the job search or the job pages (skipped this run, not switched off)."""


class Blocked(_FeedBlocked):
    """The site refused us or asked for a bot challenge: not worked around."""


def _check_slug(slug: str) -> None:
    if (slug or "").strip().lower() not in BOARDS:
        raise SiteNotFound(f"kpmg/{slug}: unknown board (only {HOST})")


def list_url(slug: str, page: int = 1) -> str:
    _check_slug(slug)
    return LIST.format(page=page)


def job_url(job_id: str) -> str:
    return DETAIL.format(id=job_id)


def _rules(session: requests.Session, slug: str):
    from app.ingest.robots import DEFAULT

    rules = DEFAULT.rules(session, HOST)
    if rules.state == "no answer":
        raise RobotsDisallowed(f"kpmg/{slug}: robots.txt did not answer")
    for url in (list_url(slug, 2), job_url("1")):
        if not rules.allows(url):
            raise RobotsDisallowed(f"kpmg/{slug}: robots.txt does not allow {url}")
    return rules


def _page(session: requests.Session, slug: str, n: int) -> list[str]:
    resp = _get(session, list_url(slug, n))
    if resp is None:
        raise RuntimeError(f"kpmg/{slug}: page {n} did not answer")
    text = resp.text or ""
    if resp.status_code in (401, 403, 429) or '"code":"challenge"' in text:
        raise Blocked(f"kpmg/{slug}: refused ({resp.status_code})")
    if resp.status_code != 200:
        raise RuntimeError(f"kpmg/{slug}: page {n} answered {resp.status_code}")
    return list(dict.fromkeys(_JOB_ID.findall(text)))


def list_jobs(session: requests.Session, slug: str, delay: float = DELAY) -> list[str]:
    """Every job ID on the job search, in list order."""
    ids: list[str] = []
    seen: set[str] = set()
    for n in range(1, MAX_PAGES + 1):
        if n > 1:
            time.sleep(delay)
        fresh = [i for i in _page(session, slug, n) if i not in seen]
        if not fresh:
            break
        seen.update(fresh)
        ids.extend(fresh)
    return ids


def parse_date(text) -> datetime | None:
    """'Nov 1, 2026' / 'November 1, 2026' / ISO -> datetime (UTC)."""
    value = clean_str(text)
    if not value:
        return None
    for fmt in ("%b %d, %Y", "%B %d, %Y", "%b. %d, %Y"):
        try:
            return datetime.strptime(value, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return _parse_date(value)


def posted_at(job: dict) -> datetime | None:
    """When we first saw the job (the site's datePosted is a monthly reset date, see the module notes)."""
    return _parse_date(job.get("first_seen"))


def site_total(session: requests.Session, slug: str) -> int | None:
    try:
        rules = _rules(session, slug)
        return len(list_jobs(session, slug, max(DELAY, rules.crawl_delay or 0)))
    except Exception:
        return None


def fetch_site(session: requests.Session, slug: str, max_age_days: int | None = None,
               known_ids: set[str] | None = None, max_new: int | None = None, remembered: set[str] | None = None,
               **_) -> tuple[list[dict], int, list[str]]:
    """(new recent jobs, jobs on the list, IDs of stored jobs listed again)."""
    _check_slug(slug)
    rules = _rules(session, slug)
    delay = max(DELAY, rules.crawl_delay or 0)
    known_ids = known_ids or set()
    remembered = remembered or set()

    listed = list_jobs(session, slug, delay)
    seen = [i for i in listed if i in known_ids]
    if not known_ids and not remembered:  # first run: what is listed now was posted before we started
        with _lock:
            LAST_LISTED[slug] = list(listed)
        return [], len(listed), seen
    now = datetime.now(timezone.utc)
    jobs: list[dict] = []
    done: list[str] = []  # IDs decided this run (already known, or read now)
    opened = 0
    for job_id in listed:
        if job_id in known_ids or job_id in remembered:
            done.append(job_id)
            continue
        if opened >= MAX_DETAILS or (max_new is not None and len(jobs) >= max_new):
            break  # the rest is read next run (not remembered yet)
        url = job_url(job_id)
        if not rules.allows(url):
            done.append(job_id)
            continue
        time.sleep(delay)
        opened += 1
        resp = _get(session, url)
        if resp is not None and resp.status_code in (403, 429):
            raise Blocked(f"kpmg/{slug}: job page refused ({resp.status_code})")
        if resp is None or resp.status_code != 200:
            continue  # tried again next run
        done.append(job_id)
        job = {"id": job_id, "url": url, **parse_job_page(resp.text or ""), "first_seen": now.isoformat()}
        jobs.append(job)
    with _lock:
        LAST_LISTED[slug] = done
    return jobs, len(listed), seen


def _location(job: dict) -> str | None:
    place = clean_str(job.get("location"))
    if not place:
        return None
    parts = [p.strip() for p in place.split(",") if p.strip()]
    return ", ".join(parts) or None


def norm_kpmg(job: dict, company: str = "KPMG", slug: str = HOST) -> dict:
    title = clean_str(job.get("title"))
    location = _location(job)
    text = f"{location or ''} {title or ''}"
    url = clean_str(job.get("url")) or job_url(str(job.get("id")))
    return {
        "source_job_id": clean_str(job.get("id")),
        "title": title,
        "company": company or "KPMG",
        "location_raw": location,
        "countries_allowed": clean_str(job.get("country")) or COUNTRY,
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
        "job_url": url,
        "apply_url": url,
        "posted_at": posted_at(job),
    }
