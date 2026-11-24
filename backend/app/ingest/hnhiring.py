"""
Hacker News "Ask HN: Who is hiring?" threads, read through the official HN Search API (Algolia, no key).

  GET https://hn.algolia.com/api/v1/search_by_date?tags=story,author_whoishiring&hitsPerPage=20
      -> the monthly threads ("Ask HN: Who is hiring? (November 2026)"), newest first
  GET https://hn.algolia.com/api/v1/search_by_date?tags=comment,story_<id>&numericFilters=created_at_i>N&hitsPerPage=1000
      -> the thread's comments: comment_text (HTML), author, created_at, parent_id

Every top-level comment (parent_id == the thread) is one company's job post; replies are discussion
and are skipped. The first line is the header, by convention
  "Company | Role | Location | REMOTE/ONSITE/HYBRID | Full-time | $150k-$200k | VISA"
Posts without at least two "|" in the header, and "SEEKING WORK/FREELANCE" posts, are skipped.

The two newest threads are read (early in a month the previous thread still gets posts) and only
comments posted in the last ATS_POSTED_WITHIN_DAYS days are kept (0 = all). The job link is the HN
comment. The post text is kept as written, including the e-mail address the poster gave for
applying (shown as a mailto link on the job page); phone numbers are removed.
robots.txt is checked first. A 403/429 or an answer that is not JSON stops the run; never worked around.
"""

from __future__ import annotations

import html as html_lib
import re
import time
from datetime import datetime, timedelta, timezone

import requests

from app.ingest.connectors import clean_str, html_to_text, to_datetime

API = "https://hn.algolia.com/api/v1"
HOST = "hn.algolia.com"
TIMEOUT = (10, 60)
THREADS = 2
PAGE_SIZE = 1000
MAX_PAGES = 5
DELAY = 1.0
ITEM_URL = "https://news.ycombinator.com/item?id={id}"

_THREAD_TITLE = re.compile(r"^\s*Ask HN:\s*Who is hiring\?", re.I)
_SEEKING = re.compile(r"^\W*(seeking|looking for work|available for|for hire)\b", re.I)
_ROLE = re.compile(
    r"\b(engineer\w*|developer|dev|programmer|scientist|designer|manager|analyst|architect|researcher|lead|head of|"
    r"director|vp|cto|founding|intern\w*|sre|devops|qa|tester|recruiter|consultant|specialist|administrator|"
    r"technician|writer|marketer|marketing|sales|account executive|product|support|operations|accountant|"
    r"counsel|editor|teacher|tutor|nurse|physician|associate|coordinator|representative|staff|principal|"
    r"(?:full|back|front)[ -]?end|full[ -]?stack|ml|ai|data)\b", re.I)
_WORKPLACE_ONLY = re.compile(r"^\W*(remote|onsite|on-site|on site|hybrid|in[- ]office|in[- ]person)(\W+(remote|onsite|on-site|hybrid|ok|only|friendly|first|possible|optional))*\W*$", re.I)
_TYPE = re.compile(r"\b(full[- ]?time|part[- ]?time|contract(?:or)?|freelance|intern(?:ship)?s?|permanent|temporary|ft|pt)\b", re.I)
_VISA = re.compile(r"\bvisa\b", re.I)
_NO_VISA = re.compile(r"\bno\s+visa|visa\s+(?:sponsorship\s+)?(?:not|unavailable|n/?a)\b", re.I)
_MONEY = re.compile(
    r"(?P<c1>[$€£])\s*(?P<a>\d[\d,.]*)\s*(?P<k1>[kK])?"
    r"(?:\s*(?:-|–|—|to)\s*(?P<c2>[$€£])?\s*(?P<b>\d[\d,.]*)\s*(?P<k2>[kK])?)?")
_PHONE = re.compile(r"(?<![\w$€£.])(?:\+\d{1,3}[\s.-]?)?\(?\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}(?!\d)")
_HREF = re.compile(r"<a\s[^>]*href=\"([^\"]+)\"[^>]*>.*?</a>", re.I | re.S)


class Refused(RuntimeError):
    """robots.txt does not allow the API, or the API refused us."""


def _check_robots(session: requests.Session) -> None:
    from app.ingest.robots import DEFAULT

    rules = DEFAULT.rules(session, HOST)
    if rules.state == "no answer" or not rules.allows(f"{API}/search_by_date"):
        raise Refused("hnhiring: robots.txt does not allow the HN Search API")


def _get(session: requests.Session, path: str, params: dict) -> dict:
    for attempt in range(1, 4):
        try:
            resp = session.get(f"{API}/{path}", params=params, timeout=TIMEOUT)
        except (requests.Timeout, requests.ConnectionError):
            if attempt == 3:
                raise RuntimeError("hnhiring: network error")
            time.sleep(3 * attempt)
            continue
        if resp.status_code in (401, 403, 429):
            raise Refused(f"hnhiring: refused ({resp.status_code})")
        if resp.status_code >= 500:
            if attempt == 3:
                raise RuntimeError(f"hnhiring: answered {resp.status_code}")
            time.sleep(5 * attempt)
            continue
        if resp.status_code != 200:
            raise RuntimeError(f"hnhiring: answered {resp.status_code}")
        try:
            data = resp.json()
        except ValueError:
            raise Refused("hnhiring: answer was not JSON") from None
        if not isinstance(data, dict):
            raise Refused("hnhiring: answer was not a search result")
        return data
    raise RuntimeError("hnhiring: no answer")


def threads(session: requests.Session) -> list[dict]:
    """The newest "Who is hiring?" threads, newest first."""
    data = _get(session, "search_by_date", {"tags": "story,author_whoishiring", "hitsPerPage": 20})
    found = [h for h in data.get("hits") or [] if _THREAD_TITLE.search(h.get("title") or "")]
    found.sort(key=lambda h: h.get("created_at_i") or 0, reverse=True)
    return found[:THREADS]


def thread_posts(session: requests.Session, story_id: str, since: datetime | None) -> list[dict]:
    """Top-level comments of one thread (posted after `since`)."""
    params = {"tags": f"comment,story_{story_id}", "hitsPerPage": PAGE_SIZE}
    if since is not None:
        params["numericFilters"] = f"created_at_i>{int(since.timestamp())}"
    posts: list[dict] = []
    for page in range(MAX_PAGES):
        time.sleep(DELAY)
        data = _get(session, "search_by_date", {**params, "page": page})
        hits = data.get("hits") or []
        posts += [h for h in hits if str(h.get("parent_id")) == str(story_id) and clean_str(h.get("comment_text"))]
        if page + 1 >= int(data.get("nbPages") or 0) or not hits:
            break
    return posts


def fetch_hnhiring(session: requests.Session, opts) -> tuple[list[dict], list[dict]]:
    _check_robots(session)
    days = getattr(opts, "ats_posted_within_days", 0) or 0
    since = datetime.now(timezone.utc) - timedelta(days=days) if days > 0 else None
    found = threads(session)
    jobs: list[dict] = []
    for story in found:
        made = to_datetime(story.get("created_at"))
        if since is not None and made is not None and made < since - timedelta(days=45):
            continue  # an old thread: nothing in it is recent
        posts = thread_posts(session, str(story.get("objectID")), since)
        jobs += [p for p in posts if header_parts(p) is not None]
        print(f"[hnhiring] {story.get('title')}: {len(posts)} posts in the last {days or 'all'} days")
    return jobs, jobs


# --------------------------------------------------------------------------- #
# Reading a post
# --------------------------------------------------------------------------- #

def _text_of(fragment: str) -> str:
    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", fragment or ""))).strip()


def header_of(post: dict) -> str:
    raw = post.get("comment_text") or ""
    first = re.split(r"<p>|\n", raw, maxsplit=1)[0]
    return _text_of(_HREF.sub(lambda m: m.group(1), first))


def header_parts(post: dict) -> list[str] | None:
    """The header's "|" parts, or None when the post is not a job post."""
    header = header_of(post)
    if not header or _SEEKING.search(header):
        return None
    parts = [p.strip(" -–*_~") for p in header.split("|")]  # *bold* / _italic_ markup some posters use
    parts = [p for p in parts if p]
    return parts if len(parts) >= 3 else None


def _company(part: str) -> str:
    name = re.sub(r"\(?\s*https?://\S+\s*\)?", "", part).strip(" -–:()")
    return name[:120] or part[:120]


def _is_money(part: str) -> bool:
    return bool(_MONEY.search(part)) or bool(re.search(r"\b\d+\s*[kK]\b", part))


def salary(parts: list[str]) -> tuple[float | None, float | None, str | None, str | None]:
    """'$175k-$230k base' -> (175000, 230000, 'USD', 'year'); '€25k–€35k' -> EUR; '$60-$80/hr' -> hour."""
    for part in parts:
        m = _MONEY.search(part)
        if not m:
            continue
        def num(v, k):
            n = float(v.replace(",", "").rstrip("."))
            return n * 1000 if k else n
        try:
            low = num(m.group("a"), m.group("k1") or m.group("k2"))
            high = num(m.group("b"), m.group("k2") or m.group("k1")) if m.group("b") else low
        except ValueError:
            continue
        low, high = min(low, high), max(low, high)
        rest = part[m.end(): m.end() + 25].lower()
        hourly = bool(re.search(r"/\s*h(ou)?r|per hour|hourly|an hour", rest + part.lower()))
        if hourly:
            period = "hour"
        elif low >= 10000:
            period = "year"
        else:
            continue  # "$150" alone: no idea what it means
        symbol = m.group("c1")
        low_part = part.lower()
        currency = {"$": "USD", "€": "EUR", "£": "GBP"}[symbol]
        for code in ("CAD", "AUD", "SGD", "NZD", "HKD"):
            if code.lower() in low_part:
                currency = code
        return low, high, currency, period
    return None, None, None, None


def workplace(header: str) -> str | None:
    low = header.lower()
    if "hybrid" in low:
        return "hybrid"
    if re.search(r"\bremote\b", low):
        return "remote"
    if re.search(r"\bon[- ]?site\b|\bin[- ]office\b|\bin[- ]person\b", low):
        return "onsite"
    return None


def employment(header: str) -> str | None:
    found = []
    for m in _TYPE.finditer(header):
        word = m.group(1).lower().replace(" ", "-")
        word = {"ft": "full-time", "fulltime": "full-time", "pt": "part-time", "parttime": "part-time",
                "contractor": "contract", "interns": "internship", "intern": "internship"}.get(word, word)
        label = {"full-time": "Full-time", "part-time": "Part-time", "contract": "Contract", "freelance": "Freelance",
                 "internship": "Internship", "permanent": "Full-time", "temporary": "Temporary"}.get(word)
        if label and label not in found:
            found.append(label)
    return ", ".join(found) or None


def split_header(parts: list[str]) -> tuple[str, str | None, str | None]:
    """(company, title, location) from the header parts."""
    company = _company(parts[0])
    rest = parts[1:]
    title = next((p for p in rest if _ROLE.search(p) and not _is_money(p) and not _WORKPLACE_ONLY.match(p)), None)
    if title is None:
        title = next((p for p in rest if not _is_money(p) and not _WORKPLACE_ONLY.match(p)
                      and not _TYPE.fullmatch(p.strip())), None)
    location = None
    for p in rest:
        if p is title or _is_money(p) or _WORKPLACE_ONLY.match(p) or re.fullmatch(r"\W*visa\W*.*", p, re.I):
            continue
        if _TYPE.search(p) and len(_TYPE.sub("", p).strip(" ,/&-")) < 3:
            continue
        if re.search(r"https?://|www\.", p):
            continue
        location = p
        break
    return company, (title[:200] if title else None), (location[:200] if location else None)


def body_text(post: dict) -> str | None:
    raw = post.get("comment_text") or ""
    raw = _HREF.sub(lambda m: html_lib.unescape(m.group(1)), raw)
    text = html_to_text(raw.replace("<p>", "\n\n"))
    if not text:
        return None
    text = _PHONE.sub("[phone removed]", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def norm_hnhiring(post: dict) -> dict:
    parts = header_parts(post) or [header_of(post) or "", "", ""]
    header = " | ".join(parts)
    company, title, location = split_header(parts)
    low, high, currency, period = salary(parts[1:])
    tags = ["HN Who is hiring"]
    if _VISA.search(header) and not _NO_VISA.search(header):
        tags.insert(0, "Visa sponsorship")
    url = ITEM_URL.format(id=post.get("objectID"))
    return {
        "source_job_id": clean_str(post.get("objectID")),
        "title": title,
        "company": company or None,
        "location_raw": location,
        "countries_allowed": None,
        "timezones": None,
        "employment_type": employment(header),
        "seniority": None,
        "salary_min": low,
        "salary_max": high,
        "currency": currency,
        "salary_period": period,
        "workplace_type": workplace(header),
        "tags": "; ".join(tags),
        "description": body_text(post),
        "job_url": url,
        "apply_url": url,
        "posted_at": to_datetime(post.get("created_at")),
    }
