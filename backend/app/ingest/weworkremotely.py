"""
We Work Remotely: the public RSS feed of every job on the board (one request, no key).

  GET https://weworkremotely.com/remote-jobs.rss
  <item>: title ("Company: Job title"), region ("USA Only", "Anywhere in the World"), country, state,
          skills, category, type, description (HTML), pubDate, expires_at, guid, link

WWR asks feed users to link back to WWR, so job_url/apply_url are the WWR job page.
Only jobs published in the last ATS_POSTED_WITHIN_DAYS days are kept (0 = all).
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

import requests

from app.ingest.connectors import clean_str, html_to_text, join_list, to_datetime

FEED = "https://weworkremotely.com/remote-jobs.rss"
TIMEOUT = (10, 60)


def _date(value) -> datetime | None:
    text = clean_str(value)
    if not text:
        return None
    try:
        dt = parsedate_to_datetime(text)
    except (TypeError, ValueError):
        return to_datetime(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def parse_feed(xml_text: str) -> list[dict]:
    root = ET.fromstring(xml_text)
    items = []
    for item in root.iter("item"):
        row: dict = {}
        for child in item:
            tag = child.tag.rsplit("}", 1)[-1]  # drop any XML namespace
            if tag not in row:
                row[tag] = (child.text or "").strip()
        if row.get("title") or row.get("guid"):
            items.append(row)
    return items


def fetch_weworkremotely(session: requests.Session, opts) -> tuple[list[dict], list[dict]]:
    resp = session.get(FEED, timeout=TIMEOUT,
                       headers={"Accept": "application/rss+xml, application/xml;q=0.9, */*;q=0.5"})
    resp.raise_for_status()
    items = parse_feed(resp.text)
    days = getattr(opts, "ats_posted_within_days", 0) or 0
    if days > 0:
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        kept = [i for i in items if (_date(i.get("pubDate")) or cutoff - timedelta(seconds=1)) >= cutoff]
    else:
        kept = items
    print(f"[weworkremotely] feed lists {len(items)} jobs, {len(kept)} posted in the last {days or 'all'} days")
    return kept, kept


def _split_title(title: str | None) -> tuple[str | None, str | None]:
    """'Acme Inc: Senior Engineer' -> ('Acme Inc', 'Senior Engineer')."""
    text = clean_str(title)
    if not text:
        return None, None
    company, sep, job = text.partition(": ")
    return (clean_str(company), clean_str(job)) if sep else (None, text)


def _job_id(item: dict) -> str | None:
    ref = clean_str(item.get("guid")) or clean_str(item.get("link"))
    return ref.rstrip("/").rsplit("/", 1)[-1] if ref else None


def norm_weworkremotely(item: dict) -> dict:
    company, title = _split_title(item.get("title"))
    region = clean_str(item.get("region"))
    place = ", ".join(x for x in (clean_str(item.get("state")), clean_str(item.get("country"))) if x)
    location = "; ".join(x for x in (region, place) if x) or None
    url = clean_str(item.get("link")) or clean_str(item.get("guid"))
    return {
        "source_job_id": _job_id(item),
        "title": html_to_text(title),
        "company": html_to_text(company),
        "location_raw": location,
        "countries_allowed": region,
        "timezones": None,
        "employment_type": clean_str(item.get("type")),
        "seniority": None,
        "salary_min": None,
        "salary_max": None,
        "currency": None,
        "salary_period": None,
        "workplace_type": "remote",  # remote-only job board
        "tags": join_list([x for x in (clean_str(item.get("category")), clean_str(item.get("skills"))) if x]),
        "description": html_to_text(item.get("description")),
        "job_url": url,
        "apply_url": url,  # WWR asks feed users to link back to the WWR job page
        "posted_at": _date(item.get("pubDate")),
    }
