"""
Jibe careers sites (iCIMS's careers-site product): the public JSON that the careers page itself loads (no key).
Rivian, Insight Global and many other employers whose iCIMS page forwards to their own careers site use it.

A board is one careers site: slug = its host, e.g. "careers.rivian.com".

  GET https://{host}/api/jobs?page=1&sortBy=posted_date&descending=true&internal=false
  -> {"totalCount", "jobs": [{"data": {req_id, slug, title, posted_date ("2026-11-18T19:29:00+0000"),
      description, responsibilities, qualifications, city, state, country, country_code, full_location,
      location_type, employment_type, salary_min_value, salary_max_value, category, categories,
      apply_url, hiring_organization, meta_data}}]}            (10 per page, newest first)

The list already carries the description: one request per page, no detail requests.
Paging stops at the first job older than N days.
python -m app.targets.ats_detect --from-saved finds the site behind a company's iCIMS page.
"""

from __future__ import annotations

import re
import time
from datetime import datetime, timedelta, timezone

import requests

from app.ingest.connectors import clean_str, html_to_text, to_float

MAX_PAGES = 60
TIMEOUT = (10, 45)
MAX_WAIT_SECONDS = 30
_HOST = re.compile(r"^[a-z0-9.-]+\.[a-z]{2,}$")


class SiteNotFound(RuntimeError):
    """The careers site has no Jibe job API."""


def host_of(slug: str) -> str:
    host = re.sub(r"^https?://", "", slug.strip().lower()).split("/")[0]
    if not _HOST.match(host):
        raise ValueError(f"not a Jibe careers host: {slug!r}")
    return host


def list_url(slug: str, page: int) -> str:
    return f"https://{host_of(slug)}/api/jobs?page={page}&sortBy=posted_date&descending=true&internal=false"


def _get(session: requests.Session, url: str, retries: int = 3) -> requests.Response | None:
    for attempt in range(1, retries + 1):
        try:
            resp = session.get(url, timeout=TIMEOUT)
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


def list_page(session: requests.Session, slug: str, page: int) -> tuple[list[dict], int]:
    resp = _get(session, list_url(slug, page))
    if resp is None:
        raise RuntimeError(f"jibe/{slug}: network error")
    if resp.status_code in (401, 403, 404, 410):
        raise SiteNotFound(f"jibe/{slug}: no job API ({resp.status_code})")
    resp.raise_for_status()
    try:
        data = resp.json()
    except ValueError:
        raise SiteNotFound(f"jibe/{slug}: answer was not JSON")
    if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
        raise SiteNotFound(f"jibe/{slug}: no job list")
    jobs = []
    for item in data["jobs"]:
        job = item.get("data", item) if isinstance(item, dict) else None
        if isinstance(job, dict) and (job.get("req_id") or job.get("slug")):
            jobs.append(job)
    return jobs, int(data.get("totalCount") or 0)


def site_total(session: requests.Session, slug: str) -> int | None:
    try:
        return list_page(session, slug, 1)[1]
    except Exception:
        return None


def job_id(job: dict) -> str | None:
    return clean_str(job.get("req_id")) or clean_str(job.get("slug"))


def posted_at(job: dict) -> datetime | None:
    for key in ("posted_date", "create_date"):
        text = clean_str(job.get(key))
        if not text:
            continue
        for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S.%f%z", "%Y-%m-%d"):
            try:
                dt = datetime.strptime(text, fmt)
                return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
            except ValueError:
                continue
    return None


def fetch_site(session: requests.Session, slug: str, max_age_days: int | None = None,
               known_ids: set[str] | None = None, max_new: int | None = None, delay: float = 0.3,
               **_) -> tuple[list[dict], int, list[str]]:
    """(new recent jobs, open jobs, IDs of stored jobs listed again)."""
    known_ids = known_ids or set()
    cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days) if max_age_days else None
    jobs: list[dict] = []
    seen: list[str] = []
    total = 0
    read = 0
    for page in range(1, MAX_PAGES + 1):
        batch, count = list_page(session, slug, page)
        if page == 1:
            total = count
        if not batch:
            break
        read += len(batch)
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
        if cutoff is None and fresh and new == 0 and page > 1:
            break
        if max_new is not None and len(jobs) >= max_new:
            break
        if total and read >= total:
            break
        time.sleep(delay)
    return jobs, total, seen


def _workplace(job: dict) -> str | None:
    text = (clean_str(job.get("location_type")) or "").lower()
    if "remote" in text:
        return "remote"
    if "hybrid" in text:
        return "hybrid"
    if "site" in text or "office" in text:
        return "onsite"
    return None


def _description(job: dict) -> str | None:
    parts = []
    for key, title in (("description", None), ("responsibilities", "Responsibilities"), ("qualifications", "Qualifications")):
        text = html_to_text(job.get(key)) if job.get(key) else None
        if text:
            parts.append(f"{title}\n{text}" if title else text)
    return "\n\n".join(parts) or None


def _tags(job: dict) -> str | None:
    tags = []
    for c in job.get("categories") or []:
        name = clean_str(c.get("name")) if isinstance(c, dict) else clean_str(c)
        if name:
            tags.append(name)
    for v in (job.get("category"), job.get("department")):
        if isinstance(v, list):
            tags += [clean_str(x) for x in v if clean_str(x)]
        elif clean_str(v):
            tags.append(clean_str(v))
    return ", ".join(dict.fromkeys(tags)) or None


def norm_jibe(job: dict, company: str, slug: str = "") -> dict:
    meta = job.get("meta_data") if isinstance(job.get("meta_data"), dict) else {}
    apply = clean_str(job.get("apply_url"))
    url = clean_str(meta.get("canonical_url")) or clean_str(job.get("url")) or apply
    location = clean_str(job.get("full_location")) or ", ".join(
        x for x in (clean_str(job.get("city")), clean_str(job.get("state")), clean_str(job.get("country"))) if x) or None
    return {
        "source_job_id": job_id(job),
        "title": clean_str(job.get("title")),
        "company": company,
        "location_raw": location,
        "countries_allowed": clean_str(job.get("country_code")),
        "timezones": None,
        "employment_type": clean_str(job.get("employment_type")),
        "seniority": None,
        "salary_min": to_float(job.get("salary_min_value")),
        "salary_max": to_float(job.get("salary_max_value")),
        "currency": "USD" if (job.get("salary_min_value") or job.get("salary_max_value")) and clean_str(job.get("country_code")) == "US" else None,
        "salary_period": None,
        "workplace_type": _workplace(job),
        "tags": _tags(job),
        "description": _description(job),
        "job_url": url,
        "apply_url": apply or url,
        "posted_at": posted_at(job),
    }


_REDIRECT = re.compile(r"location\.href\s*=\s*'([^']+)'")


def site_behind_icims(session: requests.Session, icims_sub: str) -> str | None:
    """The Jibe careers host an iCIMS page forwards to ('careers-x' -> 'careers.x.com'), or None."""
    try:
        resp = session.get(f"https://{icims_sub}.icims.com/jobs/search?ss=1&in_iframe=1", timeout=TIMEOUT,
                           headers={"Accept": "text/html"})
    except requests.RequestException:
        return None
    m = _REDIRECT.search(resp.text or "") if resp.status_code == 200 else None
    if not m:
        return None
    target = m.group(1).replace("\\/", "/")
    try:
        host = host_of(target)
    except ValueError:
        return None
    return host if site_total(session, host) is not None else None
