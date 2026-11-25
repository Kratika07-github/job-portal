"""
BambooHR career sites, read from the JSON the company's own careers page loads (no key).

A board is one company, identified by its subdomain ({slug}.bamboohr.com).

  list    GET https://{slug}.bamboohr.com/careers/list
          -> {"meta": {"totalCount": 3}, "result": [{"id": "165", "jobOpeningName": "...", "departmentLabel": "...",
              "employmentStatusLabel": "Permanent Full-Time", "location": {"city": ..., "state": ...},
              "atsLocation": {"country": ..., "state": ..., "province": ..., "city": ...}, "isRemote": null,
              "locationType": "0"}, ...]}                                          (no dates in the list)
  detail  GET https://{slug}.bamboohr.com/careers/{id}/detail
          -> {"result": {"jobOpening": {"jobOpeningShareUrl", "jobOpeningName", "description" (HTML),
              "compensation", "datePosted": "2026-10-19", "employmentStatusLabel", "location", "atsLocation",
              "minimumExperience", "locationType", ...}}}

The list has no dates, so this works like the careers-page reader:
  - first run of a board: the job IDs listed now are only remembered (ats_boards.seen_ids); nothing is opened;
  - later runs: only IDs never seen before get a detail request (newest ID first, IDs grow), at most
    MAX_DETAILS per board and run. Jobs posted before the age limit are remembered and never opened again.
A subdomain that is not (or no longer) on BambooHR is sent to bamboohr.com's own home page: that counts as
"gone" (SiteNotFound). robots.txt is checked first; a 403/429 stops the board for the run (Blocked).
"""

from __future__ import annotations

import re
import threading
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import requests

from app.ats.feed_boards import Blocked, BoardGone
from app.ingest.connectors import clean_str, html_to_text, to_datetime

TIMEOUT = (10, 45)
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
MAX_DETAILS = 30
DELAY = 1.0
LAST_LISTED: dict[str, list[str]] = {}  # slug -> job IDs decided this run (for ats_boards.seen_ids)
_lock = threading.Lock()


class SiteNotFound(BoardGone):
    """No such BambooHR careers site (404, or sent to bamboohr.com), or robots.txt does not allow it."""


def board_slug(value: str) -> str:
    text = (value or "").strip().lower()
    text = re.sub(r"^https?://", "", text).split("/")[0]
    return text.split(".bamboohr.com")[0]


def host(slug: str) -> str:
    slug = board_slug(slug)
    if not SLUG.match(slug) or slug in ("www", "api", "app"):
        raise SiteNotFound(f"bamboohr/{slug}: not a valid subdomain")
    return f"{slug}.bamboohr.com"


def list_url(slug: str) -> str:
    return f"https://{host(slug)}/careers/list"


def detail_url(slug: str, job_id) -> str:
    return f"https://{host(slug)}/careers/{job_id}/detail"


def job_url(slug: str, job_id) -> str:
    return f"https://{host(slug)}/careers/{job_id}"


def _rules(session: requests.Session, slug: str):
    from app.ingest.robots import DEFAULT

    rules = DEFAULT.rules(session, host(slug))
    if rules.state == "no answer":
        raise RuntimeError(f"bamboohr/{slug}: robots.txt did not answer")
    if not rules.allows(list_url(slug)):
        raise SiteNotFound(f"bamboohr/{slug}: robots.txt does not allow the careers list")
    return rules


def _get_json(session: requests.Session, url: str, slug: str, label: str, retries: int = 3):
    for attempt in range(1, retries + 1):
        try:
            resp = session.get(url, timeout=TIMEOUT, headers={"Accept": "application/json"})
        except (requests.Timeout, requests.ConnectionError):
            if attempt == retries:
                raise RuntimeError(f"{label}: network error")
            time.sleep(3 * attempt)
            continue
        if resp.status_code in (404, 410):
            raise SiteNotFound(f"{label}: not found ({resp.status_code})")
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
        final = urlparse(getattr(resp, "url", "") or url).netloc.lower()
        if final and final != host(slug):  # sent to www.bamboohr.com: the company is not on BambooHR
            raise SiteNotFound(f"{label}: sent to {final} (no such careers site)")
        try:
            return resp.json()
        except ValueError:
            if "<html" in (resp.text or "")[:2000].lower():
                raise SiteNotFound(f"{label}: a web page instead of the job list (no such careers site)") from None
            raise Blocked(f"{label}: answer was not JSON") from None
    raise RuntimeError(f"{label}: no answer")


def list_jobs(session: requests.Session, slug: str) -> list[dict]:
    _rules(session, slug)
    data = _get_json(session, list_url(slug), slug, f"bamboohr/{board_slug(slug)}")
    rows = data.get("result") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise Blocked(f"bamboohr/{slug}: no job list in the answer")
    return [r for r in rows if isinstance(r, dict) and clean_str(r.get("id")) and r.get("jobOpeningName")]


def probe(session: requests.Session, slug: str) -> tuple[int, str | None] | None:
    """(open jobs, None) or None when the request fails; 0 = no such careers site (or nothing open)."""
    try:
        return len(list_jobs(session, slug)), None
    except BoardGone:
        return 0, None
    except Exception:
        return None


def site_total(session: requests.Session, slug: str) -> int | None:
    r = probe(session, slug)
    return r[0] if r else None


def _id_key(jid: str):
    return (0, int(jid)) if jid.isdigit() else (1, 0)


def fetch_site(session: requests.Session, slug: str, max_age_days: int | None = None,
               known_ids: set[str] | None = None, max_new: int | None = None, remembered: set[str] | None = None,
               **_) -> tuple[list[dict], int, list[str]]:
    """(new jobs, jobs listed, IDs of stored jobs listed again). See the module notes."""
    rules = _rules(session, slug)
    delay = max(DELAY, rules.crawl_delay or 0)
    known_ids = known_ids or set()
    remembered = remembered or set()
    listed = list_jobs(session, slug)
    ids = [clean_str(r["id"]) for r in listed]
    seen = [i for i in ids if i in known_ids]
    if not known_ids and not remembered:  # first run: what is listed now was posted before we started
        with _lock:
            LAST_LISTED[slug] = ids
        return [], len(listed), seen
    cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days) if max_age_days else None
    done = [i for i in ids if i in known_ids or i in remembered]
    jobs: list[dict] = []
    opened = 0
    for row in sorted(listed, key=lambda r: _id_key(clean_str(r["id"])), reverse=True):  # newest first
        jid = clean_str(row["id"])
        if jid in known_ids or jid in remembered:
            continue
        if opened >= MAX_DETAILS or (max_new is not None and len(jobs) >= max_new):
            break  # not remembered: the next run looks at it
        url = detail_url(slug, jid)
        if not rules.allows(url):
            done.append(jid)
            continue
        time.sleep(delay)
        opened += 1
        try:
            data = _get_json(session, url, slug, f"bamboohr/{slug}/{jid}")
        except SiteNotFound:
            done.append(jid)  # closed between the list and the detail
            continue
        detail = ((data or {}).get("result") or {}).get("jobOpening") or {}
        done.append(jid)
        job = {**row, "_detail": detail}
        when = posted(job)
        if cutoff is not None and when is not None and when.date() < cutoff.date():
            continue  # older than the age limit: remembered, not stored
        jobs.append(job)
    with _lock:
        LAST_LISTED[slug] = done
    return jobs, len(listed), seen


def posted(job: dict):
    return to_datetime(clean_str((job.get("_detail") or {}).get("datePosted")))


def _place(loc) -> list[str]:
    if not isinstance(loc, dict):
        return []
    return [x for x in (clean_str(loc.get("city")), clean_str(loc.get("state")) or clean_str(loc.get("province")),
                        clean_str(loc.get("country"))) if x]


def norm_bamboohr(job: dict, company: str, slug: str = "") -> dict:
    d = job.get("_detail") or {}
    jid = clean_str(job.get("id"))
    parts = _place(d.get("atsLocation") or job.get("atsLocation")) or _place(d.get("location") or job.get("location"))
    remote = (d.get("isRemote") if d.get("isRemote") is not None else job.get("isRemote")) is True
    description = html_to_text(d.get("description"))
    pay = clean_str(d.get("compensation"))
    if pay:
        description = f"{description}\n\nCompensation: {pay}" if description else f"Compensation: {pay}"
    url = clean_str(d.get("jobOpeningShareUrl")) or (job_url(slug, jid) if slug else None)
    return {
        "source_job_id": jid,
        "title": clean_str(d.get("jobOpeningName")) or clean_str(job.get("jobOpeningName")),
        "company": company or board_slug(slug),
        "location_raw": ", ".join(dict.fromkeys(parts)) or ("Remote" if remote else None),
        "countries_allowed": None,
        "timezones": None,
        "employment_type": clean_str(d.get("employmentStatusLabel")) or clean_str(job.get("employmentStatusLabel")),
        "seniority": clean_str(d.get("minimumExperience")),
        "salary_min": None,
        "salary_max": None,
        "currency": None,
        "salary_period": None,
        "workplace_type": "remote" if remote else None,
        "tags": clean_str(d.get("departmentLabel")) or clean_str(job.get("departmentLabel")),
        "description": description,
        "job_url": url,
        "apply_url": url,
        "posted_at": posted(job),
    }
