"""
Connectors for public remote-job APIs (official JSON APIs, no scraping, no API key).

Each connector has:
  fetch(session, opts) -> (raw_payload, list_of_raw_jobs)
  normalise(job)       -> dict in the common job format (missing fields = None)

This module has no database code, so it can be tested on its own.
"""

from __future__ import annotations

import html
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from html.parser import HTMLParser
from typing import Any, Callable

import requests

TIMEOUT = 30
MAX_RETRIES = 4


@dataclass
class FetchOptions:
    user_agent: str = "Ziventra-JobResearch/0.1"
    jobicy_count: int = 100
    himalayas_limit: int = 500
    himalayas_delay_seconds: float = 1.0
    ats_delay_seconds: float = 0.3
    ats_workers: int = 6
    ats_posted_within_days: int = 0  # 0 = keep every open job
    ats_max_boards: int = 0  # 0 = all boards
    workday_max_new: int = 300  # 0 = no limit
    ats_etag_max_age_hours: int = 72  # 0 = always download in full
    smartrecruiters_workers: int = 4
    smartrecruiters_others_hours: int = 12
    feed_others_hours: int = 12  # Personio/Teamtailor boards of non-target companies: read every N hours
    feed_max_boards: int = 600  # ... and at most N of them per run (0 = no limit)
    workable_locations: str = "United States"  # comma-separated; "" = every country
    workable_delay_seconds: float = 2.0  # pause between Workable search pages
    fetch_max_minutes: str = ""  # "smartrecruiters=20": stop asking new boards of that source after N minutes
    known_ids: set = field(default_factory=set)  # source_job_ids already stored (set by the sync for Workable)


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

class _TextExtractor(HTMLParser):
    BLOCK_TAGS = {"p", "div", "br", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "tr"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag == "li":
            self.parts.append("\n- ")
        elif tag in self.BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def html_to_text(value: Any) -> str | None:
    if value in (None, ""):
        return None
    text = str(value)
    if "<" in text and ">" in text:
        parser = _TextExtractor()
        try:
            parser.feed(text)
            parser.close()
            text = "".join(parser.parts)
        except Exception:
            text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    text = text.strip()
    return text or None


def pick(d: dict, *keys: str) -> Any:
    for key in keys:
        value = d.get(key)
        if value not in (None, "", [], {}):
            return value
    return None


def join_list(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (list, tuple)):
        items = []
        for v in value:
            if isinstance(v, dict):
                v = pick(v, "name", "title", "label", "value")
            if v not in (None, ""):
                items.append(str(v).strip())
        return "; ".join(items) or None
    text = str(value).strip()
    return text or None


def to_float(value: Any) -> float | None:
    if value in (None, "", 0, "0"):
        return None
    try:
        num = float(str(value).replace(",", ""))
    except ValueError:
        return None
    return num if num > 0 else None


def to_datetime(value: Any) -> datetime | None:
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)) or (isinstance(value, str) and value.isdigit()):
        ts = float(value)
        if ts > 1e12:
            ts /= 1000
        return datetime.fromtimestamp(ts, tz=timezone.utc)
    text = str(value).strip().replace("Z", "+0000")
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S.%f%z", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(text, fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except ValueError:
            continue
    return None


_PERIODS = {
    "hour": "hour", "hourly": "hour", "hr": "hour", "per hour": "hour",
    "day": "day", "daily": "day", "per day": "day",
    "week": "week", "weekly": "week", "per week": "week",
    "month": "month", "monthly": "month", "mo": "month", "per month": "month",
    "year": "year", "yearly": "year", "annual": "year", "annually": "year", "yr": "year", "per year": "year",
}

# Field names an API may use for the salary period (checked in this order)
PERIOD_KEYS = ("salaryPeriod", "salary_period", "salaryInterval", "salaryType", "compensationPeriod", "payPeriod", "period")


def normalise_period(value: Any) -> str | None:
    if value in (None, ""):
        return None
    return _PERIODS.get(str(value).strip().lower())


def clean_str(value: Any) -> str | None:
    if value in (None, ""):
        return None
    text = str(value).strip()
    return text or None


def make_session(user_agent: str) -> requests.Session:
    session = requests.Session()
    session.headers.update({"User-Agent": user_agent, "Accept": "application/json"})
    return session


def get_json(session: requests.Session, url: str, params: dict | None = None, log: Callable[[str], None] = print) -> Any:
    """GET with retries on timeouts, 429 and 5xx. Respects Retry-After."""
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            resp = session.get(url, params=params, timeout=TIMEOUT)
        except (requests.Timeout, requests.ConnectionError) as exc:
            if attempt == MAX_RETRIES:
                raise
            wait = 2 ** attempt
            log(f"    network error ({exc.__class__.__name__}), retrying in {wait}s")
            time.sleep(wait)
            continue

        if resp.status_code == 429 or resp.status_code >= 500:
            if attempt == MAX_RETRIES:
                resp.raise_for_status()
            retry_after = resp.headers.get("Retry-After", "")
            wait = min(int(retry_after) if retry_after.isdigit() else 5 * attempt, 60)
            log(f"    HTTP {resp.status_code}, waiting {wait}s before retry")
            time.sleep(wait)
            continue

        resp.raise_for_status()
        return resp.json()
    raise RuntimeError(f"Failed to fetch {url}")


# --------------------------------------------------------------------------- #
# Jobicy
# --------------------------------------------------------------------------- #

def fetch_jobicy(session: requests.Session, opts: FetchOptions) -> tuple[Any, list[dict]]:
    payload = get_json(session, "https://jobicy.com/api/v2/remote-jobs", params={"count": opts.jobicy_count})
    jobs = payload.get("jobs", []) if isinstance(payload, dict) else []
    return payload, jobs


def norm_jobicy(job: dict) -> dict:
    return {
        "source_job_id": clean_str(pick(job, "id")),
        "title": html_to_text(pick(job, "jobTitle", "title")),
        "company": html_to_text(pick(job, "companyName", "company")),
        "location_raw": join_list(pick(job, "jobGeo", "location")),
        "countries_allowed": None,  # Jobicy gives a region string, kept in location_raw
        "timezones": None,
        "employment_type": join_list(pick(job, "jobType")),
        "seniority": join_list(pick(job, "jobLevel")),
        "salary_min": to_float(pick(job, "annualSalaryMin", "salaryMin")),
        "salary_max": to_float(pick(job, "annualSalaryMax", "salaryMax")),
        "currency": clean_str(pick(job, "salaryCurrency")),
        # Explicit period if Jobicy sends one; otherwise its annualSalary* fields are yearly by name.
        "salary_period": normalise_period(pick(job, *PERIOD_KEYS))
        or ("year" if pick(job, "annualSalaryMin", "annualSalaryMax") not in (None, 0, "0") else None),
        "workplace_type": "remote",  # remote-only job board
        "tags": join_list(pick(job, "jobIndustry", "tags")),
        "description": html_to_text(pick(job, "jobDescription", "jobExcerpt", "description")),
        "job_url": clean_str(pick(job, "url")),
        "apply_url": clean_str(pick(job, "applicationLink", "url")),
        "posted_at": to_datetime(pick(job, "pubDate", "date")),
    }


# --------------------------------------------------------------------------- #
# Himalayas
# --------------------------------------------------------------------------- #

def fetch_himalayas(session: requests.Session, opts: FetchOptions) -> tuple[Any, list[dict]]:
    url = "https://himalayas.app/jobs/api"
    page_size = 20  # Himalayas returns at most 20 jobs per request
    pages: list[Any] = []
    jobs: list[dict] = []
    offset = 0
    total = None
    while len(jobs) < opts.himalayas_limit:
        payload = get_json(session, url, params={"limit": page_size, "offset": offset})
        pages.append(payload)
        batch = payload.get("jobs", []) if isinstance(payload, dict) else []
        if total is None and isinstance(payload, dict):
            total = payload.get("totalCount")
        if not batch:
            break
        jobs.extend(batch)
        offset += len(batch)
        if total is not None and offset >= int(total):
            break
        time.sleep(opts.himalayas_delay_seconds)
    return pages, jobs[: opts.himalayas_limit]


def norm_himalayas(job: dict) -> dict:
    locations = join_list(pick(job, "locationRestrictions"))
    return {
        "source_job_id": clean_str(pick(job, "guid", "id", "slug")),
        "title": html_to_text(pick(job, "title")),
        "company": html_to_text(pick(job, "companyName", "company")),
        "location_raw": locations,
        "countries_allowed": locations,
        "timezones": join_list(pick(job, "timezoneRestrictions")),
        "employment_type": join_list(pick(job, "employmentType")),
        "seniority": join_list(pick(job, "seniority")),
        "salary_min": to_float(pick(job, "minSalary")),
        "salary_max": to_float(pick(job, "maxSalary")),
        "currency": clean_str(pick(job, "currency")),
        # Only when Himalayas states it; never guessed from the amount or the title.
        "salary_period": normalise_period(pick(job, *PERIOD_KEYS)),
        "workplace_type": "remote",  # remote-only job board
        "tags": join_list(pick(job, "categories", "parentCategories")),
        "description": html_to_text(pick(job, "description", "excerpt")),
        "job_url": clean_str(pick(job, "guid", "url")),
        "apply_url": clean_str(pick(job, "applicationLink")),
        "posted_at": to_datetime(pick(job, "pubDate")),
    }


# --------------------------------------------------------------------------- #
# RemoteOK
# --------------------------------------------------------------------------- #

def fetch_remoteok(session: requests.Session, opts: FetchOptions) -> tuple[Any, list[dict]]:
    payload = get_json(session, "https://remoteok.com/api")
    # The first element is metadata (last_updated + legal terms), not a job.
    jobs = [item for item in payload if isinstance(item, dict) and "id" in item and "position" in item]
    return payload, jobs


def norm_remoteok(job: dict) -> dict:
    has_salary = pick(job, "salary_min", "salary_max") not in (None, 0, "0")
    return {
        "source_job_id": clean_str(pick(job, "id")),
        "title": html_to_text(pick(job, "position")),
        "company": html_to_text(pick(job, "company")),
        "location_raw": html_to_text(pick(job, "location")),
        "countries_allowed": None,
        "timezones": None,
        "employment_type": None,
        "seniority": None,
        "salary_min": to_float(pick(job, "salary_min")),
        "salary_max": to_float(pick(job, "salary_max")),
        "currency": "USD" if has_salary else None,
        # RemoteOK publishes yearly USD salary ranges
        "salary_period": normalise_period(pick(job, *PERIOD_KEYS)) or ("year" if has_salary else None),
        "workplace_type": "remote",  # remote-only job board
        "tags": join_list(pick(job, "tags")),
        "description": html_to_text(pick(job, "description")),
        "job_url": clean_str(pick(job, "url")),
        "apply_url": clean_str(pick(job, "apply_url")),
        "posted_at": to_datetime(pick(job, "date", "epoch")),
    }


def fetch_workable(session: requests.Session, opts: FetchOptions) -> tuple[Any, list[dict]]:
    from app.ats.workable import fetch_workable as fetch  # imported here: that module uses the helpers above

    return fetch(session, opts)


def norm_workable(job: dict) -> dict:
    from app.ats.workable import norm_workable as norm

    return norm(job)


def fetch_weworkremotely(session: requests.Session, opts: FetchOptions) -> tuple[Any, list[dict]]:
    from app.ingest.weworkremotely import fetch_weworkremotely as fetch

    return fetch(session, opts)


def norm_weworkremotely(job: dict) -> dict:
    from app.ingest.weworkremotely import norm_weworkremotely as norm

    return norm(job)


def fetch_workingnomads(session: requests.Session, opts: FetchOptions) -> tuple[Any, list[dict]]:
    from app.ingest.workingnomads import fetch_workingnomads as fetch

    return fetch(session, opts)


def norm_workingnomads(job: dict) -> dict:
    from app.ingest.workingnomads import norm_workingnomads as norm

    return norm(job)


def fetch_hnhiring(session: requests.Session, opts: FetchOptions) -> tuple[Any, list[dict]]:
    from app.ingest.hnhiring import fetch_hnhiring as fetch

    return fetch(session, opts)


def norm_hnhiring(job: dict) -> dict:
    from app.ingest.hnhiring import norm_hnhiring as norm

    return norm(job)


CONNECTORS: dict[str, tuple[Callable, Callable]] = {
    "jobicy": (fetch_jobicy, norm_jobicy),
    "himalayas": (fetch_himalayas, norm_himalayas),
    "remoteok": (fetch_remoteok, norm_remoteok),
    "workable": (fetch_workable, norm_workable),  # jobs.workable.com search: every Workable company at once
    "weworkremotely": (fetch_weworkremotely, norm_weworkremotely),  # public RSS feed
    "workingnomads": (fetch_workingnomads, norm_workingnomads),  # public JSON API (/api/exposed_jobs/)
    "hnhiring": (fetch_hnhiring, norm_hnhiring),  # HN "Who is hiring?" threads (HN Search API)
}
