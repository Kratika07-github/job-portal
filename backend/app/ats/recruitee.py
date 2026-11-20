"""
Recruitee Careers Site API (documented, public, no key).

A board is one company, identified by its careers subdomain ({slug}.recruitee.com).

  GET https://{slug}.recruitee.com/api/offers/
  -> {"offers": [{id, slug, title, company_name, description, requirements, published_at, created_at,
      city, state_name, country_code, location, locations, remote, hybrid, on_site, department,
      category_code, employment_type_code, experience_code, salary, careers_url, careers_apply_url}]}

One request gives every published job with its description. An unknown subdomain answers 404;
a company with nothing published answers {"offers": []}.
"""

from __future__ import annotations

import re

import requests

from app.ats.feed_boards import BoardGone, keep_recent, request_json
from app.ingest.connectors import clean_str, html_to_text, normalise_period, to_datetime, to_float

SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")


def feed_url(slug: str) -> str:
    return f"https://{slug}.recruitee.com/api/offers/"


def feed(session: requests.Session, slug: str) -> list[dict]:
    if not SLUG.match(slug):
        raise BoardGone(f"recruitee/{slug}: not a valid subdomain")
    data = request_json(session, feed_url(slug), f"recruitee/{slug}")
    if not isinstance(data, dict) or not isinstance(data.get("offers"), list):
        raise BoardGone(f"recruitee/{slug}: no offer list")
    return [o for o in data["offers"] if isinstance(o, dict)]


def job_id(job: dict) -> str | None:
    return clean_str(job.get("id"))


def posted(job: dict):
    for key in ("published_at", "created_at"):
        value = clean_str(job.get(key))
        if value:
            when = to_datetime(re.sub(r"\s*UTC$", "", value))
            if when is not None:
                return when
    return None


def probe(session: requests.Session, slug: str) -> tuple[int, str | None] | None:
    """(open jobs, company name Recruitee reports) or None when the request fails; 0 = no such company."""
    try:
        offers = feed(session, slug)
    except BoardGone:
        return 0, None
    except Exception:
        return None
    return len(offers), (clean_str(offers[0].get("company_name")) if offers else None)


def fetch_company(session: requests.Session, slug: str, max_age_days: int | None = None,
                  known_ids: set[str] | None = None, max_new: int | None = None) -> tuple[list[dict], int, list[str]]:
    """(new recent jobs, open jobs, IDs of stored jobs listed again)."""
    offers = feed(session, slug)
    new, seen = keep_recent(offers, job_id, posted, max_age_days, known_ids or set(), max_new)
    return new, len(offers), seen


def _location(job: dict) -> str | None:
    places = []
    for loc in job.get("locations") or []:
        if isinstance(loc, dict):
            text = ", ".join(x for x in (clean_str(loc.get("city")), clean_str(loc.get("state")),
                                         clean_str(loc.get("country"))) if x)
            if text and text not in places:
                places.append(text)
    if places:
        return "; ".join(places)
    return clean_str(job.get("location")) or ", ".join(
        x for x in (clean_str(job.get("city")), clean_str(job.get("state_name")),
                    clean_str(job.get("country_code"))) if x) or None


def _workplace(job: dict) -> str | None:
    if job.get("remote") is True:
        return "remote"
    if job.get("hybrid") is True:
        return "hybrid"
    if job.get("on_site") is True:
        return "onsite"
    return None


def _code(value) -> str | None:
    text = clean_str(value)
    return text.replace("_", " ") if text else None


def _description(job: dict) -> str | None:
    parts = [html_to_text(job.get(k)) for k in ("description", "requirements") if job.get(k)]
    return "\n\n".join(p for p in parts if p) or None


def norm_recruitee(job: dict, company: str, slug: str = "") -> dict:
    salary = job.get("salary") if isinstance(job.get("salary"), dict) else {}
    url = clean_str(job.get("careers_url")) or (
        f"https://{slug}.recruitee.com/o/{job.get('slug')}" if slug and job.get("slug") else None)
    tags = job.get("tags") if isinstance(job.get("tags"), list) else []
    return {
        "source_job_id": job_id(job),
        "title": clean_str(job.get("title")),
        "company": clean_str(job.get("company_name")) or company,
        "location_raw": _location(job),
        "countries_allowed": None,
        "timezones": None,
        "employment_type": _code(job.get("employment_type_code")),
        "seniority": _code(job.get("experience_code")),
        "salary_min": to_float(salary.get("min")),
        "salary_max": to_float(salary.get("max")),
        "currency": clean_str(salary.get("currency")),
        "salary_period": normalise_period(salary.get("period")),
        "workplace_type": _workplace(job),
        "tags": ", ".join(x for x in [_code(job.get("category_code")), clean_str(job.get("department")),
                                      *(clean_str(t) for t in tags)] if x) or None,
        "description": _description(job),
        "job_url": url,
        "apply_url": clean_str(job.get("careers_apply_url")) or url,
        "posted_at": posted(job),
    }
