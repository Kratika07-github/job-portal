"""
Teamtailor career sites, read from the career site's public RSS feed (no key; the Teamtailor API needs one).

A board is the career site's host: "{company}.teamtailor.com" or the company's own domain ("jobs.lunar.app").

  GET https://{host}/jobs.rss
  -> RSS 2.0 with every open job:
     <item><title>FCP Onboarding Specialist</title><description>(job HTML)</description>
       <pubDate>Mon, 23 Nov 2026 09:47:40 +0100</pubDate>
       <link>https://jobs.lunar.app/jobs/8779344-fcp-onboarding-specialist</link>
       <remoteStatus>onsite</remoteStatus><guid>f0b6fa0a-...</guid>
       <tt:locations><tt:location><tt:name>Stockholm, Sweden</tt:name><tt:city>Stockholm</tt:city>
         <tt:country>Sweden</tt:country></tt:location></tt:locations>
       <tt:department>FCP</tt:department></item>

One request gives every open job with its description. The job ID is the number in the link.
robots.txt is checked first (a disallowed feed is skipped, never worked around). An unknown subdomain answers 404.
A 403/429 or an answer that is not RSS stops this board for the run (Blocked).
"""

from __future__ import annotations

import re
import time
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

import requests

from app.ats.feed_boards import Blocked, BoardGone, keep_recent
from app.ingest.connectors import clean_str, html_to_text

TIMEOUT = (10, 60)
HOST = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$")
_ID = re.compile(r"/jobs/(\d+)")


class RobotsDisallowed(BoardGone):
    """robots.txt does not allow the feed."""


def board_slug(value: str) -> str:
    """'lunar', 'lunar.teamtailor.com', 'https://jobs.lunar.app/jobs' -> the career site's host."""
    text = (value or "").strip().lower()
    text = re.sub(r"^https?://", "", text).split("/")[0].split(":")[0]
    return text if "." in text else f"{text}.teamtailor.com"


def host(slug: str) -> str:
    h = board_slug(slug)
    if not HOST.match(h):
        raise BoardGone(f"teamtailor/{slug}: not a valid career site host")
    return h


def feed_url(slug: str) -> str:
    return f"https://{host(slug)}/jobs.rss"


def check_robots(session: requests.Session, slug: str) -> None:
    from app.ingest.robots import DEFAULT

    rules = DEFAULT.rules(session, host(slug))
    if rules.state == "no answer":
        raise RuntimeError(f"teamtailor/{slug}: robots.txt did not answer")
    if not rules.allows(feed_url(slug)):
        raise RobotsDisallowed(f"teamtailor/{slug}: robots.txt does not allow the feed")


def _get(session: requests.Session, url: str, label: str, retries: int = 3) -> bytes:
    for attempt in range(1, retries + 1):
        try:
            resp = session.get(url, timeout=TIMEOUT, headers={"Accept": "application/rss+xml, application/xml"})
        except (requests.Timeout, requests.ConnectionError):
            if attempt == retries:
                raise RuntimeError(f"{label}: network error")
            time.sleep(3 * attempt)
            continue
        if resp.status_code in (404, 410):
            raise BoardGone(f"{label}: not found ({resp.status_code})")
        if resp.status_code in (401, 403):
            raise Blocked(f"{label}: refused ({resp.status_code})")
        if resp.status_code == 429 or resp.status_code >= 500:
            if attempt == retries:
                if resp.status_code == 429:
                    raise Blocked(f"{label}: too many requests (429)")
                raise RuntimeError(f"{label}: answered {resp.status_code}")
            time.sleep(10 * attempt)
            continue
        if resp.status_code != 200:
            raise RuntimeError(f"{label}: answered {resp.status_code}")
        return resp.content or b""
    raise RuntimeError(f"{label}: no answer")


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _child(el, name: str) -> str | None:
    for c in el:
        if _local(c.tag) == name:
            return clean_str(c.text) if c.text else None
    return None


def parse_rss(data: bytes) -> tuple[str | None, list[dict]]:
    """(channel title, jobs)."""
    root = ET.fromstring(data)
    channel = next((c for c in root if _local(c.tag) == "channel"), root)
    title = _child(channel, "title")
    jobs: list[dict] = []
    for item in channel:
        if _local(item.tag) != "item":
            continue
        places = []
        department = None
        for c in item:
            name = _local(c.tag)
            if name == "locations":
                for loc in c:
                    places.append({k: _child(loc, k) for k in ("name", "city", "country")})
            elif name == "department":
                department = clean_str(c.text) if c.text else None
        jobs.append({
            "title": _child(item, "title"),
            "link": _child(item, "link"),
            "description": next((c.text for c in item if _local(c.tag) == "description"), None),
            "pubDate": _child(item, "pubDate"),
            "remoteStatus": _child(item, "remoteStatus"),
            "guid": _child(item, "guid"),
            "locations": places,
            "department": department,
        })
    return title, jobs


def _read(session: requests.Session, slug: str) -> tuple[str | None, list[dict]]:
    check_robots(session, slug)
    label = f"teamtailor/{host(slug)}"
    data = _get(session, feed_url(slug), label)
    head = data[:3000].lower()
    if b"<rss" not in head and b"<channel" not in head:
        raise Blocked(f"{label}: answer was not RSS")
    try:
        title, jobs = parse_rss(data)
    except ET.ParseError:
        raise Blocked(f"{label}: RSS could not be read") from None
    return title, [j for j in jobs if job_id(j) and j.get("title")]


def feed(session: requests.Session, slug: str) -> list[dict]:
    return _read(session, slug)[1]


def job_id(job: dict) -> str | None:
    m = _ID.search(clean_str(job.get("link")) or "")
    return m.group(1) if m else None


def posted(job: dict):
    value = clean_str(job.get("pubDate"))
    if not value:
        return None
    try:
        return parsedate_to_datetime(value)
    except (TypeError, ValueError, IndexError):
        return None


def company_from_title(title: str | None, slug: str) -> str | None:
    """'Lunar - Jobs' / 'Jobs at Lunar' / 'Lunar career site' -> 'Lunar'; else the host's company word."""
    name = clean_str(title) or ""
    name = re.sub(r"(?i)^\s*(jobs|careers?|vacancies|lediga jobb)\s+(at|@|hos|bei|chez|en|bij)\s+", "", name)
    name = re.sub(r"(?i)\s*[-–|:]?\s*(jobs?|careers?|career site|karriär|karriere|vacancies|lediga jobb|"
                  r"open positions|job openings)\s*$", "", name).strip(" -–|:")
    if name:
        return name[:120]
    h = host(slug)
    parts = h.split(".")
    word = parts[0] if h.endswith(".teamtailor.com") else (parts[-2] if len(parts) >= 2 else h)
    return word.capitalize() if word else None


def probe(session: requests.Session, slug: str) -> tuple[int, str | None] | None:
    """(open jobs, company name) or None when the request fails; 0 = no such career site."""
    try:
        title, jobs = _read(session, slug)
    except BoardGone:
        return 0, None
    except Exception:
        return None
    return len(jobs), company_from_title(title, slug)


def site_total(session: requests.Session, slug: str) -> int | None:
    r = probe(session, slug)
    return r[0] if r else None


def fetch_company(session: requests.Session, slug: str, max_age_days: int | None = None,
                  known_ids: set[str] | None = None, max_new: int | None = None) -> tuple[list[dict], int, list[str]]:
    """(new recent jobs, open jobs, IDs of stored jobs listed again)."""
    jobs = feed(session, slug)
    new, seen = keep_recent(jobs, job_id, posted, max_age_days, known_ids or set(), max_new)
    return new, len(jobs), seen


def _places(job: dict) -> list[str]:
    out = []
    for loc in job.get("locations") or []:
        city, country = loc.get("city"), loc.get("country")
        text = ", ".join(x for x in (city, country) if x) or loc.get("name")
        if text and text not in out:
            out.append(text)
    return out


def _workplace(status: str | None) -> str | None:
    s = (status or "").lower()
    if s in ("fully", "remote", "fully_remote", "full"):
        return "remote"
    if s in ("hybrid", "temporary"):
        return "hybrid"
    if s in ("none", "onsite", "on_site", "no"):
        return "onsite"
    return None


def norm_teamtailor(job: dict, company: str, slug: str = "") -> dict:
    places = _places(job)
    workplace = _workplace(job.get("remoteStatus"))
    countries = sorted({loc.get("country") for loc in job.get("locations") or [] if loc.get("country")})
    link = clean_str(job.get("link"))
    return {
        "source_job_id": job_id(job),
        "title": clean_str(job.get("title")),
        "company": company or (company_from_title(None, slug) if slug else None),
        "location_raw": "; ".join(places) or ("Remote" if workplace == "remote" else None),
        "countries_allowed": ", ".join(countries) if workplace == "remote" and countries else None,
        "timezones": None,
        "employment_type": None,
        "seniority": None,
        "salary_min": None,
        "salary_max": None,
        "currency": None,
        "salary_period": None,
        "workplace_type": workplace,
        "tags": clean_str(job.get("department")),
        "description": html_to_text(job.get("description")),
        "job_url": link,
        "apply_url": link,
        "posted_at": posted(job),
    }
