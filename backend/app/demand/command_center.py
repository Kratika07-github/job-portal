"""
Global Demand Command Center (System 1 plan, section 9; 2 Dec): one read-only overview for leadership and sales.

    overview(days, role_family, country, source, offshore, today) -> dict

The funnel the plan judges System 1 on, for unique tech openings first seen in the last `days` days:

    market_signals      postings behind them (every board / repost counts: what a scraper would show)
    unique_openings     opening_ledger rows (one per real opening: Agent 2 clustering)
    offshore_fits       of those, Agent 3 Eligible or Likely (Eligible alone in offshore_eligible)
    buyer_confirmed     open buyer-confirmed requirements and their positions (app/demand/requirements.py)

plus unique openings and offshore fits per skill area and per country, the top of Agent 4's queue, and the values for
the filters. Filters narrow the ledger part; buyer_confirmed and the queue follow the skill area only (requirements
and triggers have no country or source). Country is stored on the ledger since 2 Dec (`country_known_pct` says how
many openings have one). Nothing here writes.
"""

from __future__ import annotations

import re
from collections import Counter
from datetime import date, datetime, timedelta, timezone

from app.demand import settings

FITS = ("Eligible", "Likely")
OFFSHORE_FILTERS = ("fits", "Eligible", "Likely", "Unconfirmed", "Review", "Location limited", "Restricted",
                    "unassessed")


def _mdb():
    from app.mongo.client import main_db

    return main_db()


def _D(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=timezone.utc)


def ledger_filter(since: date, role_family: str | None = None, country: str | None = None,
                  source: str | None = None, offshore: str | None = None) -> dict:
    flt: dict = {"first_seen_on": {"$gte": _D(since)}}
    if role_family:
        flt["role_family"] = role_family
    if country:
        flt["country"] = None if country == "unknown" else country
    if source:
        flt["sources"] = {"$regex": rf"(^|,){re.escape(source)}(,|$)"}
    if offshore == "fits":
        flt["offshore_class"] = {"$in": list(FITS)}
    elif offshore == "unassessed":
        flt["offshore_class"] = None
    elif offshore:
        flt["offshore_class"] = offshore
    return flt


def summarize(rows: list[dict]) -> dict:
    """Funnel and splits from ledger rows (pure: tests feed it lists)."""
    by_family: dict[str, Counter] = {}
    by_country: dict[str, Counter] = {}
    classes: Counter = Counter()
    postings = known_country = 0
    for r in rows:
        postings += r.get("posting_count") or 1
        cls = r.get("offshore_class")
        classes[cls or "unassessed"] += 1
        fit = cls in FITS
        fam = by_family.setdefault(r.get("role_family") or "unknown", Counter())
        fam["openings"] += 1
        fam["offshore_fits"] += fit
        fam["eligible"] += cls == "Eligible"
        country = r.get("country")
        known_country += bool(country)
        c = by_country.setdefault(country or "unknown", Counter())
        c["openings"] += 1
        c["offshore_fits"] += fit
    n = len(rows)
    fits = classes["Eligible"] + classes["Likely"]
    return {
        "market_signals": postings, "unique_openings": n, "offshore_fits": fits,
        "offshore_eligible": classes["Eligible"], "offshore_classes": dict(classes),
        "fit_rate_pct": round(100.0 * fits / n, 1) if n else None,
        "country_known_pct": round(100.0 * known_country / n, 1) if n else None,
        "by_role_family": sorted(({"role_family": k, **dict(v)} for k, v in by_family.items()),
                                 key=lambda x: (-x["openings"], x["role_family"])),
        "by_country": sorted(({"country": k, **dict(v)} for k, v in by_country.items()),
                             key=lambda x: (x["country"] == "unknown", -x["openings"], x["country"]))[:15],
    }


def overview(days: int = 30, role_family: str | None = None, country: str | None = None, source: str | None = None,
             offshore: str | None = None, today: date | None = None) -> dict:
    from app.demand import requirements

    today = today or datetime.now(timezone.utc).date()
    since = today - timedelta(days=days - 1)
    mdb = _mdb()
    fields = {"role_family": 1, "country": 1, "sources": 1, "offshore_class": 1, "posting_count": 1}
    rows = list(mdb["opening_ledger"].find(ledger_filter(since, role_family, country, source, offshore), fields))
    out = summarize(rows)

    # buyer-confirmed (skill area filter only): open requirements and their positions
    req_flt: dict = {"status": {"$in": list(requirements.ACTIVE)}}
    if role_family:
        req_flt["role_family"] = role_family
    reqs = list(mdb[requirements.COLLECTION].find(req_flt, {"positions": 1, "role_family": 1}))
    confirmed = {"requirements": len(reqs), "positions_known": sum(r.get("positions") or 0 for r in reqs),
                 "positions_unknown": sum(1 for r in reqs if not r.get("positions"))}
    per_family = Counter()
    for r in reqs:
        per_family[r.get("role_family") or "unknown"] += r.get("positions") or 0
    for fam in out["by_role_family"]:
        fam["confirmed_positions"] = per_family.get(fam["role_family"], 0)

    # the top of Agent 4's queue (skill area filter only)
    trig_flt: dict = {"status": {"$in": list(settings.OPEN_STATUSES)}, "excluded_reason": None}
    if role_family:
        trig_flt["role_family"] = role_family
    col = mdb["demand_triggers"]
    queue = list(col.find(trig_flt).sort([("score", -1), ("_id", 1)]).limit(10))
    opp = {"open": col.count_documents(trig_flt),
           "prioritized": col.count_documents({**trig_flt, "status": "prioritized"}),
           "past_clients": col.count_documents({**trig_flt, "signal_types": "demand_recurrence"})}

    # filter values, from the same window without the filters themselves
    window = {"first_seen_on": {"$gte": _D(since)}}
    countries = Counter(r.get("country") for r in mdb["opening_ledger"].find(window, {"country": 1}) if r.get("country"))
    sources = Counter(s for r in mdb["opening_ledger"].find(window, {"sources": 1})
                      for s in (r.get("sources") or "").split(",") if s)
    return {
        "days": days, "since": since.isoformat(), "today": today.isoformat(),
        "filters": {"role_family": role_family, "country": country, "source": source, "offshore": offshore},
        **out,
        "buyer_confirmed": confirmed,
        "opportunities": opp,
        "queue": queue,  # raw trigger documents: the route shapes them like /v1/opportunities items
        "facets": {"countries": [c for c, _ in countries.most_common(60)],
                   "sources": [s for s, _ in sources.most_common()]},
    }
