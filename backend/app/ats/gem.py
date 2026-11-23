"""
Gem ATS Job Board API (documented by Gem for companies' own careers pages; public, no key).

A board is one company's Gem job board, identified by its board name (jobs.gem.com/{slug}), e.g. "groq".

  GET https://api.gem.com/job_board/v0/{slug}/job_posts/
  -> [{id, title, absolute_url, content (HTML), content_plain, created_at, first_published_at, updated_at,
       employment_type ("full_time"), location {"name"}, location_type ("in_office", "remote", "hybrid"),
       offices [{name, location {"name"}}], departments [{name}], requisition_id}]

One request gives every published job with its description. An unknown board answers 404.
robots.txt is checked before each company (api.gem.com answers 403 for it today: no rules, allowed).
A 403 on the list or a non-JSON answer stops the run (Blocked); it is never worked around.
"""

from __future__ import annotations

import re

import requests

from app.ats.feed_boards import BoardGone, keep_recent, request_json
from app.ingest.connectors import clean_str, html_to_text, to_datetime

HOST = "api.gem.com"
SLUG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$")


class RobotsDisallowed(RuntimeError):
    """robots.txt does not allow the job list (skipped this run, not switched off)."""


def feed_url(slug: str) -> str:
    return f"https://{HOST}/job_board/v0/{slug}/job_posts/"


def check_robots(session: requests.Session, slug: str) -> None:
    from app.ingest.robots import DEFAULT

    rules = DEFAULT.rules(session, HOST)
    if rules.state == "no answer" or not rules.allows(feed_url(slug)):
        raise RobotsDisallowed(f"gem/{slug}: robots.txt does not allow the job list")


def feed(session: requests.Session, slug: str) -> list[dict]:
    if not SLUG.match(slug or ""):
        raise BoardGone(f"gem/{slug}: not a valid board name")
    check_robots(session, slug)
    data = request_json(session, feed_url(slug), f"gem/{slug}")
    if isinstance(data, dict) and isinstance(data.get("job_posts"), list):
        data = data["job_posts"]
    if not isinstance(data, list):
        raise BoardGone(f"gem/{slug}: no job list")
    return [j for j in data if isinstance(j, dict)]


def job_id(job: dict) -> str | None:
    return clean_str(job.get("id"))


def posted(job: dict):
    for key in ("first_published_at", "created_at"):
        when = to_datetime(clean_str(job.get(key)))
        if when is not None:
            return when
    return None


def probe(session: requests.Session, slug: str) -> tuple[int, str | None] | None:
    """(open jobs, None) or None when the request fails; 0 = no such board."""
    try:
        jobs = feed(session, slug)
    except BoardGone:
        return 0, None
    except Exception:
        return None
    return len(jobs), None


def site_total(session: requests.Session, slug: str) -> int | None:
    r = probe(session, slug)
    return r[0] if r else None


def fetch_company(session: requests.Session, slug: str, max_age_days: int | None = None,
                  known_ids: set[str] | None = None, max_new: int | None = None) -> tuple[list[dict], int, list[str]]:
    """(new recent jobs, open jobs, IDs of stored jobs listed again)."""
    jobs = feed(session, slug)
    new, seen = keep_recent(jobs, job_id, posted, max_age_days, known_ids or set(), max_new)
    return new, len(jobs), seen


def _place(value) -> str | None:
    if isinstance(value, dict):
        return clean_str(value.get("name"))
    return clean_str(value)


def _location(job: dict) -> str | None:
    places: list[str] = []
    main = _place(job.get("location"))
    if main:
        places.append(main)
    for office in job.get("offices") or []:
        if not isinstance(office, dict):
            continue
        name = _place(office.get("location")) or clean_str(office.get("name"))
        if name and name not in places:
            places.append(name)
    return "; ".join(places) or None


def _workplace(job: dict) -> str | None:
    kind = (clean_str(job.get("location_type")) or "").lower()
    if "remote" in kind:
        return "remote"
    if "hybrid" in kind:
        return "hybrid"
    if kind in ("in_office", "on_site", "onsite", "office"):
        return "onsite"
    return None


def _employment_type(value) -> str | None:
    text = clean_str(value)
    if not text:
        return None
    return text.replace("_", " ").replace("-", " ").title().replace("Full Time", "Full-time").replace("Part Time", "Part-time")


def _tags(job: dict) -> str | None:
    names: list[str] = []
    for dep in job.get("departments") or []:
        name = clean_str(dep.get("name")) if isinstance(dep, dict) else None
        if name and name not in names:
            names.append(name)
    return ", ".join(names) or None


def norm_gem(job: dict, company: str, slug: str = "") -> dict:
    url = clean_str(job.get("absolute_url")) or (f"https://jobs.gem.com/{slug}/{job_id(job)}" if slug else None)
    return {
        "source_job_id": job_id(job),
        "title": clean_str(job.get("title")),
        "company": company or slug,
        "location_raw": _location(job),
        "countries_allowed": None,
        "timezones": None,
        "employment_type": _employment_type(job.get("employment_type")),
        "seniority": None,
        "salary_min": None,
        "salary_max": None,
        "currency": None,
        "salary_period": None,
        "workplace_type": _workplace(job),
        "tags": _tags(job),
        "description": html_to_text(job.get("content")) or clean_str(job.get("content_plain")),
        "job_url": url,
        "apply_url": url,
        "posted_at": posted(job),
    }
