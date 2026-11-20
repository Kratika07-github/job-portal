"""
Dayforce careers sites (jobs.dayforcehcm.com): the public JSON job search that the careers page itself loads.
Dayforce (the company) and Aquent use it.

A board is one job board: slug "clientNamespace|jobBoardCode", e.g. "mydayforce|alljobs", "aquent|CANDIDATEPORTAL"
(both are in the careers page address: https://jobs.dayforcehcm.com/en-US/{namespace}/{board}).

  GET  /api/auth/csrf                                  -> {"csrfToken"}   (the page's own form token, sent back
                                                                            as x-csrf-token, as the page does)
  POST /api/geo/{namespace}/jobposting/search
       {"clientNamespace", "jobBoardCode", "cultureCode": "en-US", "distanceUnit": 0,
        "exactLocationOnly": false, "paginationStart": 0}
  -> {"maxCount", "offset", "count", "jobPostings": [{jobPostingId, jobReqId, jobTitle, jobDescription,
      postingStartTimestampUTC, postingExpiryTimestampUTC, hasVirtualLocation,
      postingLocations: [{formattedAddress, isoCountryCode, stateCode, cityName}]}]}   (25 per page)

The list already carries the description: no detail requests. robots.txt is checked before every board
(it allows /api/ today). If the site ever answers with a challenge page instead of JSON, the board is skipped
(Blocked), never worked around.
"""

from __future__ import annotations

import html as html_lib
import json
import time
from datetime import datetime, timedelta, timezone

import requests

from app.ats.feed_boards import Blocked as _FeedBlocked
from app.ingest.connectors import clean_str, html_to_text

BASE = "https://jobs.dayforcehcm.com"
PAGE_SIZE = 25
MAX_PAGES = 40
TIMEOUT = (10, 45)
DELAY = 1.0


class SiteNotFound(RuntimeError):
    """No such job board (404)."""


class RobotsDisallowed(RuntimeError):
    """robots.txt does not allow the job search (skipped this run, not switched off)."""


class Blocked(_FeedBlocked):
    """The site answered with something other than JSON (e.g. a challenge page): not worked around."""


def parse_slug(slug: str) -> tuple[str, str]:
    ns, sep, board = slug.partition("|")
    if not sep or not ns or not board or "/" in ns or "/" in board:
        raise ValueError(f"not a Dayforce slug (namespace|board): {slug!r}")
    return ns, board


def search_url(slug: str) -> str:
    return f"{BASE}/api/geo/{parse_slug(slug)[0]}/jobposting/search"


def job_url(slug: str, posting_id) -> str:
    ns, board = parse_slug(slug)
    return f"{BASE}/en-US/{ns}/{board}/jobs/{posting_id}"


def check_robots(session: requests.Session, slug: str) -> None:
    from app.ingest.robots import DEFAULT

    rules = DEFAULT.rules(session, "jobs.dayforcehcm.com")
    if rules.state == "no answer" or not rules.allows(search_url(slug)):
        raise RobotsDisallowed(f"dayforce/{slug}: robots.txt does not allow the job search")


def _token(session: requests.Session) -> str | None:
    try:
        resp = session.get(f"{BASE}/api/auth/csrf", timeout=TIMEOUT, headers={"Accept": "application/json"})
        return resp.json().get("csrfToken") if resp.status_code == 200 else None
    except Exception:
        return None


def list_page(session: requests.Session, slug: str, start: int, token: str | None) -> tuple[list[dict], int]:
    ns, board = parse_slug(slug)
    body = {"clientNamespace": ns, "jobBoardCode": board, "cultureCode": "en-US", "distanceUnit": 0,
            "exactLocationOnly": False, "paginationStart": start}
    headers = {"Accept": "application/json", "Content-Type": "application/json", "Origin": BASE,
               "Referer": f"{BASE}/en-US/{ns}/{board}"}
    if token:
        headers["x-csrf-token"] = token
    resp = None
    for attempt in range(1, 4):
        try:
            resp = session.post(search_url(slug), data=json.dumps(body), headers=headers, timeout=TIMEOUT)
        except (requests.Timeout, requests.ConnectionError):
            if attempt == 3:
                raise RuntimeError(f"dayforce/{slug}: network error")
            time.sleep(2 * attempt)
            continue
        if resp.status_code == 429 or resp.status_code >= 500:
            time.sleep(5 * attempt)
            continue
        break
    if resp is None:
        raise RuntimeError(f"dayforce/{slug}: no answer")
    if resp.status_code in (404, 410):
        raise SiteNotFound(f"dayforce/{slug}: no such job board ({resp.status_code})")
    if resp.status_code == 403:
        raise Blocked(f"dayforce/{slug}: refused (403)")
    resp.raise_for_status()
    try:
        data = resp.json()
    except ValueError:
        raise Blocked(f"dayforce/{slug}: answer was not JSON")
    if not isinstance(data, dict) or not isinstance(data.get("jobPostings"), list):
        raise SiteNotFound(f"dayforce/{slug}: no job list")
    return [j for j in data["jobPostings"] if isinstance(j, dict) and j.get("jobPostingId")], int(data.get("maxCount") or 0)


def posted_at(job: dict) -> datetime | None:
    text = clean_str(job.get("postingStartTimestampUTC"))
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def site_total(session: requests.Session, slug: str) -> int | None:
    try:
        check_robots(session, slug)
        return list_page(session, slug, 0, _token(session))[1]
    except Exception:
        return None


def fetch_site(session: requests.Session, slug: str, max_age_days: int | None = None,
               known_ids: set[str] | None = None, max_new: int | None = None, **_) -> tuple[list[dict], int, list[str]]:
    """(new recent jobs, open jobs, IDs of stored jobs listed again). Stops at a page with nothing recent."""
    check_robots(session, slug)
    known_ids = known_ids or set()
    cutoff_day = (datetime.now(timezone.utc) - timedelta(days=max_age_days)).date() if max_age_days else None
    token = _token(session)
    jobs: list[dict] = []
    seen: list[str] = []
    total = 0
    start = 0
    for n in range(MAX_PAGES):
        if n:
            time.sleep(DELAY)
        batch, count = list_page(session, slug, start, token)
        total = total or count
        if not batch:
            break
        recent = 0
        for job in batch:
            when = posted_at(job)
            if cutoff_day is not None and when is not None and when.date() < cutoff_day:
                continue
            recent += 1
            jid = str(job["jobPostingId"])
            if jid in known_ids:
                seen.append(jid)
                continue
            if max_new is None or len(jobs) < max_new:
                jobs.append(job)
        start += len(batch)
        if (cutoff_day is not None and recent == 0) or (total and start >= total):
            break  # newest first: a page with nothing recent ends the list
    return jobs, total, seen


def _location(job: dict) -> tuple[str | None, str | None]:
    from app.ingest.countries import ISO2

    places, countries = [], []
    for loc in job.get("postingLocations") or []:
        if not isinstance(loc, dict):
            continue
        text = clean_str(loc.get("formattedAddress")) or ", ".join(
            x for x in (clean_str(loc.get("cityName")), clean_str(loc.get("stateCode"))) if x)
        if text and text not in places:
            places.append(text)
        code = clean_str(loc.get("isoCountryCode"))
        if code:
            name = ISO2.get(code.upper(), code)
            if name not in countries:
                countries.append(name)
    loc = places[0] + (f" (+{len(places) - 1} more)" if len(places) > 1 else "") if places else None
    return loc, ", ".join(countries) or None


def norm_dayforce(job: dict, company: str, slug: str = "") -> dict:
    location, countries = _location(job)
    desc = clean_str(job.get("jobDescription"))
    if desc:
        desc = html_to_text(desc) if "<" in desc else html_lib.unescape(desc).strip()
    url = job_url(slug, job.get("jobPostingId")) if slug else None
    return {
        "source_job_id": clean_str(job.get("jobPostingId")),
        "title": clean_str(job.get("jobTitle")),
        "company": company,
        "location_raw": location,
        "countries_allowed": countries,
        "timezones": None,
        "employment_type": None,
        "seniority": None,
        "salary_min": None,
        "salary_max": None,
        "currency": None,
        "salary_period": None,
        "workplace_type": "remote" if job.get("hasVirtualLocation") or "remote" in (location or "").lower() else None,
        "tags": None,
        "description": desc,
        "job_url": url,
        "apply_url": url,
        "posted_at": posted_at(job),
    }
