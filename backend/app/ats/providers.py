"""
Greenhouse, Lever and Ashby public job-board APIs (no key, no scraping).

  probe(session, provider, slug) -> ProbeResult   is there a board for this slug?
  fetch_board(session, provider, slug) -> list    all open jobs on that board (full detail)
  NORMALISERS[provider](job, company) -> dict     job in our common format

No database code here, so it can be tested on its own.
"""

from __future__ import annotations

import html
import time
from dataclasses import dataclass, field
from typing import Any

import requests

from app.ingest.connectors import (
    TIMEOUT,
    clean_str,
    html_to_text,
    join_list,
    normalise_period,
    pick,
    to_datetime,
    to_float,
)

PROVIDERS = ("greenhouse", "lever", "ashby")
MAX_WAIT_SECONDS = 30  # longest pause after a 429/5xx, whatever Retry-After says
PROBE_TIMEOUT = (10, 20)  # (connect, read) seconds for existence checks

JOBS_URL = {
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{slug}/jobs",
    "lever": "https://api.lever.co/v0/postings/{slug}",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/{slug}",
}
FULL_PARAMS = {
    "greenhouse": {"content": "true"},
    "lever": {"mode": "json"},
    "ashby": {"includeCompensation": "true"},
}
PROBE_PARAMS = {"greenhouse": {}, "lever": {"mode": "json"}, "ashby": {}}


class BoardNotFound(RuntimeError):
    """The board no longer exists (HTTP 404)."""


@dataclass
class ProbeResult:
    found: bool
    status_code: int | None = None
    board_name: str | None = None
    titles: list[str] = field(default_factory=list)
    job_count: int = 0
    error: str | None = None


def _get(session: requests.Session, url: str, params: dict | None = None, retries: int = 3,
         timeout=TIMEOUT, headers: dict | None = None) -> requests.Response | None:
    """GET that retries only on network errors, 429 and 5xx. 404 (and 304) are normal answers here."""
    for attempt in range(1, retries + 1):
        try:
            extra = {"headers": headers} if headers else {}
            resp = session.get(url, params=params, timeout=timeout, **extra)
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
            time.sleep(min(wait, MAX_WAIT_SECONDS))  # never sleep for minutes on one slug
            continue
        return resp
    return None


def _jobs_from_payload(provider: str, payload: Any) -> list[dict] | None:
    """The list of jobs in a board response, or None if the payload is not a board."""
    if provider == "lever":
        return payload if isinstance(payload, list) else None
    if isinstance(payload, dict) and isinstance(payload.get("jobs"), list):
        return payload["jobs"]
    return None


def _title(provider: str, job: dict) -> str | None:
    return pick(job, "text") if provider == "lever" else pick(job, "title")


def greenhouse_board_name(session: requests.Session, slug: str) -> str | None:
    """The company name Greenhouse shows for a board (one extra request)."""
    meta = _get(session, f"https://boards-api.greenhouse.io/v1/boards/{slug}", retries=2, timeout=PROBE_TIMEOUT)
    if meta is None or meta.status_code != 200:
        return None
    try:
        return clean_str(meta.json().get("name"))
    except (ValueError, AttributeError):
        return None


def probe(session: requests.Session, provider: str, slug: str, with_name: bool = True) -> ProbeResult:
    url = JOBS_URL[provider].format(slug=slug)
    resp = _get(session, url, PROBE_PARAMS[provider], retries=2, timeout=PROBE_TIMEOUT)
    if resp is None:
        return ProbeResult(found=False, error="network error")
    if resp.status_code != 200:
        return ProbeResult(found=False, status_code=resp.status_code)
    try:
        jobs = _jobs_from_payload(provider, resp.json())
    except ValueError:
        return ProbeResult(found=False, status_code=200, error="not JSON")
    if jobs is None:
        return ProbeResult(found=False, status_code=200, error="unexpected response")

    board_name = greenhouse_board_name(session, slug) if provider == "greenhouse" and with_name else None
    titles = [t for t in (_title(provider, j) for j in jobs) if t]
    return ProbeResult(found=True, status_code=200, board_name=board_name, titles=titles, job_count=len(jobs))


@dataclass
class BoardFetch:
    jobs: list[dict] | None  # None when the board has not changed (HTTP 304)
    etag: str | None  # fingerprint of this version of the board, sent next time
    not_modified: bool


def fetch_board_conditional(session: requests.Session, provider: str, slug: str,
                            etag: str | None = None) -> BoardFetch:
    """
    All open jobs on one board, unless it has not changed since the version with this ETag:
    then the API answers 304 with no body and nothing is downloaded. Raises on failure.
    """
    url = JOBS_URL[provider].format(slug=slug)
    headers = {"If-None-Match": etag} if etag else None
    resp = _get(session, url, FULL_PARAMS[provider], headers=headers)
    if resp is None:
        raise RuntimeError(f"{provider}/{slug}: network error")
    if resp.status_code == 304 and etag:
        return BoardFetch(None, etag, True)
    if resp.status_code == 404:
        raise BoardNotFound(f"{provider}/{slug}: board not found (404)")
    resp.raise_for_status()
    jobs = _jobs_from_payload(provider, resp.json())
    if jobs is None:
        raise RuntimeError(f"{provider}/{slug}: unexpected response")
    return BoardFetch(jobs, clean_str(resp.headers.get("ETag")), False)


def fetch_board(session: requests.Session, provider: str, slug: str) -> list[dict]:
    """All open jobs on one board, with full descriptions. Raises on failure."""
    return fetch_board_conditional(session, provider, slug).jobs or []


# --------------------------------------------------------------------------- #
# Normalisers
# --------------------------------------------------------------------------- #

def normalise_workplace(value: Any) -> str | None:
    if value in (None, ""):
        return None
    v = str(value).strip().lower().replace("-", "").replace("_", "").replace(" ", "")
    if v in ("remote", "fullyremote"):
        return "remote"
    if v == "hybrid":
        return "hybrid"
    if v in ("onsite", "inoffice", "office"):
        return "onsite"
    return None


def norm_greenhouse(job: dict, company: str) -> dict:
    content = job.get("content")
    description = html_to_text(html.unescape(content)) if content else None  # Greenhouse sends escaped HTML
    location = job.get("location") if isinstance(job.get("location"), dict) else {}
    offices = join_list(job.get("offices"))
    return {
        "source_job_id": clean_str(pick(job, "id")),
        "title": html_to_text(pick(job, "title")),
        "company": company,
        "location_raw": clean_str(location.get("name")) or offices,
        "countries_allowed": None,
        "timezones": None,
        "employment_type": None,
        "seniority": None,
        "salary_min": None,
        "salary_max": None,
        "currency": None,
        "salary_period": None,
        "workplace_type": None,  # Greenhouse has no field for it; the location text may say "Remote"
        "tags": join_list(job.get("departments")),
        "description": description,
        "job_url": clean_str(pick(job, "absolute_url")),
        "apply_url": clean_str(pick(job, "absolute_url")),
        "posted_at": to_datetime(pick(job, "first_published", "updated_at")),
    }


_LEVER_INTERVAL = {
    "per-hour-wage": "hour", "per-day-wage": "day", "per-week-salary": "week",
    "per-month-salary": "month", "per-year-salary": "year", "one-time": None,
}


def norm_lever(job: dict, company: str) -> dict:
    cats = job.get("categories") if isinstance(job.get("categories"), dict) else {}
    all_locations = join_list(cats.get("allLocations"))
    parts = [job.get("descriptionPlain")]
    for block in job.get("lists") or []:
        if isinstance(block, dict):
            parts.append(block.get("text"))
            parts.append(html_to_text(block.get("content")))
    parts.append(job.get("additionalPlain"))
    description = "\n\n".join(p.strip() for p in parts if isinstance(p, str) and p.strip()) or None
    salary = job.get("salaryRange") if isinstance(job.get("salaryRange"), dict) else {}
    return {
        "source_job_id": clean_str(pick(job, "id")),
        "title": html_to_text(pick(job, "text")),
        "company": company,
        "location_raw": all_locations or clean_str(cats.get("location")),
        "countries_allowed": None,
        "timezones": None,
        "employment_type": clean_str(cats.get("commitment")),
        "seniority": None,
        "salary_min": to_float(salary.get("min")),
        "salary_max": to_float(salary.get("max")),
        "currency": clean_str(salary.get("currency")),
        "salary_period": _LEVER_INTERVAL.get(str(salary.get("interval") or ""), normalise_period(salary.get("interval"))),
        "workplace_type": normalise_workplace(job.get("workplaceType")),
        "tags": join_list([cats.get("department"), cats.get("team")]),
        "description": description,
        "job_url": clean_str(pick(job, "hostedUrl")),
        "apply_url": clean_str(pick(job, "applyUrl", "hostedUrl")),
        "posted_at": to_datetime(pick(job, "createdAt")),
    }


_ASHBY_INTERVAL = {"1 HOUR": "hour", "1 DAY": "day", "1 WEEK": "week", "1 MONTH": "month", "1 YEAR": "year"}


def _ashby_salary(job: dict) -> tuple[float | None, float | None, str | None, str | None]:
    comp = job.get("compensation") if isinstance(job.get("compensation"), dict) else {}
    for c in comp.get("summaryComponents") or []:
        if isinstance(c, dict) and str(c.get("compensationType", "")).lower() == "salary":
            return (
                to_float(c.get("minValue")),
                to_float(c.get("maxValue")),
                clean_str(c.get("currencyCode")),
                _ASHBY_INTERVAL.get(str(c.get("interval") or "").upper()),
            )
    return None, None, None, None


def norm_ashby(job: dict, company: str) -> dict:
    secondary = [s.get("location") for s in job.get("secondaryLocations") or [] if isinstance(s, dict)]
    locations = join_list([job.get("location"), *secondary])
    workplace = normalise_workplace(job.get("workplaceType")) or ("remote" if job.get("isRemote") is True else None)
    smin, smax, cur, period = _ashby_salary(job)
    return {
        "source_job_id": clean_str(pick(job, "id")),
        "title": html_to_text(pick(job, "title")),
        "company": company,
        "location_raw": locations,
        "countries_allowed": None,
        "timezones": None,
        "employment_type": clean_str(pick(job, "employmentType")),
        "seniority": None,
        "salary_min": smin,
        "salary_max": smax,
        "currency": cur,
        "salary_period": period,
        "workplace_type": workplace,
        "tags": join_list([job.get("department"), job.get("team")]),
        "description": clean_str(job.get("descriptionPlain")) or html_to_text(job.get("descriptionHtml")),
        "job_url": clean_str(pick(job, "jobUrl")),
        "apply_url": clean_str(pick(job, "applyUrl", "jobUrl")),
        "posted_at": to_datetime(pick(job, "publishedAt", "publishedDate")),
    }


NORMALISERS = {"greenhouse": norm_greenhouse, "lever": norm_lever, "ashby": norm_ashby}

_DATE_KEYS = {"greenhouse": ("first_published", "updated_at"), "lever": ("createdAt",), "ashby": ("publishedAt", "publishedDate")}


def posted_at(provider: str, job: dict):
    """The job's posting date (same fields as the normalisers use), without parsing the description."""
    return to_datetime(pick(job, *_DATE_KEYS[provider]))
