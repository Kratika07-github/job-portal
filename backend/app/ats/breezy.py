"""
Breezy HR career sites, read from the public JSON feed the career site and Breezy's job widget use (no key).

A board is one company, identified by its career-site subdomain ({slug}.breezy.hr).

  GET https://{slug}.breezy.hr/json
  -> [{"id": "ddf6ace039b401", "friendly_id": "ddf6ace039b401-net-developer-remote-opportunity",
       "name": ".Net Developer (Remote Opportunity)", "url": "https://{slug}.breezy.hr/p/ddf6...-net-developer...",
       "published_date": "2026-11-02T19:27:21.964Z", "type": {"id": "fullTime", "name": "Full-Time"},
       "location": {"country": {"name": "United States", "id": "US"}, "state": {"id": "TX", "name": "Texas"},
                    "city": "Dallas", "is_remote": true, "remote_details": {"value": "remote-location", "label": ...},
                    "name": "Dallas, TX"}, "department": "...", "salary": "...", "company": {"name": ...}}, ...]

One request lists every open job with its date. The description is on the job page (schema.org JobPosting):
it is opened only for new jobs inside the age limit, at most MAX_DETAILS per board and run; newer jobs past
that wait for the next run (3 Dec: they used to be stored without a description, and never got one).
robots.txt is checked first; an unknown subdomain answers 404 (BoardGone). A 403/429 or an answer that is
not the job list stops this board for the run (Blocked); it is never worked around.
"""

from __future__ import annotations

import re
import time

import requests

from app.ats.feed_boards import Blocked, BoardGone, keep_recent
from app.ingest.connectors import clean_str, html_to_text, to_datetime

TIMEOUT = (10, 45)
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
MAX_DETAILS = 30
DELAY = 1.0


class RobotsDisallowed(BoardGone):
    """robots.txt does not allow the feed."""


def board_slug(value: str) -> str:
    text = (value or "").strip().lower()
    text = re.sub(r"^https?://", "", text).split("/")[0]
    return text.split(".breezy.hr")[0]


def host(slug: str) -> str:
    slug = board_slug(slug)
    if not SLUG.match(slug) or slug in ("app", "www", "api"):
        raise BoardGone(f"breezy/{slug}: not a valid subdomain")
    return f"{slug}.breezy.hr"


def feed_url(slug: str) -> str:
    return f"https://{host(slug)}/json"


def _rules(session: requests.Session, slug: str):
    from app.ingest.robots import DEFAULT

    rules = DEFAULT.rules(session, host(slug))
    if rules.state == "no answer":
        raise RuntimeError(f"breezy/{slug}: robots.txt did not answer")
    if not rules.allows(feed_url(slug)):
        raise RobotsDisallowed(f"breezy/{slug}: robots.txt does not allow the feed")
    return rules


def _get(session: requests.Session, url: str, label: str, accept: str, retries: int = 3) -> requests.Response:
    for attempt in range(1, retries + 1):
        try:
            resp = session.get(url, timeout=TIMEOUT, headers={"Accept": accept})
        except (requests.Timeout, requests.ConnectionError):
            if attempt == retries:
                raise RuntimeError(f"{label}: network error")
            time.sleep(3 * attempt)
            continue
        if resp.status_code in (404, 410):
            raise BoardGone(f"{label}: not found ({resp.status_code})")
        if resp.status_code in (401, 403):
            raise Blocked(f"{label}: refused ({resp.status_code})")
        if resp.status_code == 429 or resp.status_code >= 500:
            if attempt == retries:
                if resp.status_code == 429:
                    raise Blocked(f"{label}: too many requests (429)")
                raise RuntimeError(f"{label}: answered {resp.status_code}")
            time.sleep(10 * attempt)
            continue
        if resp.status_code != 200:
            raise RuntimeError(f"{label}: answered {resp.status_code}")
        return resp
    raise RuntimeError(f"{label}: no answer")


def feed(session: requests.Session, slug: str) -> list[dict]:
    _rules(session, slug)
    label = f"breezy/{board_slug(slug)}"
    resp = _get(session, feed_url(slug), label, "application/json")
    try:
        data = resp.json()
    except ValueError:
        raise Blocked(f"{label}: answer was not JSON") from None
    if not isinstance(data, list):
        raise Blocked(f"{label}: answer was not a job list")
    return [j for j in data if isinstance(j, dict) and j.get("id") and j.get("name")]


def job_id(job: dict) -> str | None:
    return clean_str(job.get("id"))


def posted(job: dict):
    return to_datetime(clean_str(job.get("published_date")))


def company_name(jobs: list[dict]) -> str | None:
    for j in jobs:
        c = j.get("company")
        name = clean_str(c.get("name")) if isinstance(c, dict) else clean_str(c)
        if name:
            return name
    return None


def probe(session: requests.Session, slug: str) -> tuple[int, str | None] | None:
    """(open jobs, company name) or None when the request fails; 0 = no such company (or nothing open)."""
    try:
        jobs = feed(session, slug)
    except BoardGone:
        return 0, None
    except Exception:
        return None
    return len(jobs), company_name(jobs)


def site_total(session: requests.Session, slug: str) -> int | None:
    r = probe(session, slug)
    return r[0] if r else None


def _detail(session: requests.Session, rules, url: str) -> dict:
    from app.ats.careerpage import parse_job_page

    if not url or not rules.allows(url):
        return {}
    try:
        resp = session.get(url, timeout=TIMEOUT, headers={"Accept": "text/html"})
    except (requests.Timeout, requests.ConnectionError):
        return {}
    if resp.status_code != 200:
        return {}
    return parse_job_page(resp.text or "")


def fetch_company(session: requests.Session, slug: str, max_age_days: int | None = None,
                  known_ids: set[str] | None = None, max_new: int | None = None) -> tuple[list[dict], int, list[str]]:
    """(new recent jobs, open jobs, IDs of stored jobs listed again). New jobs get their job page (description)."""
    jobs = feed(session, slug)
    new, seen = keep_recent(jobs, job_id, posted, max_age_days, known_ids or set(), max_new)
    rules = _rules(session, slug)
    delay = max(DELAY, rules.crawl_delay or 0)
    new = new[:MAX_DETAILS]  # the rest next run, with their page (3 Dec: saved without a description before)
    for job in new:
        time.sleep(delay)
        job["_detail"] = _detail(session, rules, clean_str(job.get("url")))
    return new, len(jobs), seen


def _name(value) -> str | None:
    return clean_str(value.get("name")) if isinstance(value, dict) else clean_str(value)


def _location(job: dict) -> str | None:
    loc = job.get("location") if isinstance(job.get("location"), dict) else {}
    places = []
    for item in [loc, *(job.get("locations") or [])]:
        if not isinstance(item, dict):
            continue
        text = ", ".join(x for x in (clean_str(item.get("city")), _name(item.get("state")), _name(item.get("country"))) if x)
        text = text or clean_str(item.get("name"))
        if text and text not in places:
            places.append(text)
    return "; ".join(places) or None


def _workplace(job: dict) -> str | None:
    loc = job.get("location") if isinstance(job.get("location"), dict) else {}
    details = loc.get("remote_details") if isinstance(loc.get("remote_details"), dict) else {}
    label = f"{details.get('value') or ''} {details.get('label') or ''}".lower()
    if "hybrid" in label:
        return "hybrid"
    if loc.get("is_remote") is True or "remote" in label:
        return "remote"
    return "onsite" if loc else None


def norm_breezy(job: dict, company: str, slug: str = "") -> dict:
    detail = job.get("_detail") or {}
    url = clean_str(job.get("url"))
    country = _name((job.get("location") or {}).get("country")) if isinstance(job.get("location"), dict) else None
    workplace = _workplace(job)
    return {
        "source_job_id": job_id(job),
        "title": clean_str(job.get("name")),
        "company": company_name([job]) or company or board_slug(slug),
        "location_raw": _location(job),
        "countries_allowed": country if workplace == "remote" else None,
        "timezones": None,
        "employment_type": _name(job.get("type")),
        "seniority": None,
        "salary_min": None,
        "salary_max": None,
        "currency": None,
        "salary_period": None,
        "workplace_type": workplace,
        "tags": ", ".join(t for t in (_name(job.get("department")), _name(job.get("category"))) if t) or None,
        "description": detail.get("description") or html_to_text(job.get("description")),
        "job_url": url,
        "apply_url": url,
        "posted_at": posted(job),
    }
