"""
Avionte careers boards (hire.myavionte.com): the public job board JSON that the board page itself loads.
Eastridge runs its job search (jobs.eastridge.com) on it; other staffing firms on Avionte use the same address.

A board is one Avionte job board: slug "buildIdEnc|jobBoardIdEnc", both from the board page address
https://hire.myavionte.com/app/careers/#/jobs/{buildIdEnc}/{jobBoardIdEnc}, e.g. "tpFc-ORp_DE|DYOWkAweRec".

  GET https://hire.myavionte.com/sonar/v2/jobBoard/{buildIdEnc}/{jobBoardIdEnc}
  -> {"socialName", "jobBoardName", "jobPosts": {jobPostIdEnc: {jobPostIdEnc, jobTitle, location ("San Clemente, CA"),
      department, category, postDateUtc, pay, payMin, payMax, jobType ("Contract"), jobId, customJobId, zip}}}

One request lists every open job (no paging). The list has no description, and no detail request is made.
The job page is https://hire.myavionte.com/app/careers/#/job/{jobPostIdEnc}. robots.txt is checked before every
run (hire.myavionte.com has none today). A 403 or a non-JSON answer stops the run (Blocked); never worked around.
"""

from __future__ import annotations

import re
import time
from datetime import datetime, timedelta, timezone

import requests

from app.ats.feed_boards import Blocked as _FeedBlocked
from app.ingest.connectors import clean_str, to_float

HOST = "hire.myavionte.com"
TIMEOUT = (10, 60)
_KEY = re.compile(r"^[A-Za-z0-9_-]{4,40}$")


class SiteNotFound(RuntimeError):
    """No such job board."""


class RobotsDisallowed(RuntimeError):
    """robots.txt does not allow the job board (skipped this run, not switched off)."""


class Blocked(_FeedBlocked):
    """The site refused us or answered with something other than JSON: not worked around."""


def parse_slug(slug: str) -> tuple[str, str]:
    build, sep, board = (slug or "").partition("|")
    if not sep or not _KEY.match(build) or not _KEY.match(board):
        raise SiteNotFound(f"avionte/{slug}: not a board (buildIdEnc|jobBoardIdEnc)")
    return build, board


def board_url(slug: str) -> str:
    build, board = parse_slug(slug)
    return f"https://{HOST}/sonar/v2/jobBoard/{build}/{board}"


def job_url(post_id: str) -> str:
    return f"https://{HOST}/app/careers/#/job/{post_id}"


def check_robots(session: requests.Session, slug: str) -> None:
    from app.ingest.robots import DEFAULT

    rules = DEFAULT.rules(session, HOST)
    if rules.state == "no answer" or not rules.allows(board_url(slug)):
        raise RobotsDisallowed(f"avionte/{slug}: robots.txt does not allow the job board")


def board(session: requests.Session, slug: str) -> tuple[list[dict], str | None]:
    """(every job on the board, the company's name on Avionte)."""
    build, board_id = parse_slug(slug)
    headers = {"Accept": "application/json", "Referer": f"https://{HOST}/app/careers/"}
    resp = None
    for attempt in range(1, 4):
        try:
            resp = session.get(board_url(slug), headers=headers, timeout=TIMEOUT)
        except (requests.Timeout, requests.ConnectionError):
            if attempt == 3:
                raise RuntimeError(f"avionte/{slug}: network error")
            time.sleep(2 * attempt)
            continue
        if resp.status_code == 429 or resp.status_code >= 500:
            time.sleep(5 * attempt)
            continue
        break
    if resp is None:
        raise RuntimeError(f"avionte/{slug}: no answer")
    if resp.status_code in (401, 403):
        raise Blocked(f"avionte/{slug}: refused ({resp.status_code})")
    if resp.status_code in (404, 410):
        raise SiteNotFound(f"avionte/{slug}: no such job board ({resp.status_code})")
    resp.raise_for_status()
    try:
        data = resp.json()
    except ValueError:
        raise Blocked(f"avionte/{slug}: answer was not JSON")
    if not isinstance(data, dict) or not isinstance(data.get("jobPosts"), dict):
        raise SiteNotFound(f"avionte/{slug}: no job list")
    jobs = []
    for key, post in data["jobPosts"].items():
        if isinstance(post, dict):
            post.setdefault("jobPostIdEnc", key)
            jobs.append(post)
    return jobs, clean_str(data.get("socialName"))


def posted_at(job: dict) -> datetime | None:
    text = clean_str(job.get("postDateUtc"))
    if not text:
        return None
    text = text.replace("Z", "+00:00")
    text = re.sub(r"\.(\d{6})\d+", r".\1", text)  # 7 decimals -> 6, which Python reads
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def site_total(session: requests.Session, slug: str) -> int | None:
    try:
        check_robots(session, slug)
        return len(board(session, slug)[0])
    except Exception:
        return None


def fetch_site(session: requests.Session, slug: str, max_age_days: int | None = None,
               known_ids: set[str] | None = None, max_new: int | None = None, **_) -> tuple[list[dict], int, list[str]]:
    """(new recent jobs, open jobs, IDs of stored jobs listed again) from the one board request."""
    check_robots(session, slug)
    known_ids = known_ids or set()
    cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days) if max_age_days else None
    listed, _ = board(session, slug)
    listed.sort(key=lambda j: posted_at(j) or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    jobs: list[dict] = []
    seen: list[str] = []
    for job in listed:
        when = posted_at(job)
        if cutoff is not None and when is not None and when < cutoff:
            continue
        jid = clean_str(job.get("jobPostIdEnc"))
        if not jid:
            continue
        if jid in known_ids:
            seen.append(jid)
            continue
        if max_new is None or len(jobs) < max_new:
            jobs.append(job)
    return jobs, len(listed), seen


def norm_avionte(job: dict, company: str, slug: str = "") -> dict:
    jid = clean_str(job.get("jobPostIdEnc"))
    low = to_float(job.get("payMin")) or to_float(job.get("pay"))
    high = to_float(job.get("payMax")) or low
    has_pay = bool(low or high)
    top = max(x for x in (low, high) if x) if has_pay else None
    place = clean_str(job.get("location"))
    tags = [t for t in (clean_str(job.get("category")), clean_str(job.get("department"))) if t and t != "Primary"]
    url = job_url(jid) if jid else None
    return {
        "source_job_id": jid,
        "title": clean_str(job.get("jobTitle")),
        "company": company,
        "location_raw": place,
        "countries_allowed": "United States",
        "timezones": None,
        "employment_type": clean_str(job.get("jobType")),
        "seniority": None,
        "salary_min": low or None,
        "salary_max": high or None,
        "currency": "USD" if has_pay else None,
        "salary_period": ("hour" if top < 500 else "year") if has_pay else None,  # Avionte sends no period
        "workplace_type": "remote" if place and "remote" in place.lower() else None,
        "tags": ", ".join(tags) or None,
        "description": None,
        "job_url": url,
        "apply_url": url,
        "posted_at": posted_at(job),
    }
