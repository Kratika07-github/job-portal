"""
The Judge Group (staffing): the public job search that www.judge.com/jobs/ itself loads.

A board is the site with the countries to read: slug "www.judge.com|USA,CAN" (the site's country list: USA, CAN).

  POST https://www.judge.com/wp-admin/admin-ajax.php?action=jdg_get_jobs
       {"payload": {"categories": [], "countries": "USA", "geo": [{"distance": "", "latLong": [0], "location": ""}],
                    "query": "", "states": "", "type": ["Any"], "page": 0, "remote": false}}
  -> a JSON string holding {"total", "size" (20), "offset", "hits": [{jobOrderId, title, description (HTML),
     location ("Kenosha, WI" | "REMOTE"), salary (" $39.00 USD Hourly - $43.00 USD Hourly"), opened (ms),
     category {description}, type ("Contract" | "Permanent")}]}                       (newest first by "opened")

The job page is https://www.judge.com/jobs/details/{jobOrderId}/. The list carries the description: no detail
requests. robots.txt allows /wp-admin/admin-ajax.php (checked before every run). A 403 or a non-JSON answer stops
the run (Blocked); it is never worked around.
"""

from __future__ import annotations

import json
import re
import time
from datetime import datetime, timedelta, timezone

import requests

from app.ats.feed_boards import Blocked as _FeedBlocked
from app.ingest.connectors import clean_str, html_to_text, to_float

TIMEOUT = (10, 45)
DELAY = 1.0
MAX_PAGES = 60
COUNTRIES = {"USA": "United States", "CAN": "Canada"}


class SiteNotFound(RuntimeError):
    """Not a valid board (slug) or the site has no such job search."""


class RobotsDisallowed(RuntimeError):
    """robots.txt does not allow the job search (skipped this run, not switched off)."""


class Blocked(_FeedBlocked):
    """The site refused us or answered with something other than JSON: not worked around."""


def parse_slug(slug: str) -> tuple[str, list[str]]:
    host, sep, countries = (slug or "").partition("|")
    codes = [c.strip().upper() for c in countries.split(",") if c.strip()]
    if not sep or "." not in host or "/" in host or not codes:
        raise SiteNotFound(f"judge/{slug}: not a board (host|USA,CAN)")
    return host.strip().lower(), codes


def search_url(slug: str) -> str:
    return f"https://{parse_slug(slug)[0]}/wp-admin/admin-ajax.php?action=jdg_get_jobs"


def job_url(slug: str, job_id) -> str:
    return f"https://{parse_slug(slug)[0]}/jobs/details/{job_id}/"


def check_robots(session: requests.Session, slug: str) -> None:
    from app.ingest.robots import DEFAULT

    host = parse_slug(slug)[0]
    rules = DEFAULT.rules(session, host)
    if rules.state == "no answer" or not rules.allows(search_url(slug)):
        raise RobotsDisallowed(f"judge/{slug}: robots.txt does not allow the job search")


def list_page(session: requests.Session, slug: str, country: str, page: int) -> tuple[list[dict], int, int]:
    """(jobs, total, page size) for one country and page."""
    host = parse_slug(slug)[0]
    body = {"payload": {"categories": [], "countries": country,
                        "geo": [{"distance": "", "latLong": [0], "location": ""}],
                        "query": "", "states": "", "type": ["Any"], "page": page, "remote": False}}
    headers = {"Accept": "application/json", "Content-Type": "application/json",
               "Origin": f"https://{host}", "Referer": f"https://{host}/jobs/"}
    resp = None
    for attempt in range(1, 4):
        try:
            resp = session.post(search_url(slug), data=json.dumps(body), headers=headers, timeout=TIMEOUT)
        except (requests.Timeout, requests.ConnectionError):
            if attempt == 3:
                raise RuntimeError(f"judge/{slug}: network error")
            time.sleep(2 * attempt)
            continue
        if resp.status_code == 429 or resp.status_code >= 500:
            time.sleep(5 * attempt)
            continue
        break
    if resp is None:
        raise RuntimeError(f"judge/{slug}: no answer")
    if resp.status_code in (401, 403):
        raise Blocked(f"judge/{slug}: refused ({resp.status_code})")
    if resp.status_code in (404, 410):
        raise SiteNotFound(f"judge/{slug}: no job search ({resp.status_code})")
    resp.raise_for_status()
    try:
        data = resp.json()
        if isinstance(data, str):  # the site sends the result as a JSON string
            data = json.loads(data)
    except ValueError:
        raise Blocked(f"judge/{slug}: answer was not JSON")
    if not isinstance(data, dict) or not isinstance(data.get("hits"), list):
        raise RuntimeError(f"judge/{slug}: unexpected answer")
    jobs = [h for h in data["hits"] if isinstance(h, dict) and h.get("jobOrderId") is not None]
    for h in jobs:
        h["_country"] = country
    return jobs, int(data.get("total") or 0), int(data.get("size") or 20)


def posted_at(job: dict) -> datetime | None:
    number = to_float(job.get("opened"))
    if not number:
        return None
    try:
        return datetime.fromtimestamp(number / 1000, timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None


def site_total(session: requests.Session, slug: str) -> int | None:
    try:
        check_robots(session, slug)
        return sum(list_page(session, slug, c, 0)[1] for c in parse_slug(slug)[1])
    except Exception:
        return None


def fetch_site(session: requests.Session, slug: str, max_age_days: int | None = None,
               known_ids: set[str] | None = None, max_new: int | None = None, **_) -> tuple[list[dict], int, list[str]]:
    """(new recent jobs, open jobs, IDs of stored jobs listed again). Per country, stops at a page with nothing recent."""
    check_robots(session, slug)
    known_ids = known_ids or set()
    cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days) if max_age_days else None
    jobs: list[dict] = []
    seen: list[str] = []
    total = 0
    first = True
    for country in parse_slug(slug)[1]:
        read = 0
        for page in range(MAX_PAGES):
            if not first:
                time.sleep(DELAY)
            first = False
            batch, count, size = list_page(session, slug, country, page)
            if page == 0:
                total += count
            if not batch:
                break
            recent = 0
            for job in batch:
                when = posted_at(job)
                if cutoff is not None and when is not None and when < cutoff:
                    continue
                recent += 1
                jid = str(job["jobOrderId"])
                if jid in known_ids:
                    seen.append(jid)
                    continue
                if max_new is None or len(jobs) < max_new:
                    jobs.append(job)
            read += len(batch)
            if (cutoff is not None and recent == 0) or (count and read >= count):
                break  # newest first: a page with nothing recent ends this country
    return jobs, total, seen


_MONEY = re.compile(r"\$?\s*([\d,]+(?:\.\d+)?)")


def parse_salary(text) -> tuple[float | None, float | None, str | None, str | None]:
    """' $39.00 USD Hourly - $43.00 USD Hourly' -> (39.0, 43.0, 'USD', 'hour')."""
    value = clean_str(text)
    if not value:
        return None, None, None, None
    numbers = [to_float(n.replace(",", "")) for n in _MONEY.findall(value)]
    numbers = [n for n in numbers if n]
    if not numbers:
        return None, None, None, None
    low = value.lower()
    period = ("hour" if "hour" in low else "year" if ("annual" in low or "year" in low) else
              "week" if "week" in low else "month" if "month" in low else "day" if "daily" in low or " day" in low
              else None)
    currency = "CAD" if "cad" in low else "USD"
    return min(numbers), max(numbers), currency, period or ("hour" if max(numbers) < 500 else "year")


def norm_judge(job: dict, company: str, slug: str) -> dict:
    jid = clean_str(job.get("jobOrderId"))
    place = clean_str(job.get("location"))
    remote = bool(place) and place.strip().upper() == "REMOTE"
    low, high, currency, period = parse_salary(job.get("salary"))
    category = job.get("category") if isinstance(job.get("category"), dict) else {}
    country = job.get("_country") or (parse_slug(slug)[1][0] if slug else "USA")
    url = job_url(slug, jid) if slug and jid else None
    return {
        "source_job_id": jid,
        "title": clean_str(job.get("title")),
        "company": company,
        "location_raw": None if remote else place,
        "countries_allowed": COUNTRIES.get(country, country),
        "timezones": None,
        "employment_type": clean_str(job.get("type")),
        "seniority": None,
        "salary_min": low,
        "salary_max": high,
        "currency": currency,
        "salary_period": period,
        "workplace_type": "remote" if remote else None,
        "tags": clean_str(category.get("description")),
        "description": html_to_text(job.get("description")),
        "job_url": url,
        "apply_url": url,
        "posted_at": posted_at(job),
    }
