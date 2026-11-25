"""
Find out where each target company posts its jobs, by reading its own careers pages.

For every target without a good board it opens the careers page from the target list (career_url),
the website and the usual careers paths (/careers, /jobs, plus careers links found on the home page),
and looks for links to known job systems (Workday, Greenhouse, Oracle, iCIMS, ...).

  python -m app.targets.ats_detect --dry-run        # detect and print, change nothing
  python -m app.targets.ats_detect                  # detect, save the result per target, register boards
  python -m app.targets.ats_detect --all            # also re-check targets that already have a board
  python -m app.targets.ats_detect --name "Capital One"   # only targets whose name contains this
  python -m app.targets.ats_detect --system phenom --all   # re-check only targets an earlier run put on Phenom
  python -m app.targets.ats_detect --from-saved     # no page reads: register what an earlier run saved
                                                    # (after a new connector, e.g. Oracle)

What happens with a detected system:
  workday, greenhouse, lever, ashby, smartrecruiters, recruitee, oracle, eightfold, jibe, phenom, successfactors,
  paylocity, haley, personio, teamtailor, breezy, bamboohr, rippling -> checked (1 request) and registered
      as a verified board, so the next fetch brings its jobs
  workable -> nothing to register: Workable jobs already come from the jobs.workable.com search
  icims, taleo, avature, ... -> saved on the target (career_ats) and counted,
      to decide which connector to build next
  jsonld -> the careers page itself lists jobs in schema.org JobPosting data (readable later)

When the pages show nothing we can fetch, the company's domain name and full name are tried as a Workday tenant
and an Eightfold site ("found by name"); a board is only registered when it lists open jobs.

Pages are read once, without JavaScript: careers pages that build their links in the browser show
nothing here ("not found").
"""

from __future__ import annotations

import argparse
import os
import re
import threading
import time
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse

import requests

PAGE_TIMEOUT = (8, 15)
MAX_PAGES = 8
MAX_BYTES = 3_000_000
BROWSER_ACCEPT = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"

# system -> patterns; group(s) give the board reference where we can fetch it
PATTERNS: list[tuple[str, re.Pattern]] = [
    ("workday", re.compile(r"(?<![a-z0-9-])([a-z0-9][a-z0-9-]{0,62})\.(wd\d{1,3})\.myworkdayjobs\.com/(?:[a-z]{2}[-_][A-Za-z]{2}/)?([A-Za-z0-9_-]{1,100})", re.I)),
    ("greenhouse", re.compile(r"(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/(?:embed/job_board(?:/js)?\?for=)?([A-Za-z0-9_-]{1,100})", re.I)),
    ("greenhouse", re.compile(r"boards-api\.greenhouse\.io/v1/boards/([A-Za-z0-9_-]{1,100})", re.I)),
    ("lever", re.compile(r"jobs\.(?:eu\.)?lever\.co/([A-Za-z0-9_.-]{1,100})", re.I)),
    ("ashby", re.compile(r"jobs\.ashbyhq\.com/([A-Za-z0-9_.%-]{1,100})", re.I)),
    ("smartrecruiters", re.compile(r"(?:jobs|careers)\.smartrecruiters\.com/([A-Za-z0-9_-]{1,100})", re.I)),
    ("recruitee", re.compile(r"(?<![a-z0-9-])([a-z0-9][a-z0-9-]{1,62})\.recruitee\.com", re.I)),
    ("workable", re.compile(r"apply\.workable\.com/([A-Za-z0-9_-]{1,100})", re.I)),
    ("oracle", re.compile(r"(?<![a-z0-9-])([a-z0-9-]{1,63}\.fa(?:\.[a-z0-9-]{1,63})?\.oraclecloud\.com)/hcmUI/CandidateExperience/[A-Za-z_-]+/sites/([A-Za-z0-9_]+)", re.I)),
    ("oracle", re.compile(r"(?<![a-z0-9-])([a-z0-9-]{1,63}\.fa(?:\.[a-z0-9-]{1,63})?\.oraclecloud\.com)/hcmUI/CandidateExperience", re.I)),
    ("taleo", re.compile(r"(?<![a-z0-9-])([a-z0-9-]{1,63})\.taleo\.net", re.I)),
    ("icims", re.compile(r"(?<![a-z0-9-])([a-z0-9-]{1,63})\.icims\.com", re.I)),
    ("successfactors", re.compile(r"(career\d*\.successfactors\.(?:com|eu)|jobs\.sap\.com|[a-z0-9-]{1,63}\.jobs2web\.com|rmkcdn\.successfactors\.com)", re.I)),
    ("jobvite", re.compile(r"jobs\.jobvite\.com/([A-Za-z0-9_-]{1,100})", re.I)),
    ("bamboohr", re.compile(r"(?<![a-z0-9-])([a-z0-9-]{1,63})\.bamboohr\.com/(?:careers|jobs)", re.I)),
    ("breezy", re.compile(r"(?<![a-z0-9-])([a-z0-9-]{1,63})\.breezy\.hr", re.I)),
    ("jazzhr", re.compile(r"(?<![a-z0-9-])([a-z0-9-]{1,63})\.applytojob\.com", re.I)),
    ("paylocity", re.compile(r"(?<![a-z0-9-])(\d*recruiting\.paylocity\.com)/Recruiting/Jobs/All/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", re.I)),
    ("paylocity", re.compile(r"recruiting\.paylocity\.com", re.I)),
    # Haley Marketing job boards (jobs.akraya.com/index.smpl?arg=jb_search, /rss/rss.smpl, cdn.haleymarketing.com)
    ("haley", re.compile(r"(?:https?:)?//([a-z0-9][a-z0-9.-]{0,200}\.[a-z]{2,})/(?:index\.smpl\?arg=jb_|rss/rss\.smpl)", re.I)),
    ("haley", re.compile(r"(index\.smpl\?arg=jb_|rss/rss\.smpl|cdn\.haleymarketing\.com)", re.I)),
    ("adp", re.compile(r"(workforcenow\.adp\.com|myjobs\.adp\.com|recruiting\.adp\.com)", re.I)),
    ("ukg", re.compile(r"(recruiting\d*\.ultipro\.com|\.ukg\.net)", re.I)),
    ("dayforce", re.compile(r"jobs\.dayforcehcm\.com", re.I)),
    ("eightfold", re.compile(r"(?<![a-z0-9-])([a-z0-9-]{1,63})\.eightfold\.ai", re.I)),
    ("avature", re.compile(r"(?<![a-z0-9-])([a-z0-9-]{1,63})\.avature\.net", re.I)),
    # a Phenom careers site is "careers.x.com/us/en" or "jobs.x.com/us/en" (checked with the job API before it is used)
    ("phenom", re.compile(r"https?://((?:careers|jobs)\.[a-z0-9-]{1,63}(?:\.[a-z0-9-]{1,63}){1,3})/[a-z]{2}/[a-z]{2}(?:[/?\"']|$)", re.I)),
    ("phenom", re.compile(r"(cdn\.phenompeople\.com|phenom-feeds)", re.I)),
    # Radancy (TalentBrew): the board is the careers site the page is on (see board_ref)
    ("radancy", re.compile(r"(tbcdn\.talentbrew\.com|talentbrew\.com|radancy)", re.I)),
    # staffing systems (ref = what a connector would need, when the page shows it)
    ("jobdiva", re.compile(r"jobdiva\.com/(?:portal/)?(?:[A-Za-z/]*\.jsp)?\?a=([A-Za-z0-9]{6,})", re.I)),
    ("jobdiva", re.compile(r"jobdiva\.com", re.I)),
    ("bullhorn", re.compile(r"public-rest\d*\.bullhornstaffing\.com(?::\d+)?/rest-services/([A-Za-z0-9]{3,})", re.I)),
    ("bullhorn", re.compile(r"corpToken[\"'\s:=]+[\"']?([A-Za-z0-9]{3,})", re.I)),
    ("bullhorn", re.compile(r"(bullhornstaffing\.com|bullhornreach\.com|bullhorn-oscp)", re.I)),
    ("ceipal", re.compile(r"ceipal\.com", re.I)),
    ("pcrecruiter", re.compile(r"pcrecruiter\.net", re.I)),
    ("avionte", re.compile(r"(myavionte\.com|avionte\.com/|avionteboldjobs)", re.I)),
    ("jobadder", re.compile(r"jobadder\.com", re.I)),
    ("crelate", re.compile(r"crelate\.com", re.I)),
    ("vincere", re.compile(r"vincere\.io", re.I)),
    ("zoho", re.compile(r"zohorecruit\.(?:com|in|eu)", re.I)),
    ("loxo", re.compile(r"app\.loxo\.co", re.I)),
    ("manatal", re.compile(r"careers-page\.com", re.I)),
    ("recruiterflow", re.compile(r"recruiterflow\.com", re.I)),
    ("trackerrms", re.compile(r"(tracker-rms\.com|trackerrms)", re.I)),
    ("catsone", re.compile(r"catsone\.com", re.I)),
    ("hirebridge", re.compile(r"hirebridge\.com", re.I)),
    ("applicantpro", re.compile(r"applicantpro\.com", re.I)),
    ("paycor", re.compile(r"recruitingbypaycor\.com", re.I)),
    ("isolved", re.compile(r"isolvedhire\.com", re.I)),
    ("pinpoint", re.compile(r"(?<![a-z0-9-])([a-z0-9-]{1,63})\.pinpointhq\.com", re.I)),
    ("teamtailor", re.compile(r"(?<![a-z0-9-])([a-z0-9-]{1,63})\.teamtailor\.com", re.I)),
    # a Teamtailor career site on the company's own domain loads Teamtailor's assets: the page's host is the board
    ("teamtailor", re.compile(r"teamtailor-cdn\.com", re.I)),
    ("personio", re.compile(r"(?<![a-z0-9-])([a-z0-9-]{1,63})\.jobs\.personio\.(?:de|com)", re.I)),
    ("rippling", re.compile(r"ats\.rippling\.com/(?:[a-z]{2}-[A-Z]{2}/)?([A-Za-z0-9_-]{1,100})", re.I)),
]
JSONLD = re.compile(r'"@type"\s*:\s*"JobPosting"', re.I)
# systems we can fetch today (a board is registered for them)
FETCHABLE = ("workday", "greenhouse", "lever", "ashby", "smartrecruiters", "recruitee", "oracle", "eightfold", "jibe", "phenom",
             "successfactors", "radancy", "icims", "paylocity", "haley", "personio", "teamtailor",
             "breezy", "bamboohr", "rippling")  # icims: only when its page forwards to a Jibe careers site (registered as provider "jibe")
# names in the board slot that are not companies
BAD_REFS = {"vs-errors", "embed", "js", "api", "v1", "jobs", "careers", "search", "j", "wday", "en-us", "job", "apply", "static",
            "assets", "www", "app", "career"}
CAREER_LINK = re.compile(r"""href\s*=\s*["']([^"'#]*(?:career|jobs|join-us|joinus|work-with-us|opportunities|job-search|find-a-job|find-work|search-jobs|openings|job-seekers|jobseekers)[^"']*)["']""", re.I)
# staffing firms: their own staff's hiring pages, not the client jobs they recruit for
CORPORATE = re.compile(r"(internal|corporate|careers-at|career-at|join-our-team|join-the-team|work-at-|work-for-|life-at|our-people|employee)", re.I)
JOB_SEARCH = re.compile(r"(job-search|find-a-job|find-jobs|find-work|search-jobs|jobsearch|/jobs/?$|/jobs\?|job-board|openings|consultant|contractor|job-seekers|jobseekers)", re.I)
STAFFING_PATHS = ("/jobs", "/job-search", "/find-a-job", "/find-jobs", "/search-jobs", "/job-seekers", "/careers/job-search",
                  "/consultant-careers", "/open-positions", "/current-openings")


@dataclass
class Detection:
    system: str | None = None  # best system found
    ref: str | None = None  # board reference we can fetch (slug), when there is one
    page: str | None = None  # page where it was seen
    others: list[str] = field(default_factory=list)  # other systems seen
    jsonld: bool = False
    pages_read: int = 0
    error: str | None = None
    corporate: bool = False  # the system was seen on a staff-hiring page (staffing firms)
    guessed: bool = False  # not linked from a page: found by trying the company's name on the system


def _refs(system: str, m: re.Match) -> str | None:
    groups = [g for g in m.groups() if g]
    if not groups:
        return None
    if system == "workday":
        tenant, wd, site = m.group(1).lower(), m.group(2).lower(), m.group(3)
        if site.lower() in BAD_REFS:
            return None
        return f"{tenant}|{wd}|{site}"
    if system == "paylocity":
        return f"{groups[0]}|{groups[1]}".lower() if len(groups) == 2 else None
    if system == "haley":
        host = groups[0].lower()
        ok = re.fullmatch(r"[a-z0-9][a-z0-9.-]*\.[a-z]{2,}", host) and "haleymarketing" not in host and not host.endswith(".smpl")
        return host if ok else None
    if system == "oracle" and len(groups) == 2:
        return f"{groups[0].lower()}|{groups[1]}"
    ref = groups[0]
    if ref.lower() in BAD_REFS:
        return None
    return ref if system == "smartrecruiters" else ref.lower()


# a word that must be in the page for the system's patterns to match (skips the regex otherwise)
NEEDS = {"workday": "myworkdayjobs", "greenhouse": "greenhouse", "lever": "lever.co", "ashby": "ashbyhq",
         "smartrecruiters": "smartrecruiters", "recruitee": "recruitee", "workable": "workable", "oracle": "oraclecloud",
         "taleo": "taleo", "icims": "icims", "jobvite": "jobvite", "bamboohr": "bamboohr", "breezy": "breezy",
         "jazzhr": "applytojob", "eightfold": "eightfold", "avature": "avature", "pinpoint": "pinpointhq",
         "teamtailor": "teamtailor", "personio": "personio", "rippling": "rippling", "jobdiva": "jobdiva",
         "bullhorn": "bullhorn", "ceipal": "ceipal", "radancy": "talentbrew",
         # a "careers.x.com/us/en" link alone is not enough: the page must also load Phenom's code
         "phenom": "phenom"}


def find_systems(text: str) -> list[tuple[str, str | None]]:
    """[(system, board ref or None)] in order of first appearance, best ref per system."""
    found: dict[str, tuple[int, str | None]] = {}
    lowered = text.lower()
    for system, pattern in PATTERNS:
        need = NEEDS.get(system)
        if need and need not in lowered and not (system == "bullhorn" and "corptoken" in lowered):
            continue
        for m in pattern.finditer(text):
            ref = _refs(system, m)
            pos, old = found.get(system, (m.start(), None))
            if system not in found or (old is None and ref):
                found[system] = (min(pos, m.start()), ref or old)
            if ref:
                break
    return [(s, r) for s, (_, r) in sorted(found.items(), key=lambda x: x[1][0])]


def _site(url: str | None) -> str | None:
    if not url:
        return None
    url = url.strip()
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    p = urlparse(url)
    return f"{p.scheme}://{p.netloc}" if p.netloc else None


def candidate_pages(career_url: str | None, website: str | None, staffing: bool = False) -> list[str]:
    pages: list[str] = []
    for u in (career_url,):
        if u and u.strip():
            pages.append(u.strip() if re.match(r"^https?://", u.strip(), re.I) else "https://" + u.strip())
    site = _site(website)
    if site:
        if staffing:  # job-search pages first: that is where the client jobs are
            pages += [site, *(f"{site}{p}" for p in STAFFING_PATHS), f"{site}/careers"]
        else:
            pages += [site, f"{site}/careers", f"{site}/jobs"]
        base = urlparse(site).netloc.lower().removeprefix("www.")
        pages += [f"https://careers.{base}", f"https://jobs.{base}"]  # careers sites often live on a subdomain
    seen, out = set(), []
    for p in pages:
        key = p.rstrip("/").lower()
        if key not in seen:
            seen.add(key)
            out.append(p)
    return out


# sites that are never a company's own careers site
NOT_CAREERS = ("linkedin.", "indeed.", "glassdoor.", "facebook.", "twitter.", "x.com", "instagram.", "youtube.",
               "ziprecruiter.", "monster.", "dice.", "google.", "apple.com/app", "builtin.")


def _careers_site(host: str) -> bool:
    """A careers site on another domain: careers.x.com, jobs.x.com, x-careers.com, xjobs.com ..."""
    host = host.lower()
    if not host or any(n in host for n in NOT_CAREERS):
        return False
    first = host.split(".")[0]
    return first in ("careers", "jobs", "career", "join", "work") or "career" in host or "jobs" in first


PAGE_DEADLINE = 25  # seconds for one page, however slowly the server sends it
COMPANY_DEADLINE = 120  # seconds for all pages of one company


def _get(session: requests.Session, url: str) -> requests.Response | None:
    """One page, at most MAX_BYTES and PAGE_DEADLINE seconds (a server that trickles data cannot hold us)."""
    start = time.monotonic()
    try:
        resp = session.get(url, timeout=PAGE_TIMEOUT, allow_redirects=True, stream=True,
                           headers={"Accept": BROWSER_ACCEPT})
        body = bytearray()
        try:
            for chunk in resp.iter_content(chunk_size=65536):
                body.extend(chunk)
                if len(body) >= MAX_BYTES or time.monotonic() - start > PAGE_DEADLINE:
                    break
        finally:
            resp.close()
        resp._content = bytes(body)  # noqa: SLF001 (what was read in time)
        return resp
    except (requests.RequestException, OSError):
        return None


def detect(session: requests.Session, career_url: str | None, website: str | None, staffing: bool = False) -> Detection:
    """
    staffing: the company is a staffing firm. Its job-search pages are read first and systems seen only on
    its own staff-hiring pages ("corporate/internal careers") count last.
    """
    result = Detection()
    queue = candidate_pages(career_url, website, staffing)
    home = _site(website)
    visited: set[str] = set()
    best: list[tuple[str, str | None, str]] = []
    limit = MAX_PAGES + 6 if staffing else MAX_PAGES
    requests_made = 0  # pages that do not exist (404) do not count toward the limit, but toward this cap
    started = time.monotonic()
    answered = 0
    while queue and result.pages_read < limit and requests_made < limit + 12:
        if time.monotonic() - started > COMPANY_DEADLINE:
            result.error = result.error or "too slow (gave up)"
            break
        url = queue.pop(0)
        if url.rstrip("/").lower() in visited:
            continue
        visited.add(url.rstrip("/").lower())
        resp = _get(session, url)
        requests_made += 1
        if resp is not None and resp.status_code in (404, 410):
            continue
        result.pages_read += 1
        if resp is None:
            result.error = result.error or "page did not answer"
            continue
        if resp.status_code in (401, 403, 429, 503):
            result.error = result.error or f"blocked ({resp.status_code})"
            continue
        if resp.status_code >= 400:
            continue
        answered += 1
        try:
            text = resp.text or ""
        except Exception:
            text = ""
        haystack = " ".join([*(r.url for r in resp.history), resp.url, text])
        hits = find_systems(haystack)
        for system, ref in hits:
            best.append((system, ref, resp.url))
        if JSONLD.search(text):
            result.jsonld = True
            result.page = result.page or resp.url
        if any(s in FETCHABLE and s != "phenom" and r and not (staffing and CORPORATE.search(u)) for s, r, u in best):
            break  # (a "careers.x.com/us/en" link is only a Phenom guess: keep looking)
        # careers links on the home page or a careers page (same site or a careers subdomain), one hop
        if home and url.rstrip("/").lower() == home.lower():
            links = []
            for href in CAREER_LINK.findall(text)[:30]:
                link = urljoin(resp.url, href)
                host = urlparse(link).netloc.lower()
                base = urlparse(home).netloc.lower().removeprefix("www.")
                if link.rstrip("/").lower() in visited or link in links:
                    continue
                if host.endswith(base):
                    links.append(link)
                elif _careers_site(host) and sum(not urlparse(x).netloc.lower().endswith(base) for x in links) < 3:
                    links.append(link)  # e.g. walmart.com -> careers.walmart.com, spectrum.com -> jobs.spectrum.com
            if staffing:  # job-search links next, staff-hiring links last
                front = [u for u in links if not CORPORATE.search(u)]
                front.sort(key=lambda u: not JOB_SEARCH.search(u))
                back = [u for u in links if CORPORATE.search(u)]
                queue[:] = [*front[:8], *(u for u in queue if u not in front), *(u for u in back[:2] if u not in queue)]
            else:
                for link in reversed(links[:8]):
                    if link not in queue:
                        queue.insert(0, link)
    if answered and result.error == "page did not answer":
        result.error = None  # only a guessed page (careers./jobs. subdomain) did not answer
    if best:
        # prefer a system we can fetch, with a board reference (staffing firms: not on a staff-hiring page)
        # a Phenom site in front of Workday/Oracle shows the same jobs: the system behind it wins
        best.sort(key=lambda b: (staffing and bool(CORPORATE.search(b[2])), b[0] not in FETCHABLE, b[1] is None,
                                 b[0] == "phenom"))
        result.system, result.ref, result.page = best[0]
        result.corporate = bool(staffing and CORPORATE.search(result.page or ""))
        result.others = sorted({s for s, _, _ in best if s != result.system})
    elif result.jsonld:
        result.system = "jsonld"
    return result


def board_ref(system: str, ref: str | None, website: str | None, page: str | None = None) -> str | None:
    """
    The board slug for a detected reference (Eightfold also needs the company's web domain;
    a SuccessFactors board is the careers site the system was seen on, e.g. careers.wipro.com).
    """
    if system == "teamtailor":  # "acme" -> "acme.teamtailor.com"; no ref: the career site is the page's own host
        from app.ats import teamtailor

        if ref:
            return teamtailor.board_slug(ref)
        host = urlparse(page if page and "://" in page else f"https://{page or ''}").netloc.lower()
        return host if host and "teamtailor" not in host else None
    if system == "haley" and not ref:  # the job board itself (relative links): its host is the board
        host = urlparse(page if page and "://" in page else f"https://{page or ''}").netloc.lower()
        return host if host and "haleymarketing" not in host else None
    if system in ("successfactors", "radancy"):
        host = urlparse(page if page and "://" in page else f"https://{page or ''}").netloc.lower()
        if not host or "successfactors" in host or "jobs2web" in host or "talentbrew" in host:
            return None
        return host
    if not ref:
        return None
    if system == "eightfold" and "|" not in ref:
        site = _site(website)
        domain = urlparse(site).netloc.lower().removeprefix("www.") if site else None
        return f"{ref}|{domain}" if domain else None
    return ref


WORKDAY_PODS = ("wd1", "wd3", "wd5", "wd12", "wd10", "wd103")
WORKDAY_SITE_NAMES = ("External", "Careers", "{T}Careers", "{T}_Careers", "{T}", "ExternalCareers", "External_Careers",
                      "{T}ExternalCareerSite", "{T}_External", "{T}External", "SearchJobs", "Search", "jobs", "careers")
WORKDAY_SKIP_SITES = ("intern", "campus", "student", "internal", "employee", "contractor", "test")
GUESS_TIMEOUT = (6, 15)


def _workday_post(session: requests.Session, tenant: str, pod: str, site: str) -> requests.Response | None:
    url = f"https://{tenant}.{pod}.myworkdayjobs.com/wday/cxs/{tenant}/{site}/jobs"
    try:
        return session.post(url, json={"appliedFacets": {}, "limit": 1, "offset": 0, "searchText": ""},
                            timeout=GUESS_TIMEOUT)
    except (requests.RequestException, OSError):
        return None


def workday_tenant_pods(session: requests.Session, tenant: str) -> list[str]:
    """
    The Workday pods (wd1, wd5, ...) where this tenant answers. One request per pod:
    a real tenant answers an unknown careers site with 404 "not found: Job_Posting_Site_ID",
    an unknown tenant with 422.
    """
    pods = []
    for pod in WORKDAY_PODS:
        resp = _workday_post(session, tenant, pod, "zz-no-such-site")
        if resp is not None and resp.status_code == 404 and "Job_Posting_Site_ID" in (resp.text or ""):
            pods.append(pod)
        time.sleep(0.2)
    return pods


def guess_workday(session: requests.Session, name: str, website: str | None) -> tuple[str, int] | None:
    """
    Try the company's web-domain name and full name as a Workday tenant ("caterpillar", "charlesschwab"),
    then the usual careers-site names on it. Returns ("tenant|wdN|site", open jobs) for the biggest site.
    Short names (under 4 letters) are not tried: too many companies share them.
    """
    from app.targets.keys import compact, domain_key

    tenants = []
    for t in (domain_key(website), compact(name)):
        if t and len(t) >= 4 and t not in tenants:
            tenants.append(t)
    best: tuple[int, str] | None = None
    for tenant, pod in ((t, p) for t in tenants for p in workday_tenant_pods(session, t)):
        tried = set()
        cap = tenant.capitalize()
        for pattern in WORKDAY_SITE_NAMES:
            for site in dict.fromkeys((pattern.replace("{T}", cap), pattern.replace("{T}", tenant))):
                if site in tried:  # site names are case-sensitive
                    continue
                tried.add(site)
                resp = _workday_post(session, tenant, pod, site)
                time.sleep(0.2)
                if resp is None or resp.status_code != 200:
                    continue
                try:
                    total = int(resp.json().get("total") or 0)
                except (ValueError, AttributeError, TypeError):
                    continue
                if total and not any(w in site.lower() for w in WORKDAY_SKIP_SITES) and (best is None or total > best[0]):
                    best = (total, f"{tenant}|{pod}|{site}")
        if best:
            break
    return (best[1], best[0]) if best else None


def guess_eightfold(session: requests.Session, name: str, website: str | None) -> tuple[str, int] | None:
    """
    Try the company's own Eightfold site, "{name}.eightfold.ai", for its web domain (1-2 requests).
    The site must list jobs for that domain, so another company's site cannot match by accident.
    """
    from app.ats import eightfold
    from app.targets.keys import compact, domain_key

    site = _site(website)
    domain = urlparse(site).netloc.lower().removeprefix("www.") if site else None
    if not domain:
        return None
    hosts = []
    for h in (domain_key(website), compact(name)):
        if h and len(h) >= 3 and h not in hosts:
            hosts.append(h)
    for host in hosts:
        ref = f"{host}|{domain}"
        total = eightfold.site_total(session, ref)
        if total:
            return ref, total
    return None


def _check_board(session: requests.Session, system: str, ref: str) -> tuple[int, str | None] | None:
    """(open jobs, name the system reports) or None when the board does not answer."""
    from app.ats import eightfold, jibe, oracle, phenom, recruitee, smartrecruiters, workday
    from app.ats.providers import probe

    if system == "workday":
        total = workday.site_total(session, ref)
        return (total, None) if total is not None else None
    if system in ("greenhouse", "lever", "ashby"):
        r = probe(session, system, ref)
        return (r.job_count or 0, r.board_name) if r.found else None
    if system == "smartrecruiters":
        return smartrecruiters.probe_company(session, ref)
    if system == "recruitee":
        return recruitee.probe(session, ref)
    if system == "phenom":
        if "phenompeople" in ref or "." not in ref:
            return None
        total = phenom.site_total(session, ref)
        return (total, None) if total is not None else None
    if system == "radancy":
        from app.ats import radancy

        total = radancy.site_total(session, ref)
        return (total, None) if total is not None else None
    if system == "successfactors":
        from app.ats import successfactors

        total = successfactors.site_total(session, ref)
        return (total, None) if total is not None else None
    if system == "paylocity":
        from app.ats import paylocity

        total = paylocity.site_total(session, ref)
        return (total, None) if total is not None else None
    if system == "haley":
        from app.ats import haley

        return haley.probe(session, ref)
    if system == "personio":
        from app.ats import personio

        return personio.probe(session, ref)
    if system == "teamtailor":
        from app.ats import teamtailor

        return teamtailor.probe(session, ref)
    if system in ("breezy", "bamboohr", "rippling"):
        from app.ats import bamboohr, breezy, rippling

        return {"breezy": breezy, "bamboohr": bamboohr, "rippling": rippling}[system].probe(session, ref)
    if system == "jibe":
        total = jibe.site_total(session, ref)
        return (total, None) if total is not None else None
    if system == "eightfold":
        if "|" not in ref:  # needs the company's domain: see board_ref()
            return None
        total = eightfold.site_total(session, ref)
        return (total, None) if total is not None else None
    if system == "oracle":
        if "|" not in ref:  # careers host seen, but not the site number
            return None
        total = oracle.site_total(session, ref)
        return (total, None) if total is not None else None
    return None


def _register_saved(db, targets, session, dry_run: bool) -> int:
    from datetime import datetime, timezone

    from sqlalchemy import select

    from app.models import AtsBoard
    from app.targets.match import refresh_targets

    known = {(p, s.lower()) for p, s in db.execute(select(AtsBoard.provider, AtsBoard.slug)).all()}
    now = datetime.now(timezone.utc)
    added = 0
    print(f"Targets with a saved board we can fetch: {len(targets)}")
    for t in targets:
        if t.career_ats == "icims":
            from app.ats.jibe import site_behind_icims

            host = site_behind_icims(session, t.career_ats_ref)
            if not host:
                print(f"  {t.name:<32} icims {t.career_ats_ref}  (classic iCIMS page: not fetchable)")
                continue
            t.career_ats, t.career_ats_ref = "jibe", host
        if (t.career_ats, t.career_ats_ref.lower()) in known:
            print(f"  {t.name:<32} {t.career_ats} {t.career_ats_ref}  (already registered)")
            continue
        board = _check_board(session, t.career_ats, t.career_ats_ref)
        jobs = f"{board[0]} open jobs" if board else "did not answer"
        print(f"  {t.name:<32} {t.career_ats} {t.career_ats_ref}  [{jobs}]")
        if dry_run or not board or board[0] <= 0:
            continue
        db.add(AtsBoard(
            provider=t.career_ats, slug=t.career_ats_ref, company_name=t.name, board_name=board[1],
            status="verified", verify_reason=f"linked from the company's careers page ({t.career_page})"[:500],
            discovered_via="career_page", enabled=True, open_jobs=board[0], last_checked_at=now,
        ))
        known.add((t.career_ats, t.career_ats_ref.lower()))
        added += 1
    if not dry_run:
        db.commit()
        refresh_targets(db)
    print(f"Registered {added} boards.")
    return 0


def main() -> int:
    from sqlalchemy import or_, select

    from app.config import get_settings
    from app.db import SessionLocal
    from app.ingest.connectors import make_session
    from app.models import AtsBoard, TargetCompany
    from app.targets.match import refresh_targets

    parser = argparse.ArgumentParser(description="Detect the job system on each target company's careers pages.")
    parser.add_argument("--dry-run", action="store_true", help="print only, change nothing")
    parser.add_argument("--all", action="store_true", help="also targets that already have a board")
    parser.add_argument("--name", help="only targets whose name contains this text")
    parser.add_argument("--staffing", action="store_true", help="only staffing firms (their job-search pages are read first)")
    parser.add_argument("--system", help="only targets an earlier check found on this system (e.g. phenom)")
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--no-guess", action="store_true",
                        help="do not try the company name on Workday and Eightfold when its pages show nothing")
    parser.add_argument("--from-saved", action="store_true",
                        help="no page reads: register boards from what an earlier run saved (e.g. after a new connector)")
    args = parser.parse_args()
    settings = get_settings()

    with SessionLocal() as db:
        q = select(TargetCompany)
        if not args.all:
            q = q.where(TargetCompany.ats_match.notin_(("confirmed", "likely")))
        if args.name:
            q = q.where(TargetCompany.name.ilike(f"%{args.name}%"))
        if args.system:
            q = q.where(TargetCompany.career_ats == args.system.lower())
        if args.staffing:
            q = q.where(or_(TargetCompany.company_type.ilike("%staff%"), TargetCompany.company_type.ilike("%recruit%")))
        targets = db.scalars(q.order_by(TargetCompany.priority, TargetCompany.name)).all()
        if args.from_saved:
            saved = []
            for t in targets:
                if t.career_ats in FETCHABLE and t.career_ats_ref:
                    t.career_ats_ref = board_ref(t.career_ats, t.career_ats_ref, t.website, t.career_page) or t.career_ats_ref
                    saved.append(t)
            return _register_saved(db, saved, make_session(settings.user_agent), args.dry_run)
        def is_staffing(t) -> bool:
            kind = (t.company_type or "").lower()
            return "staff" in kind or "recruit" in kind

        work = [(t.id, t.name, t.career_url, t.website, is_staffing(t)) for t in targets if (t.career_url or t.website)]
        print(f"Targets to check: {len(work)} (skipped {len(targets) - len(work)} without a website)")
        if not work:
            return 0

        local = threading.local()

        def run(item):
            if not hasattr(local, "session"):
                local.session = make_session(settings.user_agent)
            tid, name, career, site, staffing = item
            res = detect(local.session, career, site, staffing=staffing)
            res.ref = board_ref(res.system, res.ref, site, res.page) if res.system in FETCHABLE else res.ref
            if res.system == "icims" and res.ref:
                from app.ats.jibe import site_behind_icims

                host = site_behind_icims(local.session, res.ref)
                if host:  # otherwise a classic iCIMS page: nothing we can fetch
                    res.system, res.ref = "jibe", host
            board = None
            if res.system in FETCHABLE and res.ref:
                board = _check_board(local.session, res.system, res.ref)
            if not (board and board[0] > 0) and not res.corporate and not staffing and not args.no_guess:
                for system, guesser in (("workday", guess_workday), ("eightfold", guess_eightfold)):
                    guess = guesser(local.session, name, site)
                    if not guess:
                        continue
                    if res.system and res.system != system:
                        res.others = sorted({*res.others, res.system})
                    res.system, res.ref, board = system, guess[0], (guess[1], None)
                    if system == "workday":
                        tenant, pod, wsite = guess[0].split("|")
                        res.page = res.page or f"https://{tenant}.{pod}.myworkdayjobs.com/{wsite}"
                    else:
                        res.page = res.page or f"https://{guess[0].split('|')[0]}.eightfold.ai/careers"
                    res.guessed = True
                    break
            time.sleep(0.3)
            return tid, name, res, board

        results = []
        pool = ThreadPoolExecutor(max_workers=max(1, args.workers))
        futures = {pool.submit(run, w): w[1] for w in work}
        pending = set(futures)
        try:
            i = 0
            while pending:
                done, pending = wait(pending, timeout=30, return_when=FIRST_COMPLETED)
                if not done:  # heartbeat: which companies are still being read
                    busy = [futures[f] for f in pending if f.running()][:6]
                    print(f"  ... still reading: {', '.join(busy)}", flush=True)
                    continue
                for f in done:
                    i += 1
                    tid, name, res, board = f.result()
                    results.append((tid, name, res, board))
                    extra = f" (+{', '.join(res.others)})" if res.others else ""
                    what = f"{res.system}{' ' + res.ref if res.ref else ''}{extra}" if res.system else f"not found{' - ' + res.error if res.error else ''}"
                    jobs = f"  [{board[0]} open jobs]" if board else ""
                    corp = "  (staff-hiring page only)" if res.corporate else ("  (found by name)" if res.guessed else "")
                    print(f"  {i:>3}/{len(work)} {name[:32]:<32} {what[:80]}{jobs}{corp}", flush=True)
        except KeyboardInterrupt:
            print("\nStopped (Ctrl+C): nothing was saved.", flush=True)
            pool.shutdown(wait=False, cancel_futures=True)
            os._exit(130)
        pool.shutdown(wait=True)

        counts = Counter((f"{r.system} (staff page)" if r.corporate else r.system) or "not found" for _, _, r, _ in results)
        print("\nWhere the targets post their jobs:")
        for system, n in counts.most_common():
            tag = "  <- fetched today" if system in FETCHABLE and system != "icims" else ("  <- jobs come from the Workable search" if system == "workable" else "")
            print(f"  {system:<16} {n}{tag}")
        if args.dry_run:
            return 0

        now = datetime.now(timezone.utc)
        known = {(p, s.lower()) for p, s in db.execute(select(AtsBoard.provider, AtsBoard.slug)).all()}
        added = 0
        for tid, name, res, board in results:
            t = db.get(TargetCompany, tid)
            t.career_ats = res.system
            t.career_ats_ref = res.ref
            t.career_page = res.page
            t.career_checked_at = now
            if res.corporate:
                continue  # a staffing firm's own staff hiring, not the client jobs it recruits for
            if res.system in FETCHABLE and res.ref and board and board[0] > 0 and (res.system, res.ref.lower()) not in known:
                db.add(AtsBoard(
                    provider=res.system, slug=res.ref, company_name=name, board_name=board[1], status="verified",
                    verify_reason=(f"found by trying the company name and domain on {res.system}" if res.guessed
                                   else f"linked from the company's careers page ({res.page})")[:500],
                    discovered_via="career_page", enabled=True, open_jobs=board[0], last_checked_at=now,
                ))
                known.add((res.system, res.ref.lower()))
                added += 1
        db.commit()
        refresh_targets(db)
        print(f"\nRegistered {added} new boards from careers pages; they are fetched in the next scheduled run.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
