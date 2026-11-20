"""
One company's Workable careers page: the public job list its page (apply.workable.com/{slug}) loads.
For companies whose jobs our Workable search source does not bring (it reads only the US search),
e.g. Hugging Face (mostly Remote / Europe jobs).

A board is one company: slug = its Workable account, e.g. "huggingface".

  GET https://apply.workable.com/api/v1/widget/accounts/{slug}?details=true
  -> {"name", "description", "jobs": [{title, shortcode, employment_type, telecommuting, department, url,
      application_url, published_on ("2026-11-19"), created_at, country, city, state, locations, description}]}

One request lists every published job with its description (no paging, no detail requests).
robots.txt of apply.workable.com is checked before each company (it allows /api/ today).
"""

from __future__ import annotations

import re

import requests

from app.ats.feed_boards import BoardGone, keep_recent, request_json
from app.ingest.connectors import clean_str, html_to_text, to_datetime

SLUG = re.compile(r"^[a-z0-9][a-z0-9_-]{0,80}$", re.I)
HOST = "apply.workable.com"


class RobotsDisallowed(RuntimeError):
    """robots.txt does not allow the job list (skipped this run, not switched off)."""


def feed_url(slug: str) -> str:
    return f"https://{HOST}/api/v1/widget/accounts/{slug}?details=true"


def check_robots(session: requests.Session, slug: str) -> None:
    from app.ingest.robots import DEFAULT

    rules = DEFAULT.rules(session, HOST)
    if rules.state == "no answer" or not rules.allows(feed_url(slug)):
        raise RobotsDisallowed(f"workable_board/{slug}: robots.txt does not allow the job list")


def feed(session: requests.Session, slug: str) -> tuple[list[dict], str | None]:
    if not SLUG.match(slug):
        raise BoardGone(f"workable_board/{slug}: not a valid account name")
    check_robots(session, slug)
    data = request_json(session, feed_url(slug), f"workable_board/{slug}")
    if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
        raise BoardGone(f"workable_board/{slug}: no job list")
    return [j for j in data["jobs"] if isinstance(j, dict)], clean_str(data.get("name"))


def job_id(job: dict) -> str | None:
    return clean_str(job.get("shortcode")) or clean_str(job.get("code")) or clean_str(job.get("id"))


def posted(job: dict):
    for key in ("published_on", "created_at"):
        when = to_datetime(clean_str(job.get(key)))
        if when is not None:
            return when
    return None


def probe(session: requests.Session, slug: str) -> tuple[int, str | None] | None:
    """(open jobs, company name on Workable) or None when the request fails; 0 = no such account."""
    try:
        jobs, name = feed(session, slug)
    except BoardGone:
        return 0, None
    except Exception:
        return None
    return len(jobs), name


def site_total(session: requests.Session, slug: str) -> int | None:
    r = probe(session, slug)
    return r[0] if r else None


def fetch_company(session: requests.Session, slug: str, max_age_days: int | None = None,
                  known_ids: set[str] | None = None, max_new: int | None = None) -> tuple[list[dict], int, list[str]]:
    """(new recent jobs, open jobs, IDs of stored jobs listed again)."""
    jobs, _ = feed(session, slug)
    new, seen = keep_recent(jobs, job_id, posted, max_age_days, known_ids or set(), max_new)
    return new, len(jobs), seen


def _location(job: dict) -> str | None:
    places = []
    for loc in job.get("locations") or []:
        if isinstance(loc, dict) and not loc.get("hidden"):
            text = ", ".join(x for x in (clean_str(loc.get("city")), clean_str(loc.get("region")),
                                         clean_str(loc.get("country"))) if x)
            if text and text not in places:
                places.append(text)
    if places:
        return "; ".join(places)
    return ", ".join(x for x in (clean_str(job.get("city")), clean_str(job.get("state")),
                                 clean_str(job.get("country"))) if x) or None


def norm_workable_board(job: dict, company: str, slug: str = "") -> dict:
    url = clean_str(job.get("url")) or (f"https://{HOST}/{slug}/j/{job_id(job)}/" if slug and job_id(job) else None)
    location = _location(job)
    remote = job.get("telecommuting") is True or bool(re.search(r"\bremote\b", f"{location or ''} {job.get('title') or ''}", re.I))
    return {
        "source_job_id": job_id(job),
        "title": clean_str(job.get("title")),
        "company": company,
        "location_raw": location,
        "countries_allowed": clean_str(job.get("country")),
        "timezones": None,
        "employment_type": clean_str(job.get("employment_type")),
        "seniority": clean_str(job.get("experience")),
        "salary_min": None,
        "salary_max": None,
        "currency": None,
        "salary_period": None,
        "workplace_type": "remote" if remote else None,
        "tags": ", ".join(x for x in (clean_str(job.get("department")), clean_str(job.get("function"))) if x) or None,
        "description": html_to_text(job.get("description")) if job.get("description") else None,
        "job_url": url,
        "apply_url": clean_str(job.get("application_url")) or url,
        "posted_at": posted(job),
    }
