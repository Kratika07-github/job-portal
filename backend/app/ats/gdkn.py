"""
GDKN: the job list on www.gdkn.com/Career (an ASP.NET WebForms page with a paged table).

A board is the whole site: slug "www.gdkn.com".

  GET  https://www.gdkn.com/Career
       -> the first page of the "Current Openings" table (RequirementsDataGrid): Job Title, Job Code (a link to
          ReqDetails?requirement_id=<code>), Country, Client Id, State, City, Type, Openings, Apply
  POST the same page with its form fields, __EVENTTARGET = the grid and __EVENTARGUMENT = "Page$N"
       -> page N of the table (what the page numbers under the table do; nothing else is posted)
  GET  https://www.gdkn.com/ReqDetails?requirement_id=<code>
       -> the job: Date Posted (MM/DD/YYYY), positions, location, pay rate and the full description

Only the job page has the date, so a job page is opened only for a code we have not decided before (stored,
or remembered in ats_boards.seen_ids). A date has no time: it is read as midnight UTC of that day.
The "Apply" link is the job page itself; nothing on the site is ever submitted except the page numbers.

robots.txt: the site has none (404), which RFC 9309 reads as no rules; it is still checked every run.
A 403/429 stops the run (Blocked); it is never worked around. Runs every 6 hours.
"""

from __future__ import annotations

import html as html_lib
import re
import threading
import time
from datetime import datetime, timedelta, timezone

import requests

from app.ats.feed_boards import Blocked as _FeedBlocked
from app.ingest.connectors import clean_str

HOST = "www.gdkn.com"
BOARDS = (HOST, "gdkn.com")
GRID = "ctl00$ContentPlaceHolder1$RequirementsDataGrid"
TIMEOUT = (15, 60)
DELAY = 1.5
MAX_PAGES = 30
MAX_DETAILS = 150  # job pages opened per run; the rest wait for the next run
BROWSER_ACCEPT = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
COUNTRY_NAMES = {"USA": "United States", "US": "United States", "CANADA": "Canada", "INDIA": "India"}

LAST_LISTED: dict[str, list[str]] = {}  # slug -> job codes decided this run (for ats_boards.seen_ids)
_lock = threading.Lock()

_INPUT = re.compile(r"<input\b[^>]*>", re.I)
_ATTR = re.compile(r'([\w:$-]+)\s*=\s*"([^"]*)"')
_ROW = re.compile(r"<tr\b[^>]*>(.*?)</tr>", re.I | re.S)
_CELL = re.compile(r"<td\b[^>]*>(.*?)</td>", re.I | re.S)
_CODE = re.compile(r"ReqDetails\?requirement_id=(\d+)", re.I)
_PAGE_ARG = re.compile(r"__doPostBack\(\s*(?:'|&#39;)([^'&]+)(?:'|&#39;)\s*,\s*(?:'|&#39;)Page\$(\d+)(?:'|&#39;)\s*\)", re.I)


class SiteNotFound(RuntimeError):
    """Not the GDKN board, or its job list page is gone."""


class RobotsDisallowed(RuntimeError):
    """robots.txt does not allow the job list (skipped this run, not switched off)."""


class Blocked(_FeedBlocked):
    """The site refused us: not worked around."""


def _check_slug(slug: str) -> None:
    if (slug or "").strip().lower() not in BOARDS:
        raise SiteNotFound(f"gdkn/{slug}: unknown board (only {HOST})")


def list_url(slug: str = HOST) -> str:
    _check_slug(slug)
    return f"https://{HOST}/Career"


def job_url(code: str) -> str:
    return f"https://{HOST}/ReqDetails?requirement_id={code}"


def _rules(session: requests.Session, slug: str):
    from app.ingest.robots import DEFAULT

    rules = DEFAULT.rules(session, HOST)
    if rules.state == "no answer":
        raise RobotsDisallowed(f"gdkn/{slug}: robots.txt did not answer")
    if not rules.allows(list_url(slug)):
        raise RobotsDisallowed(f"gdkn/{slug}: robots.txt does not allow {list_url(slug)}")
    return rules


def _attrs(tag: str) -> dict[str, str]:
    return {k.lower(): html_lib.unescape(v) for k, v in _ATTR.findall(tag)}


def _text(fragment: str) -> str:
    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", fragment or ""))).strip()


def page_form(page_html: str, page: int) -> dict[str, str]:
    """What a page number under the table posts: the hidden fields, the text fields as they are, checked boxes,
    and the grid's paging event. No button (search, sign-in, apply) is included."""
    form: dict[str, str] = {}
    for tag in _INPUT.findall(page_html):
        a = _attrs(tag)
        name, kind = a.get("name"), (a.get("type") or "text").lower()
        if not name:
            continue
        if kind == "hidden":
            form[name] = a.get("value", "")
        elif kind == "text":
            form[name] = a.get("value", "")
        elif kind in ("checkbox", "radio") and "checked" in tag.lower():
            form[name] = a.get("value", "on")
    form["__EVENTTARGET"] = GRID
    form["__EVENTARGUMENT"] = f"Page${page}"
    return form


def parse_rows(page_html: str) -> list[dict]:
    """The jobs in the table of one page."""
    jobs: list[dict] = []
    for row in _ROW.findall(page_html):
        cells = _CELL.findall(row)
        if len(cells) < 8:
            continue
        m = _CODE.search(cells[1]) or _CODE.search(row)
        if not m:
            continue
        values = [_text(c) for c in cells]
        jobs.append({
            "id": m.group(1),
            "title": clean_str(values[0]),
            "country": clean_str(values[2]),
            "state": clean_str(values[4]),
            "city": clean_str(values[5]),
            "type": clean_str(values[6]),
            "openings": clean_str(values[7]),
        })
    return jobs


def next_page(page_html: str, current: int) -> int | None:
    """The smallest page number above the current one that the pager links to."""
    pages = [int(n) for target, n in _PAGE_ARG.findall(page_html) if html_lib.unescape(target) == GRID]
    later = [n for n in pages if n > current]
    return min(later) if later else None


def _request(session: requests.Session, url: str, **kw) -> requests.Response:
    try:
        return session.request(kw.pop("method", "GET"), url, timeout=TIMEOUT,
                               headers={"Accept": BROWSER_ACCEPT, "Referer": list_url()}, **kw)
    except (requests.Timeout, requests.ConnectionError) as e:
        raise RuntimeError(f"gdkn: {url} did not answer ({type(e).__name__})")


def _check(resp: requests.Response, what: str) -> None:
    if resp.status_code in (401, 403, 429):
        raise Blocked(f"gdkn: {what} refused ({resp.status_code})")
    if resp.status_code in (404, 410):
        raise SiteNotFound(f"gdkn: {what} gone ({resp.status_code})")
    if resp.status_code != 200:
        raise RuntimeError(f"gdkn: {what} answered {resp.status_code}")


def list_jobs(session: requests.Session, slug: str, delay: float = DELAY) -> list[dict]:
    """Every job on every page of the table (each code once, in the order listed)."""
    url = list_url(slug)
    resp = _request(session, url)
    _check(resp, "list page")
    jobs: dict[str, dict] = {}
    page = 1
    for _ in range(MAX_PAGES):
        text = resp.text or ""
        before = len(jobs)
        for job in parse_rows(text):
            jobs.setdefault(job["id"], job)
        if page > 1 and len(jobs) == before:
            break  # a page with nothing new
        nxt = next_page(text, page)
        if nxt is None:
            break
        time.sleep(delay)
        resp = _request(session, url, method="POST", data=page_form(text, nxt))
        if resp.status_code in (401, 403, 429):
            raise Blocked(f"gdkn: page {nxt} refused ({resp.status_code})")
        if resp.status_code != 200:
            break  # keep what the earlier pages gave
        page = nxt
    return list(jobs.values())


def _lines(page_html: str) -> str:
    """A page as text with line breaks where blocks end."""
    body = re.sub(r"<(script|style|noscript)\b.*?</\1>", " ", page_html or "", flags=re.I | re.S)
    body = re.sub(r"<br\s*/?>|</(p|div|li|tr|h\d|ul|ol|table)>", "\n", body, flags=re.I)
    body = re.sub(r"<li\b[^>]*>", "\n• ", body, flags=re.I)
    text = html_lib.unescape(re.sub(r"<[^>]+>", " ", body)).replace("\xa0", " ")
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.split("\n")]
    out: list[str] = []
    for ln in lines:
        if ln or (out and out[-1]):
            out.append(ln)
    return "\n".join(out).strip()


def _after(label: str, flat: str, until: str) -> str | None:
    m = re.search(rf"{label}\s*:?\s*(.*?)\s*(?:{until})", flat, re.I | re.S)
    return clean_str(m.group(1)) if m else None


_DESC_CELL = re.compile(r"<td\b[^>]*>\s*Job Description\s*:?\s*</td>\s*<td\b[^>]*>", re.I)
_TD = re.compile(r"<(/?)td\b[^>]*>", re.I)


def description_html(page_html: str) -> str | None:
    """The cell next to the "Job Description" label (to its own </td>, nested cells counted)."""
    m = _DESC_CELL.search(page_html or "")
    if not m:
        return None
    depth = 1
    for tag in _TD.finditer(page_html, m.end()):
        depth += -1 if tag.group(1) else 1
        if depth == 0:
            return page_html[m.end():tag.start()]
    end = page_html.find("</table>", m.end())
    return page_html[m.end():end] if end >= 0 else None


def parse_job_page(page_html: str) -> dict:
    """Date, positions, location, pay and description from a ReqDetails page."""
    text = _lines(page_html)
    start = text.find("Requirement Detail")
    flat = re.sub(r"\s+", " ", text[start:] if start >= 0 else text)
    job: dict = {}
    m = re.search(r"Date Posted\s*:?\s*(\d{1,2}/\d{1,2}/\d{4})", flat, re.I)
    job["posted"] = m.group(1) if m else None
    job["detail_title"] = _after("Job Title", flat, r"Job Code")
    job["positions"] = _after("Number Of Positions Available", flat, r"Client Id|Location|Pay Rate|Job Description")
    job["location"] = _after(r"\bLocation", flat, r"Pay Rate|Job Description")
    job["pay"] = _after("Pay Rate", flat, r"Job Description")
    cell = description_html(page_html)
    desc = _lines(cell) if cell is not None else None
    job["description"] = desc[:12000] if desc else None
    return job


def _parse_date(value) -> datetime | None:
    try:
        return datetime.strptime(str(value).strip(), "%m/%d/%Y").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def site_total(session: requests.Session, slug: str) -> int | None:
    try:
        _rules(session, slug)
        return len(list_jobs(session, slug))
    except Exception:
        return None


def fetch_site(session: requests.Session, slug: str, max_age_days: int | None = None,
               known_ids: set[str] | None = None, max_new: int | None = None, remembered: set[str] | None = None,
               **_) -> tuple[list[dict], int, list[str]]:
    """(new recent jobs, jobs on the list, IDs of stored jobs listed again)."""
    _check_slug(slug)
    rules = _rules(session, slug)
    delay = max(DELAY, rules.crawl_delay or 0)
    known_ids = known_ids or set()
    remembered = remembered or set()
    first_run = not known_ids and not remembered
    cutoff_day = (datetime.now(timezone.utc) - timedelta(days=max_age_days)).date() if max_age_days else None

    listed = list_jobs(session, slug, delay)
    seen = [j["id"] for j in listed if j["id"] in known_ids]
    now = datetime.now(timezone.utc)
    jobs: list[dict] = []
    done: list[str] = []  # codes decided this run (already known, stored now, or too old)
    opened = 0
    for row in listed:
        code = row["id"]
        if code in known_ids or code in remembered:
            done.append(code)
            continue
        if opened >= MAX_DETAILS or (max_new is not None and len(jobs) >= max_new):
            break  # the rest is read next run (not remembered yet)
        url = job_url(code)
        if not rules.allows(url):
            done.append(code)
            continue
        time.sleep(delay)
        opened += 1
        resp = _request(session, url)
        if resp.status_code in (401, 403, 429):
            raise Blocked(f"gdkn/{slug}: job page refused ({resp.status_code})")
        if resp.status_code != 200:
            continue  # tried again next run
        done.append(code)
        job = {**row, "url": url, **parse_job_page(resp.text or "")}
        when = _parse_date(job.get("posted"))
        if when is None:
            if first_run:
                continue  # no date and listed before we started: only remembered
            job["first_seen"] = now.isoformat()
        elif cutoff_day is not None and when.date() < cutoff_day:
            continue  # too old: remembered, not stored
        jobs.append(job)
    with _lock:
        LAST_LISTED[slug] = done
    return jobs, len(listed), seen


def posted_at(job: dict) -> datetime | None:
    when = _parse_date(job.get("posted"))
    if when:
        return when
    try:
        return datetime.fromisoformat(job.get("first_seen"))
    except (TypeError, ValueError):
        return None


def _pay(value: str | None) -> tuple[float | None, float | None, str | None, str | None]:
    """'$50.00/Hour' -> (50.0, 50.0, 'USD', 'hour'); '$40 - $45/hr' -> (40.0, 45.0, 'USD', 'hour')."""
    text = clean_str(value)
    if not text:
        return None, None, None, None
    nums = [float(n.replace(",", "")) for n in re.findall(r"\d[\d,]*(?:\.\d+)?", text)]
    nums = [n for n in nums if n > 0]
    if not nums:
        return None, None, None, None
    low = text.lower()
    period = ("hour" if re.search(r"hour|/hr|\bhr\b", low) else "year" if re.search(r"year|annum|/yr|annual", low)
              else "month" if "month" in low else "week" if "week" in low else "day" if re.search(r"\bday|daily", low)
              else None)
    currency = "USD" if "$" in text or "usd" in low else "CAD" if "cad" in low else "INR" if ("inr" in low or "₹" in text) else None
    return min(nums), max(nums), currency, period


def _location(job: dict) -> str | None:
    place = clean_str(job.get("location"))
    if place:
        return place
    parts = [clean_str(job.get(k)) for k in ("city", "state", "country")]
    return ", ".join(p for p in parts if p) or None


def norm_gdkn(job: dict, company: str = "GDKN", slug: str = HOST) -> dict:
    from app.ingest.countries import country_of

    location = _location(job)
    country = COUNTRY_NAMES.get((clean_str(job.get("country")) or "").upper()) or clean_str(job.get("country"))
    low, high, currency, period = _pay(job.get("pay"))
    url = clean_str(job.get("url")) or job_url(str(job.get("id")))
    head = [f"Job code: {job.get('id')}"]
    if clean_str(job.get("pay")):
        head.append(f"Pay rate: {clean_str(job.get('pay'))}")
    if clean_str(job.get("positions") or job.get("openings")):
        head.append(f"Openings: {clean_str(job.get('positions') or job.get('openings'))}")
    description = "\n".join(head)
    if clean_str(job.get("description")):
        description += "\n\n" + job["description"].strip()
    text = f"{location or ''} {job.get('title') or ''}"
    return {
        "source_job_id": clean_str(job.get("id")),
        "title": clean_str(job.get("title")) or clean_str(job.get("detail_title")),
        "company": company or "GDKN",
        "location_raw": location,
        "countries_allowed": country_of(location, country) if (location or country) else None,
        "timezones": None,
        "employment_type": None,
        "seniority": None,
        "salary_min": low,
        "salary_max": high,
        "currency": currency,
        "salary_period": period,
        "workplace_type": "remote" if re.search(r"\bremote\b", text, re.I) else None,
        "tags": clean_str(job.get("type")),
        "description": description,
        "job_url": url,
        "apply_url": url,
        "posted_at": posted_at(job),
    }
