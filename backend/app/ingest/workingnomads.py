"""
Working Nomads: the public JSON API linked as "API" in the site's footer (one request, no key).

  GET https://www.workingnomads.com/api/exposed_jobs/
  -> [{"url": "https://www.workingnomads.com/job/go/2043539/", "title": ..., "description": (HTML),
       "company_name": ..., "category_name": "Development", "tags": "python,django",
       "location": "North America", "pub_date": "2026-11-23T04:14:27-05:00"}, ...]

The list holds the newest jobs only (about 40), so it is read every 2 hours. All jobs are remote.
The job ID is the number in the URL; job_url/apply_url are the Working Nomads link, as the API gives it.
robots.txt is checked before the request. A 403/429 or an answer that is not a job list stops the run;
it is never worked around. Only jobs published in the last ATS_POSTED_WITHIN_DAYS days are kept (0 = all).
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

import requests

from app.ingest.connectors import clean_str, get_json, html_to_text, join_list, to_datetime

API = "https://www.workingnomads.com/api/exposed_jobs/"
_ID = re.compile(r"/job/go/(\d+)/?")


class Refused(RuntimeError):
    """robots.txt does not allow the API, or the site refused us."""


def _check_robots(session: requests.Session) -> None:
    from app.ingest.robots import DEFAULT

    rules = DEFAULT.rules(session, "www.workingnomads.com")
    if rules.state == "no answer" or not rules.allows(API):
        raise Refused("workingnomads: robots.txt does not allow the API")


def job_id(job: dict) -> str | None:
    m = _ID.search(clean_str(job.get("url")) or "")
    return m.group(1) if m else None


def fetch_workingnomads(session: requests.Session, opts) -> tuple[list[dict], list[dict]]:
    _check_robots(session)
    try:
        payload = get_json(session, API)
    except requests.HTTPError as exc:
        status = exc.response.status_code if exc.response is not None else None
        if status in (401, 403, 429):
            raise Refused(f"workingnomads: refused ({status})") from None
        raise
    if not isinstance(payload, list):
        raise Refused("workingnomads: answer was not a job list")
    jobs = [j for j in payload if isinstance(j, dict) and job_id(j) and clean_str(j.get("title"))]
    days = getattr(opts, "ats_posted_within_days", 0) or 0
    if days > 0:
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        kept = [j for j in jobs if (to_datetime(j.get("pub_date")) or cutoff - timedelta(seconds=1)) >= cutoff]
    else:
        kept = jobs
    print(f"[workingnomads] API lists {len(jobs)} jobs, {len(kept)} posted in the last {days or 'all'} days")
    return kept, kept


def norm_workingnomads(job: dict) -> dict:
    location = clean_str(job.get("location"))
    url = clean_str(job.get("url"))
    tags = [clean_str(job.get("category_name"))] + [clean_str(t) for t in (job.get("tags") or "").split(",")]
    return {
        "source_job_id": job_id(job),
        "title": html_to_text(job.get("title")),
        "company": html_to_text(job.get("company_name")),
        "location_raw": location,
        "countries_allowed": location,  # a region such as "North America", "Europe", "Anywhere"
        "timezones": None,
        "employment_type": None,
        "seniority": None,
        "salary_min": None,
        "salary_max": None,
        "currency": None,
        "salary_period": None,
        "workplace_type": "remote",  # remote-only job board
        "tags": join_list([t for t in dict.fromkeys(tags) if t]),
        "description": html_to_text(job.get("description")),
        "job_url": url,
        "apply_url": url,
        "posted_at": to_datetime(job.get("pub_date")),
    }
