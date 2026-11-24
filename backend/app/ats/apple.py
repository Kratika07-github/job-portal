"""
Apple: the job search pages on jobs.apple.com (plain GET pages; the results are in the page's own JSON).

A board is one search: slug "<locale>|<location>", e.g. "en-us|united-states-USA" (location may be empty).

  GET https://jobs.apple.com/{locale}/search?location={location}&sort=newest&page={n}
  -> HTML with window.__staticRouterHydrationData = JSON.parse("..."): somewhere inside, "searchResults"
     (20 jobs a page: id, positionId, postingTitle, transformedPostingTitle, jobSummary, locations, team,
     postingDate "Nov 24, 2026", postDateInGMT, reqId, homeOffice, ...) and "totalRecords".

Results come newest first, so a run reads pages until the jobs are older than the age limit (or a page has
nothing new). The site's own search API (it asks for a CSRF token) is never used.
robots.txt: none today (404), which RFC 9309 reads as no rules; it is checked every run.
A 403/429 stops the run (Blocked); it is never worked around. Pages are DELAY seconds apart.
"""

from __future__ import annotations

import json
import re
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import requests

from app.ats.feed_boards import Blocked as _FeedBlocked
from app.ingest.connectors import clean_str, to_datetime

HOST = "jobs.apple.com"
TIMEOUT = (15, 60)
DELAY = 2.0
MAX_PAGES = 60  # 1,200 jobs a run at most
BROWSER_ACCEPT = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
SLUG = re.compile(r"^[a-z]{2}-[a-z]{2}\|[A-Za-z0-9-]*$")
_HYDRATION = re.compile(r"__staticRouterHydrationData\s*=\s*JSON\.parse\((\"(?:[^\"\\]|\\.)*\")\)", re.S)


class SiteNotFound(RuntimeError):
    """Not a valid Apple search board, or the search page is gone."""


class RobotsDisallowed(RuntimeError):
    """robots.txt does not allow the search pages (skipped this run, not switched off)."""


class Blocked(_FeedBlocked):
    """The site refused us: not worked around."""


def _parts(slug: str) -> tuple[str, str]:
    slug = (slug or "").strip()
    if not SLUG.match(slug):
        raise SiteNotFound(f"apple/{slug}: not a valid board (expected locale|location, e.g. en-us|united-states-USA)")
    locale, location = slug.split("|", 1)
    return locale, location


def search_url(slug: str, page: int = 1) -> str:
    locale, location = _parts(slug)
    query = f"location={quote(location)}&" if location else ""
    return f"https://{HOST}/{locale}/search?{query}sort=newest&page={page}"


def _rules(session: requests.Session, slug: str):
    from app.ingest.robots import DEFAULT

    rules = DEFAULT.rules(session, HOST)
    if rules.state == "no answer":
        raise RobotsDisallowed(f"apple/{slug}: robots.txt did not answer")
    if not rules.allows(search_url(slug)):
        raise RobotsDisallowed(f"apple/{slug}: robots.txt does not allow the search pages")
    return rules


def _find(obj, key: str, depth: int = 0):
    if depth > 12:
        return None
    if isinstance(obj, dict):
        if key in obj:
            return obj[key]
        for v in obj.values():
            found = _find(v, key, depth + 1)
            if found is not None:
                return found
    elif isinstance(obj, list):
        for v in obj:
            found = _find(v, key, depth + 1)
            if found is not None:
                return found
    return None


def parse_page(page_html: str) -> tuple[list[dict], int | None]:
    """(jobs on the page, total results) from the page's hydration JSON."""
    m = _HYDRATION.search(page_html or "")
    if not m:
        return [], None
    try:
        data = json.loads(json.loads(m.group(1)))
    except (ValueError, TypeError):
        return [], None
    results = _find(data, "searchResults")
    total = _find(data, "totalRecords")
    jobs = [j for j in results if isinstance(j, dict)] if isinstance(results, list) else []
    try:
        total = int(total) if total is not None else None
    except (TypeError, ValueError):
        total = None
    return jobs, total


def _get(session: requests.Session, url: str) -> requests.Response:
    try:
        resp = session.get(url, timeout=TIMEOUT, headers={"Accept": BROWSER_ACCEPT})
    except (requests.Timeout, requests.ConnectionError) as e:
        raise RuntimeError(f"apple: {url} did not answer ({type(e).__name__})")
    if resp.status_code in (401, 403, 429):
        raise Blocked(f"apple: {url} refused ({resp.status_code})")
    if resp.status_code in (404, 410):
        raise SiteNotFound(f"apple: {url} gone ({resp.status_code})")
    if resp.status_code != 200:
        raise RuntimeError(f"apple: {url} answered {resp.status_code}")
    return resp


def job_id(job: dict) -> str | None:
    return clean_str(job.get("positionId")) or clean_str(job.get("id"))


def posted(job: dict) -> datetime | None:
    when = to_datetime(clean_str(job.get("postDateInGMT")))
    if when:
        return when
    text = clean_str(job.get("postingDate"))
    for fmt in ("%b %d, %Y", "%B %d, %Y", "%d %b %Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text or "", fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def site_total(session: requests.Session, slug: str) -> int | None:
    try:
        _rules(session, slug)
        jobs, total = parse_page(_get(session, search_url(slug)).text)
        return total if total is not None else len(jobs)
    except Exception:
        return None


def fetch_site(session: requests.Session, slug: str, max_age_days: int | None = None,
               known_ids: set[str] | None = None, max_new: int | None = None, **_) -> tuple[list[dict], int, list[str]]:
    """(new recent jobs, jobs in the search, IDs of stored jobs listed again)."""
    _parts(slug)
    rules = _rules(session, slug)
    delay = max(DELAY, rules.crawl_delay or 0)
    known_ids = known_ids or set()
    cutoff_day = (datetime.now(timezone.utc) - timedelta(days=max_age_days)).date() if max_age_days else None
    new: list[dict] = []
    seen: list[str] = []
    ids: set[str] = set()
    total = 0
    for page in range(1, MAX_PAGES + 1):
        if page > 1:
            time.sleep(delay)
        jobs, page_total = parse_page(_get(session, search_url(slug, page)).text)
        if page == 1:
            if not jobs and page_total is None:
                raise Blocked(f"apple/{slug}: no job data on the search page")
            total = page_total if page_total is not None else len(jobs)
        fresh = 0
        old = 0
        for job in jobs:
            jid = job_id(job)
            if not jid or jid in ids:
                continue
            ids.add(jid)
            fresh += 1
            when = posted(job)
            if cutoff_day is not None and when is not None and when.date() < cutoff_day:
                old += 1
                continue
            if jid in known_ids:
                seen.append(jid)
                continue
            if max_new is None or len(new) < max_new:
                new.append({**job, "_locale": _parts(slug)[0]})
        if not jobs or fresh == 0:
            break  # past the last page
        if cutoff_day is not None and old == fresh:
            break  # a whole page older than the limit: the rest is older (newest first)
        if max_new is not None and len(new) >= max_new:
            break
        if total and page * 20 >= total:
            break
    return new, total, seen


def _place(loc: dict) -> str | None:
    if not isinstance(loc, dict):
        return clean_str(loc)
    name = clean_str(loc.get("name"))
    city = clean_str(loc.get("city"))
    state = clean_str(loc.get("stateProvince") or loc.get("state"))
    country = clean_str(loc.get("countryName") or loc.get("country"))
    parts = [p for p in (city or name, state, country) if p]
    out: list[str] = []
    for p in parts:
        if p not in out:
            out.append(p)
    return ", ".join(out) or name


def _location(job: dict) -> str | None:
    places = [p for p in (_place(loc) for loc in (job.get("locations") or [])) if p]
    return "; ".join(dict.fromkeys(places)) or None


def _team(job: dict) -> tuple[str | None, str | None]:
    team = job.get("team")
    if isinstance(team, dict):
        return clean_str(team.get("teamName")), clean_str(team.get("teamCode"))
    return clean_str(team), None


def job_url(job: dict) -> str:
    locale = job.get("_locale") or "en-us"
    pid = clean_str(job.get("positionId")) or clean_str(job.get("id")) or ""
    slug = clean_str(job.get("transformedPostingTitle")) or ""
    _, code = _team(job)
    url = f"https://{HOST}/{locale}/details/{pid}" + (f"/{slug}" if slug else "")
    return url + (f"?team={code}" if code else "")


def _country(countries: list[str], location: str | None) -> str | None:
    from app.ingest.countries import country_of

    if len(countries) > 1:
        return "Multiple"
    if countries:
        return country_of(countries[0]) or countries[0]
    return country_of(location) if location else None


def norm_apple(job: dict, company: str = "Apple", slug: str = "") -> dict:
    location = _location(job)
    countries = [clean_str(loc.get("countryName")) for loc in (job.get("locations") or []) if isinstance(loc, dict)]
    countries = [c for c in dict.fromkeys(countries) if c]
    team, _ = _team(job)
    remote = bool(job.get("homeOffice")) or bool(re.search(r"\bremote\b", location or "", re.I))
    url = job_url(job)
    return {
        "source_job_id": job_id(job),
        "title": clean_str(job.get("postingTitle")),
        "company": company or "Apple",
        "location_raw": location,
        "countries_allowed": _country(countries, location),
        "timezones": None,
        "employment_type": None,
        "seniority": None,
        "salary_min": None,
        "salary_max": None,
        "currency": None,
        "salary_period": None,
        "workplace_type": "remote" if remote else None,
        "tags": team,
        "description": clean_str(job.get("jobSummary")),
        "job_url": url,
        "apply_url": url,
        "posted_at": posted(job),
    }
