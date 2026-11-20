"""
Workable's public job search (jobs.workable.com): new jobs of every Workable company in one list.

  GET https://jobs.workable.com/api/v1/jobs?location=United%20States&day_range=2[&pageToken=...]
  -> {"totalSize", "nextPageToken", "jobs": [{id, title, description, requirementsSection,
      benefitsSection, employmentType, department, url, locations, location, workplace,
      created, updated, company: {id, title, website, url}}]}

20 jobs per page, newest first. day_range (1, 2, 3, 7, ...) keeps only jobs posted in the last N days.
This replaces asking every company's careers widget one by one (apply.workable.com rate-limits that
quickly, and it needs a company list). robots.txt only disallows the /search HTML pages, not /api.

Paging stops at the first page whose jobs are all stored already (the list is newest first), at the
end of the list, or at a 429 (what was read so far is kept). No database code here.
"""

from __future__ import annotations

import time

import requests

from app.ingest.connectors import clean_str, html_to_text, to_datetime

API = "https://jobs.workable.com/api/v1/jobs"
DAY_RANGES = (1, 2, 3, 7, 14, 30)
MAX_PAGES = 600  # 12,000 jobs per location and run
TIMEOUT = (10, 45)
# name of the paging parameter: not documented, so the first one that moves the list on is used
TOKEN_PARAMS = ("pageToken", "nextPageToken", "token", "page_token", "cursor")


class RateLimited(RuntimeError):
    pass


def day_range_for(days: int) -> int:
    """Smallest supported day_range that covers `days` (0 = keep everything -> 30)."""
    if days <= 0:
        return DAY_RANGES[-1]
    return next((d for d in DAY_RANGES if d >= days), DAY_RANGES[-1])


def _page(session: requests.Session, params: dict, retries: int = 3) -> dict:
    for attempt in range(1, retries + 1):
        try:
            resp = session.get(API, params=params, timeout=TIMEOUT)
        except (requests.Timeout, requests.ConnectionError):
            if attempt == retries:
                raise
            time.sleep(5 * attempt)
            continue
        if resp.status_code in (403, 429):
            raise RateLimited(f"workable search answered {resp.status_code}")
        if resp.status_code >= 500 and attempt < retries:
            time.sleep(5 * attempt)
            continue
        resp.raise_for_status()
        try:
            data = resp.json()
        except ValueError:
            raise RateLimited("workable search answered with a page instead of JSON")
        if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
            raise RuntimeError("workable search: unexpected answer")
        return data
    raise RuntimeError("workable search: no answer")


def search(session: requests.Session, location: str, day_range: int, known_ids: set[str] | None = None,
           delay: float = 2.0, max_pages: int = MAX_PAGES, log=print) -> tuple[list[dict], int, str]:
    """
    (jobs, total the site reports, why paging stopped). Returns stored jobs too (until the first page
    that is all stored), so they get their last_seen_at updated.
    """
    known_ids = known_ids or set()
    params = {"location": location, "day_range": day_range} if location else {"day_range": day_range}
    jobs: list[dict] = []
    seen_ids: set[str] = set()
    total = 0
    token_param = None
    first_ids: list[str] = []
    stop = "end of list"
    for page in range(max_pages):
        try:
            data = _page(session, params)
        except RateLimited as exc:
            stop = f"{exc} (kept what was read)"
            break
        batch = [j for j in data["jobs"] if isinstance(j, dict) and j.get("id")]
        ids = [str(j["id"]) for j in batch]
        if page == 0:
            total = int(data.get("totalSize") or 0)
            first_ids = ids
        elif ids and ids == first_ids:  # the token parameter was ignored: try the next name
            i = TOKEN_PARAMS.index(token_param) + 1
            if i < len(TOKEN_PARAMS):
                params = {k: v for k, v in params.items() if k != token_param}
                token_param = TOKEN_PARAMS[i]
                params[token_param] = token
                time.sleep(delay)
                continue
            stop = "paging did not work (only the first page was read)"
            break
        fresh = [j for j, i in zip(batch, ids) if i not in seen_ids]
        seen_ids.update(ids)
        jobs.extend(fresh)
        if ids and all(i in known_ids for i in ids):
            stop = "reached jobs stored earlier"
            break
        token = data.get("nextPageToken")
        if not batch or not token:
            break
        token_param = token_param or TOKEN_PARAMS[0]
        params = {**params, token_param: token}
        if (page + 1) % 25 == 0:
            log(f"[workable] {location or 'all'}: {page + 1} pages, {len(jobs)} jobs ...")
        time.sleep(delay)
    else:
        stop = f"page limit ({max_pages})"
    return jobs, total, stop


def norm_workable(job: dict) -> dict:
    company = job.get("company") if isinstance(job.get("company"), dict) else {}
    locs = [clean_str(x) for x in (job.get("locations") or []) if clean_str(x)]
    if not locs and isinstance(job.get("location"), dict):
        loc = job["location"]
        text = ", ".join(x for x in (clean_str(loc.get("city")), clean_str(loc.get("subregion")),
                                     clean_str(loc.get("countryName"))) if x)
        locs = [text] if text else []
    workplace = clean_str(job.get("workplace"))
    workplace = {"on_site": "onsite", "onsite": "onsite", "remote": "remote", "hybrid": "hybrid"}.get(
        (workplace or "").lower())
    parts = []
    for key, title in (("description", None), ("requirementsSection", "Requirements"), ("benefitsSection", "Benefits")):
        text = html_to_text(job.get(key)) if job.get(key) else None
        if text:
            parts.append(f"{title}\n{text}" if title else text)
    url = clean_str(job.get("url"))
    return {
        "source_job_id": clean_str(job.get("id")),
        "title": clean_str(job.get("title")),
        "company": clean_str(company.get("title")),
        "location_raw": "; ".join(dict.fromkeys(locs)) or None,
        "countries_allowed": None,
        "timezones": None,
        "employment_type": clean_str(job.get("employmentType")),
        "seniority": None,
        "salary_min": None,
        "salary_max": None,
        "currency": None,
        "salary_period": None,
        "workplace_type": workplace,
        "tags": clean_str(job.get("department")),
        "description": "\n\n".join(parts) or None,
        "job_url": url,
        "apply_url": url,
        "posted_at": to_datetime(job.get("created")),
    }


def fetch_workable(session: requests.Session, opts) -> tuple[list[dict], list[dict]]:
    """Connector entry point: every configured location, newest jobs first."""
    day_range = day_range_for(opts.ats_posted_within_days)
    known = set(getattr(opts, "known_ids", None) or ())
    jobs: list[dict] = []
    seen: set[str] = set()
    for location in [x.strip() for x in (opts.workable_locations or "").split(",")]:
        found, total, stop = search(session, location, day_range, known, delay=opts.workable_delay_seconds)
        new = sum(1 for j in found if str(j["id"]) not in known)
        print(f"[workable] {location or 'all'} (last {day_range} days): site lists {total}, read {len(found)} "
              f"({new} new), stopped: {stop}")
        for j in found:
            if str(j["id"]) not in seen:
                seen.add(str(j["id"]))
                jobs.append(j)
    return jobs, jobs
