"""
Radancy (TalentBrew) careers sites: the job search that the careers page itself loads (no key).
Citi (jobs.citi.com), UnitedHealth Group / Optum (careers.unitedhealthgroup.com) and many other large employers use it.

A board is one careers site: slug = its host, e.g. "jobs.citi.com".

  list    GET https://{host}/sitemap.xml  -> every open job: https://{host}/job/{city}/{title}/{orgId}/{jobId}
          (its <lastmod> is when the sitemap was built, not the posting date)
  detail  GET https://{host}/job/...      -> schema.org JobPosting JSON (title, datePosted "2026-11-19",
          description, jobLocation, employmentType)

robots.txt: these sites disallow /search-jobs/ (the search the page itself uses), so we do not call it.
The sitemap and /job/ pages are allowed; every run first checks that this is still so (robots.txt), and
stops for that site if not (RobotsDisallowed).

The sitemap has no dates. Each run keeps the job IDs not stored yet and opens their pages newest ID first
(IDs grow over time). It stops when several jobs in a row are older than the age limit, or at max_new.
"""

from __future__ import annotations

import html as html_lib
import json
import re
import time
from datetime import datetime, timedelta, timezone

import requests

from app.ingest.connectors import clean_str, html_to_text

TIMEOUT = (10, 45)
MAX_WAIT_SECONDS = 30
OLD_IN_A_ROW = 8  # this many older jobs in a row (newest ID first) ends a run
_HOST = re.compile(r"^[a-z0-9.-]+\.[a-z]{2,}$")
BROWSER_ACCEPT = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"


class SiteNotFound(RuntimeError):
    """The careers site has no Radancy job list."""


class RobotsDisallowed(SiteNotFound):
    """The site's robots.txt does not allow the pages we read."""


def robots_allows(session: requests.Session, host: str, paths: list[str]) -> tuple[bool, str | None]:
    """(allowed, first disallowed path), by the site's robots.txt (RFC 9309 rules, kept 6 hours)."""
    from app.ingest.robots import DEFAULT

    rules = DEFAULT.rules(session, host)
    if rules.state == "no answer":
        return False, "/robots.txt (no answer)"
    for path in paths:
        if not rules.allows(path):
            return False, path
    return True, None


def check_robots(session: requests.Session, host: str, sample_job: str = "/job/x/y/1/1") -> None:
    ok, path = robots_allows(session, host, ["/sitemap.xml", sample_job])
    if not ok:
        raise RobotsDisallowed(f"radancy/{host}: robots.txt does not allow {path}")


def host_of(slug: str) -> str:
    host = re.sub(r"^https?://", "", slug.strip().lower()).split("/")[0]
    if not _HOST.match(host):
        raise ValueError(f"not a careers host: {slug!r}")
    return host


def _request(session: requests.Session, url: str, retries: int = 3, **kw) -> requests.Response | None:
    for attempt in range(1, retries + 1):
        try:
            resp = session.get(url, timeout=TIMEOUT, **kw)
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


_LOC = re.compile(r"<loc>\s*([^<\s]+)\s*</loc>", re.I)
_JOB_URL = re.compile(r"^https?://[^/]+(/job/[^?#]*?/(\d{6,}))/?$", re.I)


def parse_sitemap(xml: str) -> list[dict]:
    """Job pages listed in the sitemap: [{"id", "path"}], one per job ID."""
    jobs: dict[str, dict] = {}
    for loc in _LOC.findall(xml):
        m = _JOB_URL.match(html_lib.unescape(loc.strip()))
        if m and m.group(2) not in jobs:
            jobs[m.group(2)] = {"id": m.group(2), "path": m.group(1)}
    return list(jobs.values())


def list_jobs(session: requests.Session, slug: str) -> list[dict]:
    """Every open job on the site, from its sitemap (after checking robots.txt)."""
    host = host_of(slug)
    check_robots(session, host)
    resp = _request(session, f"https://{host}/sitemap.xml", headers={"Accept": "application/xml,text/xml,*/*"})
    if resp is None:
        raise RuntimeError(f"radancy/{host}: network error")
    if resp.status_code in (403, 404, 410):
        raise SiteNotFound(f"radancy/{host}: no sitemap ({resp.status_code})")
    resp.raise_for_status()
    jobs = parse_sitemap(resp.text or "")
    if not jobs:
        raise SiteNotFound(f"radancy/{host}: the sitemap lists no job pages")
    return jobs


def site_total(session: requests.Session, slug: str) -> int | None:
    try:
        return len(list_jobs(session, slug))
    except Exception:
        return None


_LD = re.compile(r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.I | re.S)  # ' or " (Randstad)


def _is_posting(item: dict) -> bool:
    kind = item.get("@type", "")
    kinds = kind if isinstance(kind, list) else [kind]
    return any(str(k).lower() == "jobposting" for k in kinds)


def _job_posting(page_html: str) -> dict | None:
    for block in _LD.findall(page_html):
        try:
            data = json.loads(block.strip())
        except ValueError:
            try:  # raw line breaks or tabs inside strings (seen on kpmguscareers.com)
                data = json.loads(block.strip(), strict=False)
            except ValueError:
                continue
        items = data if isinstance(data, list) else data.get("@graph", [data]) if isinstance(data, dict) else []
        for item in items:
            if isinstance(item, dict) and _is_posting(item):
                return item
    return None


def job_page(session: requests.Session, host: str, path: str) -> dict:
    """Date, description, place and type from the job's own page (schema.org JobPosting)."""
    resp = _request(session, f"https://{host}{path}", retries=2, headers={"Accept": BROWSER_ACCEPT})
    if resp is None or resp.status_code != 200:
        return {}
    posting = _job_posting(resp.text or "")
    if not posting:
        return {}
    out: dict = {"posted": clean_str(posting.get("datePosted")), "description": html_to_text(posting.get("description")),
                 "employment_type": posting.get("employmentType"), "title": html_lib.unescape(clean_str(posting.get("title")) or "") or None}
    if str(posting.get("jobLocationType", "")).upper() == "TELECOMMUTE":
        out["setting"] = "Remote"
    places = posting.get("jobLocation")
    places = places if isinstance(places, list) else [places] if places else []
    countries = []
    for p in places:
        addr = p.get("address") if isinstance(p, dict) else None
        country = addr.get("addressCountry") if isinstance(addr, dict) else None
        if isinstance(country, dict):
            country = country.get("name")
        country = clean_str(country)
        if country and len(country) == 2 and country.isalpha():
            from app.ingest.countries import ISO2

            country = ISO2.get(country.upper(), country)  # "US" -> "United States" ("IN" alone would read as Indiana)
        if country and country not in countries:
            countries.append(country)
    out["countries"] = countries
    places_text = []
    for p in places:
        addr = p.get("address") if isinstance(p, dict) else None
        if isinstance(addr, dict):
            country = addr.get("addressCountry")
            country = clean_str(country.get("name") if isinstance(country, dict) else country)
            if country and len(country) == 2 and country.isalpha():
                from app.ingest.countries import ISO2

                country = ISO2.get(country.upper(), country)
            parts = [clean_str(addr.get("addressLocality")), clean_str(addr.get("addressRegion")), country]
            text = ", ".join(x for x in parts if x)
            if text and text not in places_text:
                places_text.append(text)
    if places_text:
        out["location"] = places_text[0] + (f" (+{len(places_text) - 1} more)" if len(places_text) > 1 else "")
    return out


def parse_day(text: str | None) -> datetime | None:
    t = clean_str(text)
    if not t:
        return None
    try:
        dt = datetime.fromisoformat(t.replace("Z", "+00:00"))
    except ValueError:
        m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", t)
        if not m:
            return None
        dt = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def posted_at(job: dict) -> datetime | None:
    return parse_day(job.get("posted"))


def job_id(job: dict) -> str | None:
    return clean_str(job.get("id"))


def fetch_site(session: requests.Session, slug: str, max_age_days: int | None = None,
               known_ids: set[str] | None = None, max_new: int | None = None, delay: float = 0.3,
               **_) -> tuple[list[dict], int, list[str]]:
    """(new recent jobs, open jobs on the site, IDs of stored jobs listed again)."""
    host = host_of(slug)
    known_ids = known_ids or set()
    cutoff_day = (datetime.now(timezone.utc) - timedelta(days=max_age_days)).date() if max_age_days else None
    listed = {j["id"]: j for j in list_jobs(session, slug)}
    total = len(listed)
    seen = [jid for jid in listed if jid in known_ids]
    fresh = sorted((j for jid, j in listed.items() if jid not in known_ids), key=lambda j: int(j["id"]), reverse=True)
    jobs: list[dict] = []
    old_in_a_row = 0
    for j in fresh:  # newest ID first: their pages give the date
        if max_new is not None and len(jobs) >= max_new:
            break
        j.update(job_page(session, host, j["path"]))
        j["_host"] = host
        time.sleep(delay)
        when = posted_at(j)
        if cutoff_day is not None and when is not None and when.date() < cutoff_day:
            old_in_a_row += 1
            if old_in_a_row >= OLD_IN_A_ROW:
                break
            continue
        old_in_a_row = 0
        jobs.append(j)
    return jobs, total, seen


def _workplace(job: dict) -> str | None:
    text = (job.get("setting") or "").lower()
    if "remote" in text:
        return "remote"
    if "hybrid" in text:
        return "hybrid"
    if "site" in text or "office" in text:
        return "onsite"
    return None


def _title_from_path(path: str | None) -> str | None:
    parts = (path or "").strip("/").split("/")
    return parts[2].replace("-", " ").strip().capitalize() if len(parts) >= 3 else None


def norm_radancy(job: dict, company: str, slug: str = "") -> dict:
    host = job.get("_host") or (host_of(slug) if slug else "")
    url = f"https://{host}{job['path']}" if host and job.get("path") else None
    kind = job.get("employment_type")
    kind = ", ".join(str(k) for k in kind) if isinstance(kind, list) else clean_str(kind)
    return {
        "source_job_id": job_id(job),
        "title": clean_str(job.get("title")) or _title_from_path(job.get("path")),
        "company": company,
        "location_raw": clean_str(job.get("location")),
        "countries_allowed": ", ".join(job.get("countries") or []) or None,
        "timezones": None,
        "employment_type": kind,
        "seniority": None,
        "salary_min": None,
        "salary_max": None,
        "currency": None,
        "salary_period": None,
        "workplace_type": _workplace(job),
        "tags": None,
        "description": clean_str(job.get("description")),
        "job_url": url,
        "apply_url": url,
        "posted_at": posted_at(job),
    }
