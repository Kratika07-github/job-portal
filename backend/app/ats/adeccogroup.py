"""
Adecco Group brand careers sites (PDS Tech today; Akkodis, Pontoon and other brands run the same site):
the public JSON job search the site's own job search page loads.

A board is one brand site: slug "host|brand|country|language[|siteName]", e.g. "www.pdstech.com|pds|US|en-US",
"www.akkodis.com|modis|US|en|akkodis" (Akkodis US: brand "modis", site "akkodis"; siteName defaults to the brand).

  list    POST https://{host}/api/data/jobs/summarized
          {"brand", "siteName", "countryCode", "languageCode", "countryCookie", "langCookie", "range": 0,
           "filtersToDisplay": "", "queryString": "&sort=PostedDate desc"}
          (PDS reads countryCode/languageCode, Akkodis countryCookie/langCookie: both are sent)
          -> {"pagination": {"total", "nextRange", "pageCount"}, "jobs": [{jobId, jobTitle, jobLocation, cityName,
              stateName, contractTypeTitle, minsalary, maxsalary, salaryCurrency, salaryTimeScale, isRemote,
              jobCategoryTitle, jobSubCategoryTitle, postedDate, firstPostedDate, jobCreationDate, ...}]}
              (10 per page, newest first; "description" is empty in the list)
  detail  GET https://{host}/api/data/jobs/job-description-details/{jobId}/{brand}/{country}/{language}/job-details
          -> {jobDescription (HTML), ...}

Paging stops at the first page with nothing posted in the last N days (by postedDate, the sort order). The
posting date stored is firstPostedDate, so a reposted job keeps its first date. Only new jobs get a detail
request. The recruiter's name in the detail is not stored. robots.txt is checked before every run (it allows
/api/data/ today; it disallows /data/ and /infos/). A 403 or a non-JSON answer stops the run (Blocked).
"""

from __future__ import annotations

import json
import re
import time
from datetime import datetime, timedelta, timezone

import requests

from app.ats.feed_boards import Blocked as _FeedBlocked
from app.ingest.connectors import clean_str, html_to_text, normalise_period, to_float

TIMEOUT = (10, 45)
DELAY = 1.0
MAX_PAGES = 30
COUNTRIES = {"US": "United States", "CA": "Canada", "GB": "United Kingdom", "UK": "United Kingdom"}


class SiteNotFound(RuntimeError):
    """Not a valid board (slug) or the site has no such job search."""


class RobotsDisallowed(RuntimeError):
    """robots.txt does not allow the job search (skipped this run, not switched off)."""


class Blocked(_FeedBlocked):
    """The site refused us or answered with something other than JSON: not worked around."""


def _parts(slug: str) -> list[str]:
    parts = [p.strip() for p in (slug or "").split("|")]
    if len(parts) not in (4, 5) or not all(parts) or "/" in parts[0] or "." not in parts[0]:
        raise SiteNotFound(f"adeccogroup/{slug}: not a board (host|brand|country|language[|siteName])")
    return parts


def parse_slug(slug: str) -> tuple[str, str, str, str]:
    host, brand, country, language = _parts(slug)[:4]
    return host.lower(), brand, country, language


def site_name(slug: str) -> str:
    parts = _parts(slug)
    return parts[4] if len(parts) == 5 else parts[1]


# job page address per site: {id} (lower case), {country}, {lang} (lower case), {name} (title + city + state as
# words joined by "-", e.g. "technician-ost-melbourne-florida"); default: /job-search?jobId={id}
JOB_PAGES = {
    "www.pdstech.com": "/job-search?jobId={id}",
    "www.akkodis.com": "/{lang}-{country}/careers/jobs/{name}/{id}",
}


def _words(*values) -> str:
    text = " ".join(v for v in values if v)
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def list_url(slug: str) -> str:
    return f"https://{parse_slug(slug)[0]}/api/data/jobs/summarized"


def detail_url(slug: str, job_id: str) -> str:
    host, brand, country, language = parse_slug(slug)
    return f"https://{host}/api/data/jobs/job-description-details/{job_id}/{brand}/{country}/{language}/job-details"


def job_url(slug: str, job: dict | str) -> str:
    """The job's page on the site (job: the job from the list, or just its ID)."""
    info = job if isinstance(job, dict) else {"jobId": job}
    job_id = clean_str(info.get("jobId")) or ""
    host, _, country, language = parse_slug(slug)
    path = JOB_PAGES.get(host, "/job-search?jobId={id}")
    lang = language.split("-")[0].lower()
    name = _words(clean_str(info.get("jobTitle")), clean_str(info.get("cityName")), clean_str(info.get("stateName")))
    return f"https://{host}" + path.format(id=job_id.lower(), country=country.lower(), lang=lang, name=name or "job")


def check_robots(session: requests.Session, slug: str) -> None:
    from app.ingest.robots import DEFAULT

    host = parse_slug(slug)[0]
    rules = DEFAULT.rules(session, host)
    if rules.state == "no answer" or not rules.allows(list_url(slug)) or not rules.allows(detail_url(slug, "X")):
        raise RobotsDisallowed(f"adeccogroup/{slug}: robots.txt does not allow the job search")


def _send(session: requests.Session, slug: str, method: str, url: str, body: dict | None = None):
    host = parse_slug(slug)[0]
    headers = {"Accept": "application/json", "Origin": f"https://{host}", "Referer": f"https://{host}/job-search"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    resp = None
    for attempt in range(1, 4):
        try:
            if method == "POST":
                resp = session.post(url, data=json.dumps(body), headers=headers, timeout=TIMEOUT)
            else:
                resp = session.get(url, headers=headers, timeout=TIMEOUT)
        except (requests.Timeout, requests.ConnectionError):
            if attempt == 3:
                raise RuntimeError(f"adeccogroup/{slug}: network error")
            time.sleep(2 * attempt)
            continue
        if resp.status_code == 429 or resp.status_code >= 500:
            time.sleep(5 * attempt)
            continue
        break
    if resp is None:
        raise RuntimeError(f"adeccogroup/{slug}: no answer")
    if resp.status_code in (401, 403):
        raise Blocked(f"adeccogroup/{slug}: refused ({resp.status_code})")
    return resp


def list_page(session: requests.Session, slug: str, start: int) -> tuple[list[dict], int, int | None]:
    """(jobs, total, next start or None)."""
    _, brand, country, language = parse_slug(slug)
    body = {"brand": brand, "siteName": site_name(slug), "countryCode": country, "languageCode": language,
            "countryCookie": country, "langCookie": language, "range": start, "filtersToDisplay": "",
            "queryString": "&sort=PostedDate desc"}
    resp = _send(session, slug, "POST", list_url(slug), body)
    if resp.status_code in (404, 410):
        raise SiteNotFound(f"adeccogroup/{slug}: no job search ({resp.status_code})")
    resp.raise_for_status()
    try:
        data = resp.json()
    except ValueError:
        raise Blocked(f"adeccogroup/{slug}: answer was not JSON")
    if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
        raise RuntimeError(f"adeccogroup/{slug}: unexpected answer")
    paging = data.get("pagination") if isinstance(data.get("pagination"), dict) else {}
    jobs = [j for j in data["jobs"] if isinstance(j, dict) and clean_str(j.get("jobId"))]
    nxt = paging.get("nextRange")
    nxt = int(nxt) if isinstance(nxt, (int, float)) or (isinstance(nxt, str) and nxt.isdigit()) else None
    return jobs, int(paging.get("total") or 0), nxt


def detail(session: requests.Session, slug: str, job_id: str) -> dict | None:
    """The job's detail, or None when it cannot be read (the job is kept without a description)."""
    resp = _send(session, slug, "GET", detail_url(slug, job_id))
    if resp.status_code != 200:
        return None
    try:
        data = resp.json()
    except ValueError:
        raise Blocked(f"adeccogroup/{slug}: detail answer was not JSON")
    return data if isinstance(data, dict) else None


def _date(value) -> datetime | None:
    text = clean_str(value)
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def posted_at(job: dict) -> datetime | None:
    """First posting date (kept when the job is reposted)."""
    for key in ("firstPostedDate", "postedDate", "jobCreationDate", "jobCreatedDate"):
        when = _date(job.get(key))
        if when is not None:
            return when
    return None


def _sort_date(job: dict) -> datetime | None:
    return _date(job.get("postedDate")) or posted_at(job)


def site_total(session: requests.Session, slug: str) -> int | None:
    try:
        check_robots(session, slug)
        return list_page(session, slug, 0)[1]
    except Exception:
        return None


def fetch_site(session: requests.Session, slug: str, max_age_days: int | None = None,
               known_ids: set[str] | None = None, max_new: int | None = None, **_) -> tuple[list[dict], int, list[str]]:
    """(new recent jobs with their description, open jobs, IDs of stored jobs listed again)."""
    check_robots(session, slug)
    known_ids = known_ids or set()
    cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days) if max_age_days else None
    jobs: list[dict] = []
    seen: list[str] = []
    total = 0
    start: int | None = 0
    for n in range(MAX_PAGES):
        if start is None:
            break
        if n:
            time.sleep(DELAY)
        batch, count, nxt = list_page(session, slug, start)
        total = total or count
        if not batch:
            break
        recent = 0
        for job in batch:
            listed = _sort_date(job)
            if cutoff is not None and listed is not None and listed < cutoff:
                continue
            recent += 1
            first = posted_at(job)
            if cutoff is not None and first is not None and first < cutoff:
                continue  # reposted: first posted long ago
            jid = clean_str(job.get("jobId"))
            if jid in known_ids:
                seen.append(jid)
                continue
            if max_new is None or len(jobs) < max_new:
                jobs.append(job)
        if cutoff is not None and recent == 0:
            break  # newest first: a page with nothing recent ends the list
        if nxt is None or nxt <= start or (total and nxt >= total):
            break
        start = nxt
    for job in jobs:  # only new jobs get a detail request
        time.sleep(DELAY)
        info = detail(session, slug, clean_str(job.get("jobId")))
        if info:
            job["_description"] = info.get("jobDescription")
    return jobs, total, seen


def norm_adeccogroup(job: dict, company: str, slug: str) -> dict:
    jid = clean_str(job.get("jobId"))
    city, state = clean_str(job.get("cityName")), clean_str(job.get("stateName"))
    location = clean_str(job.get("jobLocation")) or ", ".join(x for x in (city, state) if x) or None
    country = parse_slug(slug)[2].upper() if slug else ""
    low, high = to_float(job.get("minsalary")), to_float(job.get("maxsalary"))
    has_salary = bool(low or high)
    tags = [t for t in (clean_str(job.get("jobCategoryTitle")), clean_str(job.get("jobSubCategoryTitle"))) if t]
    url = job_url(slug, job) if slug and jid else None
    apply = clean_str(job.get("applyUri"))
    return {
        "source_job_id": jid,
        "title": clean_str((job.get("jobTitle") or "").strip()),
        "company": company,
        "location_raw": location,
        "countries_allowed": COUNTRIES.get(country, country or None),
        "timezones": None,
        "employment_type": clean_str(job.get("contractTypeTitle")) or clean_str(job.get("jobType"))
        or clean_str(job.get("employmentTypeTitle")),
        "seniority": clean_str(job.get("exeprienceLevel")),
        "salary_min": low or None,
        "salary_max": high or None,
        "currency": (clean_str(job.get("salaryCurrency")) or "USD") if has_salary else None,
        "salary_period": (normalise_period(job.get("salaryTimeScale")) or "year") if has_salary else None,
        "workplace_type": "remote" if job.get("isRemote") is True else None,
        "tags": ", ".join(tags) or None,
        "description": html_to_text(job.get("_description") or job.get("description")),
        "job_url": url,
        "apply_url": apply if apply and apply.startswith("http") else url,
        "posted_at": posted_at(job),
    }
