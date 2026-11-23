"""
Amazon: the public JSON job search that www.amazon.jobs itself loads. Every country (India included).
Jobs are stored under the company "Amazon" (the list's company_name is the hiring legal entity, e.g. "ADCI - Karnataka").

A board is the whole site: slug "amazon".

  GET https://www.amazon.jobs/en/search.json?sort=recent&result_limit=100&offset=0
  -> {"hits" (capped at 10000), "jobs": [{id_icims, title, posted_date ("November 23, 2026"),
      updated_time ("43 minutes", "about 4 hours", "3 days"), normalized_location, location, city, state,
      country_code ("IND"), locations [JSON strings with normalizedCountryName, type], job_schedule_type,
      job_category, job_family, description (HTML), basic_qualifications, preferred_qualifications,
      job_path ("/en/jobs/10611191/..."), url_next_step}]}

"sort=recent" is NOT ordered by posted_date: a check on 23 Nov 2026 found jobs posted in the last 2 days spread
over all 100 pages. So every run reads the whole list the search shows (100 pages x 100 = 10000 jobs, its limit)
and keeps the jobs whose posted_date (a day, no time) is in the window. It runs every 6 hours (about 400 requests
a day). Jobs past the 10000th are not reachable this way.

posted_date has no time. When the list's "updated_time" ("43 minutes", "about 4 hours") falls on that day or the
next, the job's time is taken from it (the time it was last updated, read when the page was fetched); otherwise
the job keeps midnight UTC of its posted day.

amazon.jobs posts no terms of use and its robots.txt allows the search (checked before every run). Requests are
spaced by DELAY seconds. A 403/429-wall or a non-JSON answer stops the run (Blocked); it is never worked around.
"""

from __future__ import annotations

import json
import re
import time
from datetime import datetime, timedelta, timezone

import requests

from app.ats.feed_boards import Blocked as _FeedBlocked
from app.ingest.connectors import clean_str, html_to_text

HOST = "www.amazon.jobs"
SEARCH = f"https://{HOST}/en/search.json"
PAGE_SIZE = 100
MAX_PAGES = 100         # the whole list: 100 x 100 = 10000 jobs
MAX_OFFSET = 10000      # the search answers no further than this
MAX_NEW = 500           # used when the caller gives no limit
TIMEOUT = (10, 45)
DELAY = 1.5
BOARDS = ("amazon",)
COMPANY = "Amazon"


class SiteNotFound(RuntimeError):
    """Not an Amazon board name."""


class RobotsDisallowed(RuntimeError):
    """robots.txt does not allow the job search (skipped this run, not switched off)."""


class Blocked(_FeedBlocked):
    """The site refused us or answered with something other than JSON: not worked around."""


def _check_slug(slug: str) -> str:
    name = (slug or "").strip().lower()
    if name not in BOARDS:
        raise SiteNotFound(f"amazon/{slug}: unknown board (only 'amazon')")
    return name


def search_url(slug: str, offset: int = 0, rows: int = PAGE_SIZE) -> str:
    _check_slug(slug)
    return f"{SEARCH}?sort=recent&result_limit={rows}&offset={offset}"


def job_url(job: dict) -> str | None:
    path = clean_str(job.get("job_path"))
    if path:
        return path if path.startswith("http") else f"https://{HOST}/{path.lstrip('/')}"
    jid = clean_str(job.get("id_icims"))
    return f"https://{HOST}/en/jobs/{jid}" if jid else None


def check_robots(session: requests.Session, slug: str) -> None:
    from app.ingest.robots import DEFAULT

    rules = DEFAULT.rules(session, HOST)
    if rules.state == "no answer" or not rules.allows(search_url(slug)):
        raise RobotsDisallowed(f"amazon/{slug}: robots.txt does not allow the job search")


def list_page(session: requests.Session, slug: str, offset: int) -> tuple[list[dict], int]:
    url = search_url(slug, offset)
    headers = {"Accept": "application/json", "Referer": f"https://{HOST}/en/search"}
    resp = None
    for attempt in range(1, 4):
        try:
            resp = session.get(url, headers=headers, timeout=TIMEOUT)
        except (requests.Timeout, requests.ConnectionError):
            if attempt == 3:
                raise RuntimeError(f"amazon/{slug}: network error")
            time.sleep(2 * attempt)
            continue
        if resp.status_code == 429 or resp.status_code >= 500:
            if attempt == 3:
                raise Blocked(f"amazon/{slug}: kept refusing ({resp.status_code})")
            time.sleep(10 * attempt)
            continue
        break
    if resp is None:
        raise RuntimeError(f"amazon/{slug}: no answer")
    if resp.status_code in (401, 403):
        raise Blocked(f"amazon/{slug}: refused ({resp.status_code})")
    resp.raise_for_status()
    try:
        data = resp.json()
    except ValueError:
        raise Blocked(f"amazon/{slug}: answer was not JSON")
    if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
        raise RuntimeError(f"amazon/{slug}: unexpected answer")
    if data.get("error"):
        raise RuntimeError(f"amazon/{slug}: search error {str(data.get('error'))[:200]}")
    jobs = [j for j in data["jobs"] if isinstance(j, dict) and clean_str(j.get("id_icims"))]
    return jobs, int(data.get("hits") or 0)


def posted_at(job: dict) -> datetime | None:
    text = clean_str(job.get("posted_date"))
    if not text:
        return None
    for fmt in ("%B %d, %Y", "%b %d, %Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


_AGO = re.compile(r"^(?:about|over|almost|less than)?\s*(a|an|\d+)\s+(minute|hour|day)s?$", re.I)
_UNIT = {"minute": timedelta(minutes=1), "hour": timedelta(hours=1), "day": timedelta(days=1)}


def updated_ago(text) -> timedelta | None:
    """'43 minutes' / 'about 4 hours' / '2 days' / 'less than a minute' -> how long ago. Months and years: None."""
    value = (clean_str(text) or "").strip().lower().removesuffix(" ago")
    if not value:
        return None
    if value.startswith("less than a minute"):
        return timedelta(0)
    m = _AGO.match(value)
    if not m:
        return None
    count = 1 if m.group(1) in ("a", "an") else int(m.group(1))
    return count * _UNIT[m.group(2).lower()]


def job_time(job: dict) -> datetime | None:
    """posted_date with the time of the last update when that update is on the posted day or the next."""
    day = posted_at(job)
    ago = updated_ago(job.get("updated_time"))
    try:
        fetched = datetime.fromisoformat(job.get("_fetched_at"))
    except (TypeError, ValueError):
        return day
    if day is None or ago is None:
        return day
    updated = fetched - ago
    if day <= updated < day + timedelta(days=2) and updated <= datetime.now(timezone.utc):
        return updated
    return day


def site_total(session: requests.Session, slug: str) -> int | None:
    try:
        check_robots(session, slug)
        return list_page(session, slug, 0)[1]
    except Exception:
        return None


def fetch_site(session: requests.Session, slug: str, max_age_days: int | None = None,
               known_ids: set[str] | None = None, max_new: int | None = None, **_) -> tuple[list[dict], int, list[str]]:
    """(new recent jobs, open jobs, IDs of stored jobs listed again)."""
    check_robots(session, slug)
    known_ids = known_ids or set()
    limit = max_new or MAX_NEW
    cutoff = None
    if max_age_days:
        day = datetime.now(timezone.utc) - timedelta(days=max_age_days)
        cutoff = day.replace(hour=0, minute=0, second=0, microsecond=0)  # posted_date is a day
    jobs: list[dict] = []
    seen: list[str] = []
    taken: set[str] = set()
    total = 0
    for page in range(MAX_PAGES):
        offset = page * PAGE_SIZE
        if offset >= MAX_OFFSET or (total and offset >= total):
            break
        if page:
            time.sleep(DELAY)
        batch, count = list_page(session, slug, offset)
        fetched = datetime.now(timezone.utc)
        total = total or count
        if not batch:
            break
        for job in batch:
            when = posted_at(job)
            if cutoff is not None and when is not None and when < cutoff:
                continue
            jid = str(clean_str(job.get("id_icims")))
            if jid in taken:
                continue  # the list can shift between pages
            taken.add(jid)
            if jid in known_ids:
                seen.append(jid)
                continue
            if len(jobs) < limit:
                job["_fetched_at"] = fetched.isoformat()  # reads "updated_time" ("43 minutes") against this
                jobs.append(job)
    return jobs, total, seen


def _locations(job: dict) -> list[dict]:
    out = []
    for item in job.get("locations") or []:
        if isinstance(item, str):
            try:
                item = json.loads(item)
            except ValueError:
                continue
        if isinstance(item, dict):
            out.append(item)
    return out


def _countries(job: dict, places: list[dict]) -> str | None:
    names: list[str] = []
    for place in places:
        name = clean_str(place.get("normalizedCountryName"))
        if name and name not in names:
            names.append(name)
    if not names:
        code = clean_str(job.get("country_code"))
        if code:
            names.append(code)
    return ", ".join(names) or None


def _workplace(job: dict, places: list[dict]) -> str | None:
    kinds = {(clean_str(p.get("type")) or "").upper() for p in places}
    if "REMOTE" in kinds or "VIRTUAL" in kinds:
        return "remote"
    if "HYBRID" in kinds:
        return "hybrid"
    text = f"{job.get('title') or ''} {job.get('normalized_location') or ''}"
    return "remote" if re.search(r"\b(remote|virtual)\b", text, re.I) else None


def _employment_type(value) -> str | None:
    text = clean_str(value)
    if not text:
        return None
    return text.replace("-", " ").replace("_", " ").title().replace("Full Time", "Full-time").replace("Part Time", "Part-time")


def _description(job: dict) -> str | None:
    parts = []
    main = html_to_text(job.get("description"))
    if main:
        parts.append(main)
    for label, key in (("Basic qualifications", "basic_qualifications"),
                       ("Preferred qualifications", "preferred_qualifications")):
        text = html_to_text(job.get(key))
        if text:
            parts.append(f"{label}\n{text}")
    return "\n\n".join(parts) or None


def _tags(job: dict) -> str | None:
    tags: list[str] = []
    for key in ("job_category", "job_family"):
        value = clean_str(job.get(key))
        if value and value not in tags:
            tags.append(value)
    return ", ".join(tags) or None


def norm_amazon(job: dict, company: str = COMPANY, slug: str = "amazon") -> dict:
    places = _locations(job)
    location = clean_str(job.get("normalized_location")) or clean_str(job.get("location"))
    if len(places) > 1:
        names = [clean_str(p.get("normalizedLocation")) or clean_str(p.get("location")) for p in places]
        names = [n for i, n in enumerate(names) if n and n not in names[:i]]
        if names:
            location = "; ".join(names[:5]) + (f" (+{len(names) - 5} more)" if len(names) > 5 else "")
    url = job_url(job)
    return {
        "source_job_id": clean_str(job.get("id_icims")),
        "title": clean_str(job.get("title")),
        "company": company or COMPANY,
        "location_raw": location,
        "countries_allowed": _countries(job, places),
        "timezones": None,
        "employment_type": _employment_type(job.get("job_schedule_type")),
        "seniority": None,
        "salary_min": None,
        "salary_max": None,
        "currency": None,
        "salary_period": None,
        "workplace_type": _workplace(job, places),
        "tags": _tags(job),
        "description": _description(job),
        "job_url": url,
        "apply_url": url,  # the job page: url_next_step is a sign-in page
        "posted_at": job_time(job),
    }
