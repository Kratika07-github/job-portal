"""
Ziventra System 1 - Day 1: fetch jobs from public remote-job APIs.

Sources (official public JSON APIs, no scraping, no API key):
  - Jobicy     https://jobicy.com/api/v2/remote-jobs
  - Himalayas  https://himalayas.app/jobs/api
  - RemoteOK   https://remoteok.com/api

What it does:
  1. Fetches jobs from each source (politely, within limits)
  2. Saves the raw responses as JSON (data/raw/<source>/<timestamp>.json)
  3. Converts every job into one common format
  4. Writes all jobs to one CSV (data/jobs_<timestamp>.csv)
  5. Prints a summary: how many jobs per source and how complete each field is

No filtering, no rules, no LLM. Missing fields stay empty; nothing is invented.

Usage:
  pip install -r requirements.txt
  python fetch_jobs.py
  python fetch_jobs.py --himalayas-limit 1000
  python fetch_jobs.py --sources jobicy remoteok
"""

from __future__ import annotations

import argparse
import csv
import html
import json
import re
import sys
import time
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Callable

import requests

# If an API starts blocking requests, add a contact here, e.g.
# "Ziventra-JobResearch/0.1 (+https://ziventra.com)" or a company email.
USER_AGENT = "Ziventra-JobResearch/0.1"
TIMEOUT = 30  # seconds per request
MAX_RETRIES = 4

CSV_COLUMNS = [
    "source",
    "source_job_id",
    "title",
    "company",
    "location_raw",
    "countries_allowed",
    "timezones",
    "employment_type",
    "seniority",
    "salary_min",
    "salary_max",
    "currency",
    "tags",
    "description",
    "job_url",
    "apply_url",
    "posted_at",
    "fetched_at",
]

# Fields shown in the completeness summary
SUMMARY_FIELDS = [
    "company",
    "location_raw",
    "countries_allowed",
    "employment_type",
    "salary_min",
    "tags",
    "description",
    "apply_url",
    "posted_at",
]


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

class _TextExtractor(HTMLParser):
    """Turns HTML job descriptions into readable plain text."""

    BLOCK_TAGS = {"p", "div", "br", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "tr"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag == "li":
            self.parts.append("\n- ")
        elif tag in self.BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def html_to_text(value: Any) -> str:
    if not value:
        return ""
    text = str(value)
    if "<" in text and ">" in text:
        parser = _TextExtractor()
        try:
            parser.feed(text)
            parser.close()
            text = "".join(parser.parts)
        except Exception:
            text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    return text.strip()


def pick(d: dict, *keys: str) -> Any:
    """Return the first non-empty value among several possible field names."""
    for key in keys:
        value = d.get(key)
        if value not in (None, "", [], {}):
            return value
    return None


def join_list(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        items = []
        for v in value:
            if isinstance(v, dict):
                v = pick(v, "name", "title", "label", "value")
            if v not in (None, ""):
                items.append(str(v).strip())
        return "; ".join(items)
    return str(value).strip()


def to_number(value: Any) -> str:
    if value in (None, "", 0, "0"):
        return ""
    try:
        num = float(str(value).replace(",", ""))
        return str(int(num)) if num.is_integer() else str(num)
    except ValueError:
        return ""


def to_iso(value: Any) -> str:
    """Normalise dates (unix seconds/ms or common strings) to ISO 8601 UTC."""
    if value in (None, ""):
        return ""
    if isinstance(value, (int, float)) or (isinstance(value, str) and value.isdigit()):
        ts = float(value)
        if ts > 1e12:  # milliseconds
            ts /= 1000
        return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
    text = str(value).strip()
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S.%f%z", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(text.replace("Z", "+0000"), fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc).isoformat()
        except ValueError:
            continue
    return text  # keep the original if the format is unknown


def make_session() -> requests.Session:
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
    return session


def get_json(session: requests.Session, url: str, params: dict | None = None) -> Any:
    """GET with retries on timeouts, 429 and 5xx. Respects Retry-After."""
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            resp = session.get(url, params=params, timeout=TIMEOUT)
        except (requests.Timeout, requests.ConnectionError) as exc:
            if attempt == MAX_RETRIES:
                raise
            wait = 2 ** attempt
            print(f"    network error ({exc.__class__.__name__}), retrying in {wait}s ...")
            time.sleep(wait)
            continue

        if resp.status_code == 429 or resp.status_code >= 500:
            if attempt == MAX_RETRIES:
                resp.raise_for_status()
            retry_after = resp.headers.get("Retry-After", "")
            wait = int(retry_after) if retry_after.isdigit() else 5 * attempt
            print(f"    HTTP {resp.status_code}, waiting {wait}s before retry ...")
            time.sleep(wait)
            continue

        resp.raise_for_status()
        return resp.json()
    raise RuntimeError(f"Failed to fetch {url}")


# --------------------------------------------------------------------------- #
# Sources: each returns (raw_payload, list_of_raw_jobs)
# --------------------------------------------------------------------------- #

def fetch_jobicy(session: requests.Session, args: argparse.Namespace) -> tuple[Any, list[dict]]:
    url = "https://jobicy.com/api/v2/remote-jobs"
    payload = get_json(session, url, params={"count": args.jobicy_count})
    jobs = payload.get("jobs", []) if isinstance(payload, dict) else []
    return payload, jobs


def fetch_himalayas(session: requests.Session, args: argparse.Namespace) -> tuple[Any, list[dict]]:
    url = "https://himalayas.app/jobs/api"
    page_size = 20  # Himalayas returns at most 20 jobs per request
    pages: list[Any] = []
    jobs: list[dict] = []
    offset = 0
    total = None
    while len(jobs) < args.himalayas_limit:
        payload = get_json(session, url, params={"limit": page_size, "offset": offset})
        pages.append(payload)
        batch = payload.get("jobs", []) if isinstance(payload, dict) else []
        if total is None and isinstance(payload, dict):
            total = payload.get("totalCount")
        if not batch:
            break
        jobs.extend(batch)
        offset += len(batch)
        if total is not None and offset >= int(total):
            break
        time.sleep(args.himalayas_delay)  # be polite between pages
    return pages, jobs[: args.himalayas_limit]


def fetch_remoteok(session: requests.Session, args: argparse.Namespace) -> tuple[Any, list[dict]]:
    url = "https://remoteok.com/api"
    payload = get_json(session, url)
    # The first element is metadata (last_updated + legal terms), not a job.
    jobs = [item for item in payload if isinstance(item, dict) and "id" in item and "position" in item]
    return payload, jobs


# --------------------------------------------------------------------------- #
# Normalisers: raw job -> common format
# --------------------------------------------------------------------------- #

def norm_jobicy(job: dict, fetched_at: str) -> dict:
    return {
        "source": "jobicy",
        "source_job_id": str(pick(job, "id") or ""),
        "title": html_to_text(pick(job, "jobTitle", "title")),
        "company": html_to_text(pick(job, "companyName", "company")),
        "location_raw": join_list(pick(job, "jobGeo", "location")),
        "countries_allowed": "",  # Jobicy gives a region string in jobGeo, kept in location_raw
        "timezones": "",
        "employment_type": join_list(pick(job, "jobType")),
        "seniority": join_list(pick(job, "jobLevel")),
        "salary_min": to_number(pick(job, "annualSalaryMin", "salaryMin")),
        "salary_max": to_number(pick(job, "annualSalaryMax", "salaryMax")),
        "currency": str(pick(job, "salaryCurrency") or ""),
        "tags": join_list(pick(job, "jobIndustry", "tags")),
        "description": html_to_text(pick(job, "jobDescription", "jobExcerpt", "description")),
        "job_url": str(pick(job, "url") or ""),
        "apply_url": str(pick(job, "applicationLink", "url") or ""),
        "posted_at": to_iso(pick(job, "pubDate", "date")),
        "fetched_at": fetched_at,
    }


def norm_himalayas(job: dict, fetched_at: str) -> dict:
    locations = pick(job, "locationRestrictions")
    return {
        "source": "himalayas",
        "source_job_id": str(pick(job, "guid", "id", "slug") or ""),
        "title": html_to_text(pick(job, "title")),
        "company": html_to_text(pick(job, "companyName", "company")),
        "location_raw": join_list(locations),
        "countries_allowed": join_list(locations),
        "timezones": join_list(pick(job, "timezoneRestrictions")),
        "employment_type": join_list(pick(job, "employmentType")),
        "seniority": join_list(pick(job, "seniority")),
        "salary_min": to_number(pick(job, "minSalary")),
        "salary_max": to_number(pick(job, "maxSalary")),
        "currency": str(pick(job, "currency") or ""),
        "tags": join_list(pick(job, "categories", "parentCategories")),
        "description": html_to_text(pick(job, "description", "excerpt")),
        "job_url": str(pick(job, "guid", "url") or ""),
        "apply_url": str(pick(job, "applicationLink") or ""),
        "posted_at": to_iso(pick(job, "pubDate")),
        "fetched_at": fetched_at,
    }


def norm_remoteok(job: dict, fetched_at: str) -> dict:
    return {
        "source": "remoteok",
        "source_job_id": str(pick(job, "id") or ""),
        "title": html_to_text(pick(job, "position")),
        "company": html_to_text(pick(job, "company")),
        "location_raw": html_to_text(pick(job, "location")),
        "countries_allowed": "",
        "timezones": "",
        "employment_type": "",
        "seniority": "",
        "salary_min": to_number(pick(job, "salary_min")),
        "salary_max": to_number(pick(job, "salary_max")),
        "currency": "USD" if pick(job, "salary_min", "salary_max") else "",
        "tags": join_list(pick(job, "tags")),
        "description": html_to_text(pick(job, "description")),
        "job_url": str(pick(job, "url") or ""),
        "apply_url": str(pick(job, "apply_url") or ""),
        "posted_at": to_iso(pick(job, "date", "epoch")),
        "fetched_at": fetched_at,
    }


SOURCES: dict[str, tuple[Callable, Callable]] = {
    "jobicy": (fetch_jobicy, norm_jobicy),
    "himalayas": (fetch_himalayas, norm_himalayas),
    "remoteok": (fetch_remoteok, norm_remoteok),
}


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #

def dedupe_within_source(rows: list[dict]) -> list[dict]:
    seen: set[str] = set()
    out = []
    for row in rows:
        key = row["source_job_id"] or f'{row["company"]}|{row["title"]}'.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(row)
    return out


def norm_key(row: dict) -> str:
    text = f'{row["company"]}|{row["title"]}'.lower()
    return re.sub(r"[^a-z0-9|]+", "", text)


def print_summary(rows: list[dict], errors: dict[str, str]) -> None:
    print("\n" + "=" * 100)
    print("SUMMARY")
    print("=" * 100)
    header = f'{"source":<11}{"jobs":>6}  ' + "".join(f"{f[:11]:>12}" for f in SUMMARY_FIELDS)
    print(header)
    print("-" * len(header))
    for source in SOURCES:
        src_rows = [r for r in rows if r["source"] == source]
        if not src_rows:
            status = f"ERROR: {errors[source]}" if source in errors else "0 jobs"
            print(f"{source:<11}{0:>6}  {status}")
            continue
        n = len(src_rows)
        cells = "".join(
            f'{round(100 * sum(1 for r in src_rows if r[f]) / n):>11}%' for f in SUMMARY_FIELDS
        )
        print(f"{source:<11}{n:>6}  {cells}")
    print("-" * len(header))
    print("(% = share of jobs from that source where the field is filled)")

    # Same company + title seen on more than one source
    by_key: dict[str, set[str]] = {}
    for r in rows:
        by_key.setdefault(norm_key(r), set()).add(r["source"])
    cross = sum(1 for sources in by_key.values() if len(sources) > 1)
    print(f"\nTotal jobs: {len(rows)}")
    print(f"Same company + title found on 2+ sources: {cross}")
    companies = {r["company"].strip().lower() for r in rows if r["company"]}
    print(f"Unique companies: {len(companies)}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch jobs from public remote-job APIs.")
    parser.add_argument("--sources", nargs="+", choices=list(SOURCES), default=list(SOURCES))
    parser.add_argument("--out", default="data", help="Output folder (default: data)")
    parser.add_argument("--jobicy-count", type=int, default=100, help="Jobs to request from Jobicy")
    parser.add_argument("--himalayas-limit", type=int, default=500, help="Max jobs from Himalayas")
    parser.add_argument("--himalayas-delay", type=float, default=1.0, help="Seconds between Himalayas pages")
    args = parser.parse_args()

    out_dir = Path(args.out)
    run_id = datetime.now().strftime("%Y-%m-%d_%H%M")
    fetched_at = datetime.now(timezone.utc).isoformat()
    session = make_session()

    all_rows: list[dict] = []
    errors: dict[str, str] = {}

    for name in args.sources:
        fetch, normalise = SOURCES[name]
        print(f"\n[{name}] fetching ...")
        try:
            raw, jobs = fetch(session, args)
        except Exception as exc:  # one failing source must not stop the others
            errors[name] = f"{exc.__class__.__name__}: {exc}"[:120]
            print(f"[{name}] FAILED: {errors[name]}")
            continue

        raw_dir = out_dir / "raw" / name
        raw_dir.mkdir(parents=True, exist_ok=True)
        raw_path = raw_dir / f"{run_id}.json"
        raw_path.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")

        rows = []
        for job in jobs:
            try:
                rows.append(normalise(job, fetched_at))
            except Exception as exc:
                print(f"[{name}] skipped one job: {exc}")
        rows = dedupe_within_source(rows)
        all_rows.extend(rows)
        print(f"[{name}] {len(rows)} jobs  (raw saved to {raw_path})")

    out_dir.mkdir(parents=True, exist_ok=True)
    csv_path = out_dir / f"jobs_{run_id}.csv"
    with csv_path.open("w", newline="", encoding="utf-8-sig") as fh:  # utf-8-sig opens cleanly in Excel
        writer = csv.DictWriter(fh, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(all_rows)

    print_summary(all_rows, errors)
    print(f"\nCSV saved to: {csv_path}")
    print("Attribution: keep job_url when showing these jobs; RemoteOK and Himalayas ask for credit/link-back.")
    return 0 if all_rows else 1


if __name__ == "__main__":
    sys.exit(main())
