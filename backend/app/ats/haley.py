"""
Haley Marketing job boards (the "index.smpl" boards many US staffing firms use), read from the board's RSS feed.

A board is the job board's host, e.g. "jobs.akraya.com".

  GET https://{host}/rss/rss.smpl?ff=1&view=1
  -> RSS 2.0 with every open job: <item><title>IT Security Administrator: 26-03540</title>
     <link>https://{host}/jb/IT-Security-Administrator-26-03540-Jobs-in-San-Ramon-California/14429117</link>
     <description>(the full job HTML)</description><pubDate>Mon, 23 Nov 2026 00:00:00 PST</pubDate></item>

One request gives every job with its description. The job ID is the number at the end of the link; the place is
the "-Jobs-in-<City>-<State>" part of the link. pubDate has no time of day (midnight, the board's time zone).
robots.txt is checked before each run. A 403/429 or a page that is not RSS stops the run (Blocked); it is never
worked around.
"""

from __future__ import annotations

import html as html_lib
import re
import time
from email.utils import parsedate_to_datetime
from urllib.parse import urlparse

import requests

from app.ats.feed_boards import Blocked, BoardGone, keep_recent
from app.ingest.connectors import clean_str, html_to_text

TIMEOUT = (10, 90)
HOST = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$")

_ITEM = re.compile(r"<item\b[^>]*>(.*?)</item>", re.I | re.S)
_ID = re.compile(r"/(\d+)/?(?:[?#].*)?$")
_IN = re.compile(r"-Jobs-in-(.+?)/\d+/?$", re.I)
_CODE = re.compile(r"\s*[:\-–]\s*\d{2}-\d{3,6}\s*$")
_PAY = re.compile(r"(?:pay\s*range|pay\s*rate|salary(?:\s*range)?|compensation)\s*:?\s*([^<\n]{0,80})", re.I)
_US_STATES = ("Alabama", "Alaska", "Arizona", "Arkansas", "California", "Colorado", "Connecticut", "Delaware", "Florida",
              "Georgia", "Hawaii", "Idaho", "Illinois", "Indiana", "Iowa", "Kansas", "Kentucky", "Louisiana", "Maine",
              "Maryland", "Massachusetts", "Michigan", "Minnesota", "Mississippi", "Missouri", "Montana", "Nebraska",
              "Nevada", "New Hampshire", "New Jersey", "New Mexico", "New York", "North Carolina", "North Dakota", "Ohio",
              "Oklahoma", "Oregon", "Pennsylvania", "Rhode Island", "South Carolina", "South Dakota", "Tennessee", "Texas",
              "Utah", "Vermont", "Virginia", "Washington", "West Virginia", "Wisconsin", "Wyoming", "District of Columbia")


class RobotsDisallowed(RuntimeError):
    """robots.txt does not allow the feed (skipped this run, not switched off)."""


def _host(slug: str) -> str:
    host = (slug or "").strip().lower()
    if not HOST.match(host):
        raise BoardGone(f"haley/{slug}: not a valid board host")
    return host


def feed_url(slug: str) -> str:
    return f"https://{_host(slug)}/rss/rss.smpl?ff=1&view=1"


def check_robots(session: requests.Session, slug: str) -> None:
    from app.ingest.robots import DEFAULT

    rules = DEFAULT.rules(session, _host(slug))
    if rules.state == "no answer" or not rules.allows(feed_url(slug)):
        raise RobotsDisallowed(f"haley/{slug}: robots.txt does not allow the feed")


def _get(session: requests.Session, url: str, label: str, retries: int = 3) -> str:
    for attempt in range(1, retries + 1):
        try:
            resp = session.get(url, timeout=TIMEOUT, headers={"Accept": "application/rss+xml, application/xml, text/xml"})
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
        return resp.text or ""
    raise RuntimeError(f"{label}: no answer")


def _cdata(value: str | None) -> str | None:
    if value is None:
        return None
    m = re.fullmatch(r"\s*<!\[CDATA\[(.*?)\]\]>\s*", value, re.S)
    return m.group(1) if m else html_lib.unescape(value)


def _tag(item: str, name: str) -> str | None:
    m = re.search(rf"<{name}\b[^>]*>(.*?)</{name}>", item, re.I | re.S)
    return _cdata(m.group(1)) if m else None


def parse_rss(text: str) -> list[dict]:
    jobs: list[dict] = []
    for item in _ITEM.findall(text or ""):
        link = clean_str(_tag(item, "link"))
        jobs.append({
            "title": clean_str(_tag(item, "title")),
            "link": link,
            "description": _tag(item, "description"),
            "pubDate": clean_str(_tag(item, "pubDate")),
            "category": clean_str(_tag(item, "category")),
        })
    return jobs


def feed(session: requests.Session, slug: str) -> list[dict]:
    check_robots(session, slug)
    text = _get(session, feed_url(slug), f"haley/{slug}")
    if "<rss" not in text[:2000].lower() and "<channel" not in text[:4000].lower():
        raise Blocked(f"haley/{slug}: answer was not RSS")
    return [j for j in parse_rss(text) if job_id(j)]


def job_id(job: dict) -> str | None:
    m = _ID.search(clean_str(job.get("link")) or "")
    return m.group(1) if m else None


def posted(job: dict):
    value = clean_str(job.get("pubDate"))
    if not value:
        return None
    try:
        return parsedate_to_datetime(re.sub(r"\b(PST|PDT)\b", lambda m: "-0800" if m.group(1) == "PST" else "-0700", value))
    except (TypeError, ValueError, IndexError):
        return None


def probe(session: requests.Session, slug: str) -> tuple[int, str | None] | None:
    """(open jobs, None) or None when the request fails; 0 = no such board."""
    try:
        jobs = feed(session, slug)
    except BoardGone:
        return 0, None
    except Exception:
        return None
    return len(jobs), None


def site_total(session: requests.Session, slug: str) -> int | None:
    r = probe(session, slug)
    return r[0] if r else None


def fetch_company(session: requests.Session, slug: str, max_age_days: int | None = None,
                  known_ids: set[str] | None = None, max_new: int | None = None) -> tuple[list[dict], int, list[str]]:
    """(new recent jobs, open jobs, IDs of stored jobs listed again)."""
    jobs = feed(session, slug)
    new, seen = keep_recent(jobs, job_id, posted, max_age_days, known_ids or set(), max_new)
    return new, len(jobs), seen


def place(job: dict) -> str | None:
    """'.../IT-Security-Administrator-26-03540-Jobs-in-San-Ramon-California/14429117' -> 'San Ramon, California'."""
    m = _IN.search(urlparse(clean_str(job.get("link")) or "").path)
    if not m:
        return None
    words = m.group(1).replace("-", " ").strip()
    for state in sorted(_US_STATES, key=len, reverse=True):
        if words.lower() == state.lower():
            return state
        if words.lower().endswith(" " + state.lower()):
            city = words[: -len(state)].strip()
            return f"{city}, {state}" if city else state
    return words or None


def title_of(job: dict) -> str | None:
    title = clean_str(job.get("title"))
    return clean_str(_CODE.sub("", title)) if title else None


def pay(description: str | None) -> tuple[float | None, float | None, str | None, str | None]:
    """'Pay Range: $40/hr.-$45/hr.' -> (40.0, 45.0, 'USD', 'hour')."""
    text = html_to_text(description) if description else None
    if not text:
        return None, None, None, None
    m = _PAY.search(text)
    if not m:
        return None, None, None, None
    value = re.sub(r"\b(w-?2|c2c|corp[- ]to[- ]corp|1099|401\s*k)\b", " ", m.group(1), flags=re.I)
    nums = [float(n.replace(",", "")) for n in re.findall(r"\d[\d,]*(?:\.\d+)?", value)]
    nums = [n for n in nums if n > 0]
    if not nums:
        return None, None, None, None
    low = value.lower()
    if re.search(r"\d\s*k\b", low):
        nums = [n * 1000 if n < 1000 else n for n in nums]
    period = ("hour" if re.search(r"hour|/\s*hr|\bhr\b|hourly", low) else "year" if re.search(r"year|annum|/\s*yr|annual|\bk\b", low)
              else "month" if "month" in low else "week" if "week" in low else "day" if re.search(r"\bday|daily", low) else None)
    currency = "USD" if ("$" in value or "usd" in low) else "CAD" if "cad" in low else None
    return min(nums), max(nums), currency, period


def norm_haley(job: dict, company: str, slug: str = "") -> dict:
    from app.ingest.countries import country_of

    location = place(job)
    description = html_to_text(job.get("description"))
    low, high, currency, period = pay(job.get("description"))
    text = f"{location or ''} {job.get('title') or ''} {(description or '')[:600]}"
    remote = bool(re.search(r"\bremote\b", f"{location or ''} {job.get('title') or ''}", re.I))
    in_us = bool(location) and any(location.lower().endswith(s.lower()) for s in _US_STATES)
    url = clean_str(job.get("link"))
    title = clean_str(job.get("title"))
    code = _CODE.search(title or "")
    if code and description:
        description = f"Job code: {code.group(0).strip(' :-–')}\n\n{description}"
    return {
        "source_job_id": job_id(job),
        "title": title_of(job),
        "company": company or slug,
        "location_raw": location,
        "countries_allowed": "United States" if in_us else (country_of(location) if location else None),
        "timezones": None,
        "employment_type": "Contract" if re.search(r"contract type\s*:?\s*(w2|c2c|1099|contract)", text, re.I) else None,
        "seniority": None,
        "salary_min": low,
        "salary_max": high,
        "currency": currency,
        "salary_period": period,
        "workplace_type": "remote" if remote else ("onsite" if re.search(r"#LI-Onsite", text, re.I) else
                                                    "hybrid" if re.search(r"#LI-Hybrid", text, re.I) else None),
        "tags": clean_str(job.get("category")),
        "description": description,
        "job_url": url,
        "apply_url": url,
        "posted_at": posted(job),
    }
