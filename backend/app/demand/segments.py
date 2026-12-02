"""
Demand Opportunity Matrix (System 1 plan 5.1 / 5.2; 2 Dec): demand and sales results per segment, so sales time goes
where verified openings and offers come from, not where most postings are. Read only.

    matrix(days, by, today) -> {"rows": [...], "totals": {...}, "by": [...], "sales_by_ok": bool, ...}

A segment is any mix of these dimensions (by, 1 to 3 of them):

    role_family   skill area (Agent 2)
    country       the opening's country (ledger, stored from 2 Dec)
    client_type   end_client / staffing / si / msp from the target lists (company_type); "not_listed" when the
                  company is not on a target list (most companies)
    engagement    permanent / contract / contract_to_hire / ... (Agent 2, ledger from 2 Dec)

Per segment, from unique openings first seen in the last `days` days: openings, offshore fits (Eligible + Likely),
fit rate, accounts (companies with openings) and accounts with a fit. From our own sales records in the same days
(sales steps and buyer-confirmed requirements), by company and skill area: companies contacted, companies that
replied, requirements confirmed, offers (offer / placed steps), and the rates between them. Sales records carry no
country or engagement, so with those dimensions the sales columns are left out (sales_by_ok = false), never guessed.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

DIMENSIONS = ("role_family", "country", "client_type", "engagement")
SALES_DIMENSIONS = ("role_family", "client_type")
CLIENT_TYPES = {"end_client": "End client / product", "staffing": "Staffing firm", "si": "Systems integrator",
                "msp": "MSP / VMS", "not_listed": "Not on a target list"}
FITS = ("Eligible", "Likely")
REPLIED = ("reply", "meeting", "submitted", "interview", "offer", "placed")
OFFERS = ("offer", "placed")
MIN_N = 5  # a rate on fewer than this many is shown as counts only (rate None)


def client_type(company_type: str | None) -> str:
    kind = (company_type or "").lower()
    if not kind:
        return "not_listed"
    if "msp" in kind or "vms" in kind:
        return "msp"
    if "integrator" in kind or kind.startswith("si"):
        return "si"
    if "staff" in kind or "recruit" in kind:
        return "staffing"
    return "end_client"


def _rate(a: int, b: int) -> float | None:
    return round(100.0 * a / b, 1) if b >= MIN_N else None


def _D(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=timezone.utc)


def _mdb():
    from app.mongo.client import main_db

    return main_db()


def group_openings(rows: list[dict], by: tuple[str, ...]) -> dict[tuple, dict]:
    """Ledger rows (with client_type set) -> per segment counts (pure)."""
    out: dict[tuple, dict] = {}
    for r in rows:
        key = tuple(r.get(d) or "unknown" for d in by)
        s = out.setdefault(key, {"openings": 0, "offshore_fits": 0, "eligible": 0, "_acc": set(), "_fit_acc": set()})
        s["openings"] += 1
        fit = r.get("offshore_class") in FITS
        s["offshore_fits"] += fit
        s["eligible"] += r.get("offshore_class") == "Eligible"
        s["_acc"].add(r.get("company_key"))
        if fit:
            s["_fit_acc"].add(r.get("company_key"))
    for s in out.values():
        s["accounts"] = len(s.pop("_acc"))
        s["accounts_with_fits"] = len(s.pop("_fit_acc"))
        s["fit_rate"] = round(100.0 * s["offshore_fits"] / s["openings"], 1) if s["openings"] else None
    return out


def group_sales(steps: list[dict], reqs: list[dict], by: tuple[str, ...]) -> dict[tuple, dict]:
    """Sales steps and confirmed requirements (with role_family / client_type set) -> per segment (pure). Companies
    are counted once per segment (a company contacted twice is one contact)."""
    acc: dict[tuple, dict] = defaultdict(lambda: {"contacted": set(), "replied": set(), "requirements": 0, "offers": 0})
    for s in steps:
        key = tuple(s.get(d) or "unknown" for d in by)
        a = acc[key]
        a["contacted"].add(s["company_key"])
        if s["stage"] in REPLIED:
            a["replied"].add(s["company_key"])
        if s["stage"] in OFFERS:
            a["offers"] += 1
    for q in reqs:
        key = tuple(q.get(d) or "unknown" for d in by)
        acc[key]["requirements"] += 1
        acc[key]["contacted"].add(q["company_key"])  # a buyer who gave a requirement was talked to
        acc[key]["replied"].add(q["company_key"])
    out = {}
    for key, a in acc.items():
        c, r = len(a["contacted"]), len(a["replied"])
        out[key] = {"contacted": c, "replied": r, "requirements": a["requirements"], "offers": a["offers"],
                    "response_rate": _rate(r, c), "requirement_rate": _rate(a["requirements"], c),
                    "offer_rate": _rate(a["offers"], a["requirements"])}
    return out


def matrix(days: int = 90, by: tuple[str, ...] = ("role_family", "client_type"), today: date | None = None) -> dict:
    from app.demand import outcomes
    from app.mongo import router as storage

    by = tuple(d for d in by if d in DIMENSIONS)[:3] or ("role_family",)
    today = today or datetime.now(timezone.utc).date()
    since = _D(today - timedelta(days=days - 1))
    mdb = _mdb()
    types = {c["_id"]: client_type(c.get("company_type"))
             for c in mdb["demand_companies"].find({}, {"company_type": 1})}

    rows = list(mdb["opening_ledger"].find({"first_seen_on": {"$gte": since}},
                                           {"company_key": 1, "role_family": 1, "country": 1, "engagement": 1,
                                            "offshore_class": 1}))
    for r in rows:
        r["client_type"] = types.get(r.get("company_key"), "not_listed")
    seg = group_openings(rows, by)

    sales_ok = all(d in SALES_DIMENSIONS for d in by)
    sales: dict[tuple, dict] = {}
    if sales_ok:
        steps = [s for col in storage.collections_for_read(outcomes.COLLECTION)
                 for s in col.find({"happened_on": {"$gte": since}},
                                   {"company_key": 1, "stage": 1, "role_family": 1})]
        reqs = list(mdb["requirements"].find({"confirmed_at": {"$gte": since}, "status": {"$nin": ["cancelled", "rejected"]}},
                                             {"company_key": 1, "role_family": 1}))
        for x in steps + reqs:
            x["client_type"] = types.get(x.get("company_key"), "not_listed")
        sales = group_sales(steps, reqs, by)

    out_rows = []
    for key in set(seg) | set(sales):
        o = seg.get(key) or {"openings": 0, "offshore_fits": 0, "eligible": 0, "accounts": 0, "accounts_with_fits": 0,
                             "fit_rate": None}
        row = {"segment": dict(zip(by, key)), **o}
        if sales_ok:
            row.update(sales.get(key) or {"contacted": 0, "replied": 0, "requirements": 0, "offers": 0,
                                          "response_rate": None, "requirement_rate": None, "offer_rate": None})
        out_rows.append(row)
    # plan 5.2: offers and verified (buyer-confirmed) openings first, then offshore fits; never raw posting volume
    out_rows.sort(key=lambda r: (-r.get("offers", 0), -r.get("requirements", 0), -r["offshore_fits"], -r["openings"]))
    totals = {k: sum(r.get(k, 0) or 0 for r in out_rows)
              for k in ("openings", "offshore_fits", "eligible", "requirements", "offers")}
    totals["fit_rate"] = round(100.0 * totals["offshore_fits"] / totals["openings"], 1) if totals["openings"] else None
    known = sum(1 for r in rows if r.get("client_type") != "not_listed")
    return {"days": days, "since": since.date().isoformat(), "by": list(by), "sales_by_ok": sales_ok,
            "rows": out_rows, "totals": totals, "client_types": CLIENT_TYPES,
            "notes": {"client_type_known_pct": round(100.0 * known / len(rows), 1) if rows else None,
                      "engagement_known_pct": round(100.0 * sum(1 for r in rows if r.get("engagement")) / len(rows), 1)
                      if rows else None,
                      "country_known_pct": round(100.0 * sum(1 for r in rows if r.get("country")) / len(rows), 1)
                      if rows else None,
                      "min_n": MIN_N}}
