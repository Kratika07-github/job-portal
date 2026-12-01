"""
Phenom careers sites: the public JSON that the careers page itself loads (no key).
TEKsystems, Aerotek, Actalent, Aston Carter (Allegis), GE HealthCare, RTX, Chewy and many other large
employers run their careers site on Phenom.

A board is one careers site: slug = its host, e.g. "careers.teksystems.com".

  list    POST https://{host}/widgets  {"ddoKey": "refineSearch", "from": 0, "size": 50,
                                         "sort": {"field": "postedDate", "order": "desc"}, ...}
          -> {"refineSearch": {"totalHits", "data": {"jobs": [{jobId, title, postedDate, dateCreated, city, state,
              country, cityStateCountry, location, category, subCategory, type, descriptionTeaser, ml_skills,
              applyUrl, multi_location_array}]}}}                                     (newest first)
  detail  POST https://{host}/widgets  {"ddoKey": "jobDetail", "jobId": ...}
          -> {"jobDetail": {"data": {"job": {description, ...}}}}

Paging stops at the first job older than N days. Only new jobs get a detail request.
"""

from __future__ import annotations

import re
import time
from datetime import datetime, timedelta, timezone

import requests

from app.ingest.connectors import clean_str, html_to_text

PAGE_SIZE = 50
MAX_PAGES = 60
TIMEOUT = (10, 45)
MAX_WAIT_SECONDS = 30
_HOST = re.compile(r"^[a-z0-9.-]+\.[a-z]{2,}$")


class SiteNotFound(RuntimeError):
    """The site has no Phenom job API."""


def host_of(slug: str) -> str:
    host = re.sub(r"^https?://", "", slug.strip().lower()).split("/")[0]
    if not _HOST.match(host):
        raise ValueError(f"not a Phenom careers host: {slug!r}")
    return host


def _post(session: requests.Session, slug: str, body: dict, retries: int = 3) -> requests.Response | None:
    host = host_of(slug)
    headers = {"Content-Type": "application/json", "Accept": "application/json",
               "Origin": f"https://{host}", "Referer": f"https://{host}/us/en/search-results"}
    for attempt in range(1, retries + 1):
        try:
            resp = session.post(f"https://{host}/widgets", json=body, headers=headers, timeout=TIMEOUT)
        except (requests.Timeout, requests.ConnectionError):
            if attempt == retries:
                return None
            time.sleep(2 * attempt)
            continue
        if resp.status_code == 429 or resp.status_code >= 500:
            if attempt == retries:
                return resp
            retry_after = resp.headers.get("Retry-After", "")
            wait = int(retry_after) if retry_after.isdigit() else 5 * attempt
            time.sleep(min(wait, MAX_WAIT_SECONDS))
            continue
        return resp
    return None


def search_body(start: int, size: int = PAGE_SIZE) -> dict:
    return {"lang": "en_us", "deviceType": "desktop", "country": "us", "pageName": "search-results",
            "ddoKey": "refineSearch", "sortBy": "Most recent", "subsearch": "", "from": start, "jobs": True,
            "counts": False, "all_fields": [], "size": size, "clearAll": False, "jdsource": "facets",
            "isSliderEnable": False, "pageId": "page1", "siteType": "external", "keywords": "", "global": True,
            "selected_fields": {}, "sort": {"order": "desc", "field": "postedDate"}, "locationData": {}}


def list_page(session: requests.Session, slug: str, start: int, size: int = PAGE_SIZE) -> tuple[list[dict], int]:
    resp = _post(session, slug, search_body(start, size))
    if resp is None:
        raise RuntimeError(f"phenom/{slug}: network error")
    if resp.status_code in (401, 403, 404, 405, 410):
        raise SiteNotFound(f"phenom/{slug}: no job API ({resp.status_code})")
    resp.raise_for_status()
    try:
        block = resp.json().get("refineSearch") or {}
    except (ValueError, AttributeError):
        raise SiteNotFound(f"phenom/{slug}: answer was not JSON")
    data = block.get("data") if isinstance(block, dict) else None
    if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
        raise SiteNotFound(f"phenom/{slug}: no job list")
    jobs = [j for j in data["jobs"] if isinstance(j, dict) and (j.get("jobId") or j.get("reqId"))]
    return jobs, int(block.get("totalHits") or 0)


def site_total(session: requests.Session, slug: str) -> int | None:
    try:
        return list_page(session, slug, 0, size=1)[1]
    except Exception:
        return None


def job_id(job: dict) -> str | None:
    return clean_str(job.get("jobId")) or clean_str(job.get("reqId"))


def posted_at(job: dict, now: datetime | None = None) -> datetime | None:
    """postedDate, else dateCreated. Some sites (DHL) send a future postedDate; a future date is never used."""
    now = now or datetime.now(timezone.utc)
    found = False
    for key in ("postedDate", "dateCreated"):
        text = clean_str(job.get(key))
        if not text:
            continue
        for fmt in ("%Y-%m-%dT%H:%M:%S.%f%z", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%d"):
            try:
                dt = datetime.strptime(text, fmt)
            except ValueError:
                continue
            dt = (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
            if dt <= now:
                return dt
            found = True
            break
    return now if found else None


def fetch_site(session: requests.Session, slug: str, max_age_days: int | None = None,
               known_ids: set[str] | None = None, max_new: int | None = None, with_details: bool = True,
               delay: float = 0.3) -> tuple[list[dict], int, list[str]]:
    """(new recent jobs with details, open jobs, IDs of stored jobs listed again)."""
    known_ids = known_ids or set()
    cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days) if max_age_days else None
    jobs: list[dict] = []
    seen: list[str] = []
    total = 0
    start = 0
    for page in range(MAX_PAGES):
        batch, count = list_page(session, slug, start)
        if page == 0:
            total = count
        if not batch:
            break
        start += len(batch)
        fresh = new = 0
        for j in batch:
            when = posted_at(j)
            if cutoff is not None and (when is None or when < cutoff):
                continue
            fresh += 1
            jid = job_id(j)
            if jid in known_ids:
                seen.append(jid)
                continue
            if max_new is not None and len(jobs) >= max_new:
                continue
            new += 1
            jobs.append(j)
        if cutoff is not None and fresh < len(batch):
            break  # newest first: an older job on this page means the rest is older too
        if cutoff is None and fresh and new == 0 and page > 0:
            break
        if max_new is not None and len(jobs) >= max_new:
            break
        if total and start >= total:
            break
        time.sleep(delay)
    if with_details:
        for job in jobs:
            resp = _post(session, slug, {"lang": "en_us", "deviceType": "desktop", "country": "us",
                                         "pageName": "job", "ddoKey": "jobDetail", "jobId": job_id(job)}, retries=2)
            if resp is not None and resp.status_code == 200:
                try:
                    detail = ((resp.json().get("jobDetail") or {}).get("data") or {}).get("job")
                    if isinstance(detail, dict):
                        job["_detail"] = detail
                except (ValueError, AttributeError):
                    pass
            time.sleep(delay)
    return jobs, total, seen


def _skills(job: dict) -> list[str]:
    out = []
    for s in job.get("ml_skills") or []:
        name = clean_str(s.get("name") if isinstance(s, dict) else s)
        if name:
            out.append(name)
    return out


def _workplace(job: dict) -> str | None:
    text = " ".join(str(job.get(k) or "") for k in ("title", "location", "cityStateCountry", "type")).lower()
    if "remote" in text:
        return "remote"
    if "hybrid" in text:
        return "hybrid"
    return None


def norm_phenom(job: dict, company: str, slug: str = "") -> dict:
    detail = job.get("_detail") or {}
    jid = job_id(job)
    url = f"https://{host_of(slug)}/us/en/job/{jid}" if slug and jid else clean_str(job.get("applyUrl"))
    places = [clean_str(x) for x in (job.get("multi_location_array") or []) if isinstance(x, str)]
    location = "; ".join(p for p in dict.fromkeys(places) if p) or clean_str(job.get("cityStateCountry")) \
        or clean_str(job.get("location"))
    description = detail.get("description") or job.get("descriptionTeaser")
    tags = [clean_str(job.get("category")), clean_str(job.get("subCategory")), *_skills(job)]
    return {
        "source_job_id": jid,
        "title": clean_str(job.get("title")),
        "company": company,
        "location_raw": location,
        "countries_allowed": clean_str(job.get("country")),
        "timezones": None,
        "employment_type": clean_str(job.get("type")),
        "seniority": None,
        "salary_min": None,
        "salary_max": None,
        "currency": None,
        "salary_period": None,
        "workplace_type": _workplace(job),
        "tags": ", ".join(t for t in dict.fromkeys(tags) if t) or None,
        "description": html_to_text(description) if description else None,
        "job_url": url,
        "apply_url": clean_str(job.get("applyUrl")) or url,
        "posted_at": posted_at(job),
    }
