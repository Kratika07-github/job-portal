"""
HealthCare Support (healthcare staffing, vendor VND-060): the job list on www.healthcaresupport.com/jobs.

The page is built on the server and carries its jobs in the page's own data block (<script id="__NEXT_DATA__">,
an Algolia search result): 10 jobs per page, ?page=0, 1, 2, ... (nbPages tells how many). There is no
"newest first" order on the site (only relevance, title or pay), so every run reads every page and keeps the jobs
added in the last N days. Run once a day (SCHEDULE: healthcaresupport=24), 2 seconds between pages.

  GET https://www.healthcaresupport.com/jobs?page=N
  __NEXT_DATA__.props.pageProps.dehydratedState.queries[0].state.data.pages[0]
  -> {"nbHits", "nbPages", "hitsPerPage", "page", "hits": [{id, title, address {city, state, zip}, employmentType,
      dateAdded (ms), dateLastModified (ms, refreshed every day), startDate (ms), durationWeeks, hoursPerWeek,
      hourlyPayLow, hourlyPayHigh, salaryMin, salaryMax, categories {data: [{name}]}, specialties {data: [{name}]},
      shifts, clientCorporation {name}}]}

dateAdded is the posting date (dateLastModified changes every day). The job link is taken from the page when it
links to the job, otherwise /jobs/{id}. robots.txt is checked before every run (it allows everything today).
A 403 or a page without its data block stops the run (Blocked); it is never worked around.
"""

from __future__ import annotations

import json
import re
import time
from datetime import datetime, timedelta, timezone

import requests

from app.ats.feed_boards import Blocked as _FeedBlocked
from app.ingest.connectors import clean_str, to_float

HOST = "www.healthcaresupport.com"
LIST = f"https://{HOST}/jobs"
TIMEOUT = (10, 45)
DELAY = 2.0
MAX_PAGES = 80
SLUGS = ("healthcaresupport",)
COMPANY = "HealthCare Support"
_DATA = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)


class SiteNotFound(RuntimeError):
    """Not a HealthCare Support board name."""


class RobotsDisallowed(RuntimeError):
    """robots.txt does not allow the job list (skipped this run, not switched off)."""


class Blocked(_FeedBlocked):
    """The site refused us or sent a page without its job data: not worked around."""


def _check_slug(slug: str) -> None:
    if (slug or "").strip().lower() not in SLUGS:
        raise SiteNotFound(f"healthcaresupport/{slug}: unknown board (only 'healthcaresupport')")


def page_url(slug: str, page: int = 0) -> str:
    _check_slug(slug)
    return f"{LIST}?page={page}"


def check_robots(session: requests.Session, slug: str) -> None:
    from app.ingest.robots import DEFAULT

    rules = DEFAULT.rules(session, HOST)
    if rules.state == "no answer" or not rules.allows(page_url(slug, 1)):
        raise RobotsDisallowed(f"healthcaresupport/{slug}: robots.txt does not allow the job list")


def parse_page(html: str) -> tuple[list[dict], int, int]:
    """(jobs on the page, number of pages, number of jobs) from the page's data block."""
    match = _DATA.search(html or "")
    if not match:
        raise Blocked("healthcaresupport: page without its job data")
    try:
        data = json.loads(match.group(1))
        result = data["props"]["pageProps"]["dehydratedState"]["queries"][0]["state"]["data"]["pages"][0]
    except (ValueError, KeyError, IndexError, TypeError):
        raise Blocked("healthcaresupport: job data in an unknown shape")
    hits = [h for h in result.get("hits") or [] if isinstance(h, dict) and h.get("id") is not None]
    links = _links(html)
    for h in hits:
        h["_url"] = links.get(str(h["id"]))
    return hits, int(result.get("nbPages") or 0), int(result.get("nbHits") or 0)


def _links(html: str) -> dict[str, str]:
    """Job id -> link to its page, for the links the page itself has."""
    found: dict[str, str] = {}
    for href in re.findall(r'href="(/[^"#?]*?(\d{5,})[^"#?]*)"', html or ""):
        path, jid = href
        if "/job" in path.lower() and jid not in found:
            found[jid] = f"https://{HOST}{path}"
    return found


def list_page(session: requests.Session, slug: str, page: int) -> tuple[list[dict], int, int]:
    url = page_url(slug, page)
    headers = {"Accept": "text/html,application/xhtml+xml"}
    resp = None
    for attempt in range(1, 4):
        try:
            resp = session.get(url, headers=headers, timeout=TIMEOUT)
        except (requests.Timeout, requests.ConnectionError):
            if attempt == 3:
                raise RuntimeError(f"healthcaresupport/{slug}: network error")
            time.sleep(2 * attempt)
            continue
        if resp.status_code == 429 or resp.status_code >= 500:
            time.sleep(5 * attempt)
            continue
        break
    if resp is None:
        raise RuntimeError(f"healthcaresupport/{slug}: no answer")
    if resp.status_code in (401, 403):
        raise Blocked(f"healthcaresupport/{slug}: refused ({resp.status_code})")
    resp.raise_for_status()
    return parse_page(resp.text)


def _ms(value) -> datetime | None:
    number = to_float(value)
    if not number:
        return None
    try:
        return datetime.fromtimestamp(number / 1000, timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None


def posted_at(job: dict) -> datetime | None:
    return _ms(job.get("dateAdded"))


def site_total(session: requests.Session, slug: str) -> int | None:
    try:
        check_robots(session, slug)
        return list_page(session, slug, 0)[2]
    except Exception:
        return None


def fetch_site(session: requests.Session, slug: str, max_age_days: int | None = None,
               known_ids: set[str] | None = None, max_new: int | None = None, **_) -> tuple[list[dict], int, list[str]]:
    """(new recent jobs, open jobs, IDs of stored jobs listed again). Reads every page (no date order)."""
    check_robots(session, slug)
    known_ids = known_ids or set()
    cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days) if max_age_days else None
    jobs: list[dict] = []
    seen: list[str] = []
    ids: set[str] = set()
    pages, total = 1, 0
    page = 0
    while page < min(pages, MAX_PAGES):
        if page:
            time.sleep(DELAY)
        batch, n_pages, n_jobs = list_page(session, slug, page)
        if page == 0:
            pages, total = max(n_pages, 1), n_jobs
        if not batch:
            break
        for job in batch:
            jid = str(job["id"])
            if jid in ids:
                continue  # the order can move while we page: a job may show up twice
            ids.add(jid)
            when = posted_at(job)
            if cutoff is not None and when is not None and when < cutoff:
                continue
            if jid in known_ids:
                seen.append(jid)
                continue
            if max_new is None or len(jobs) < max_new:
                jobs.append(job)
        page += 1
    return jobs, total, seen


def _names(value) -> list[str]:
    items = value.get("data") if isinstance(value, dict) else value
    names = []
    for item in items or []:
        name = clean_str(item.get("name")) if isinstance(item, dict) else clean_str(item)
        if name and name not in names:
            names.append(name)
    return names


def _pay(job: dict) -> tuple[float | None, float | None, str | None]:
    low, high = to_float(job.get("hourlyPayLow")), to_float(job.get("hourlyPayHigh"))
    if low or high:
        return low or None, high or None, "hour"
    low, high = to_float(job.get("salaryMin")), to_float(job.get("salaryMax"))
    if low or high:
        return low or None, high or None, "year"
    return None, None, None


def norm_healthcaresupport(job: dict, company: str = COMPANY, slug: str = "healthcaresupport") -> dict:
    address = job.get("address") if isinstance(job.get("address"), dict) else {}
    place = ", ".join(x for x in (clean_str(address.get("city")), clean_str(address.get("state"))) if x)
    low, high, period = _pay(job)
    specialties, categories = _names(job.get("specialties")), _names(job.get("categories"))
    shifts = _names(job.get("shifts")) if isinstance(job.get("shifts"), (list, dict)) else (
        [clean_str(job.get("shifts"))] if clean_str(job.get("shifts")) else [])
    start = _ms(job.get("startDate"))
    facts = [
        f"Specialty: {', '.join(specialties)}" if specialties else None,
        f"Category: {', '.join(categories)}" if categories else None,
        f"Starts: {start.strftime('%b %d, %Y')}" if start else None,
        f"Duration: {int(to_float(job.get('durationWeeks')))} weeks" if to_float(job.get("durationWeeks")) else None,
        f"Hours: {int(to_float(job.get('hoursPerWeek')))} hr/week" if to_float(job.get("hoursPerWeek")) else None,
        f"Shift: {', '.join(shifts)}" if shifts else None,
        f"Openings: {int(to_float(job.get('numOpenings')))}" if to_float(job.get("numOpenings")) else None,
    ]
    url = job.get("_url") or f"{LIST}/{job.get('id')}"
    return {
        "source_job_id": clean_str(job.get("id")),
        "title": clean_str(job.get("title")),
        "company": company or COMPANY,
        "location_raw": place or None,
        "countries_allowed": "United States",
        "timezones": None,
        "employment_type": clean_str(job.get("employmentType")) or clean_str(job.get("rawEmploymentType")),
        "seniority": None,
        "salary_min": low,
        "salary_max": high,
        "currency": "USD" if (low or high) else None,
        "salary_period": period,
        "workplace_type": None,
        "tags": ", ".join(specialties + [c for c in categories if c not in specialties]) or None,
        "description": "\n".join(f for f in facts if f) or None,
        "job_url": url,
        "apply_url": url,
        "posted_at": posted_at(job),
    }
