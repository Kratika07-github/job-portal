"""
SmartRecruiters companies, read from their public careers pages (no key, no API).

A board is one company, identified by its SmartRecruiters company identifier (slug), e.g. "ServiceNow".

Why not the Posting API (api.smartrecruiters.com)? Its robots.txt allows only LinkedInBot
("User-agent: *  Disallow: /"). The careers pages are allowed: careers.smartrecruiters.com and
jobs.smartrecruiters.com have no robots.txt (404). Every run checks that this is still so.

  company page  GET https://careers.smartrecruiters.com/{slug}
                -> jobs grouped by location: <section data-qty="5"> ... <a href="https://jobs.smartrecruiters.com/{slug}/{id}-...">
                   data-groups-pages="16" data-more="/{slug}/api/groups"  (the other group pages)
                   "Show more jobs": <a data-type="location" data-value="Amsterdam%2C%20NL" data-page="0"
                                        data-more="/{slug}/api/more">
  group pages   GET https://careers.smartrecruiters.com/{slug}/api/groups?page=N         (html fragment, ~12 KB)
  more jobs     GET https://careers.smartrecruiters.com/{slug}/api/more?type=location&value=...&page=N  (~1 KB)
  job page      GET https://jobs.smartrecruiters.com/{slug}/{id}-...
                -> schema.org microdata: datePosted, title, description, addressLocality/Region/Country, employmentType

The lists have no dates. So each run collects every job ID of the company, keeps the IDs not stored yet,
and opens their pages newest ID first (IDs grow over time). It stops when several jobs in a row are older
than the age limit, or at max_new. Jobs already stored get no request at all.
"""

from __future__ import annotations

import re
import time
from datetime import datetime, timedelta, timezone

import requests

from app.ats.slugs import SUFFIXES
from app.ingest.connectors import clean_str, html_to_text, to_datetime

API = "https://api.smartrecruiters.com/v1/companies"  # not used: robots.txt allows only LinkedInBot
CAREERS = "https://careers.smartrecruiters.com"
JOBS = "https://jobs.smartrecruiters.com"
PAGE_SIZE = 100
MAX_PAGES = 30
MAX_GROUP_PAGES = 60  # group pages per company and run
MAX_MORE_PAGES = 40  # "show more" pages per group
OLD_IN_A_ROW = 8  # this many older jobs in a row (newest ID first) ends a company
TIMEOUT = (10, 30)
BROWSER_ACCEPT = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
MAX_WAIT_SECONDS = 30
SECTION_ORDER = ("companyDescription", "jobDescription", "qualifications", "additionalInformation")


class CompanyNotFound(RuntimeError):
    """No such SmartRecruiters company (HTTP 404)."""


class RobotsDisallowed(RuntimeError):
    """robots.txt of the careers sites does not allow the pages we read (the run skips SmartRecruiters)."""


def _request(session: requests.Session, url: str, params: dict | None = None, retries: int = 3,
             headers: dict | None = None):
    for attempt in range(1, retries + 1):
        try:
            resp = session.get(url, params=params, timeout=TIMEOUT, headers=headers)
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


def check_robots(session: requests.Session, slug: str = "x") -> None:
    """Raise RobotsDisallowed if robots.txt no longer allows the careers pages we read."""
    from app.ingest.robots import DEFAULT

    for url in (f"{CAREERS}/{slug}", f"{CAREERS}/{slug}/api/groups?page=1", f"{CAREERS}/{slug}/api/more?page=1",
                f"{JOBS}/{slug}/1-x"):
        rules = DEFAULT.rules(session, url.split("/")[2])
        if rules.state == "no answer":
            raise RobotsDisallowed(f"smartrecruiters: robots.txt of {url.split('/')[2]} did not answer")
        if not rules.allows(url):
            raise RobotsDisallowed(f"smartrecruiters: robots.txt does not allow {url}")


_SECTION_SPLIT = re.compile(r"<section\b", re.I)
_QTY = re.compile(r'data-qty="(\d+)"', re.I)
_GROUP_PAGES = re.compile(r'data-groups-pages="(\d+)"', re.I)
_GROUPS_MORE = re.compile(r'data-groups-pages="\d+"[^>]*data-more="([^"]+)"|data-more="([^"]+/api/groups)"', re.I)
_A_TAG = re.compile(r"<a\b([^>]*)>", re.I)
_ATTR = re.compile(r'([\w-]+)="([^"]*)"')


def _job_ids(fragment: str, slug: str) -> dict[str, str]:
    """{job id: job page url} for the job links in an html fragment."""
    out: dict[str, str] = {}
    for m in re.finditer(r'https://jobs\.smartrecruiters\.com/([^/"\'<>\s]+)/(\d{6,})(-[^"\'<>\s?#]*)?', fragment):
        if m.group(1).lower() == slug.lower() and m.group(2) not in out:
            out[m.group(2)] = m.group(0)
    return out


def _more_links(fragment: str) -> list[dict]:
    links = []
    for attrs in _A_TAG.findall(fragment):
        a = dict(_ATTR.findall(attrs))
        if "js-more" in a.get("class", "") and a.get("data-more") and a.get("data-type"):
            links.append(a)
    return links


def parse_listing(page_html: str, slug: str) -> tuple[dict[str, str], list[dict], int]:
    """From a company page or a group page: (job links, "show more" links still needed, jobs the groups say they hold)."""
    jobs = _job_ids(page_html, slug)
    more: list[dict] = []
    expected = 0
    chunks = _SECTION_SPLIT.split(page_html)
    for chunk in chunks[1:]:
        q = _QTY.search(chunk[:400])
        qty = int(q.group(1)) if q else 0
        expected += qty
        shown = len(_job_ids(chunk, slug))
        links = _more_links(chunk)
        if links and (not qty or shown < qty):
            more.extend({**l, "_qty": qty, "_shown": shown} for l in links[:1])
    if len(chunks) <= 1:  # not grouped: any "more" link on the page
        more.extend(_more_links(page_html))
    return jobs, more, expected


def _get_html(session: requests.Session, url: str, xhr: bool = False) -> requests.Response | None:
    headers = {"Accept": BROWSER_ACCEPT}
    if xhr:
        headers["X-Requested-With"] = "XMLHttpRequest"
    return _request(session, url, retries=3, headers=headers)


_LIST_MORE = re.compile(r'<ul\b(?=[^>]*js-openings-load)(?=[^>]*data-more="(?P<more>[^"]+)")(?:(?=[^>]*data-page="(?P<page>\d+)"))?[^>]*>', re.I)
_NEXT_PAGE = re.compile(r'href="\?search=&(?:amp;)?page=\d+"[^>]*>\s*Next page', re.I)


def _page_through(session: requests.Session, jobs: dict[str, str], slug: str, start: int, url_of, delay: float,
                  xhr: bool = True) -> None:
    """Read pages start, start+1, ... until one brings no new job."""
    for n in range(start, start + MAX_PAGES * 4):
        time.sleep(delay)
        r = _get_html(session, url_of(n), xhr=xhr)
        if r is None or r.status_code != 200:
            return
        new = {k: v for k, v in _job_ids(r.text or "", slug).items() if k not in jobs}
        if not new:
            return
        jobs.update(new)


def list_jobs(session: requests.Session, slug: str, delay: float = 0.3) -> tuple[dict[str, str], int]:
    """Every open job of the company: ({job id: job page url}, jobs the page says it has)."""
    resp = _get_html(session, f"{CAREERS}/{slug}")
    if resp is None:
        raise RuntimeError(f"smartrecruiters/{slug}: network error")
    if resp.status_code in (404, 410):
        raise CompanyNotFound(f"smartrecruiters/{slug}: no careers page")
    if resp.status_code != 200:
        raise RuntimeError(f"smartrecruiters/{slug}: careers page answered {resp.status_code}")
    page = resp.text or ""
    jobs, more, expected = parse_listing(page, slug)
    gp = _GROUP_PAGES.search(page)
    gm = _GROUPS_MORE.search(page)
    groups_url = (gm.group(1) or gm.group(2)) if gm else f"/{slug}/api/groups"
    for n in range(1, min(int(gp.group(1)) if gp else 1, MAX_GROUP_PAGES)):
        time.sleep(delay)
        r = _get_html(session, f"{CAREERS}{groups_url}?page={n}", xhr=True)
        if r is None or r.status_code != 200:
            break
        j, m, e = parse_listing(r.text or "", slug)
        jobs.update(j)
        more.extend(m)
        expected += e
    if not gp:  # not grouped (one list, e.g. AristaNetworks): <ul data-page="0" data-more="/{slug}/api/more" class="js-openings-load">
        lm = _LIST_MORE.search(page)
        if lm:
            _page_through(session, jobs, slug, int(lm.group("page") or 0) + 1,
                          lambda n: f"{CAREERS}{lm.group('more')}?page={n}", delay)
        if _NEXT_PAGE.search(page):  # no-JavaScript paging, in case the "more" answers stopped early
            _page_through(session, jobs, slug, 1, lambda n: f"{CAREERS}/{slug}?search=&page={n}", delay, xhr=False)
    for link in more:  # "Show more jobs" of one group, page by page
        start = int(link.get("data-page") or 0) + 1
        got = link.get("_shown", 0)
        for n in range(start, start + MAX_MORE_PAGES):
            time.sleep(delay)
            url = f"{CAREERS}{link['data-more']}?type={link['data-type']}&value={link.get('data-value', '')}&page={n}"
            r = _get_html(session, url, xhr=True)
            if r is None or r.status_code != 200:
                break
            j = _job_ids(r.text or "", slug)
            new = {k: v for k, v in j.items() if k not in jobs}
            jobs.update(new)
            got += len(j)
            if not new or (link.get("_qty") and got >= link["_qty"]):
                break
    return jobs, expected


_META = r'itemprop="{}"[^>]*?content="([^"]*)"'
_DATE = re.compile(_META.format("datePosted"), re.I)
_PLACE = {k: re.compile(_META.format(k), re.I) for k in ("addressLocality", "addressRegion", "addressCountry")}
_EMPLOYMENT = re.compile(_META.format("employmentType"), re.I)
_TITLE = re.compile(r'<h1[^>]*itemprop="title"[^>]*>(.*?)</h1>|<meta property="og:title" content="([^"]*)"', re.I | re.S)
_DESC_START = re.compile(r'itemprop="description"[^>]*>', re.I)
_DESC_END = re.compile(r'(<footer|id="st-apply"|class="[^"]*job-sections-footer|<aside|data-test="footer"|itemprop="hiringOrganization")', re.I)
_REMOTE = re.compile(r'(?:workplace|location)[^<]{0,80}\bremote\b|"remote"\s*:\s*true', re.I)


def _unescape(text: str | None) -> str | None:
    import html as html_lib

    t = clean_str(re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", text or ""))))
    return t or None


def job_page(session: requests.Session, url: str) -> dict:
    """Title, date, place, type and description from a job's page (schema.org microdata)."""
    resp = _get_html(session, url)
    if resp is None or resp.status_code != 200:
        return {}
    t = resp.text or ""
    out: dict = {"_page": url}
    m = _DATE.search(t)
    if m:
        out["posted"] = m.group(1)
    m = _TITLE.search(t)
    if m:
        out["title"] = _unescape(m.group(1) or m.group(2))
    place = {k: (_unescape(r.search(t).group(1)) if r.search(t) else None) for k, r in _PLACE.items()}
    out["city"], out["region"], out["country"] = place["addressLocality"], place["addressRegion"], place["addressCountry"]
    m = _EMPLOYMENT.search(t)
    if m:
        out["employment_type"] = _unescape(m.group(1))
    m = _DESC_START.search(t)
    if m:
        body = t[m.end(): m.end() + 80000]
        end = _DESC_END.search(body)
        out["description"] = html_to_text(body[: end.start()] if end else body)
    if _REMOTE.search(t):
        out["remote"] = True
    return out


def probe_company(session: requests.Session, company: str) -> tuple[int, str | None] | None:
    """(open jobs on the careers page, company name on the page) or None when the request fails.
    No careers page (404) answers 0, so only a positive count proves a live board."""
    resp = _get_html(session, f"{CAREERS}/{company}")
    if resp is None:
        return None
    if resp.status_code in (404, 410):
        return 0, None
    if resp.status_code != 200:
        return None
    page = resp.text or ""
    jobs, _, expected = parse_listing(page, company)
    m = re.search(r'<meta property="og:site_name" content="([^"]*)"|<title>\s*([^<|]+?)\s*(?:\||</title>)', page, re.I)
    name = _unescape((m.group(1) or m.group(2))) if m else None
    gp = _GROUP_PAGES.search(page)
    count = max(len(jobs), expected) if not gp or int(gp.group(1)) <= 1 else max(len(jobs), expected, 1)
    return count, name


def _domain(website: str | None) -> str | None:
    host = re.sub(r"^https?://", "", website or "").split("/")[0].lower()
    host = host[4:] if host.startswith("www.") else host
    return host.split(".")[0].replace("-", "") or None


def id_candidates(name: str, website: str | None) -> list[str]:
    """'Bosch Group' -> ['BoschGroup', 'boschgroup', 'Bosch', 'bosch', ...] plus the website domain."""
    words = re.findall(r"[A-Za-z0-9]+", name)
    core = [w for w in words if w.lower() not in SUFFIXES] or words
    out: list[str] = []
    for ws in (words, core):
        joined = "".join(w[:1].upper() + w[1:] for w in ws)
        out += [joined, joined.lower()]
    dom = _domain(website)
    if dom:
        out.append(dom)
    seen, result = set(), []
    for c in out:
        if len(c) >= 3 and c not in seen:
            seen.add(c)
            result.append(c)
    return result


def released(posting: dict) -> datetime | None:
    if posting.get("_kind") == "page":
        return to_datetime(posting.get("posted"))
    return to_datetime(posting.get("releasedDate"))


def fetch_company(session: requests.Session, company: str, max_age_days: int | None = None,
                  known_ids: set[str] | None = None, max_new: int | None = None,
                  with_details: bool = True, delay: float = 0.3) -> tuple[list[dict], int, list[str]]:
    """
    New postings of one company from its careers pages.
    Returns (new jobs with their page data, open jobs, IDs of stored jobs listed again).
    """
    check_robots(session, company)
    known_ids = known_ids or set()
    cutoff_day = (datetime.now(timezone.utc) - timedelta(days=max_age_days)).date() if max_age_days else None
    listed, expected = list_jobs(session, company, delay=delay)
    seen = [jid for jid in listed if jid in known_ids]
    fresh = sorted((jid for jid in listed if jid not in known_ids), key=int, reverse=True)
    jobs: list[dict] = []
    old_in_a_row = 0
    for jid in fresh:  # newest ID first: their pages give the date
        if max_new is not None and len(jobs) >= max_new:
            break
        job = {"_kind": "page", "id": jid, "url": listed[jid]}
        if with_details:
            time.sleep(delay)
            job.update(job_page(session, listed[jid]))
        when = released(job)
        if cutoff_day is not None and when is not None and when.date() < cutoff_day:
            old_in_a_row += 1
            if old_in_a_row >= OLD_IN_A_ROW:
                break
            continue
        old_in_a_row = 0
        jobs.append(job)
    return jobs, max(len(listed), expected), seen


def _label(value) -> str | None:
    return clean_str(value.get("label")) if isinstance(value, dict) else clean_str(value)


def _description(detail: dict) -> str | None:
    sections = ((detail.get("jobAd") or {}).get("sections") or {}) if isinstance(detail, dict) else {}
    parts = []
    for key in SECTION_ORDER:
        sec = sections.get(key)
        if isinstance(sec, dict) and sec.get("text"):
            title = clean_str(sec.get("title"))
            text = html_to_text(sec.get("text"))
            if text:
                parts.append(f"{title}\n{text}" if title else text)
    return "\n\n".join(parts) or None


def norm_page(job: dict, company: str, slug: str = "") -> dict:
    from app.ingest.countries import ISO2

    country = clean_str(job.get("country"))
    if country and len(country) == 2 and country.isalpha():
        country = ISO2.get(country.upper(), country)
    location = ", ".join(x for x in (clean_str(job.get("city")), clean_str(job.get("region")), country) if x) or None
    url = clean_str(job.get("url")) or (f"{JOBS}/{slug}/{job.get('id')}" if slug else None)
    return {
        "source_job_id": clean_str(job.get("id")),
        "title": clean_str(job.get("title")),
        "company": company,
        "location_raw": location,
        "countries_allowed": country,
        "timezones": None,
        "employment_type": clean_str(job.get("employment_type")),
        "seniority": None,
        "salary_min": None,
        "salary_max": None,
        "currency": None,
        "salary_period": None,
        "workplace_type": "remote" if job.get("remote") else None,
        "tags": None,
        "description": clean_str(job.get("description")),
        "job_url": url,
        "apply_url": url,
        "posted_at": released(job),
    }


def norm_smartrecruiters(job: dict, company: str, slug: str = "") -> dict:
    if job.get("_kind") == "page":
        return norm_page(job, company, slug)
    d = job.get("_detail") if isinstance(job.get("_detail"), dict) else {}
    loc = job.get("location") if isinstance(job.get("location"), dict) else {}
    location = clean_str(loc.get("fullLocation")) or ", ".join(
        x for x in (clean_str(loc.get("city")), clean_str(loc.get("region")), clean_str(loc.get("country"))) if x
    ) or None
    workplace = "remote" if loc.get("remote") else ("hybrid" if loc.get("hybrid") else None)
    if workplace is None and (loc.get("remote") is False and loc.get("hybrid") is False):
        workplace = "onsite"
    pid = clean_str(job.get("id"))
    url = clean_str(d.get("postingUrl")) or (f"https://jobs.smartrecruiters.com/{slug}/{pid}" if slug and pid else None)
    return {
        "source_job_id": pid,
        "title": clean_str(job.get("name")),
        "company": clean_str((job.get("company") or {}).get("name")) or company,
        "location_raw": location,
        "countries_allowed": None,
        "timezones": None,
        "employment_type": _label(job.get("typeOfEmployment")),
        "seniority": _label(job.get("experienceLevel")),
        "salary_min": None,
        "salary_max": None,
        "currency": None,
        "salary_period": None,
        "workplace_type": workplace,
        "tags": ", ".join(x for x in (_label(job.get("function")), _label(job.get("department"))) if x) or None,
        "description": _description(d),
        "job_url": url,
        "apply_url": clean_str(d.get("applyUrl")) or url,
        "posted_at": released(job),
    }
