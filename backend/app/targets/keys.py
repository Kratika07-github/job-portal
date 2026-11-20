"""
Match target companies to ATS boards and to jobs. Pure functions (no database, no network).

A target matches a board when one of its keys (compact name, website domain) equals one of the
board's keys (slug, company name, Greenhouse board name). Each match gets a quality:

  confirmed  Greenhouse reports a board name that matches the target name
  likely     the slug equals the target's website domain or full compact name (long enough to be distinctive)
  possible   only a short or generic key matches: check by hand
"""

from __future__ import annotations

import re
from collections import Counter
from datetime import datetime, timedelta
from urllib.parse import urlparse

from app.ats.slugs import _ascii_words, name_similarity, normalize_name, normalize_title

QUALITY_RANK = {"confirmed": 3, "likely": 2, "possible": 1, "none": 0}
STATUS_RANK = {"verified": 3, "unverified": 2, "empty": 1}
MIN_DISTINCT = 6  # name keys shorter than this (ibm, ups, epic) are too generic to trust
MIN_CONFIRM = 4  # names shorter than this (GTT, TCS) are never confirmed by name alone
# providers whose API reports the company name -> label
NAMED_BOARDS = {"greenhouse": "Greenhouse", "smartrecruiters": "SmartRecruiters", "workable": "Workable",
                "recruitee": "Recruitee"}
MIN_DOMAIN = 5  # a slug equal to the website domain is trusted from 5 letters (veeva, adobe)


def compact(text: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def domain_key(website: str | None) -> str | None:
    if not website:
        return None
    url = website if "://" in website else f"https://{website}"
    host = (urlparse(url).hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    label = host.split(".")[0] if host else ""
    return label.replace("-", "") or None


def target_keys(name: str, website: str | None) -> tuple[set[str], str | None]:
    """(name keys, domain key). 'Veeva Systems' -> ({'veeva', 'veevasystems'}, 'veeva')."""
    keys = {compact(normalize_name(name)), compact(" ".join(_ascii_words(name)))}
    return {k for k in keys if len(k) >= 2}, domain_key(website)


def slug_name(slug: str) -> str:
    """The company part of a slug: Workday slugs are tenant|wdN|site."""
    return slug.split("|", 1)[0]


# a Workday site named after the company plus one of these words: "caterpillarcareers", "wellsfargojobs"
SITE_SUFFIXES = ("careers", "career", "jobs", "job", "external", "externalcareers", "externalcareersite",
                 "careersite", "careersexternal", "jobsexternal", "us", "usa", "global", "searchjobs",
                 "opportunities", "careeropportunities", "externalsite", "experienced")
MIN_SITE_KEY = 5  # matching by Workday site name needs a longer company name


def workday_site_key(slug: str) -> str | None:
    """Company key in a Workday site name: 'cat|wd5|caterpillarcareers' -> 'caterpillar' (None when too short)."""
    parts = slug.split("|")
    if len(parts) != 3:
        return None
    key = compact(parts[2])
    for suffix in sorted(SITE_SUFFIXES, key=len, reverse=True):
        if key.endswith(suffix) and len(key) - len(suffix) >= MIN_SITE_KEY:
            return key[: -len(suffix)]
    return key if len(key) >= MIN_SITE_KEY else None


def tenant_fits(tenant: str, key: str, name: str) -> bool:
    """
    A tenant can own a site named after the company only when it is short for that name:
    'cat' for caterpillar, 'wf' for Wells Fargo. 'chartermfg' (Charter Manufacturing) is not short for 'charter'.
    """
    t = compact(tenant)
    initials = "".join(w[0] for w in _ascii_words(name) if w)
    return bool(t) and (key.startswith(t) or t == initials.lower())


def board_keys(slug: str, company_name: str | None, board_name: str | None) -> set[str]:
    keys = {compact(slug_name(slug)), compact(normalize_name(company_name)), compact(normalize_name(board_name))}
    return {k for k in keys if len(k) >= 2}


def judge(target_name: str, name_keys: set[str], dom: str | None, provider: str, slug: str,
          board_name: str | None) -> tuple[str, str]:
    """(quality, note) for one target-board pair that share a key."""
    if provider in NAMED_BOARDS and board_name:
        label = NAMED_BOARDS[provider]
        score = name_similarity(target_name, board_name)
        if score >= 0.85 and len(compact(normalize_name(target_name))) >= MIN_CONFIRM:
            return "confirmed", f"{label} company name '{board_name}' matches"
        if score >= 0.85:
            return "possible", f"{label} company name '{board_name}' matches, but the name is too short to trust"
        return "possible", f"{label} company name '{board_name}' differs from the target name"
    s = compact(slug_name(slug))
    if provider == "workday" and s in name_keys | ({dom} if dom else set()) and len(s) >= 4:
        return "likely", f"Workday site '{slug}' belongs to tenant '{slug_name(slug)}'"
    site_key = workday_site_key(slug) if provider == "workday" else None
    if site_key and site_key in name_keys | ({dom} if dom else set()) and tenant_fits(slug_name(slug), site_key, target_name):
        return "likely", f"Workday site '{slug}' is named after the company"
    if dom and s == dom and len(s) >= MIN_DOMAIN:
        return "likely", f"board '{slug}' equals the website domain"
    if s in name_keys and len(s) >= MIN_DISTINCT:
        return "likely", f"board '{slug}' equals the company name"
    return "possible", f"board '{slug}' matches a short or partial name: check"


def best_board(target_name: str, website: str | None, boards: list[dict], index: dict[str, list[int]]):
    """
    boards: [{provider, slug, company_name, board_name, status, open_jobs}], index: key -> board positions.
    Returns (board or None, quality, note, number of candidate boards).
    """
    name_keys, dom = target_keys(target_name, website)
    seen: set[int] = set()
    for k in name_keys | ({dom} if dom else set()):
        seen.update(index.get(k, ()))
    if not seen:
        return None, "none", None, 0
    scored = []
    for i in seen:
        b = boards[i]
        if b.get("discovered_via") in ("career_page", "sitemap_probe", "domain_guess") and compact(normalize_name(b.get("company_name") or "")) == compact(normalize_name(target_name)):
            quality, note = "confirmed", "linked from the company's own careers page"
        else:
            quality, note = judge(target_name, name_keys, dom, b["provider"], b["slug"], b.get("board_name"))
        scored.append((QUALITY_RANK[quality], STATUS_RANK.get(b["status"], 0), b.get("open_jobs") or 0, i, quality, note))
    scored.sort(reverse=True)
    _, _, _, i, quality, note = scored[0]
    if len(scored) > 1:
        note = f"{note} (+{len(scored) - 1} other board{'s' if len(scored) > 2 else ''})"
    return boards[i], quality, note, len(scored)


def build_board_index(boards: list[dict]) -> dict[str, list[int]]:
    index: dict[str, list[int]] = {}
    for i, b in enumerate(boards):
        for k in board_keys(b["slug"], b.get("company_name"), b.get("board_name")):
            index.setdefault(k, []).append(i)
    return index


def job_stats(jobs: list[tuple], now: datetime) -> dict:
    """jobs: [(source, title, posted_at)] -> counts, latest date, top titles, sources."""
    d2, d7 = now - timedelta(days=2), now - timedelta(days=7)
    titles: Counter = Counter()
    display: dict[str, str] = {}
    latest = None
    total = n7 = n2 = 0
    sources: set[str] = set()
    for source, title, posted in jobs:
        total += 1
        sources.add(source)
        if posted is not None:
            n7 += posted >= d7
            n2 += posted >= d2
            latest = posted if latest is None or posted > latest else latest
        if title:
            key = normalize_title(title)
            titles[key] += 1
            display.setdefault(key, title.strip())
    top = "; ".join(f"{display[k]} ({n})" if n > 1 else display[k] for k, n in titles.most_common(3)) or None
    return {"jobs_total": total, "jobs_7d": n7, "jobs_2d": n2, "last_posted_at": latest,
            "top_titles": top, "job_sources": ", ".join(sorted(sources)) or None}
