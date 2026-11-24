"""
Tech Mahindra: the job lists on careers.techmahindra.com (an ASP.NET WebForms site with no job links).

A board is the whole site: slug "careers.techmahindra.com". Two lists are read, IT and BPS:

  GET  https://careers.techmahindra.com/CurrentOpportunity.aspx   (and BPSOpportunity.aspx)
       -> the form: __VIEWSTATE, __EVENTVALIDATION, ... and the search button (btnFreeSearch)
  POST the same page with those fields, an empty keyword and the search button
       -> every open job of that list in one answer (about 2 MB): for each job a hidden input
          ...$ctlNN$HdnJobCode (the job code, e.g. 100524), then its category (IT / BPS), title,
          "Skill Set : ...", "Experience : 3.00-15.00 Years", "Location : NOIDA"

What the site does not give: a posting date, a page per job, a full description. The only button on a job is
"Apply/Shortlist" (it needs a sign-in); it is never pressed. So:
- a job's time is when we first saw its code; the first run of the board only remembers every code and stores
  nothing (those jobs were posted before we started); after that, a code not seen before is a new job
  (the codes are remembered on the board, ats_boards.seen_ids);
- the link of every job is its list page; the description is its skills, experience and job code.

robots.txt: the site has none (404), which RFC 9309 reads as no rules; it is still checked every run.
A 403/429 stops the run (Blocked); it is never worked around. Runs every 6 hours: 4 requests a run.
"""

from __future__ import annotations

import html as html_lib
import re
import threading
import time
from datetime import datetime, timezone

import requests

from app.ats.feed_boards import Blocked as _FeedBlocked
from app.ingest.connectors import clean_str

HOST = "careers.techmahindra.com"
BOARDS = (HOST,)
LISTS = {"IT": "CurrentOpportunity.aspx", "BPS": "BPSOpportunity.aspx"}
TIMEOUT = (15, 120)
DELAY = 2.0
BROWSER_ACCEPT = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"

LAST_LISTED: dict[str, list[str]] = {}  # slug -> job codes on the lists this run (for ats_boards.seen_ids)
_lock = threading.Lock()

_INPUT = re.compile(r"<input\b[^>]*>", re.I)
_ATTR = re.compile(r'([\w:-]+)\s*=\s*"([^"]*)"')
_CODE_INPUT = re.compile(r'<input\b[^>]*name="[^"]*\$ctl\d+\$HdnJobCode"[^>]*>', re.I)
_FIELD = {
    "skills": re.compile(r"Skill\s*Set[\s|]*:\s*([^|]*)", re.I),
    "experience": re.compile(r"Experience[\s|]*:\s*([^|]*)", re.I),
    "location": re.compile(r"Location[\s|]*:\s*([^|]*)", re.I),
}


class SiteNotFound(RuntimeError):
    """Not the Tech Mahindra board, or its job list page is gone."""


class RobotsDisallowed(RuntimeError):
    """robots.txt does not allow the job lists (skipped this run, not switched off)."""


class Blocked(_FeedBlocked):
    """The site refused us: not worked around."""


def _check_slug(slug: str) -> None:
    if (slug or "").strip().lower() not in BOARDS:
        raise SiteNotFound(f"techmahindra/{slug}: unknown board (only {HOST})")


def list_url(slug: str, kind: str = "IT") -> str:
    _check_slug(slug)
    return f"https://{HOST}/{LISTS[kind]}"


def _rules(session: requests.Session, slug: str):
    from app.ingest.robots import DEFAULT

    rules = DEFAULT.rules(session, HOST)
    if rules.state == "no answer":
        raise RobotsDisallowed(f"techmahindra/{slug}: robots.txt did not answer")
    for kind in LISTS:
        if not rules.allows(list_url(slug, kind)):
            raise RobotsDisallowed(f"techmahindra/{slug}: robots.txt does not allow {list_url(slug, kind)}")
    return rules


def _attrs(tag: str) -> dict[str, str]:
    return {k.lower(): html_lib.unescape(v) for k, v in _ATTR.findall(tag)}


def search_form(page_html: str) -> dict[str, str]:
    """The fields the search button posts: hidden and text inputs (text empty) and the search button."""
    form: dict[str, str] = {}
    button = None
    for tag in _INPUT.findall(page_html):
        a = _attrs(tag)
        name, kind = a.get("name"), (a.get("type") or "text").lower()
        if not name:
            continue
        if kind == "hidden":
            form[name] = a.get("value", "")
        elif kind == "text":
            form[name] = ""
        elif kind == "submit" and button is None and "freesearch" in name.lower():
            button = (name, a.get("value", "Search"))
    if button is None:
        raise RuntimeError("techmahindra: no search button on the page")
    form[button[0]] = button[1]
    return form


def _text(fragment: str) -> str:
    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " | ", fragment)))


def parse_jobs(page_html: str, kind: str) -> list[dict]:
    """The jobs in a search answer: one per HdnJobCode input, with the text up to the next one."""
    marks = list(_CODE_INPUT.finditer(page_html))
    jobs: list[dict] = []
    for i, m in enumerate(marks):
        code = clean_str(_attrs(m.group(0)).get("value"))
        if not code:
            continue
        end = marks[i + 1].start() if i + 1 < len(marks) else min(len(page_html), m.end() + 6000)
        text = _text(page_html[m.end():end])
        head = text.split("Skill Set")[0] if "Skill Set" in text else text
        parts = [p.strip() for p in head.split("|") if p.strip()]
        category = parts[0] if parts and parts[0].upper() in ("IT", "BPS") else kind
        title = next((p for p in parts if p.upper() not in ("IT", "BPS")), None)
        job = {"id": code, "kind": kind, "category": category, "title": title}
        for key, rx in _FIELD.items():
            f = rx.search(text)
            job[key] = clean_str(f.group(1)) if f else None
        jobs.append(job)
    return jobs


def _get(session: requests.Session, url: str, **kw) -> requests.Response:
    try:
        return session.request(kw.pop("method", "GET"), url, timeout=TIMEOUT,
                               headers={"Accept": BROWSER_ACCEPT, "Referer": url}, **kw)
    except (requests.Timeout, requests.ConnectionError) as e:
        raise RuntimeError(f"techmahindra: {url} did not answer ({type(e).__name__})")


def _check(resp: requests.Response, what: str) -> None:
    if resp.status_code in (401, 403, 429):
        raise Blocked(f"techmahindra: {what} refused ({resp.status_code})")
    if resp.status_code in (404, 410):
        raise SiteNotFound(f"techmahindra: {what} gone ({resp.status_code})")
    if resp.status_code != 200:
        raise RuntimeError(f"techmahindra: {what} answered {resp.status_code}")


def read_list(session: requests.Session, slug: str, kind: str) -> list[dict]:
    url = list_url(slug, kind)
    page = _get(session, url)
    _check(page, f"{kind} page")
    time.sleep(DELAY)
    answer = _get(session, url, method="POST", data=search_form(page.text or ""))
    _check(answer, f"{kind} search")
    return parse_jobs(answer.text or "", kind)


def list_jobs(session: requests.Session, slug: str) -> list[dict]:
    """Every job on the IT and BPS lists (each code once). The IT list must answer; BPS may be empty."""
    jobs: dict[str, dict] = {}
    for n, kind in enumerate(LISTS):
        if n:
            time.sleep(DELAY)
        try:
            found = read_list(session, slug, kind)
        except (Blocked, RobotsDisallowed):
            raise
        except Exception:
            if kind == "IT":
                raise
            found = []
        for job in found:
            jobs.setdefault(job["id"], job)
    return list(jobs.values())


def site_total(session: requests.Session, slug: str) -> int | None:
    try:
        _rules(session, slug)
        return len(list_jobs(session, slug))
    except Exception:
        return None


def fetch_site(session: requests.Session, slug: str, max_age_days: int | None = None,
               known_ids: set[str] | None = None, max_new: int | None = None, remembered: set[str] | None = None,
               **_) -> tuple[list[dict], int, list[str]]:
    """(new jobs, jobs on the lists, IDs of stored jobs listed again). See the module notes for dates."""
    _check_slug(slug)
    _rules(session, slug)
    known_ids = known_ids or set()
    remembered = remembered or set()
    listed = list_jobs(session, slug)
    codes = [j["id"] for j in listed]
    seen = [c for c in codes if c in known_ids]
    if not known_ids and not remembered:  # first run: what is listed now was posted before we started
        with _lock:
            LAST_LISTED[slug] = codes
        return [], len(listed), seen
    now = datetime.now(timezone.utc).isoformat()
    jobs: list[dict] = []
    done: list[str] = []
    for job in listed:
        if job["id"] in known_ids or job["id"] in remembered:
            done.append(job["id"])
            continue
        if max_new is not None and len(jobs) >= max_new:
            break  # the rest next run (not remembered yet)
        done.append(job["id"])
        jobs.append({**job, "first_seen": now})
    with _lock:
        LAST_LISTED[slug] = done
    return jobs, len(listed), seen


def posted_at(job: dict) -> datetime | None:
    try:
        return datetime.fromisoformat(job.get("first_seen"))
    except (TypeError, ValueError):
        return None


def _location(value) -> str | None:
    text = clean_str(value)
    if not text:
        return None
    return ", ".join(p.strip().title() if p.strip().isupper() else p.strip() for p in text.split(",") if p.strip()) or None


def norm_techmahindra(job: dict, company: str = "Tech Mahindra", slug: str = HOST) -> dict:
    from app.ingest.countries import country_of

    location = _location(job.get("location"))
    kind = job.get("kind") if job.get("kind") in LISTS else "IT"
    url = f"https://{HOST}/{LISTS[kind]}"
    skills = clean_str(job.get("skills"))
    lines = [f"Job code: {job.get('id')} ({job.get('category') or kind}). Search this code on the Tech Mahindra careers page."]
    if skills:
        lines.append(f"Skills: {skills}")
    if clean_str(job.get("experience")):
        lines.append(f"Experience: {clean_str(job.get('experience'))}")
    if location:
        lines.append(f"Location: {location}")
    tags = [t for t in (clean_str(job.get("category")), skills) if t]
    return {
        "source_job_id": clean_str(job.get("id")),
        "title": clean_str(job.get("title")),
        "company": company or "Tech Mahindra",
        "location_raw": location,
        "countries_allowed": country_of(location) if location else None,
        "timezones": None,
        "employment_type": None,
        "seniority": None,
        "salary_min": None,
        "salary_max": None,
        "currency": None,
        "salary_period": None,
        "workplace_type": "remote" if location and re.search(r"\bremote\b", location, re.I) else None,
        "tags": ", ".join(tags) or None,
        "description": "\n".join(lines),
        "job_url": url,
        "apply_url": url,
        "posted_at": posted_at(job),
    }
