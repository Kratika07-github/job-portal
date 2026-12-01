"""
Shared code for ATS platforms that list every open job of a company in one public request
(Recruitee). No paging and no detail requests: the list already carries the description.

A provider module (recruitee.py) gives: feed(session, slug) -> jobs, probe(session, slug),
job_id(job), posted(job) and a normaliser. No database code here.
"""

from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta, timezone

import requests

LISTED = threading.local()  # LISTED.ids: every job id of the last feed read in this thread (job index, closings)

TIMEOUT = (10, 45)
MAX_WAIT_SECONDS = 30


class BoardGone(RuntimeError):
    """The company is not (or no longer) on this ATS (HTTP 404)."""


class Blocked(RuntimeError):
    """The site refused us (HTTP 403, or 429 after retries): stop asking it for this run."""


def request_json(session: requests.Session, url: str, label: str, params: dict | None = None,
                 retries: int = 3):
    for attempt in range(1, retries + 1):
        try:
            resp = session.get(url, params=params, timeout=TIMEOUT)
        except (requests.Timeout, requests.ConnectionError):
            if attempt == retries:
                raise RuntimeError(f"{label}: network error")
            time.sleep(2 * attempt)
            continue
        if resp.status_code == 404:
            raise BoardGone(f"{label}: not found (404)")
        if resp.status_code == 403:
            raise Blocked(f"{label}: refused (403)")
        if resp.status_code == 429 or resp.status_code >= 500:
            if attempt == retries:
                if resp.status_code == 429:
                    raise Blocked(f"{label}: too many requests (429)")
                resp.raise_for_status()
            retry_after = resp.headers.get("Retry-After", "")
            wait = int(retry_after) if retry_after.isdigit() else 5 * attempt
            time.sleep(min(wait, MAX_WAIT_SECONDS))
            continue
        resp.raise_for_status()
        try:
            return resp.json()
        except ValueError:  # e.g. a challenge page instead of JSON
            raise Blocked(f"{label}: answer was not JSON")
    raise RuntimeError(f"{label}: no answer")


def keep_recent(jobs: list[dict], job_id, posted, max_age_days: int | None, known_ids: set[str],
                max_new: int | None) -> tuple[list[dict], list[str]]:
    """
    (new jobs to store, IDs of stored jobs listed again).
    Only jobs posted in the last max_age_days count. Dates without a time (Workable) are compared
    by day, so a job dated yesterday is never lost to the clock time.
    """
    cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days) if max_age_days else None
    LISTED.ids = {str(i) for i in (job_id(j) for j in jobs if isinstance(j, dict)) if i}
    new: list[dict] = []
    seen: list[str] = []
    for job in jobs:
        if not isinstance(job, dict):
            continue
        if cutoff is not None:
            when = posted(job)
            if when is None or when.date() < cutoff.date():
                continue
        jid = job_id(job)
        if not jid:
            continue
        if jid in known_ids:
            seen.append(jid)
            continue
        new.append(job)
    new.sort(key=lambda j: posted(j) or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    if max_new is not None:
        new = new[:max_new]  # newest first
    return new, seen
