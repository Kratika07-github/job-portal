"""
Personio career sites, read from the public XML feed Personio documents for job boards (no key).

A board is one company, identified by its career-site subdomain ({slug}.jobs.personio.de).

  GET https://{slug}.jobs.personio.de/xml?language=en
  -> <workzag-jobs><position>
       <id>2879169</id><subcompany>Westwing GmbH</subcompany><office>Munich Office</office>
       <additionalOffices><office>Berlin</office></additionalOffices><department>Operations</department>
       <recruitingCategory>Experienced</recruitingCategory><name>(Senior) B2B Account Manager (m/f/d)</name>
       <jobDescriptions><jobDescription><name>Your tasks</name><value><![CDATA[<ul>...]]></value></jobDescription>...
       <employmentType>permanent</employmentType><seniority>experienced</seniority><schedule>full-time</schedule>
       <yearsOfExperience>2-5</yearsOfExperience><keywords>B2B,Benelux</keywords>
       <createdAt>2026-11-06T13:15:55+00:00</createdAt>
     </position>...</workzag-jobs>

One request gives every open job with its description (no salary in the feed). The feed is parsed as XML
from the raw bytes, so umlauts come out right (the server sends no charset). robots.txt of the company's
host is checked first: Personio answers an unknown subdomain with a robots.txt that disallows everything,
so a disallowed feed counts as "no such company" (BoardGone). A 403/429 or an answer that is not the feed
stops this board for the run (Blocked); it is never worked around.
"""

from __future__ import annotations

import re
import time
import xml.etree.ElementTree as ET
from collections import Counter

import requests

from app.ats.feed_boards import Blocked, BoardGone, keep_recent
from app.ingest.connectors import clean_str, html_to_text, to_datetime

TIMEOUT = (10, 60)
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")


class RobotsDisallowed(BoardGone):
    """robots.txt does not allow the feed (Personio does this for subdomains that do not exist)."""


def board_slug(value: str) -> str:
    """'Westwing', 'westwing.jobs.personio.com', 'https://westwing.jobs.personio.de/job/1' -> 'westwing'."""
    text = (value or "").strip().lower()
    text = re.sub(r"^https?://", "", text).split("/")[0]
    return text.split(".jobs.personio.")[0]


def host(slug: str) -> str:
    slug = board_slug(slug)
    if not SLUG.match(slug):
        raise BoardGone(f"personio/{slug}: not a valid subdomain")
    return f"{slug}.jobs.personio.de"


def feed_url(slug: str) -> str:
    return f"https://{host(slug)}/xml?language=en"


def job_url(slug: str, job_id: str) -> str:
    return f"https://{host(slug)}/job/{job_id}?language=en"


def check_robots(session: requests.Session, slug: str) -> None:
    from app.ingest.robots import DEFAULT

    rules = DEFAULT.rules(session, host(slug))
    if rules.state == "no answer":
        raise RuntimeError(f"personio/{slug}: robots.txt did not answer")
    if not rules.allows(feed_url(slug)):
        raise RobotsDisallowed(f"personio/{slug}: robots.txt does not allow the feed (no such company?)")


def _get(session: requests.Session, url: str, label: str, retries: int = 3) -> bytes:
    for attempt in range(1, retries + 1):
        try:
            resp = session.get(url, timeout=TIMEOUT, headers={"Accept": "application/xml, text/xml"})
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


def _text(el, name: str) -> str | None:
    child = el.find(name)
    return clean_str(child.text) if child is not None and child.text else None


def parse_xml(data: bytes) -> list[dict]:
    root = ET.fromstring(data)
    jobs: list[dict] = []
    for pos in root.iter("position"):
        sections = []
        for d in pos.iter("jobDescription"):
            sections.append({"name": _text(d, "name"), "value": (d.findtext("value") or "").strip()})
        extra = pos.find("additionalOffices")
        jobs.append({
            "id": _text(pos, "id"),
            "subcompany": _text(pos, "subcompany"),
            "office": _text(pos, "office"),
            "additionalOffices": [clean_str(o.text) for o in extra.iter("office") if o.text] if extra is not None else [],
            "department": _text(pos, "department"),
            "recruitingCategory": _text(pos, "recruitingCategory"),
            "name": _text(pos, "name"),
            "jobDescriptions": sections,
            "employmentType": _text(pos, "employmentType"),
            "seniority": _text(pos, "seniority"),
            "schedule": _text(pos, "schedule"),
            "yearsOfExperience": _text(pos, "yearsOfExperience"),
            "keywords": _text(pos, "keywords"),
            "occupationCategory": _text(pos, "occupationCategory"),
            "createdAt": _text(pos, "createdAt"),
        })
    return jobs


def feed(session: requests.Session, slug: str) -> list[dict]:
    check_robots(session, slug)
    label = f"personio/{board_slug(slug)}"
    data = _get(session, feed_url(slug), label)
    head = data[:3000].lower()
    if b"<workzag-jobs" not in head and b"<position" not in head:
        if b"<html" in head:
            raise Blocked(f"{label}: answer was a web page, not the job feed")
        if not data.strip() or b"<?xml" in head:
            return []  # an empty feed: the company has nothing published
        raise Blocked(f"{label}: answer was not the job feed")
    try:
        jobs = parse_xml(data)
    except ET.ParseError:
        raise Blocked(f"{label}: job feed could not be read") from None
    return [j for j in jobs if j.get("id") and j.get("name")]


def job_id(job: dict) -> str | None:
    return clean_str(job.get("id"))


def posted(job: dict):
    return to_datetime(clean_str(job.get("createdAt")))


def company_name(jobs: list[dict]) -> str | None:
    """The company name most jobs give, without the legal-entity number ("ottonova ... AG - 9698")."""
    names = Counter(re.sub(r"\s*[-–]\s*\d+\s*$", "", j["subcompany"]).strip() for j in jobs if j.get("subcompany"))
    return names.most_common(1)[0][0] if names else None


def probe(session: requests.Session, slug: str) -> tuple[int, str | None] | None:
    """(open jobs, company name) or None when the request fails; 0 = no such company (or nothing open)."""
    try:
        jobs = feed(session, slug)
    except BoardGone:
        return 0, None
    except Exception:
        return None
    return len(jobs), company_name(jobs)


def site_total(session: requests.Session, slug: str) -> int | None:
    r = probe(session, slug)
    return r[0] if r else None


def fetch_company(session: requests.Session, slug: str, max_age_days: int | None = None,
                  known_ids: set[str] | None = None, max_new: int | None = None) -> tuple[list[dict], int, list[str]]:
    """(new recent jobs, open jobs, IDs of stored jobs listed again)."""
    jobs = feed(session, slug)
    new, seen = keep_recent(jobs, job_id, posted, max_age_days, known_ids or set(), max_new)
    return new, len(jobs), seen


_TYPES = {"permanent": "Permanent", "intern": "Internship", "trainee": "Trainee", "freelance": "Freelance",
          "temporary": "Temporary", "working_student": "Working student"}
_SCHEDULES = {"full-time": "Full-time", "part-time": "Part-time", "full-or-part-time": "Full-time or part-time"}


def _employment(job: dict) -> str | None:
    schedule = _SCHEDULES.get((job.get("schedule") or "").lower()) or clean_str(job.get("schedule"))
    kind = (job.get("employmentType") or "").lower()
    label = _TYPES.get(kind) or (clean_str(kind.replace("_", " ")) if kind else None)
    parts = [p for p in (schedule, None if kind == "permanent" else label) if p]
    return ", ".join(parts) or label


def _workplace(places: list[str], title: str) -> str | None:
    text = " ".join([*places, title]).lower()
    if "hybrid" in text:
        return "hybrid"
    if re.search(r"\bremote\b|\bhome ?office\b|\bmobile? arbeit", text):
        return "remote" if all(re.search(r"remote|home ?office", p.lower()) for p in places if p) else "hybrid"
    return "onsite" if places else None


def _description(job: dict) -> str | None:
    parts = []
    for section in job.get("jobDescriptions") or []:
        body = html_to_text(section.get("value"))
        if not body:
            continue
        name = clean_str(section.get("name"))
        parts.append(f"{name}\n{body}" if name else body)
    return "\n\n".join(parts) or None


def norm_personio(job: dict, company: str, slug: str = "") -> dict:
    places = [p for p in dict.fromkeys([job.get("office"), *(job.get("additionalOffices") or [])]) if p]
    title = clean_str(job.get("name")) or ""
    keywords = [clean_str(k) for k in (job.get("keywords") or "").split(",")]
    tags = [clean_str(job.get("department")), *keywords]
    seniority = clean_str((job.get("seniority") or "").replace("-", " ").replace("_", " "))
    url = job_url(slug, job_id(job)) if slug else None
    return {
        "source_job_id": job_id(job),
        "title": title or None,
        "company": company or company_name([job]) or board_slug(slug),
        "location_raw": "; ".join(places) or None,
        "countries_allowed": None,
        "timezones": None,
        "employment_type": _employment(job),
        "seniority": seniority.capitalize() if seniority else None,
        "salary_min": None,
        "salary_max": None,
        "currency": None,
        "salary_period": None,
        "workplace_type": _workplace(places, title),
        "tags": ", ".join(t for t in dict.fromkeys(tags) if t) or None,
        "description": _description(job),
        "job_url": url,
        "apply_url": url,
        "posted_at": posted(job),
    }
