"""
Workday public careers API (the JSON API behind *.myworkdayjobs.com pages; no key, no scraping).

A Workday "board" is one careers site, written as a slug:  tenant|wdN|site   e.g. nvidia|wd5|NVIDIAExternalCareerSite

  list:    POST https://{tenant}.{wdN}.myworkdayjobs.com/wday/cxs/{tenant}/{site}/jobs
           body {"appliedFacets": {}, "limit": 20, "offset": N, "searchText": ""}   (20 is the maximum)
           -> {"total", "jobPostings": [{title, externalPath, locationsText, postedOn, bulletFields}]}
           Postings come newest first; "total" is only filled on the first page.
  detail:  GET  https://{tenant}.{wdN}.myworkdayjobs.com/wday/cxs/{tenant}/{site}{externalPath}
           -> {"jobPostingInfo": {jobDescription, startDate, timeType, remoteType, location, externalUrl, ...}}

No database code here, so it can be tested on its own.
"""

from __future__ import annotations

import re
import time
from datetime import datetime, timedelta, timezone

import requests

from app.ingest.connectors import clean_str, html_to_text, join_list, to_datetime

PAGE_SIZE = 20
MAX_PAGES = 60  # safety cap: 1,200 postings per site and run
TIMEOUT = (10, 30)
MAX_WAIT_SECONDS = 30


class SiteNotFound(RuntimeError):
    """The Workday site does not exist (HTTP 404 / 422)."""


def parse_slug(slug: str) -> tuple[str, str, str]:
    parts = slug.split("|")
    if len(parts) != 3 or not all(parts):
        raise ValueError(f"not a Workday slug (tenant|wdN|site): {slug!r}")
    return parts[0], parts[1], parts[2]


def base_url(slug: str) -> str:
    tenant, wd, _ = parse_slug(slug)
    return f"https://{tenant}.{wd}.myworkdayjobs.com"


def api_url(slug: str) -> str:
    tenant, _, site = parse_slug(slug)
    return f"{base_url(slug)}/wday/cxs/{tenant}/{site}"


def public_url(slug: str, external_path: str | None) -> str | None:
    if not external_path:
        return None
    _, _, site = parse_slug(slug)
    return f"{base_url(slug)}/{site}{external_path}"


_DAYS = re.compile(r"(\d+)\+?\s*day", re.I)
_ID_LIKE = re.compile(r"^(?=.*\d)[A-Za-z0-9_.\-]{3,40}$")


def posted_days_ago(text: str | None) -> int | None:
    """'Posted Today' -> 0, 'Posted Yesterday' -> 1, 'Posted 5 Days Ago' -> 5, 'Posted 30+ Days Ago' -> 30."""
    if not text:
        return None
    t = text.lower().replace(" ", "")
    if "today" in t:
        return 0
    if "yesterday" in t:
        return 1
    m = _DAYS.search(text)
    return int(m.group(1)) if m else None


def _request(session: requests.Session, method: str, url: str, json_body=None, retries: int = 3):
    for attempt in range(1, retries + 1):
        try:
            resp = session.request(method, url, json=json_body, timeout=TIMEOUT)
        except (requests.Timeout, requests.ConnectionError):
            if attempt == retries:
                return None
            time.sleep(2 * attempt)
            continue
        if resp.status_code == 429 or resp.status_code >= 500:
            if attempt == retries:
                return resp
            retry_after = resp.headers.get("Retry-After", "")
            wait = int(retry_after) if retry_after.isdigit() else 5 * attempt
            time.sleep(min(wait, MAX_WAIT_SECONDS))
            continue
        return resp
    return None


def list_page(session: requests.Session, slug: str, offset: int) -> dict:
    resp = _request(session, "POST", f"{api_url(slug)}/jobs",
                    {"appliedFacets": {}, "limit": PAGE_SIZE, "offset": offset, "searchText": ""})
    if resp is None:
        raise RuntimeError(f"workday/{slug}: network error")
    if resp.status_code in (404, 410, 422):
        raise SiteNotFound(f"workday/{slug}: site not found ({resp.status_code})")
    resp.raise_for_status()
    data = resp.json()
    if not isinstance(data, dict) or not isinstance(data.get("jobPostings"), list):
        raise RuntimeError(f"workday/{slug}: unexpected response")
    return data


def site_total(session: requests.Session, slug: str) -> int | None:
    """Open jobs on a site (one small request), or None when the site does not answer."""
    resp = _request(session, "POST", f"{api_url(slug)}/jobs",
                    {"appliedFacets": {}, "limit": 1, "offset": 0, "searchText": ""}, retries=2)
    if resp is None or resp.status_code != 200:
        return None
    try:
        return int(resp.json().get("total") or 0)
    except (ValueError, AttributeError, TypeError):
        return None


def listing_key(posting: dict) -> str | None:
    """Job ID as shown in the listing (the requisition ID), used to recognise jobs we already have."""
    bullets = posting.get("bulletFields") if isinstance(posting.get("bulletFields"), list) else []
    first = clean_str(bullets[0]) if bullets else None
    if first and _ID_LIKE.match(first):  # e.g. JR2009084, R-12345 (some sites put a location here instead)
        return first
    return clean_str(posting.get("externalPath"))


def fetch_site(session: requests.Session, slug: str, max_age_days: int | None = None,
               with_details: bool = True, delay: float = 0.2, known_ids: set[str] | None = None,
               stop_at_known: bool = False, max_new: int | None = None) -> tuple[list[dict], int, list[str]]:
    """
    New postings of one site, newest first. Returns (new jobs with details, total open jobs, IDs of known jobs seen).

    max_age_days  postings older than this are skipped; paging stops after two pages with nothing recent
    known_ids     listing IDs already in the database: not returned again and no detail request is made
    stop_at_known paging also stops after two pages with only known postings (use when the last run is recent)
    max_new       at most this many new jobs per run (the newest first)
    Sites that do not list newest first are detected and read up to MAX_PAGES instead of stopping early.
    """
    known_ids = known_ids or set()
    jobs: list[dict] = []
    seen_known: list[str] = []
    total = 0
    unsorted = False
    prev_days = None
    quiet_pages = 0  # consecutive pages with nothing recent (or nothing new)
    for page in range(MAX_PAGES):
        data = list_page(session, slug, page * PAGE_SIZE)
        if page == 0:
            total = int(data.get("total") or 0)
        postings = [p for p in data["jobPostings"] if isinstance(p, dict)]
        if not postings:
            break
        fresh = new = 0
        for p in postings:
            days = posted_days_ago(p.get("postedOn"))
            if days is not None:
                if prev_days is not None and days < prev_days:
                    unsorted = True  # a newer posting after an older one
                prev_days = days
            if max_age_days is not None and (days is None or days > max_age_days):
                continue
            fresh += 1
            key = listing_key(p)
            if key and key in known_ids:
                seen_known.append(key)
                continue
            if max_new is not None and len(jobs) >= max_new:
                continue
            new += 1
            jobs.append({**p, "_days_ago": days})

        nothing_recent = max_age_days is not None and fresh == 0
        # with an age limit, pages of stored jobs do not end the run: jobs left over by max_new are still reached
        nothing_new = stop_at_known and new == 0 and max_age_days is None
        quiet_pages = quiet_pages + 1 if (nothing_recent or nothing_new) else 0
        if not unsorted and quiet_pages >= 2:
            break  # newest first: the rest is older or already known
        if not unsorted and max_new is not None and len(jobs) >= max_new:
            break
        if len(postings) < PAGE_SIZE or (page + 1) * PAGE_SIZE >= total > 0:
            break
        time.sleep(delay)

    if with_details:
        for job in jobs:
            path = job.get("externalPath")
            if not path:
                continue
            resp = _request(session, "GET", f"{api_url(slug)}{path}", retries=2)
            if resp is not None and resp.status_code == 200:
                try:
                    job["_detail"] = resp.json().get("jobPostingInfo") or {}
                except ValueError:
                    pass
            time.sleep(delay)
    return jobs, total, seen_known


def posted_at(job: dict, now: datetime | None = None) -> datetime | None:
    """Posting time from 'Posted N Days Ago' (relative to now), used for the date filter."""
    days = job.get("_days_ago")
    if days is None:
        days = posted_days_ago(job.get("postedOn"))
    if days is None:
        return None
    return (now or datetime.now(timezone.utc)) - timedelta(days=days)


def _workplace(value) -> str | None:
    v = str(value or "").strip().lower().replace("-", "").replace(" ", "")
    if v in ("remote", "fullyremote"):
        return "remote"
    if v in ("hybrid", "flexible"):
        return "hybrid"
    if v in ("onsite", "inoffice", "office"):
        return "onsite"
    return None


def norm_workday(job: dict, company: str, slug: str = "") -> dict:
    d = job.get("_detail") if isinstance(job.get("_detail"), dict) else {}
    req_id = listing_key(job) or clean_str(d.get("jobReqId"))
    locations = join_list([d.get("location"), *(d.get("additionalLocations") or [])]) or clean_str(job.get("locationsText"))
    start = to_datetime(d.get("startDate")) if d.get("startDate") else None
    url = clean_str(d.get("externalUrl")) or (public_url(slug, job.get("externalPath")) if slug else None)
    return {
        "source_job_id": req_id or clean_str(job.get("externalPath")),
        "title": clean_str(d.get("title")) or clean_str(job.get("title")),
        "company": company,
        "location_raw": locations,
        "countries_allowed": None,
        "timezones": None,
        "employment_type": clean_str(d.get("timeType")),
        "seniority": None,
        "salary_min": None,
        "salary_max": None,
        "currency": None,
        "salary_period": None,
        "workplace_type": _workplace(d.get("remoteType")),
        "tags": None,
        "description": html_to_text(d.get("jobDescription")),
        "job_url": url,
        "apply_url": url,
        "posted_at": start or posted_at(job),
    }
