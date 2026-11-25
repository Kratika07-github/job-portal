"""
Rippling job boards, read from the board API the company's Rippling careers page loads (no key).

A board is one company, identified by its board slug (ats.rippling.com/{slug}/jobs).

  list    GET https://api.rippling.com/platform/api/ats/v1/board/{slug}/jobs
          -> [{"uuid": "96601a74-...", "name": "Account Executive, ...", "department": {"id": "Sales", "label": "Sales"},
               "url": "https://ats.rippling.com/{slug}/jobs/96601a74-...", "workLocation": {"label": "DE", "id": "DE"}}, ...]
             one row per job and location (no dates)
  detail  GET https://api.rippling.com/platform/api/ats/v1/board/{slug}/jobs/{uuid}
          -> {"uuid", "name", "description", "workLocations", "department", "employmentType",
              "createdOn": "2026-08-12T12:08:39.818000-07:00", "url", "payRangeDetails": [...], "companyName", ...}

api.rippling.com has no robots.txt (RFC 9309: everything allowed); it is checked before every run anyway.
Job IDs are UUIDs (no order), so this works like the careers-page reader:
  - first run of a board: the job IDs listed now are only remembered (ats_boards.seen_ids); nothing is opened;
  - later runs: only IDs never seen before get a detail request, at most MAX_DETAILS per board and run.
    Jobs created before the age limit are remembered and never opened again.
An unknown board answers 404 (SiteNotFound). A 403/429 stops the board for the run (Blocked).
"""

from __future__ import annotations

import re
import threading
import time
from datetime import datetime, timedelta, timezone

import requests

from app.ats.feed_boards import Blocked, BoardGone
from app.ingest.connectors import clean_str, html_to_text, normalise_period, to_datetime, to_float

API = "https://api.rippling.com/platform/api/ats/v1/board"
HOST = "api.rippling.com"
TIMEOUT = (10, 45)
SLUG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,99}$")
MAX_DETAILS = 30
DELAY = 1.0
LAST_LISTED: dict[str, list[str]] = {}  # slug -> job IDs decided this run (for ats_boards.seen_ids)
_lock = threading.Lock()


class SiteNotFound(BoardGone):
    """No such Rippling board (404), or robots.txt does not allow it."""


def board_slug(value: str) -> str:
    """'acme', 'https://ats.rippling.com/acme/jobs', 'ats.rippling.com/en-GB/acme/jobs' -> 'acme'."""
    text = (value or "").strip()
    m = re.search(r"ats\.rippling\.com/(?:[a-z]{2}-[A-Z]{2}/)?([A-Za-z0-9_-]+)", text)
    return (m.group(1) if m else text.strip("/")).lower()


def _slug(slug: str) -> str:
    s = board_slug(slug)
    if not SLUG.match(s):
        raise SiteNotFound(f"rippling/{slug}: not a valid board slug")
    return s


def list_url(slug: str) -> str:
    return f"{API}/{_slug(slug)}/jobs"


def detail_url(slug: str, uuid: str) -> str:
    return f"{API}/{_slug(slug)}/jobs/{uuid}"


def _rules(session: requests.Session, slug: str):
    from app.ingest.robots import DEFAULT

    rules = DEFAULT.rules(session, HOST)
    if rules.state == "no answer":
        raise RuntimeError(f"rippling/{slug}: robots.txt did not answer")
    if not rules.allows(list_url(slug)):
        raise SiteNotFound(f"rippling/{slug}: robots.txt does not allow the board API")
    return rules


def _get_json(session: requests.Session, url: str, label: str, retries: int = 3):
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
        try:
            return resp.json()
        except ValueError:
            raise Blocked(f"{label}: answer was not JSON") from None
    raise RuntimeError(f"{label}: no answer")


def _label(value) -> str | None:
    if isinstance(value, dict):
        return clean_str(value.get("label")) or clean_str(value.get("name")) or clean_str(value.get("id"))
    return clean_str(value)


def list_jobs(session: requests.Session, slug: str) -> list[dict]:
    """One entry per job (rows for the same job in several places are merged: "locations")."""
    _rules(session, slug)
    data = _get_json(session, list_url(slug), f"rippling/{board_slug(slug)}")
    rows = data if isinstance(data, list) else (data.get("items") or data.get("results") or []) if isinstance(data, dict) else []
    jobs: dict[str, dict] = {}
    for r in rows:
        if not isinstance(r, dict) or not clean_str(r.get("uuid")) or not r.get("name"):
            continue
        job = jobs.setdefault(clean_str(r["uuid"]), {**r, "locations": []})
        place = _label(r.get("workLocation"))
        if place and place not in job["locations"]:
            job["locations"].append(place)
    return list(jobs.values())


def probe(session: requests.Session, slug: str) -> tuple[int, str | None] | None:
    """(open jobs, None) or None when the request fails; 0 = no such board (or nothing open)."""
    try:
        return len(list_jobs(session, slug)), None
    except BoardGone:
        return 0, None
    except Exception:
        return None


def site_total(session: requests.Session, slug: str) -> int | None:
    r = probe(session, slug)
    return r[0] if r else None


def fetch_site(session: requests.Session, slug: str, max_age_days: int | None = None,
               known_ids: set[str] | None = None, max_new: int | None = None, remembered: set[str] | None = None,
               **_) -> tuple[list[dict], int, list[str]]:
    """(new jobs, jobs listed, IDs of stored jobs listed again). See the module notes."""
    rules = _rules(session, slug)
    delay = max(DELAY, rules.crawl_delay or 0)
    known_ids = known_ids or set()
    remembered = remembered or set()
    listed = list_jobs(session, slug)
    ids = [clean_str(j["uuid"]) for j in listed]
    seen = [i for i in ids if i in known_ids]
    if not known_ids and not remembered:  # first run: what is listed now was posted before we started
        with _lock:
            LAST_LISTED[slug] = ids
        return [], len(listed), seen
    cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days) if max_age_days else None
    done = [i for i in ids if i in known_ids or i in remembered]
    jobs: list[dict] = []
    opened = 0
    for row in listed:
        jid = clean_str(row["uuid"])
        if jid in known_ids or jid in remembered:
            continue
        if opened >= MAX_DETAILS or (max_new is not None and len(jobs) >= max_new):
            break  # not remembered: the next run looks at it
        time.sleep(delay)
        opened += 1
        try:
            detail = _get_json(session, detail_url(slug, jid), f"rippling/{slug}/{jid}")
        except SiteNotFound:
            done.append(jid)  # closed between the list and the detail
            continue
        done.append(jid)
        job = {**row, "_detail": detail if isinstance(detail, dict) else {}}
        when = posted(job)
        if cutoff is not None and when is not None and when < cutoff:
            continue  # older than the age limit: remembered, not stored
        jobs.append(job)
    with _lock:
        LAST_LISTED[slug] = done
    return jobs, len(listed), seen


def posted(job: dict):
    return to_datetime(clean_str((job.get("_detail") or {}).get("createdOn")))


def _description(value) -> str | None:
    if isinstance(value, dict):  # e.g. {"company": "<p>..</p>", "role": "<p>..</p>"}
        parts = [html_to_text(v) for v in value.values() if isinstance(v, str)]
        return "\n\n".join(p for p in parts if p) or None
    return html_to_text(value) if isinstance(value, str) else None


def _pay(details) -> tuple[float | None, float | None, str | None, str | None]:
    """First pay range, whatever its key names: (min, max, currency, period)."""
    for d in details if isinstance(details, list) else []:
        if not isinstance(d, dict):
            continue
        low = next((to_float(d[k]) for k in ("rangeStart", "min", "minimum", "start", "low") if d.get(k) is not None), None)
        high = next((to_float(d[k]) for k in ("rangeEnd", "max", "maximum", "end", "high") if d.get(k) is not None), None)
        if low is None and high is None:
            continue
        currency = clean_str(d.get("currency") or d.get("currencyCode"))
        period = normalise_period(clean_str(d.get("frequency") or d.get("interval") or d.get("period")))
        return low, high, currency, period
    return None, None, None, None


def _places(job: dict) -> list[str]:
    d = job.get("_detail") or {}
    out = []
    for w in d.get("workLocations") or []:
        text = _label(w) if not isinstance(w, str) else clean_str(w)
        if text and text not in out:
            out.append(text)
    return out or list(job.get("locations") or [])


def norm_rippling(job: dict, company: str, slug: str = "") -> dict:
    d = job.get("_detail") or {}
    places = _places(job)
    low, high, currency, period = _pay(d.get("payRangeDetails"))
    remote = any("remote" in p.lower() for p in places)
    url = clean_str(d.get("url")) or clean_str(job.get("url"))
    return {
        "source_job_id": clean_str(job.get("uuid")),
        "title": clean_str(d.get("name")) or clean_str(job.get("name")),
        "company": clean_str(d.get("companyName")) or company or board_slug(slug),
        "location_raw": "; ".join(places) or None,
        "countries_allowed": None,
        "timezones": None,
        "employment_type": _label(d.get("employmentType")),
        "seniority": None,
        "salary_min": low,
        "salary_max": high,
        "currency": currency,
        "salary_period": period,
        "workplace_type": "remote" if remote else None,
        "tags": _label(d.get("department")) or _label(job.get("department")),
        "description": _description(d.get("description")),
        "job_url": url,
        "apply_url": url,
        "posted_at": posted(job),
    }
