"""
Oracle Recruiting Cloud (Oracle Fusion HCM "Candidate Experience") careers sites: the public JSON that the
careers page itself loads (no key). JPMorgan Chase, BNY, Honeywell and many other large employers use it.

A board is one careers site: slug "host|siteNumber", e.g. "jpmc.fa.oraclecloud.com|CX_1001"
(python -m app.targets.ats_detect finds these on the company's careers pages).

  list   GET https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitions
             ?onlyData=true&expand=requisitionList.secondaryLocations
             &finder=findReqs;siteNumber={site},limit=25,offset=0,sortBy=POSTING_DATES_DESC
         -> {"items": [{"TotalJobsCount", "requisitionList": [{Id, Title, PostedDate ("2026-11-19"),
             PrimaryLocation, PrimaryLocationCountry, WorkplaceType, JobFamily, JobFunction,
             ShortDescriptionStr, secondaryLocations}]}]}
  detail GET .../recruitingCEJobRequisitionDetails?expand=all&onlyData=true&finder=ById;Id="{id}",siteNumber={site}
         -> {"items": [{ExternalDescriptionStr, ExternalResponsibilitiesStr, ExternalQualificationsStr, skills, ...}]}

Newest first: paging stops at the first page with nothing posted in the last N days (compared by day:
the list has no time), or with only jobs already stored. Only new jobs get a detail request.
"""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

import requests

from app.ingest.connectors import clean_str, html_to_text, to_datetime

PAGE_SIZE = 25
MAX_PAGES = 40
TIMEOUT = (10, 45)
MAX_WAIT_SECONDS = 30
API = "https://{host}/hcmRestApi/resources/latest"


class SiteNotFound(RuntimeError):
    """The careers site does not exist (any more)."""


def parse_slug(slug: str) -> tuple[str, str]:
    host, sep, site = slug.partition("|")
    if not sep or not host or not site or "/" in host:
        raise ValueError(f"not an Oracle slug (host|siteNumber): {slug!r}")
    return host.lower(), site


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


def list_url(slug: str, offset: int = 0, limit: int = PAGE_SIZE) -> str:
    host, site = parse_slug(slug)
    # the finder is written as Oracle's own page writes it (';' and ',' unencoded)
    return (f"{API.format(host=host)}/recruitingCEJobRequisitions?onlyData=true"
            f"&expand=requisitionList.secondaryLocations"
            f"&finder=findReqs;siteNumber={site},limit={limit},offset={offset},sortBy=POSTING_DATES_DESC")


def detail_url(slug: str, job_id: str) -> str:
    host, site = parse_slug(slug)
    return (f"{API.format(host=host)}/recruitingCEJobRequisitionDetails?expand=all&onlyData=true"
            f"&finder=ById;Id=%22{job_id}%22,siteNumber={site}")


def public_url(slug: str, job_id: str) -> str:
    host, site = parse_slug(slug)
    return f"https://{host}/hcmUI/CandidateExperience/en/sites/{site}/job/{job_id}"


def list_page(session: requests.Session, slug: str, offset: int, limit: int = PAGE_SIZE) -> tuple[list[dict], int]:
    resp = _get(session, list_url(slug, offset, limit))
    if resp is None:
        raise RuntimeError(f"oracle/{slug}: network error")
    if resp.status_code in (400, 404, 410):
        raise SiteNotFound(f"oracle/{slug}: site not found ({resp.status_code})")
    resp.raise_for_status()
    try:
        data = resp.json()
        block = data["items"][0]
    except (ValueError, KeyError, IndexError, TypeError):
        raise RuntimeError(f"oracle/{slug}: unexpected response")
    reqs = [r for r in (block.get("requisitionList") or []) if isinstance(r, dict) and r.get("Id")]
    return reqs, int(block.get("TotalJobsCount") or 0)


def site_total(session: requests.Session, slug: str) -> int | None:
    """Open jobs on a site (one small request), or None when it does not answer."""
    try:
        return list_page(session, slug, 0, limit=1)[1]
    except Exception:
        return None


def posted_at(job: dict) -> datetime | None:
    return to_datetime(job.get("PostedDate"))


def fetch_site(session: requests.Session, slug: str, max_age_days: int | None = None,
               known_ids: set[str] | None = None, max_new: int | None = None, with_details: bool = True,
               delay: float = 0.2) -> tuple[list[dict], int, list[str]]:
    """(new recent jobs with details, open jobs, IDs of stored jobs listed again)."""
    known_ids = known_ids or set()
    cutoff_day = (datetime.now(timezone.utc) - timedelta(days=max_age_days)).date() if max_age_days else None
    cutoff_none = cutoff_day is None
    jobs: list[dict] = []
    seen: list[str] = []
    total = 0
    for page in range(MAX_PAGES):
        reqs, count = list_page(session, slug, page * PAGE_SIZE)
        if page == 0:
            total = count
        if not reqs:
            break
        fresh = new = 0
        for r in reqs:
            when = posted_at(r)
            if cutoff_day is not None and (when is None or when.date() < cutoff_day):
                continue
            fresh += 1
            rid = str(r["Id"])
            if rid in known_ids:
                seen.append(rid)
                continue
            if max_new is not None and len(jobs) >= max_new:
                continue
            new += 1
            jobs.append(r)
        if cutoff_day is not None and fresh < len(reqs):
            break  # newest first: an older job on this page means the rest is older too
        if cutoff_none and fresh and new == 0 and page > 0:
            break  # no age limit: a whole page of stored jobs ends the run. With an age limit we read on,
            # so jobs left over by max_new last time (big sites) are still reached
        if max_new is not None and len(jobs) >= max_new:
            break
        if len(reqs) < PAGE_SIZE or (page + 1) * PAGE_SIZE >= total > 0:
            break
        time.sleep(delay)
    if with_details:
        for job in jobs:
            resp = _get(session, detail_url(slug, str(job["Id"])), retries=2)
            if resp is not None and resp.status_code == 200:
                try:
                    items = resp.json().get("items") or []
                    if items and isinstance(items[0], dict):
                        job["_detail"] = items[0]
                except ValueError:
                    pass
            time.sleep(delay)
    return jobs, total, seen


def _description(job: dict) -> str | None:
    d = job.get("_detail") or {}
    parts = []
    for key, title in (("ExternalDescriptionStr", None), ("ExternalResponsibilitiesStr", "Responsibilities"),
                       ("ExternalQualificationsStr", "Qualifications")):
        text = html_to_text(d.get(key)) if d.get(key) else None
        if text:
            parts.append(f"{title}\n{text}" if title else text)
    if not parts and job.get("ShortDescriptionStr"):
        parts.append(html_to_text(job["ShortDescriptionStr"]) or "")
    return "\n\n".join(p for p in parts if p) or None


def _workplace(job: dict) -> str | None:
    text = (clean_str(job.get("WorkplaceType")) or clean_str((job.get("_detail") or {}).get("WorkplaceType")) or "").lower()
    if "remote" in text:
        return "remote"
    if "hybrid" in text:
        return "hybrid"
    if "site" in text or "office" in text:
        return "onsite"
    return None


def _locations(job: dict) -> str | None:
    places = [clean_str(job.get("PrimaryLocation"))]
    for loc in job.get("secondaryLocations") or []:
        if isinstance(loc, dict):
            places.append(clean_str(loc.get("Name")))
    places = [p for p in dict.fromkeys(places) if p]
    return "; ".join(places) or None


def _skills(job: dict) -> list[str]:
    out = []
    for s in (job.get("_detail") or {}).get("skills") or []:
        if isinstance(s, dict):
            name = clean_str(s.get("Skill") or s.get("Name"))
            if name:
                out.append(name)
    return out


def norm_oracle(job: dict, company: str, slug: str = "") -> dict:
    jid = clean_str(job.get("Id"))
    detail = job.get("_detail") or {}
    url = public_url(slug, jid) if slug and jid else None
    tags = [clean_str(job.get("JobFamily")), clean_str(job.get("JobFunction") or detail.get("JobFunction")),
            *_skills(job)]
    return {
        "source_job_id": jid,
        "title": clean_str(job.get("Title")),
        "company": company,
        "location_raw": _locations(job),
        "countries_allowed": clean_str(job.get("PrimaryLocationCountry")),
        "timezones": None,
        "employment_type": clean_str(detail.get("JobSchedule") or job.get("JobSchedule") or detail.get("JobType")),
        "seniority": clean_str(detail.get("JobLevel")),
        "salary_min": None,
        "salary_max": None,
        "currency": None,
        "salary_period": None,
        "workplace_type": _workplace(job),
        "tags": ", ".join(t for t in dict.fromkeys(tags) if t) or None,
        "description": _description(job),
        "job_url": url,
        "apply_url": url,
        "posted_at": posted_at(job),
    }
