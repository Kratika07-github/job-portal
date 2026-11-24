"""
Atlassian: the job list on www.atlassian.com/company/careers/all-jobs (every open job is in the page itself).

A board is the whole site: slug "www.atlassian.com".

  GET https://www.atlassian.com/company/careers/all-jobs
  -> HTML whose data holds, for every job, {"fields": {"applyUrl": "https://careers-americas.icims.com/jobs/29781/
     head-of-america%27s-partner-sales/job?mode=apply", "category": "Sales", "id": "29781",
     "locations": ["Remote - Americas - Remote", ...], "portalId": "111", "title": "...", ...}}

robots.txt disallows /company/careers/detail/* (the job pages): they are never opened. The list page is allowed and is
the only request. The list has no posting date, so (like Tech Mahindra) a job's time is when we first saw it: the
first run only remembers every job ID and stores nothing; after that a new ID is a new job (ats_boards.seen_ids).
A job's link is its iCIMS job page (the apply link without "?mode=apply"). A 403/429 stops the run (Blocked).
"""

from __future__ import annotations

import json
import re
import threading
from datetime import datetime, timezone
from urllib.parse import urlsplit, urlunsplit

import requests

from app.ats.feed_boards import Blocked as _FeedBlocked
from app.ingest.connectors import clean_str

HOST = "www.atlassian.com"
BOARDS = (HOST, "atlassian.com")
LIST_URL = f"https://{HOST}/company/careers/all-jobs"
TIMEOUT = (15, 90)
BROWSER_ACCEPT = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
_FIELDS = re.compile(r'"fields"\s*:\s*(?=\{\s*"applyUrl")')

LAST_LISTED: dict[str, list[str]] = {}  # slug -> job IDs decided this run (for ats_boards.seen_ids)
_lock = threading.Lock()


class SiteNotFound(RuntimeError):
    """Not the Atlassian board, or its job list is gone."""


class RobotsDisallowed(RuntimeError):
    """robots.txt does not allow the job list (skipped this run, not switched off)."""


class Blocked(_FeedBlocked):
    """The site refused us: not worked around."""


def _check_slug(slug: str) -> None:
    if (slug or "").strip().lower() not in BOARDS:
        raise SiteNotFound(f"atlassian/{slug}: unknown board (only {HOST})")


def list_url(slug: str = HOST) -> str:
    _check_slug(slug)
    return LIST_URL


def _rules(session: requests.Session, slug: str):
    from app.ingest.robots import DEFAULT

    rules = DEFAULT.rules(session, HOST)
    if rules.state == "no answer":
        raise RobotsDisallowed(f"atlassian/{slug}: robots.txt did not answer")
    if not rules.allows(list_url(slug)):
        raise RobotsDisallowed(f"atlassian/{slug}: robots.txt does not allow the job list")
    return rules


def parse_jobs(page_html: str) -> list[dict]:
    """Every job object in the page (each ID once)."""
    decoder = json.JSONDecoder()
    jobs: dict[str, dict] = {}
    for m in _FIELDS.finditer(page_html or ""):
        try:
            obj, _ = decoder.raw_decode(page_html, m.end())
        except ValueError:
            continue
        if not isinstance(obj, dict):
            continue
        jid = clean_str(obj.get("id"))
        if jid and clean_str(obj.get("title")):
            jobs.setdefault(jid, obj)
    return list(jobs.values())


def list_jobs(session: requests.Session, slug: str) -> list[dict]:
    try:
        resp = session.get(list_url(slug), timeout=TIMEOUT, headers={"Accept": BROWSER_ACCEPT})
    except (requests.Timeout, requests.ConnectionError) as e:
        raise RuntimeError(f"atlassian: job list did not answer ({type(e).__name__})")
    if resp.status_code in (401, 403, 429):
        raise Blocked(f"atlassian: job list refused ({resp.status_code})")
    if resp.status_code in (404, 410):
        raise SiteNotFound(f"atlassian: job list gone ({resp.status_code})")
    if resp.status_code != 200:
        raise RuntimeError(f"atlassian: job list answered {resp.status_code}")
    jobs = parse_jobs(resp.text or "")
    if not jobs:
        raise Blocked("atlassian: no job data on the page")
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
    _rules(session, slug)
    known_ids = known_ids or set()
    remembered = remembered or set()
    listed = list_jobs(session, slug)
    ids = [clean_str(j.get("id")) for j in listed]
    seen = [i for i in ids if i in known_ids]
    if not known_ids and not remembered:  # first run: what is listed now was posted before we started
        with _lock:
            LAST_LISTED[slug] = ids
        return [], len(listed), seen
    now = datetime.now(timezone.utc).isoformat()
    jobs: list[dict] = []
    done: list[str] = []
    for job, jid in zip(listed, ids):
        if jid in known_ids or jid in remembered:
            done.append(jid)
            continue
        if max_new is not None and len(jobs) >= max_new:
            break  # the rest next run (not remembered yet)
        done.append(jid)
        jobs.append({**job, "first_seen": now})
    with _lock:
        LAST_LISTED[slug] = done
    return jobs, len(listed), seen


def posted_at(job: dict) -> datetime | None:
    try:
        return datetime.fromisoformat(job.get("first_seen"))
    except (TypeError, ValueError):
        return None


def job_url(job: dict) -> str | None:
    url = clean_str(job.get("applyUrl"))
    if not url:
        return None
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


def _places(job: dict) -> list[tuple[str, str | None]]:
    """[(place, country or region)] from 'Sydney - Australia - Sydney, 2000 Australia'."""
    out: list[tuple[str, str | None]] = []
    for loc in job.get("locations") or []:
        text = clean_str(loc)
        if not text:
            continue
        parts = [p.strip() for p in text.split(" - ") if p.strip()]
        city = parts[0] if parts else text
        area = parts[1] if len(parts) > 1 else None
        out.append((city if not area or area == city else f"{city}, {area}", area))
    return out


def norm_atlassian(job: dict, company: str = "Atlassian", slug: str = HOST) -> dict:
    from app.ingest.countries import country_of

    places = _places(job)
    location = "; ".join(dict.fromkeys(p for p, _ in places)) or None
    countries = [c for c in dict.fromkeys(country_of(a) for _, a in places if a) if c]
    remote = any(p.lower().startswith("remote") for p, _ in places)
    category = clean_str(job.get("category"))
    lines = [f"Job ID: {clean_str(job.get('id'))}"]
    if category:
        lines.append(f"Team: {category}")
    if location:
        lines.append(f"Locations: {location}")
    url = job_url(job)
    return {
        "source_job_id": clean_str(job.get("id")),
        "title": clean_str(job.get("title")),
        "company": company or "Atlassian",
        "location_raw": location,
        "countries_allowed": countries[0] if len(countries) == 1 else ("Multiple" if countries else None),
        "timezones": None,
        "employment_type": None,
        "seniority": None,
        "salary_min": None,
        "salary_max": None,
        "currency": None,
        "salary_period": None,
        "workplace_type": "remote" if remote else None,
        "tags": category,
        "description": "\n".join(lines),
        "job_url": url,
        "apply_url": url,
        "posted_at": posted_at(job),
    }
