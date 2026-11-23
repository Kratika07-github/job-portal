"""
Eightfold careers sites ("PCSX"): the public JSON that the careers page itself loads (no key).
Morgan Stanley, Lockheed Martin, Northrop Grumman, UKG and other large employers use it.

A board is one careers site: slug "host|domain", e.g. "morganstanley|morganstanley.com"
(host = the part before .eightfold.ai; domain = the company's web domain the site asks for).
A site on the company's own address (e.g. careers.deere.com) is written with its full host:
"careers.deere.com|johndeere.com"; the same /api/pcsx addresses are asked there.

  list   GET https://{host}.eightfold.ai/api/pcsx/search?domain={domain}&query=&location=&start=0&sort_by=timestamp
         -> {"data": {"count", "positions": [{id, name, locations, standardizedLocations, postedTs (epoch s),
             department, workLocationOption, displayJobId, positionUrl}]}}      (10 per page, newest first)
  detail GET https://{host}.eightfold.ai/api/pcsx/position_details?position_id={id}&domain={domain}&hl=en
         -> {"data": {"jobDescription" (HTML), ...}}

Older sites (e.g. Netflix, explore.jobs.netflix.net) answer 403 on /api/pcsx; they are read through the older
public API instead, which the same careers page loads:
  list   GET {base}/api/apply/v2/jobs?domain={domain}&start=0&num=10&sort_by=new&query=
         -> {"count", "positions": [{id, name, location, locations, department, t_create (epoch s),
             work_location_option, canonicalPositionUrl, type}]}                     (newest first)
  detail GET {base}/api/apply/v2/jobs/{id}?domain={domain}  -> {job_description (HTML), type, ...}
Positions from it are turned into the shape above, so the rest of the code is the same.

Paging stops at the first page with a job older than N days, or with only jobs already stored.
Only new jobs get a detail request.
"""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

import requests

from app.ingest.connectors import clean_str, html_to_text

MAX_PAGES = 60
TIMEOUT = (10, 45)
MAX_WAIT_SECONDS = 30


class SiteNotFound(RuntimeError):
    """The careers site does not exist (any more)."""


def parse_slug(slug: str) -> tuple[str, str]:
    host, sep, domain = slug.partition("|")
    host = host.lower().removesuffix(".eightfold.ai")
    if not sep or not host or not domain or "/" in host:
        raise ValueError(f"not an Eightfold slug (host|domain): {slug!r}")
    return host, domain.lower()


def base_url(slug: str) -> str:
    host = parse_slug(slug)[0]
    return f"https://{host}" if "." in host else f"https://{host}.eightfold.ai"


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


def list_url(slug: str, start: int = 0) -> str:
    _, domain = parse_slug(slug)
    return f"{base_url(slug)}/api/pcsx/search?domain={domain}&query=&location=&start={start}&sort_by=timestamp"


def detail_url(slug: str, job_id: str) -> str:
    _, domain = parse_slug(slug)
    return f"{base_url(slug)}/api/pcsx/position_details?position_id={job_id}&domain={domain}&hl=en"


def v2_list_url(slug: str, start: int = 0) -> str:
    _, domain = parse_slug(slug)
    return f"{base_url(slug)}/api/apply/v2/jobs?domain={domain}&start={start}&num=10&sort_by=new&query="


def v2_detail_url(slug: str, job_id: str) -> str:
    _, domain = parse_slug(slug)
    return f"{base_url(slug)}/api/apply/v2/jobs/{job_id}?domain={domain}"


def _from_v2(p: dict) -> dict:
    """An older-API position in the /api/pcsx shape."""
    locs = p.get("locations") if isinstance(p.get("locations"), list) else []
    if not locs and clean_str(p.get("location")):
        locs = [p.get("location")]
    return {"id": p.get("id"), "name": p.get("name") or p.get("posting_name"), "locations": locs,
            "postedTs": p.get("t_create"), "department": p.get("department"),
            "workLocationOption": p.get("work_location_option"), "positionUrl": p.get("canonicalPositionUrl"),
            "_v2": True}


def _v2_page(session: requests.Session, slug: str, start: int) -> tuple[list[dict], int] | None:
    resp = _get(session, v2_list_url(slug, start))
    if resp is None or resp.status_code != 200:
        return None
    try:
        data = resp.json()
    except ValueError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("positions"), list):
        return None
    positions = [_from_v2(p) for p in data["positions"] if isinstance(p, dict) and p.get("id")]
    return positions, int(data.get("count") or 0)


def list_page(session: requests.Session, slug: str, start: int) -> tuple[list[dict], int]:
    resp = _get(session, list_url(slug, start))
    if resp is None:
        raise RuntimeError(f"eightfold/{slug}: network error")
    if resp.status_code in (401, 403, 404, 410):
        older = _v2_page(session, slug, start)  # older Eightfold sites: /api/apply/v2
        if older is not None:
            return older
        raise SiteNotFound(f"eightfold/{slug}: site not found ({resp.status_code})")
    resp.raise_for_status()
    try:
        data = resp.json().get("data") or {}
    except (ValueError, AttributeError):
        raise RuntimeError(f"eightfold/{slug}: unexpected response")
    if not isinstance(data, dict) or not isinstance(data.get("positions"), list):
        raise RuntimeError(f"eightfold/{slug}: unexpected response")
    positions = [p for p in data["positions"] if isinstance(p, dict) and p.get("id")]
    return positions, int(data.get("count") or 0)


def site_total(session: requests.Session, slug: str) -> int | None:
    """Open jobs on a site (one request), or None when it does not answer."""
    try:
        return list_page(session, slug, 0)[1]
    except Exception:
        return None


def posted_at(job: dict) -> datetime | None:
    ts = job.get("postedTs") or job.get("creationTs")
    try:
        return datetime.fromtimestamp(int(ts), tz=timezone.utc) if ts else None
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def fetch_site(session: requests.Session, slug: str, max_age_days: int | None = None,
               known_ids: set[str] | None = None, max_new: int | None = None, with_details: bool = True,
               delay: float = 0.3) -> tuple[list[dict], int, list[str]]:
    """(new recent jobs with details, open jobs, IDs of stored jobs listed again)."""
    known_ids = known_ids or set()
    cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days) if max_age_days else None
    cutoff_none = cutoff is None
    jobs: list[dict] = []
    seen: list[str] = []
    total = 0
    start = 0
    for page in range(MAX_PAGES):
        positions, count = list_page(session, slug, start)
        if page == 0:
            total = count
        if not positions:
            break
        fresh = new = 0
        for p in positions:
            when = posted_at(p)
            if cutoff is not None and (when is None or when < cutoff):
                continue
            fresh += 1
            pid = str(p["id"])
            if pid in known_ids:
                seen.append(pid)
                continue
            if max_new is not None and len(jobs) >= max_new:
                continue
            new += 1
            jobs.append(p)
        start += len(positions)
        if cutoff is not None and fresh < len(positions):
            break  # newest first: an older job on this page means the rest is older too
        if cutoff_none and fresh and new == 0 and page > 0:
            break  # no age limit: a whole page of stored jobs ends the run. With an age limit we read on,
            # so jobs left over by max_new last time (big sites) are still reached
        if max_new is not None and len(jobs) >= max_new:
            break
        if total and start >= total:
            break
        time.sleep(delay)
    if with_details:
        for job in jobs:
            v2 = bool(job.get("_v2"))
            url = v2_detail_url(slug, str(job["id"])) if v2 else detail_url(slug, str(job["id"]))
            resp = _get(session, url, retries=2)
            if resp is not None and resp.status_code == 200:
                try:
                    body = resp.json()
                    detail = body if v2 else body.get("data")
                    if isinstance(detail, dict):
                        if v2:
                            detail = {"jobDescription": detail.get("job_description"),
                                      "type": None if detail.get("type") == "ATS" else detail.get("type")}
                        job["_detail"] = detail
                except ValueError:
                    pass
            time.sleep(delay)
    return jobs, total, seen


def _country(job: dict) -> str | None:
    codes = []
    for loc in job.get("standardizedLocations") or []:
        part = clean_str(str(loc).split(",")[-1])
        if part and len(part) == 2 and part.isalpha():
            codes.append(part.upper())
    return ", ".join(dict.fromkeys(codes)) or None


def _workplace(job: dict) -> str | None:
    text = (clean_str(job.get("workLocationOption")) or "").lower()
    if "remote" in text:
        return "remote"
    if "hybrid" in text:
        return "hybrid"
    if "site" in text or "office" in text:
        return "onsite"
    return None


def norm_eightfold(job: dict, company: str, slug: str = "") -> dict:
    detail = job.get("_detail") or {}
    path = clean_str(job.get("positionUrl"))
    url = f"{base_url(slug)}{path}" if slug and path and path.startswith("/") else path
    locs = [clean_str(x) for x in (job.get("locations") or []) if clean_str(x)]
    return {
        "source_job_id": clean_str(job.get("id")),
        "title": clean_str(job.get("name")),
        "company": company,
        "location_raw": "; ".join(dict.fromkeys(locs)) or None,
        "countries_allowed": _country(job),
        "timezones": None,
        "employment_type": clean_str(detail.get("type") or detail.get("employmentType")),
        "seniority": None,
        "salary_min": None,
        "salary_max": None,
        "currency": None,
        "salary_period": None,
        "workplace_type": _workplace(job),
        "tags": clean_str(job.get("department")),
        "description": html_to_text(detail.get("jobDescription")) if detail.get("jobDescription") else None,
        "job_url": url,
        "apply_url": url,
        "posted_at": posted_at(job),
    }
