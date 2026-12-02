"""
Agent 4 opening ledger: the pure logic, no database (store.py reads and writes the tables with it).

One unique opening = one Agent 2 cluster_key. The ledger remembers it after its jobs are deleted (4 days), so a repost
or the same job on another board is never counted as a new opening, and the daily snapshot keeps its history.

    group_openings(postings, today) -> {cluster_key: Opening}   live postings -> unique openings
    merge(existing, opening, today) -> dict                      ledger row values after this run
    snapshot_rows(items, days, coverage_by_day) -> [dict]        day x company x role family counts
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

from app.demand import settings
from app.intel.dedup import normalize_company

# Agent 3 label -> snapshot column. demand-2 (1 Dec): Likely and Location limited have their own columns (before they
# were counted as Unconfirmed / Restricted, so "ask, don't reject" jobs scored 0 and pushed companies out of the queue)
CLASSES = {"Eligible": "eligible", "Likely": "likely", "Unconfirmed": "unconfirmed", "Review": "review",
           "Location limited": "location_limited", "Restricted": "restricted"}
CLASS_COLUMNS = tuple(CLASSES.values())


@dataclass
class Posting:
    """One live job as read from jobs + job_intel (+ job_assessments when Agent 3 has run)."""

    job_id: int
    company: str | None
    source: str | None
    posted_at: datetime | None
    first_seen_at: datetime | None
    cluster_key: str | None
    role_family: str | None
    positions_explicit: int | None = None
    offshore_class: str | None = None
    assessed_at: datetime | None = None
    url: str | None = None  # the job's page on its board (job_url, else apply_url)
    title: str | None = None
    country: str | None = None  # jobs.country (2 Dec: the Command Center's country filter)
    engagement: str | None = None  # Agent 2 job_intel.engagement (2 Dec: the segment matrix)


@dataclass
class Opening:
    """One unique opening in this run (all live postings with the same cluster_key)."""

    cluster_key: str
    company_key: str
    company: str
    role_family: str
    first_seen_on: date  # posting day (or first fetch day), not before the rebuild window
    fetched_on: date  # first day we fetched one of its postings
    job_ids: list[int] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)
    posting_count: int = 1
    positions_explicit: int | None = None
    offshore_class: str | None = None
    url: str | None = None  # original posting, kept after the job is cleaned up (4 days): the page links to it
    title: str | None = None
    country: str | None = None  # the most common country of its postings (None when no posting gives one)
    engagement: str | None = None  # the most common Agent 2 engagement of its postings (permanent, contract, ...)


def day_of(value) -> date | None:
    """Calendar day in UTC (Postgres returns aware datetimes, SQLite naive ones: both are UTC here)."""
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            value = value.astimezone(timezone.utc)
        return value.date()
    return value


def _ts(value) -> float:
    if value is None:
        return 0.0
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.timestamp()


def window_start(today: date) -> date:
    return today - timedelta(days=settings.SNAPSHOT_REBUILD_DAYS - 1)


def is_staffing(company_type: str | None) -> bool:
    kind = (company_type or "").lower()
    return any(word in kind for word in settings.STAFFING_WORDS)


def coverage_pct(live_jobs: int, with_intel: int) -> float:
    """Share of live jobs with a job_intel row on the current rules (0-100, one decimal)."""
    return round(100.0 * with_intel / live_jobs, 1) if live_jobs else 0.0


def group_openings(postings, today: date, key_of=None) -> dict[str, Opening]:
    """Live postings -> unique openings. Postings without a cluster key, role family or company name are skipped.
    key_of(company name) -> company key: the entity key (app/companies/entities.py; store.py passes company_key with
    the aliases) or, by default, its alias-free form (pure). The opening's key is "<company key>|<Agent 2 cluster key
    without its company part>", so one job posted under two names of one company is one opening (2 Dec)."""
    from app.companies.entities import raw_key

    key_of = key_of or raw_key
    groups: dict[str, list[Posting]] = {}
    keys: dict[str, str] = {}
    for p in postings:
        company_key = key_of(p.company)
        if not p.cluster_key or not p.role_family or not company_key:
            continue
        key = (f"{company_key}|{p.cluster_key.split('|', 1)[1]}"[:300] if "|" in p.cluster_key
               else p.cluster_key)
        groups.setdefault(key, []).append(p)
        keys.setdefault(key, company_key)
    lo = window_start(today)
    out: dict[str, Opening] = {}
    for cluster_key, items in groups.items():
        items.sort(key=lambda p: p.job_id)
        fetched = min((day_of(p.first_seen_at) or today) for p in items)
        posted = min((day_of(p.posted_at) or day_of(p.first_seen_at) or today) for p in items)
        assessed = [p for p in items if p.offshore_class]
        latest = max(assessed, key=lambda p: (_ts(p.assessed_at), p.job_id)) if assessed else None
        positions = [p.positions_explicit for p in items if p.positions_explicit]
        out[cluster_key] = Opening(
            cluster_key=cluster_key,
            company_key=keys[cluster_key],
            company=Counter((p.company or "").strip() for p in items).most_common(1)[0][0],
            role_family=Counter(p.role_family for p in items).most_common(1)[0][0],
            first_seen_on=min(max(posted, lo), today),
            fetched_on=min(fetched, today),
            job_ids=[p.job_id for p in items][-settings.JOB_IDS_KEPT:],
            sources=sorted({p.source for p in items if p.source}),
            posting_count=len(items),
            positions_explicit=max(positions) if positions else None,
            offshore_class=latest.offshore_class if latest else None,
            url=next((p.url for p in items if p.url), None),  # oldest posting first (sorted by job_id)
            title=next((p.title.strip() for p in items if p.title and p.title.strip()), None),
            country=(Counter(p.country.strip() for p in items if p.country and p.country.strip()).most_common(1)
                     or [(None, 0)])[0][0],
            engagement=(Counter(p.engagement for p in items if p.engagement).most_common(1) or [(None, 0)])[0][0],
        )
    return out


def merge(existing: dict | None, opening: Opening, today: date) -> dict:
    """Ledger values after this run. A known opening keeps its first_seen_on: seeing it again is not a new opening."""
    values = {
        "company_key": opening.company_key,
        "company": opening.company,
        "role_family": opening.role_family,
        "last_seen_on": today,
        "posting_count": opening.posting_count,
        "positions_explicit": opening.positions_explicit,
        "sources": ",".join(opening.sources) or None,
        "offshore_class": opening.offshore_class,
        "job_ids": list(opening.job_ids),
        "url": opening.url,
        "title": opening.title,
        "country": opening.country,
        "engagement": opening.engagement,
    }
    if existing is None:
        values["first_seen_on"] = opening.first_seen_on
        return values
    values["first_seen_on"] = existing["first_seen_on"]
    values["last_seen_on"] = max(existing["last_seen_on"] or today, today)
    values["posting_count"] = max(existing.get("posting_count") or 0, opening.posting_count)
    known = [v for v in (existing.get("positions_explicit"), opening.positions_explicit) if v]
    values["positions_explicit"] = max(known) if known else None
    sources = set(filter(None, (existing.get("sources") or "").split(","))) | set(opening.sources)
    values["sources"] = ",".join(sorted(sources)) or None
    values["offshore_class"] = opening.offshore_class or existing.get("offshore_class")
    values["url"] = existing.get("url") or opening.url  # the first link stays: it is the one people saw
    values["title"] = existing.get("title") or opening.title
    values["country"] = existing.get("country") or opening.country  # rows from before 2 Dec get one when seen again
    values["engagement"] = opening.engagement or existing.get("engagement")  # Agent 2 may read it better later
    return values


def snapshot_rows(items, days: list[date], coverage_by_day: dict) -> list[dict]:
    """
    Day x company x role family counts from ledger rows (objects or dicts with company_key, role_family,
    first_seen_on, last_seen_on, posting_count, offshore_class). Only non-zero rows come out.

    new_openings  = openings first seen that day (Agent 3 classes are counted on these)
    open_openings = openings live that day (first_seen_on <= day <= last_seen_on)
    postings      = postings behind the open openings (the most seen at once)
    """
    get = (lambda r, k: r[k]) if items and isinstance(items[0], dict) else getattr
    agg: dict[tuple, dict] = {}
    for item in items:
        first, last = get(item, "first_seen_on"), get(item, "last_seen_on")
        for day in days:
            is_new = first == day
            is_open = first <= day <= last
            if not (is_new or is_open):
                continue
            key = (day, get(item, "company_key"), get(item, "role_family"))
            row = agg.get(key)
            if row is None:
                row = agg[key] = {"day": day, "company_key": key[1], "role_family": key[2], "new_openings": 0,
                                  "open_openings": 0, "postings": 0, **{c: 0 for c in CLASS_COLUMNS},
                                  "coverage_pct": coverage_by_day.get(day)}
            if is_open:
                row["open_openings"] += 1
                row["postings"] += get(item, "posting_count") or 1
            if is_new:
                row["new_openings"] += 1
                column = CLASSES.get(get(item, "offshore_class") or "")
                if column:
                    row[column] += 1
    return sorted(agg.values(), key=lambda r: (r["day"], r["company_key"], r["role_family"]))


def target_index(targets) -> dict:
    """{key: (target id, company_type)} by the target's name and its board's company name (two spellings each)."""
    from app.targets.lists import name_key

    index: dict = {}
    for target_id, name, board_company, company_type in targets:
        for text in (name, board_company):
            if text:
                for key in (f"n:{name_key(text)}", f"c:{normalize_company(text)}"):
                    if key not in ("n:", "c:"):
                        index.setdefault(key, (target_id, company_type))
    return index


def match_target(company: str | None, index: dict) -> tuple:
    from app.targets.lists import name_key

    if not company:
        return None, None
    return index.get(f"n:{name_key(company)}") or index.get(f"c:{normalize_company(company)}") or (None, None)
