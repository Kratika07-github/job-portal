"""
Paylocity Recruiting: a company's public job board on {NNNN}recruiting.paylocity.com.

A board is "<host>|<company guid>", e.g. "2000recruiting.paylocity.com|e2bcef5a-b6e5-4c5a-8fdd-c4da179dd98c".

  GET https://{host}/Recruiting/Jobs/All/{guid}
      -> HTML with window.pageData = {..., "Jobs": [{JobId, JobTitle, LocationName, PublishedDate, Description (a
         short start), IsInternal, HiringDepartment, JobLocation {Name, City, State, ...}}, ...]}: every open job
  GET https://{host}/Recruiting/Jobs/Details/{JobId}
      -> the job page, with a schema.org JobPosting (JSON-LD): full description, employment type, place

The list gives every job and its date in one request; a job page is opened only for a new job posted within the
age limit (at most MAX_DETAILS a run). Internal jobs (IsInternal) are left out. Nothing is ever submitted.
robots.txt is checked for the list and the job pages. A 403/429 stops the run (Blocked); never worked around.
"""

from __future__ import annotations

import json
import re
import time
from datetime import datetime, timedelta, timezone

import requests

from app.ats.feed_boards import Blocked as _FeedBlocked
from app.ingest.connectors import clean_str, html_to_text, to_datetime

TIMEOUT = (15, 60)
DELAY = 1.5
MAX_DETAILS = 100
BROWSER_ACCEPT = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
SLUG = re.compile(r"^((?:\d+)?recruiting\.paylocity\.com)\|([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})$")
_PAGE_DATA = re.compile(r"window\.pageData\s*=\s*", re.I)


class SiteNotFound(RuntimeError):
    """Not a valid Paylocity board, or the board is gone."""


class RobotsDisallowed(RuntimeError):
    """robots.txt does not allow the board (skipped this run, not switched off)."""


class Blocked(_FeedBlocked):
    """The site refused us: not worked around."""


def _parts(slug: str) -> tuple[str, str]:
    m = SLUG.match((slug or "").strip())
    if not m:
        raise SiteNotFound(f"paylocity/{slug}: not a valid board (expected <host>|<company guid>)")
    return m.group(1).lower(), m.group(2).lower()


def list_url(slug: str) -> str:
    host, guid = _parts(slug)
    return f"https://{host}/Recruiting/Jobs/All/{guid}"


def detail_url(slug: str, job_id) -> str:
    host, _ = _parts(slug)
    return f"https://{host}/Recruiting/Jobs/Details/{job_id}"


def _rules(session: requests.Session, slug: str):
    from app.ingest.robots import DEFAULT

    host, _ = _parts(slug)
    rules = DEFAULT.rules(session, host)
    if rules.state == "no answer":
        raise RobotsDisallowed(f"paylocity/{slug}: robots.txt did not answer")
    if not rules.allows(list_url(slug)):
        raise RobotsDisallowed(f"paylocity/{slug}: robots.txt does not allow the job list")
    return rules


def _get(session: requests.Session, url: str) -> requests.Response:
    try:
        resp = session.get(url, timeout=TIMEOUT, headers={"Accept": BROWSER_ACCEPT})
    except (requests.Timeout, requests.ConnectionError) as e:
        raise RuntimeError(f"paylocity: {url} did not answer ({type(e).__name__})")
    if resp.status_code in (401, 403, 429):
        raise Blocked(f"paylocity: {url} refused ({resp.status_code})")
    return resp


def page_data(page_html: str) -> dict | None:
    m = _PAGE_DATA.search(page_html or "")
    if not m:
        return None
    try:
        data, _ = json.JSONDecoder().raw_decode(page_html, m.end())
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def list_jobs(session: requests.Session, slug: str) -> list[dict]:
    resp = _get(session, list_url(slug))
    if resp.status_code in (404, 410):
        raise SiteNotFound(f"paylocity/{slug}: board gone ({resp.status_code})")
    if resp.status_code != 200:
        raise RuntimeError(f"paylocity/{slug}: list answered {resp.status_code}")
    data = page_data(resp.text)
    if data is None:
        raise Blocked(f"paylocity/{slug}: no job data on the page")
    jobs = data.get("Jobs") or []
    return [j for j in jobs if isinstance(j, dict) and j.get("JobId") is not None and not j.get("IsInternal")]


def job_id(job: dict) -> str | None:
    return clean_str(job.get("JobId"))


def posted(job: dict) -> datetime | None:
    return to_datetime(clean_str(job.get("PublishedDate")))


def site_total(session: requests.Session, slug: str) -> int | None:
    try:
        _rules(session, slug)
        return len(list_jobs(session, slug))
    except Exception:
        return None


def fetch_site(session: requests.Session, slug: str, max_age_days: int | None = None,
               known_ids: set[str] | None = None, max_new: int | None = None, **_) -> tuple[list[dict], int, list[str]]:
    """(new recent jobs, open jobs, IDs of stored jobs listed again)."""
    from app.ats.careerpage import parse_job_page

    rules = _rules(session, slug)
    delay = max(DELAY, rules.crawl_delay or 0)
    known_ids = known_ids or set()
    cutoff_day = (datetime.now(timezone.utc) - timedelta(days=max_age_days)).date() if max_age_days else None
    listed = list_jobs(session, slug)
    seen = [job_id(j) for j in listed if job_id(j) in known_ids]
    fresh = [j for j in listed if job_id(j) not in known_ids
             and not (cutoff_day is not None and posted(j) is not None and posted(j).date() < cutoff_day)]
    fresh.sort(key=lambda j: posted(j) or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    if max_new is not None:
        fresh = fresh[:max_new]
    jobs: list[dict] = []
    for n, job in enumerate(fresh):
        row = {**job, "_url": detail_url(slug, job_id(job))}
        if n < MAX_DETAILS and rules.allows(row["_url"]):
            time.sleep(delay)
            resp = _get(session, row["_url"])
            if resp.status_code == 200:
                row["_detail"] = parse_job_page(resp.text or "")
        jobs.append(row)
    return jobs, len(listed), seen


def _location(job: dict) -> str | None:
    place = job.get("JobLocation") if isinstance(job.get("JobLocation"), dict) else {}
    name = clean_str(job.get("LocationName")) or clean_str(place.get("Name"))
    if name:
        return name
    parts = [clean_str(place.get(k)) for k in ("City", "State", "Country")]
    return ", ".join(p for p in parts if p) or None


def norm_paylocity(job: dict, company: str, slug: str = "") -> dict:
    from app.ingest.countries import country_of

    detail = job.get("_detail") or {}
    location = _location(job) or clean_str(detail.get("location"))
    text = f"{location or ''} {job.get('JobTitle') or ''}"
    remote = bool(detail.get("remote")) or bool(re.search(r"\bremote\b", text, re.I))
    url = clean_str(job.get("_url")) or (detail_url(slug, job_id(job)) if slug else None)
    return {
        "source_job_id": job_id(job),
        "title": clean_str(job.get("JobTitle")) or clean_str(detail.get("title")),
        "company": company or "Paylocity",
        "location_raw": location,
        "countries_allowed": clean_str(detail.get("country")) and (country_of(detail.get("country")) or detail.get("country"))
        or (country_of(location) if location else None),
        "timezones": None,
        "employment_type": clean_str(detail.get("employment_type")),
        "seniority": None,
        "salary_min": None,
        "salary_max": None,
        "currency": None,
        "salary_period": None,
        "workplace_type": "remote" if remote else None,
        "tags": clean_str(job.get("HiringDepartment")),
        "description": clean_str(detail.get("description")) or html_to_text(job.get("Description")),
        "job_url": url,
        "apply_url": url,
        "posted_at": posted(job),
    }
