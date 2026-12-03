"""
SAP SuccessFactors careers sites (Recruiting Marketing): the public job lists that the careers page itself shows
(no key). Wipro, HCLTech, EY, PwC, ExxonMobil, GXO, Birlasoft and many other large employers use it.

A board is one careers site: slug = its host, e.g. "careers.wipro.com".
Two kinds of site, tried in this order (the kind that answers is remembered per host):

  api   newer sites (Career Site Builder): the JSON the page loads, newest first
        POST https://{host}/services/recruiting/v1/jobs
             {"locale": "en_US", "pageNumber": 0, "sortBy": "date", "keywords": "", ...}
        -> {"jobSearchResult": [{"response": {id, unifiedStandardTitle, unifiedStandardStart ("11/19/26"),
            unifiedUrlTitle, jobLocationShort, jobLocationCountry | custCountryRegion, ...}}], "totalJobs"?}
        no description in the list: new jobs get one request for their page (3 Dec: HCLTech and Wipro had none)
  html  classic sites: the search page, newest first, 25 (or 10) rows a page
        GET https://{host}/search/?q=&sortColumn=referencedate&sortDirection=desc&startrow=0
        rows: <tr class="data-row"> a.jobTitle-link (href /job/.../{id}/), span.jobLocation, span.jobDate;
        "Results 1 – 25 of 1361". New jobs get one request for their page (the description).

Jobs in every country are kept (the portal filters by country); us_only=True keeps only US jobs.
Dates have no time: paging stops at the first page with a job posted before the last N days (by day),
or with only jobs already stored.
"""

from __future__ import annotations

import html as html_lib
import re
import time
from datetime import datetime, timedelta, timezone

import requests

from app.ingest.connectors import clean_str, html_to_text

MAX_PAGES = 80
TIMEOUT = (10, 45)
MAX_WAIT_SECONDS = 30
_HOST = re.compile(r"^[a-z0-9.-]+\.[a-z]{2,}$")
BROWSER_ACCEPT = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"

_mode: dict[str, str] = {}  # host -> "api" | "html"


class SiteNotFound(RuntimeError):
    """The careers site does not exist (any more)."""


def host_of(slug: str) -> str:
    host = re.sub(r"^https?://", "", slug.strip().lower()).split("/")[0]
    if not _HOST.match(host):
        raise ValueError(f"not a careers host: {slug!r}")
    return host


def _request(session: requests.Session, method: str, url: str, retries: int = 3, **kw) -> requests.Response | None:
    for attempt in range(1, retries + 1):
        try:
            resp = session.request(method, url, timeout=TIMEOUT, **kw)
        except (requests.Timeout, requests.ConnectionError):
            if attempt == retries:
                return None
            time.sleep(2 * attempt)
            continue
        if resp.status_code == 429 or resp.status_code >= 500:
            if attempt == retries:
                return resp
            retry_after = resp.headers.get("Retry-After", "")
            wait = int(retry_after) if retry_after.isdigit() else 5 * attempt
            time.sleep(min(wait, MAX_WAIT_SECONDS))
            continue
        return resp
    return None


# ---------------------------------------------------------------- dates, places

_MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}


def parse_day(text: str | None) -> datetime | None:
    """'11/19/26', '11/19/2026', 'Nov 19, 2026', '19 Nov 2026', '2026-11-19', '19.11.2026' -> midnight UTC."""
    t = (clean_str(text) or "").strip()
    if not t:
        return None
    m = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{2}|\d{4})$", t)
    if m:
        mo, d, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        y += 2000 if y < 100 else 0
    else:
        m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})", t)
        if m:
            y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        else:
            m = re.match(r"^(\d{1,2})\.(\d{1,2})\.(\d{4})$", t)
            if m:
                d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
            else:
                m = re.match(r"^([A-Za-z]{3})[a-z]*\.?\s+(\d{1,2}),?\s+(\d{4})$", t) or None
                if m:
                    mo, d, y = _MONTHS.get(m.group(1).lower()), int(m.group(2)), int(m.group(3))
                else:
                    m = re.match(r"^(\d{1,2})\s+([A-Za-z]{3})[a-z]*\.?,?\s+(\d{4})$", t)
                    if not m:
                        return None
                    d, mo, y = int(m.group(1)), _MONTHS.get(m.group(2).lower()), int(m.group(3))
    try:
        return datetime(y, mo, d, tzinfo=timezone.utc) if mo else None
    except (ValueError, TypeError):
        return None


_US = re.compile(r"(?i:united states)|\bUSA?\b|\bU\.S\.")
_STATES = ("AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND "
           "OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY PR").split()
# "Plano, TX 75024" (no country): a US state then a ZIP code, at the end
_US_STATE_ZIP = re.compile(r",\s*(" + "|".join(_STATES) + r")\s+\d{5}(?:-\d{4})?\s*$")


def is_us(location: str | None, countries: list[str] | None = None) -> bool:
    if countries:
        return any(_US.search(c or "") for c in countries)
    loc = location or ""
    if _US.search(loc) or _US_STATE_ZIP.search(loc):
        return True
    return False


# ---------------------------------------------------------------- api sites

def _api_body(page: int) -> dict:
    return {"locale": "en_US", "pageNumber": page, "sortBy": "date", "keywords": "", "location": "",
            "facetFilters": {}, "brand": "", "skills": [], "categoryId": 0, "alertId": "", "rcmCandidateId": ""}


def api_page(session: requests.Session, host: str, page: int) -> tuple[list[dict], int] | None:
    """(jobs, total) from the JSON search, or None when the site has no such API."""
    resp = _request(session, "POST", f"https://{host}/services/recruiting/v1/jobs", json=_api_body(page),
                    headers={"Accept": "application/json", "Origin": f"https://{host}", "Referer": f"https://{host}/search/"})
    if resp is None:
        raise RuntimeError(f"successfactors/{host}: network error")
    if resp.status_code != 200:
        return None
    try:
        data = resp.json()
    except ValueError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("jobSearchResult"), list):
        return None
    jobs = []
    for item in data["jobSearchResult"]:
        job = item.get("response") if isinstance(item, dict) else None
        if isinstance(job, dict) and job.get("id"):
            jobs.append({**job, "_kind": "api", "_host": host})
    total = 0
    for key in ("totalJobs", "total", "totalCount"):
        try:
            total = int(data.get(key) or 0)
        except (TypeError, ValueError):
            total = 0
        if total:
            break
    return jobs, total


def _first(value) -> str | None:
    if isinstance(value, list):
        value = next((v for v in value if clean_str(v)), None)
    text = clean_str(value)
    return html_lib.unescape(text) if text else None  # the API sends "Support &amp; Operations"


def _api_location(job: dict) -> str | None:
    loc = _first(job.get("jobLocationShort"))
    if loc:
        return re.sub(r"<br\s*/?>", "", loc).strip(" ,") or None
    parts = [_first(job.get("custprimecity")), _first(job.get("jobLocationState")),
             _first(job.get("jobLocationCountry")) or _first(job.get("custCountryRegion"))]
    return ", ".join(p for p in parts if p) or None


def _api_countries(job: dict) -> list[str]:
    out = []
    for key in ("jobLocationCountry", "custCountryRegion"):
        v = job.get(key)
        out += [clean_str(x) for x in (v if isinstance(v, list) else [v]) if clean_str(x)]
    return out


# ---------------------------------------------------------------- classic (html) sites

_ROW_SPLIT = re.compile(r'class="data-row', re.I)
_TITLE = re.compile(r'<a[^>]*href="([^"]*/job/[^"]*)"[^>]*>(.*?)</a>', re.I | re.S)
_SPAN = r'<span[^>]*class="[^"]*\b{}\b[^"]*"[^>]*>(.*?)</span>'
_LOCATION = re.compile(_SPAN.format("jobLocation"), re.I | re.S)
_DATE = re.compile(_SPAN.format("jobDate"), re.I | re.S)
_TOTAL = re.compile(r"paginationLabel.{0,200}?of\s*(?:<b>)?\s*([\d,.]+)", re.I | re.S)
_JOB_ID = re.compile(r"/(\d{4,})/?(?:\?|$)")


def _text(fragment: str | None) -> str | None:
    if not fragment:
        return None
    return clean_str(re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", fragment))))


def parse_rows(page_html: str, host: str) -> list[dict]:
    rows = []
    chunks = _ROW_SPLIT.split(page_html)[1:]
    for chunk in chunks:
        chunk = chunk.split("</tr>")[0]
        t = _TITLE.search(chunk)
        if not t:
            continue
        href = html_lib.unescape(t.group(1))
        m = _JOB_ID.search(href.split("#")[0])
        if not m:
            continue
        loc = _LOCATION.search(chunk)
        day = _DATE.search(chunk)
        rows.append({"id": m.group(1), "title": _text(t.group(2)), "url": href if href.startswith("http") else f"https://{host}{href}",
                     "location": _text(loc.group(1)) if loc else None, "date": _text(day.group(1)) if day else None,
                     "_kind": "html", "_host": host})
    return rows


def html_page(session: requests.Session, host: str, start: int) -> tuple[list[dict], int] | None:
    url = f"https://{host}/search/?q=&sortColumn=referencedate&sortDirection=desc&startrow={start}"
    resp = _request(session, "GET", url, headers={"Accept": BROWSER_ACCEPT})
    if resp is None:
        raise RuntimeError(f"successfactors/{host}: network error")
    if resp.status_code in (404, 410):
        raise SiteNotFound(f"successfactors/{host}: site not found ({resp.status_code})")
    if resp.status_code != 200:
        return None
    text = resp.text or ""
    rows = parse_rows(text, host)
    m = _TOTAL.search(text)
    total = int(re.sub(r"[^\d]", "", m.group(1)) or 0) if m else 0
    if not rows and not m:
        return None
    return rows, total


_META_DATE = re.compile(r'itemprop="datePosted"\s+content="([^"]+)"', re.I)
_SHOWN_DATE = re.compile(r'data-careersite-propertyid="date"[^>]*>\s*([^<]+?)\s*<', re.I)
_META_COUNTRY = re.compile(r'itemprop="addressCountry"\s+content="([A-Za-z]{2})"', re.I)


def parse_meta_date(text: str | None) -> datetime | None:
    """'Thu Nov 19 02:01:00 UTC 2026' -> 2026-11-19 02:01 UTC (or any parse_day format)."""
    t = (text or "").strip()
    m = re.match(r"^[A-Za-z]{3}\s+([A-Za-z]{3})\s+(\d{1,2})\s+(\d{1,2}):(\d{2}):(\d{2})\s+\w+\s+(\d{4})$", t)
    if m:
        mo = _MONTHS.get(m.group(1).lower())
        try:
            return datetime(int(m.group(6)), mo, int(m.group(2)), int(m.group(3)), int(m.group(4)), int(m.group(5)),
                            tzinfo=timezone.utc) if mo else None
        except ValueError:
            return None
    return parse_day(t)


_DESCRIPTION = re.compile(r'<span[^>]*class="[^"]*\bjobdescription\b[^"]*"[^>]*>(.*?)</span>\s*</div>', re.I | re.S)
_DESCRIPTION_ITEMPROP = re.compile(r'itemprop="description"[^>]*>(.*?)</(?:span|div)>\s*</div>', re.I | re.S)


def job_page(session: requests.Session, url: str) -> dict:
    """From a job's page (both kinds of site): description, posting date and country code (whatever it shows)."""
    resp = _request(session, "GET", url, retries=2, headers={"Accept": BROWSER_ACCEPT})
    if resp is None or resp.status_code != 200:
        return {}
    text = resp.text or ""
    out: dict = {}
    m = _DESCRIPTION.search(text) or _DESCRIPTION_ITEMPROP.search(text)
    if m:
        out["description"] = html_to_text(m.group(1))
    m = _META_DATE.search(text) or _SHOWN_DATE.search(text)
    when = parse_meta_date(html_lib.unescape(m.group(1))) if m else None
    if when:
        out["posted"] = when.isoformat()
    m = _META_COUNTRY.search(text)
    if m:
        out["country_code"] = m.group(1).upper()
    return out


def job_description(session: requests.Session, url: str) -> str | None:
    return job_page(session, url).get("description")


# ---------------------------------------------------------------- one interface for both kinds

def _api_disallowed(session: requests.Session, host: str) -> bool:
    """robots.txt disallows the JSON search (/services/...). Most SuccessFactors sites do."""
    from app.ingest.robots import DEFAULT

    rules = DEFAULT.rules(session, host)
    return rules.state == "robots.txt" and not rules.allows(f"https://{host}/services/recruiting/v1/jobs")


def list_page(session: requests.Session, slug: str, index: int, offset: int) -> tuple[list[dict], int]:
    """
    Page `index` (api) / rows from `offset` (html), newest first.
    The kind of site is found once per host and remembered. Where robots.txt disallows /services/, the search
    page (/search/, allowed) is tried first, so classic sites never get a /services/ request. Sites whose search
    page shows no jobs (Wipro, HCLTech) then fall back to the JSON search: a known exception, kept by decision.
    """
    host = host_of(slug)
    mode = _mode.get(host)
    order = ("html", "api") if mode is None and _api_disallowed(session, host) else ("api", "html")
    for kind in order:
        if mode not in (None, kind):
            continue
        if kind == "api":
            result = api_page(session, host, index)
            if result is not None and (result[0] or mode == "api"):
                _mode[host] = "api"
                return result
        else:
            result = html_page(session, host, offset)
            if result is not None and (result[0] or result[1] or mode == "html"):
                _mode[host] = "html"
                return result
    raise SiteNotFound(f"successfactors/{host}: no job list on this site")


def site_total(session: requests.Session, slug: str) -> int | None:
    try:
        jobs, total = list_page(session, slug, 0, 0)
    except Exception:
        return None
    return total or len(jobs)


def job_id(job: dict) -> str | None:
    return clean_str(job.get("id"))


def posted_at(job: dict) -> datetime | None:
    if job.get("_kind") == "api":
        return parse_day(job.get("unifiedStandardStart"))
    if job.get("posted"):  # from the job's own page (sites whose list has no date column, e.g. EY)
        try:
            return datetime.fromisoformat(job["posted"])
        except ValueError:
            pass
    return parse_day(job.get("date"))


def location(job: dict) -> str | None:
    return _api_location(job) if job.get("_kind") == "api" else clean_str(job.get("location"))


def in_us(job: dict) -> bool:
    if job.get("_kind") == "api":
        return is_us(_api_location(job), _api_countries(job))
    return is_us(job.get("location"))


def fetch_site(session: requests.Session, slug: str, max_age_days: int | None = None,
               known_ids: set[str] | None = None, max_new: int | None = None, delay: float = 0.4,
               us_only: bool = False, **_) -> tuple[list[dict], int, list[str]]:
    """
    (new recent jobs, open jobs on the site, IDs of stored jobs listed again).

    Newest first. With an age limit, paging stops at the first job posted before it: from the list's date, or,
    when the list shows no dates (EY), from the date on the job's own page. Pages of stored jobs do not stop it
    then, so jobs left over by the max_new cap of an earlier run still come in.
    """
    known_ids = known_ids or set()
    cutoff_day = (datetime.now(timezone.utc) - timedelta(days=max_age_days)).date() if max_age_days else None
    host = host_of(slug)
    jobs: list[dict] = []
    seen: list[str] = []
    total = 0
    offset = 0
    full = False
    for index in range(MAX_PAGES):
        batch, count = list_page(session, slug, index, offset)
        if index == 0:
            total = count
        if not batch:
            break
        offset += len(batch)
        older = listed = listed_known = 0
        for j in batch:
            when = posted_at(j)
            if cutoff_day is not None and when is not None and when.date() < cutoff_day:
                older += 1
                continue
            if us_only and not in_us(j):
                continue
            listed += 1
            jid = job_id(j)
            if jid in known_ids:
                seen.append(jid)
                listed_known += 1
                continue
            if full:
                continue
            j["_host"] = host
            if j.get("_kind") == "html" and j.get("url"):  # classic sites: description (and date) on the job's page
                j.update(job_page(session, j["url"]))
                time.sleep(delay)
                when = posted_at(j)
                if cutoff_day is not None and when is not None and when.date() < cutoff_day:
                    older += 1
                    continue
            if j.get("_kind") == "api":  # newer sites: the list has no description, the job's page does (3 Dec)
                url = job_url(j)
                if url:
                    page = job_page(session, url)
                    if page.get("description"):
                        j["description"] = page["description"]
                    time.sleep(delay)
            jobs.append(j)
            full = max_new is not None and len(jobs) >= max_new
        if older:
            break  # newest first: the rest is older
        if cutoff_day is None and listed and listed_known == listed and index > 0:
            break  # no age limit: a page of stored jobs means the rest was stored before
        if full:
            break
        if total and offset >= total:
            break
        time.sleep(delay)
    return jobs, total, seen


def job_url(job: dict) -> str | None:
    if job.get("_kind") == "html":
        return clean_str(job.get("url"))
    host, jid = job.get("_host"), job_id(job)
    title = _first(job.get("unifiedUrlTitle")) or _first(job.get("urlTitle")) or "job"
    return f"https://{host}/job/{title}/{jid}-en_US" if host and jid else None


def _countries(job: dict) -> str | None:
    if job.get("_kind") == "api":
        return ", ".join(_api_countries(job)) or None
    from app.ingest.countries import ISO2

    code = clean_str(job.get("country_code"))
    return ISO2.get(code.upper()) if code else None  # "CA" -> "Canada" (a bare "CA" would read as California)


def norm_successfactors(job: dict, company: str, slug: str = "") -> dict:
    title = _first(job.get("unifiedStandardTitle")) if job.get("_kind") == "api" else clean_str(job.get("title"))
    url = job_url(job)
    loc = location(job)
    return {
        "source_job_id": job_id(job),
        "title": title,
        "company": company,
        "location_raw": loc,
        "countries_allowed": _countries(job),
        "timezones": None,
        "employment_type": None,
        "seniority": None,
        "salary_min": None,
        "salary_max": None,
        "currency": None,
        "salary_period": None,
        "workplace_type": "remote" if re.search(r"\bremote\b", f"{loc or ''} {title or ''}", re.I) else None,
        "tags": _first(job.get("custRMKMappingPicklist")),
        "description": clean_str(job.get("description")),
        "job_url": url,
        "apply_url": url,
        "posted_at": posted_at(job),
    }
