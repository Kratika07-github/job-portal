"""
Agent 4 news source 2: US federal contract awards from USAspending.gov (plan Tier 2: "public contract awards and
procurement notices"; Trigger A; 2 Dec). Public, official, free; no key.

An IT services contract newly awarded to a company Agent 4 tracks is project evidence: the company (often an
implementation partner, the plan's real buyer) has work starting and may need delivery capacity. It is a signal, never
a requirement.

    POST https://api.usaspending.gov/api/v2/search/spending_by_award/
    filters: contracts (award types A-D), IT services (NAICS 541511 / 541512 / 541519 / 541513 / 518210)

The search's time period matches awards with ANY transaction in it (a modification of a 2017 contract too), so the
results are sorted by Start Date (newest first) and only awards that START in the last LOOKBACK_DAYS (30) days are kept (agencies report late; a
shorter window would miss those for good);
paging stops at the first page that goes older. Awards under MIN_AMOUNT dollars are skipped.

Matching: the recipient name's entity key (app/companies/entities.py) must equal a company Agent 4 tracks
("ACCENTURE FEDERAL SERVICES LLC" -> "accenture federal services"; joined to "accenture" only when an admin joined
those names). The description names the skill area when it can ("ServiceNow", "Salesforce", "SAP", "cloud", "data"):
then the signal is for that area, else company-wide.

Saved in demand_signals (signal_type "contract_award", source "usaspending"): one row per company x skill area x
start day; award ids added with $addToSet, so a re-run changes nothing. Off until USASPENDING_ENABLED=true (like
EDGAR). Daily after a fetch (once a UTC day). At most MAX_PAGES requests a run, one a second.

    python -m app.demand.usaspending --days 30           # read only: print what would be saved
    python -m app.demand.usaspending --days 30 --store    # save (USASPENDING_ENABLED=true)
"""

from __future__ import annotations

import argparse
import re
import sys
import time
from datetime import date, datetime, timedelta, timezone

URL = "https://api.usaspending.gov/api/v2/search/spending_by_award/"
AWARD_URL = "https://www.usaspending.gov/award/{}"
NAICS = ["541511", "541512", "541513", "541519", "518210"]
FIELDS = ["Award ID", "Recipient Name", "Recipient UEI", "Award Amount", "Start Date", "End Date", "Awarding Agency",
          "Description", "NAICS", "PSC", "generated_internal_id"]
LOOKBACK_DAYS = 30  # agencies report awards days to weeks late; a re-run saves nothing twice
MIN_AMOUNT = 1_000_000.0
PAGE_SIZE = 100
MAX_PAGES = 20
DELAY_SECONDS = 1.0
TIMEOUT = 30
SIGNAL_TYPE = "contract_award"
SOURCE = "usaspending"
FLAG = "USASPENDING_ENABLED"

# description words -> Agent 2 skill area (only clear ones; otherwise company-wide)
FAMILY_WORDS = [(re.compile(p, re.I), fam) for p, fam in (
    (r"\bservice\s?now\b", "servicenow"), (r"\bsalesforce\b", "salesforce"), (r"\bsap\b|\bs/4\s?hana\b", "sap"),
    (r"\bdynamics\s?365\b|\bpower\s?platform\b|\bpower\s?apps\b", "microsoft_dynamics_power"),
    (r"\bworkday\b|\boracle\b|\bpeoplesoft\b|\bpega\b|\bguidewire\b", "enterprise_apps"),
    (r"\bcyber\s?security\b|\bzero\s?trust\b|\bsecurity operations\b|\bsoc\b", "security"),
    (r"\bdata\s?(?:platform|warehouse|lake|analytics|management|engineering)\b|\betl\b", "data_engineering"),
    (r"\bmachine learning\b|\bartificial intelligence\b|\b(?:gen)?ai\b", "data_science_ai"),
    (r"\bcloud\b|\bdevops\b|\bdevsecops\b|\bkubernetes\b|\baws\b|\bazure\b", "devops_cloud"),
    (r"\b(?:software|application) (?:testing|qa)\b|\bquality assurance\b", "qa_testing"),
)]


class UsaSpendingError(RuntimeError):
    pass


def enabled() -> bool:
    try:
        from app.config import get_settings

        return bool(get_settings().usaspending_enabled)
    except Exception:
        return False


# ---------------------------------------------------------------- pure

def body(since: date, until: date, page: int) -> dict:
    return {"filters": {"award_type_codes": ["A", "B", "C", "D"],
                        "time_period": [{"start_date": since.isoformat(), "end_date": until.isoformat()}],
                        "naics_codes": {"require": NAICS},
                        "award_amounts": [{"lower_bound": MIN_AMOUNT}]},  # fewer pages; parse() checks again
            "fields": FIELDS, "limit": PAGE_SIZE, "page": page, "sort": "Start Date", "order": "desc"}


def family_of(description: str | None) -> str | None:
    hits = [fam for rx, fam in FAMILY_WORDS if rx.search(description or "")]
    return hits[0] if len(set(hits)) == 1 else None  # one clear area, else company-wide


def parse(results: list[dict], since: date) -> tuple[list[dict], bool]:
    """(awards starting on or after `since` and worth MIN_AMOUNT+, whether the page went older than `since`)."""
    out, older = [], False
    for r in results:
        try:
            start = date.fromisoformat(str(r.get("Start Date"))[:10])
        except ValueError:
            continue
        if start < since:
            older = True
            continue
        amount = float(r.get("Award Amount") or 0)
        if amount < MIN_AMOUNT or not r.get("Recipient Name"):
            continue
        desc = (r.get("Description") or "").strip()
        out.append({"award_id": r.get("Award ID"), "recipient": r["Recipient Name"].strip(),
                    "uei": r.get("Recipient UEI"), "amount": round(amount, 2), "start": start,
                    "end": str(r.get("End Date") or "")[:10] or None, "agency": r.get("Awarding Agency"),
                    "description": desc[:300], "naics": (r.get("NAICS") or {}).get("code"),
                    "psc": (r.get("PSC") or {}).get("code"), "family": family_of(desc),
                    "url": AWARD_URL.format(r["generated_internal_id"]) if r.get("generated_internal_id") else None})
    return out, older


def match(awards: list[dict], tracked: set[str]) -> list[dict]:
    """Awards whose recipient is a company Agent 4 tracks (by entity key), with company_key set."""
    from app.companies.entities import company_key

    out = []
    for a in awards:
        key = company_key(a["recipient"])
        if key in tracked:
            out.append({**a, "company_key": key})
    return out


# ---------------------------------------------------------------- reading and saving

def fetch(since: date, until: date, session=None, log=print, sleep=time.sleep) -> list[dict]:
    import requests

    session = session or requests.Session()
    awards: list[dict] = []
    for page in range(1, MAX_PAGES + 1):
        if page > 1:
            sleep(DELAY_SECONDS)
        resp = session.post(URL, json=body(since, until, page), timeout=TIMEOUT,
                            headers={"User-Agent": "Ziventra job-portal (agent 4 news)", "Accept": "application/json"})
        if resp.status_code == 429:
            log("[usaspending] 429 rate limited: stopping this run, the rest next run")
            break
        if resp.status_code != 200:
            raise UsaSpendingError(f"HTTP {resp.status_code}: {resp.text[:200]}")
        data = resp.json()
        got, older = parse(data.get("results") or [], since)
        awards += got
        if older or not (data.get("page_metadata") or {}).get("hasNext"):
            break
    return awards


def tracked_companies() -> set[str]:
    from app.demand.store import _mdb

    return set(_mdb()["demand_companies"].distinct("_id"))


def store(awards: list[dict], today: date | None = None, log=print) -> dict:
    """Save matched awards (company_key set) into demand_signals; idempotent by award id."""
    if not enabled():
        raise UsaSpendingError(f"saving is off: set {FLAG}=true")
    from app.demand import score
    from app.demand.store import D, _mdb
    from app.mongo import ids

    today = today or datetime.now(timezone.utc).date()
    col = _mdb()["demand_signals"]
    counts = {"new": 0, "updated": 0, "unchanged": 0}
    for a in awards:
        key = {"signal_type": SIGNAL_TYPE, "company_key": a["company_key"], "role_family": a["family"],
               "observed_on": D(a["start"])}
        row = col.find_one(key, {"evidence.award_ids": 1})
        if row is None:
            sid = ids.next_id(_mdb(), "demand_signals")
            col.insert_one({"_id": sid, "id": sid, **key, "source": SOURCE,
                            "metrics": {"recipient": a["recipient"], "amount": a["amount"], "agency": a["agency"],
                                        "descriptions": [a["description"]], "end": a["end"], "psc": a["psc"]},
                            "evidence": {"award_ids": [a["award_id"]], "urls": [a["url"]] if a["url"] else []},
                            "credibility": 100.0, "freshness": score.freshness((today - a["start"]).days),
                            "created_at": datetime.now(timezone.utc)})
            counts["new"] += 1
        elif a["award_id"] in ((row.get("evidence") or {}).get("award_ids") or []):
            counts["unchanged"] += 1
        else:
            col.update_one({"_id": row["_id"]}, {"$addToSet": {"evidence.award_ids": a["award_id"],
                                                               "evidence.urls": a["url"],
                                                               "metrics.descriptions": a["description"]},
                                                 "$inc": {"metrics.amount": a["amount"]}})
            counts["updated"] += 1
    log(f"[usaspending] saved: {counts}")
    return counts


_daily = {"day": None}


def run_daily(log=print, today: date | None = None, session=None) -> dict | None:
    """Once a UTC day after a fetch, only while USASPENDING_ENABLED is on; never raises."""
    if not enabled():
        return None
    today = today or datetime.now(timezone.utc).date()
    if _daily["day"] == today:
        return None
    _daily["day"] = today
    try:
        since = today - timedelta(days=LOOKBACK_DAYS)
        awards = fetch(since, today, session=session, log=log)
        matched = match(awards, tracked_companies())
        out = {"awards": len(awards), "matched": len(matched), **store(matched, today, log)}
    except Exception as exc:
        out = {"error": f"{exc.__class__.__name__}: {str(exc)[:200]}"}
    log(f"[usaspending] daily: {out}")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="USAspending.gov contract awards for Agent 4 (read only unless --store)")
    ap.add_argument("--days", type=int, default=LOOKBACK_DAYS)
    ap.add_argument("--store", action="store_true")
    args = ap.parse_args(argv)
    today = datetime.now(timezone.utc).date()
    awards = fetch(today - timedelta(days=args.days), today)
    matched = match(awards, tracked_companies())
    print(f"{len(awards)} new IT contract awards of ${MIN_AMOUNT:,.0f}+ in {args.days} days; {len(matched)} to companies "
          f"Agent 4 tracks")
    for a in matched[:50]:
        print(f"  {a['start']}  ${a['amount']:>14,.0f}  {a['recipient'][:40]:<40} {a['family'] or '-':<22} "
              f"{a['description'][:60]}")
    if args.store:
        store(matched, today)
    return 0


if __name__ == "__main__":
    sys.exit(main())
