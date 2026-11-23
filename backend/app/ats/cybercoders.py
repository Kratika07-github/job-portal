"""
CyberCoders (recruiting company): the public JSON job search that www.cybercoders.com itself loads.
Its jobs are roles CyberCoders recruits for; they are stored under the company "CyberCoders".

A board is the whole site: slug "cybercoders" (business unit 1, the one cybercoders.com shows).

  GET https://www.cybercoders.com/ccv5-jobs/search?keyword=&rows=50&page=1&sortType=date&daysPosted=0&buid=1
  -> {"numFound", "jobs": [{Id, jobId, jobTitle, tags, JobURL, SalaryMin, SalaryMax, SalaryType ("Annually",
      "Hourly"), DatePost ("2026-11-20T17:51:32.940Z"), City [..], StateCode [..], TaxTerm ("PERM", ...),
      ShortDescription, WorkLocationTypeId, CompanyName, IsCorporateJob}]}          (newest first)

The job page is https://www.cybercoders.com/{JobURL}. The list already carries a short description: no detail
requests. daysPosted is not used: it filters on another date than DatePost, so paging stops at the first page
with nothing posted in the last N days instead. robots.txt is checked before every run (it allows the search
today). A 403 or a non-JSON answer stops the run (Blocked); it is never worked around.
"""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

import requests

from app.ats.feed_boards import Blocked as _FeedBlocked
from app.ingest.connectors import clean_str, html_to_text, join_list, normalise_period, to_float

HOST = "www.cybercoders.com"
SEARCH = f"https://{HOST}/ccv5-jobs/search"
PAGE_SIZE = 50
MAX_PAGES = 20
TIMEOUT = (10, 45)
DELAY = 1.0
BUSINESS_UNITS = {"cybercoders": 1}


class SiteNotFound(RuntimeError):
    """Not a CyberCoders board name."""


class RobotsDisallowed(RuntimeError):
    """robots.txt does not allow the job search (skipped this run, not switched off)."""


class Blocked(_FeedBlocked):
    """The site refused us or answered with something other than JSON: not worked around."""


def business_unit(slug: str) -> int:
    unit = BUSINESS_UNITS.get((slug or "").strip().lower())
    if unit is None:
        raise SiteNotFound(f"cybercoders/{slug}: unknown board (only 'cybercoders')")
    return unit


def search_url(slug: str, page: int = 1, rows: int = PAGE_SIZE) -> str:
    return (f"{SEARCH}?keyword=&rows={rows}&page={page}&sortType=date&daysPosted=0"
            f"&buid={business_unit(slug)}")


def job_url(job: dict) -> str | None:
    path = clean_str(job.get("JobURL"))
    if not path:
        return None
    return path if path.startswith("http") else f"https://{HOST}/{path.lstrip('/')}"


def check_robots(session: requests.Session, slug: str) -> None:
    from app.ingest.robots import DEFAULT

    rules = DEFAULT.rules(session, HOST)
    if rules.state == "no answer" or not rules.allows(search_url(slug)):
        raise RobotsDisallowed(f"cybercoders/{slug}: robots.txt does not allow the job search")


def list_page(session: requests.Session, slug: str, page: int) -> tuple[list[dict], int]:
    url = search_url(slug, page)
    headers = {"Accept": "application/json", "Referer": f"https://{HOST}/jobs"}
    resp = None
    for attempt in range(1, 4):
        try:
            resp = session.get(url, headers=headers, timeout=TIMEOUT)
        except (requests.Timeout, requests.ConnectionError):
            if attempt == 3:
                raise RuntimeError(f"cybercoders/{slug}: network error")
            time.sleep(2 * attempt)
            continue
        if resp.status_code == 429 or resp.status_code >= 500:
            time.sleep(5 * attempt)
            continue
        break
    if resp is None:
        raise RuntimeError(f"cybercoders/{slug}: no answer")
    if resp.status_code in (401, 403):
        raise Blocked(f"cybercoders/{slug}: refused ({resp.status_code})")
    resp.raise_for_status()
    try:
        data = resp.json()
    except ValueError:
        raise Blocked(f"cybercoders/{slug}: answer was not JSON")
    if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
        raise RuntimeError(f"cybercoders/{slug}: unexpected answer")
    jobs = [j for j in data["jobs"] if isinstance(j, dict) and clean_str(j.get("Id"))]
    return jobs, int(data.get("numFound") or 0)


def posted_at(job: dict) -> datetime | None:
    text = clean_str(job.get("DatePost"))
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
        return list_page(session, slug, 1)[1]
    except Exception:
        return None


def fetch_site(session: requests.Session, slug: str, max_age_days: int | None = None,
               known_ids: set[str] | None = None, max_new: int | None = None, **_) -> tuple[list[dict], int, list[str]]:
    """(new recent jobs, open jobs, IDs of stored jobs listed again). Stops at a page with nothing recent."""
    check_robots(session, slug)
    known_ids = known_ids or set()
    cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days) if max_age_days else None
    jobs: list[dict] = []
    seen: list[str] = []
    total = 0
    read = 0
    for page in range(1, MAX_PAGES + 1):
        if page > 1:
            time.sleep(DELAY)
        batch, count = list_page(session, slug, page)
        total = total or count
        if not batch:
            break
        recent = 0
        for job in batch:
            when = posted_at(job)
            if cutoff is not None and when is not None and when < cutoff:
                continue
            recent += 1
            jid = str(clean_str(job.get("Id")))
            if jid in known_ids:
                seen.append(jid)
                continue
            if max_new is None or len(jobs) < max_new:
                jobs.append(job)
        read += len(batch)
        if (cutoff is not None and recent == 0) or (total and read >= total):
            break  # newest first: a page with nothing recent ends the list
    return jobs, total, seen


def employment_type(tax_term) -> str | None:
    """CyberCoders' TaxTerm in words the job type rules read (PERM -> Permanent, ...)."""
    text = (clean_str(tax_term) or "").upper()
    if not text:
        return None
    if text in ("CTH", "C2H") or "TO HIRE" in text or "TO PERM" in text:
        return "Contract to hire"
    if text.startswith("PERM") or text in ("FTE", "DIRECT HIRE", "DIRECT"):
        return "Permanent"
    if text.startswith("CONT") or text in ("TEMP", "1099", "W2", "C2C"):
        return "Contract"
    return clean_str(tax_term)


def _location(job: dict) -> str | None:
    def first(value):
        if isinstance(value, list):
            return clean_str(value[0]) if value else None
        return clean_str(value)

    city, state = first(job.get("City")), first(job.get("StateCode"))
    place = ", ".join(x for x in (city, state) if x)
    return place or None


def norm_cybercoders(job: dict, company: str = "CyberCoders", slug: str = "cybercoders") -> dict:
    title = clean_str(job.get("jobTitle")) or clean_str(job.get("JobTitleThirdParty"))
    low, high = to_float(job.get("SalaryMin")), to_float(job.get("SalaryMax"))
    has_salary = bool(low or high)
    url = job_url(job)
    remote = "remote" in (title or "").lower()
    return {
        "source_job_id": clean_str(job.get("Id")),
        "title": title,
        "company": company or "CyberCoders",
        "location_raw": _location(job),
        "countries_allowed": "United States",
        "timezones": None,
        "employment_type": employment_type(job.get("TaxTerm")),
        "seniority": None,
        "salary_min": low or None,
        "salary_max": high or None,
        "currency": "USD" if has_salary else None,
        "salary_period": (normalise_period(job.get("SalaryType")) or "year") if has_salary else None,
        "workplace_type": "remote" if remote else None,
        "tags": join_list(job.get("tags")),
        "description": html_to_text(job.get("ShortDescription")),
        "job_url": url,
        "apply_url": url,
        "posted_at": posted_at(job),
    }
