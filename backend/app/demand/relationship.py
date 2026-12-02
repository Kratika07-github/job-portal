"""
Agent 4 relationship strength (R in the score) and Trigger E, "existing partner demand recurrence" (2 Dec).

R (0-100) = what Ziventra already has with the company, from our own records only (never guessed):

    contact in the contact sheet (vendor_contacts)          15
    sales step contacted / reply / meeting                  20 / 40 / 55
    sales step submitted / interview / offer / placed       70 / 85 / 95 / 100
    a buyer-confirmed requirement (app/demand/requirements)  75   (not once it is cancelled)

The strongest item counts, weighed by age: full for RECENT_DAYS, then AGED_FACTOR, after OLD_DAYS OLD_FACTOR (a contact
in the sheet does not age). A "no" stops it: when the company's latest closed sales step is lost for no_offshore, or
the eligibility memory (Agent 3) says "no", R is at most NO_OFFSHORE_CAP, whatever came before.

Trigger E fires for a company x skill area when the company had past demand with us (a confirmed requirement, or a
submitted / interview / placed step, in the last RECURRENCE_DAYS) in that skill area (an item without a skill area
counts for every area) and it has at least one new opening there in the last 14 days. It needs no acceleration:
the point is to tell the account owner early, so an E trigger is prioritized whatever its score.

    score(items, today, said_no_on) -> {"r", "level", "basis", ...}        pure
    recurrence(items, family, today) -> the past demand items it rests on    pure
    load(company_keys, today) -> {company_key: {"items": [...], "said_no_on": date | None, "owner": user id}}
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from app.demand import settings

POINTS = {"contact": 15.0, "contacted": 20.0, "reply": 40.0, "meeting": 55.0, "submitted": 70.0, "requirement": 75.0,
          "interview": 85.0, "offer": 95.0, "placed": 100.0}
LABELS = {"contact": "contact in our sheet", "contacted": "we contacted them", "reply": "they replied",
          "meeting": "meeting held", "submitted": "profiles submitted", "requirement": "buyer-confirmed requirement",
          "interview": "interview", "offer": "offer made", "placed": "placement"}
PAST_DEMAND = ("requirement", "submitted", "interview", "offer", "placed")  # what Trigger E rests on
NOT_COUNTED = ("cancelled", "rejected")  # requirement statuses that never count (2 Dec: a cancelled test entry did)


def _day(value) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return None


def age_factor(on: date | None, today: date) -> float:
    if on is None:
        return 1.0
    days = (today - on).days
    if days <= settings.R_RECENT_DAYS:
        return 1.0
    if days <= settings.R_OLD_DAYS:
        return settings.R_AGED_FACTOR
    return settings.R_OLD_FACTOR


def score(items: list[dict], today: date, said_no_on: date | None = None) -> dict:
    """R for one company. items: {"kind", "on" (date or None), "role_family", "by_user"}. Pure."""
    best, basis = 0.0, None
    for it in items:
        points = POINTS.get(it["kind"], 0.0) * (1.0 if it["kind"] == "contact" else age_factor(it.get("on"), today))
        if points > best or (points == best and basis and (it.get("on") or date.min) > (basis.get("on") or date.min)):
            best, basis = points, it
    capped = said_no_on is not None and best > settings.R_NO_OFFSHORE_CAP
    r = min(best, settings.R_NO_OFFSHORE_CAP) if said_no_on is not None else best
    return {"r": round(r, 1), "level": basis["kind"] if basis else None,
            "basis_on": basis["on"].isoformat() if basis and basis.get("on") else None,
            "said_no_on": said_no_on.isoformat() if said_no_on else None, "capped": capped}


def describe(rel: dict) -> str | None:
    """One line for the card, e.g. "Relationship: placement (12 Oct 2026)"."""
    if not rel or not rel.get("level"):
        return None
    when = f" ({rel['basis_on']})" if rel.get("basis_on") else ""
    line = f"Relationship: {LABELS[rel['level']]}{when}"
    if rel.get("said_no_on"):
        line += f"; but they said no to offshore on {rel['said_no_on']}"
    return line


def recurrence(items: list[dict], family: str, today: date) -> list[dict]:
    """Past demand in this skill area (or with no skill area) within RECURRENCE_DAYS, newest first. Pure."""
    since = today - timedelta(days=settings.RECURRENCE_DAYS)
    hits = [it for it in items if it["kind"] in PAST_DEMAND and it.get("on") and it["on"] >= since
            and (it.get("role_family") in (None, family))]
    return sorted(hits, key=lambda it: it["on"], reverse=True)


# ---------------------------------------------------------------- database (read only)

def _mdb():
    from app.mongo.client import main_db

    return main_db()


def load(company_keys, today: date) -> dict[str, dict]:
    """Our own records per company: contacts, sales steps, confirmed requirements, offshore "no" answers."""
    from app.demand import outcomes
    from app.eligibility import memory
    from app.mongo import router as storage
    from app.targets.contacts import normalize_name

    keys = sorted(set(company_keys))
    out: dict[str, dict] = {k: {"items": [], "said_no_on": None, "owner": None} for k in keys}
    if not keys:
        return out
    mdb = _mdb()
    comps = {c["_id"]: c for c in mdb["demand_companies"].find({"_id": {"$in": keys}},
                                                                 {"company": 1, "target_id": 1})}

    # contacts: by the sheet's vendor name, or by the target the company matched
    by_name = {normalize_name(c.get("company") or k): k for k, c in comps.items()}
    by_name.update({normalize_name(k): k for k in keys if normalize_name(k) not in by_name})
    by_target = {c["target_id"]: k for k, c in comps.items() if c.get("target_id") is not None}
    for vc in mdb["vendor_contacts"].find({"$or": [{"vendor_key": {"$in": sorted(by_name)}},
                                                    {"target_id": {"$in": sorted(by_target)}}]},
                                          {"vendor_key": 1, "target_id": 1}):
        key = by_name.get(vc.get("vendor_key")) or by_target.get(vc.get("target_id"))
        if key and not any(it["kind"] == "contact" for it in out[key]["items"]):
            out[key]["items"].append({"kind": "contact", "on": None, "role_family": None, "by_user": None})

    # sales steps (history collection: every cluster); the latest closed step decides a "no"
    steps = [r for col in storage.collections_for_read(outcomes.COLLECTION)
             for r in col.find({"company_key": {"$in": keys}},
                               {"company_key": 1, "stage": 1, "happened_on": 1, "role_family": 1, "by_user": 1,
                                "lost_reason": 1})]
    steps.sort(key=lambda r: (r["happened_on"], r["_id"]))
    for r in steps:
        rec, on = out[r["company_key"]], _day(r["happened_on"])
        if r["stage"] == "lost":
            rec["said_no_on"] = on if r.get("lost_reason") == "no_offshore" else rec["said_no_on"]
            continue
        if r["stage"] in ("placed", "contacted") and rec["said_no_on"] and on and on > rec["said_no_on"]:
            rec["said_no_on"] = None  # a newer track (contacted again, or even placed) replaces the old "no"
        rec["items"].append({"kind": r["stage"], "on": on, "role_family": r.get("role_family"),
                             "by_user": r.get("by_user")})

    # buyer-confirmed requirements (confirmed at some point, not cancelled since: a wrong entry or work that stopped)
    for q in mdb["requirements"].find({"company_key": {"$in": keys}, "confirmed_at": {"$ne": None},
                                       "status": {"$nin": list(NOT_COUNTED)}},
                                      {"company_key": 1, "confirmed_at": 1, "role_family": 1, "created_by": 1}):
        out[q["company_key"]]["items"].append({"kind": "requirement", "on": _day(q["confirmed_at"]),
                                               "role_family": q.get("role_family"), "by_user": q.get("created_by")})

    # Agent 3 eligibility memory: the company told us "no delivery from India"
    for k, doc in memory.get_many(keys).items():
        no_on = memory.said_no(doc, today)  # a valid company-wide "no" (a skill-area one does not cap R)
        if no_on:
            out[k]["said_no_on"] = out[k]["said_no_on"] or no_on

    for rec in out.values():  # account owner: whoever logged the newest step / requirement
        dated = [it for it in rec["items"] if it.get("on") and it.get("by_user") is not None]
        rec["owner"] = max(dated, key=lambda it: it["on"])["by_user"] if dated else None
    return out


def past_demand_companies(today: date) -> set[str]:
    """Companies with past demand inside RECURRENCE_DAYS (the only ones Trigger E can fire for): a small set."""
    from app.demand import outcomes
    from app.mongo import router as storage

    since = datetime(today.year, today.month, today.day) - timedelta(days=settings.RECURRENCE_DAYS)
    keys = {q["company_key"] for q in _mdb()["requirements"].find(
        {"confirmed_at": {"$gte": since}, "status": {"$nin": list(NOT_COUNTED)}}, {"company_key": 1})}
    for col in storage.collections_for_read(outcomes.COLLECTION):
        keys |= {r["company_key"] for r in col.find({"stage": {"$in": ["submitted", "interview", "offer", "placed"]},
                                                     "happened_on": {"$gte": since}}, {"company_key": 1})}
    return keys
