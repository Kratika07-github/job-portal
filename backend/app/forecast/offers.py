"""
Agent 5: offers forecast and pipeline gap (plan 5.3 / 5.4 / 12; 2 Dec). Read only, transparent funnel arithmetic,
no LLM guess:

    E[offers] = sum over open buyer-confirmed requirements of p_i x q_i

    q_i  positions still open: the buyer's number minus offers already made on it; a requirement without a number
         counts as 1 (a conservative planning estimate, flagged `positions_estimated`)
    p_i  chance that one of its positions gets an offer, by how far it got: confirmed (no profiles yet) / submitted /
         interview (furthest sales step linked to it). Starts at PRIOR and moves to what really happened:
             p = (offers + PRIOR_WEIGHT x prior) / (resolved + PRIOR_WEIGHT)
         over requirements that reached the stage and are resolved (got an offer, or filled / cancelled); with few
         resolved ones it stays near the prior. A requirement idle for STALE_DAYS (no step, no status change) counts at
         STALE_FACTOR.

Only buyer-confirmed requirements are summed: a job posting or an Agent 4 hypothesis is never counted as demand, and
the same opening cannot count twice (one requirement, its own positions). Offers this month = sales steps "offer",
plus "placed" steps with no offer step before them for the same requirement (or company when none is named).

    month_view(today, target) -> {target, achieved, expected, range, gap, openings_needed, pipeline, probabilities,
                                   recommendations}

Recommendations come only from records we have: past clients hiring again (Trigger E), prioritized opportunities not
contacted yet, confirmed requirements without profiles (candidate supply), skill areas with many openings and few
offshore fits, requirements waiting for review. The gap is never filled by inventing requirements.
"""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone

STAGES = ("confirmed", "submitted", "interview")  # how far an open requirement got (before an offer)
PRIOR = {"confirmed": 0.20, "submitted": 0.30, "interview": 0.50}  # starting assumptions, until outcomes say more
PRIOR_WEIGHT = 10  # how many resolved requirements the prior is worth
STALE_DAYS = 45
STALE_FACTOR = 0.5
OFFER_STEPS = ("offer", "placed")
NO_SUPPLY_DAYS = 7  # a confirmed requirement without profiles after this many days: candidate supply problem
LOW_FIT_MIN_OPENINGS = 30  # a skill area with this many openings in 30 days ...
LOW_FIT_PCT = 10.0  # ... and fewer offshore fits than this share: spend less sales time there


def _aware(dt):
    return dt.replace(tzinfo=timezone.utc) if isinstance(dt, datetime) and dt.tzinfo is None else dt


def _day(v) -> date | None:
    v = _aware(v)
    return v.date() if isinstance(v, datetime) else v if isinstance(v, date) else None


# ---------------------------------------------------------------- pure arithmetic

def stage_of(steps: list[str]) -> str:
    """How far a requirement got from its linked sales steps (offer / placed are counted as offers, not a stage)."""
    if "interview" in steps:
        return "interview"
    if "submitted" in steps:
        return "submitted"
    return "confirmed"


def probabilities(resolved: list[dict]) -> dict:
    """resolved: [{"stage_reached": s, "offered": bool}] -> {stage: {"p", "prior", "resolved", "offered"}}. A requirement
    that reached "interview" also reached "submitted" and "confirmed"."""
    out = {}
    for i, stage in enumerate(STAGES):
        reached = [r for r in resolved if STAGES.index(r["stage_reached"]) >= i]
        k = sum(1 for r in reached if r["offered"])
        n = len(reached)
        p = (k + PRIOR_WEIGHT * PRIOR[stage]) / (n + PRIOR_WEIGHT)
        out[stage] = {"p": round(p, 3), "prior": PRIOR[stage], "resolved": n, "offered": k}
    return out


def expected(items: list[dict]) -> tuple[float, float, float]:
    """items: [{"p", "q"}] -> (expected offers, low, high): a range of about 8 in 10 (+-1.28 sd of independent openings)."""
    mean = sum(i["p"] * i["q"] for i in items)
    sd = math.sqrt(sum(i["q"] * i["p"] * (1 - i["p"]) for i in items))
    return round(mean, 1), round(max(0.0, mean - 1.28 * sd), 1), round(mean + 1.28 * sd, 1)


def count_offers(steps: list[dict], start: date, end: date) -> int:
    """Offers made between start and end (inclusive): "offer" steps, plus "placed" steps with no "offer" step before
    them on the same requirement (or the same company when the step names no requirement)."""
    def key(s):
        return ("req", s["requirement_id"]) if s.get("requirement_id") else ("co", s.get("company_key"))

    offers_by_key: dict = {}
    for s in steps:
        if s["stage"] == "offer":
            offers_by_key.setdefault(key(s), []).append(s["on"])
    n = 0
    for s in steps:
        if not (start <= s["on"] <= end):
            continue
        if s["stage"] == "offer":
            n += 1
        elif s["stage"] == "placed" and not any(o <= s["on"] for o in offers_by_key.get(key(s), [])):
            n += 1
    return n


# ---------------------------------------------------------------- reading the records

def _mdb():
    from app.mongo.client import main_db

    return main_db()


def _steps() -> list[dict]:
    from app.demand import outcomes
    from app.mongo import router as storage

    rows = [r for col in storage.collections_for_read(outcomes.COLLECTION)
            for r in col.find({}, {"stage": 1, "happened_on": 1, "requirement_id": 1, "company_key": 1, "trigger_id": 1,
                                   "role_family": 1})]
    return [{"stage": r["stage"], "on": _day(r["happened_on"]), "requirement_id": r.get("requirement_id"),
             "company_key": r.get("company_key"), "trigger_id": r.get("trigger_id"), "role_family": r.get("role_family")}
            for r in rows if _day(r.get("happened_on"))]


def pipeline(today: date, steps: list[dict] | None = None) -> tuple[list[dict], dict]:
    """(open requirements with p and q, the stage probabilities used)."""
    from app.demand import requirements as req

    steps = _steps() if steps is None else steps
    by_req: dict[int, list[dict]] = {}
    for s in steps:
        if s.get("requirement_id"):
            by_req.setdefault(s["requirement_id"], []).append(s)
    docs = list(_mdb()[req.COLLECTION].find({"confirmed_at": {"$ne": None}}, {"history": 0}))

    resolved = []
    for d in docs:
        mine = by_req.get(d["_id"], [])
        offered = any(s["stage"] in OFFER_STEPS for s in mine)
        if offered or d["status"] in ("filled", "cancelled"):
            resolved.append({"stage_reached": stage_of([s["stage"] for s in mine]), "offered": offered})
    probs = probabilities(resolved)

    items = []
    for d in docs:
        if d["status"] not in req.ACTIVE:
            continue
        mine = by_req.get(d["_id"], [])
        offers_made = sum(1 for s in mine if s["stage"] in OFFER_STEPS)
        estimated = not d.get("positions")
        q = max((d.get("positions") or 1) - offers_made, 0)
        if q == 0:
            continue
        stage = stage_of([s["stage"] for s in mine])
        last = max([_day(d.get("status_changed_at")) or today] + [s["on"] for s in mine])
        stale = (today - last).days > STALE_DAYS
        p = probs[stage]["p"] * (STALE_FACTOR if stale else 1.0)
        items.append({"requirement_id": d["_id"], "company": d.get("company"), "title": d.get("title"),
                      "role_family": d.get("role_family"), "status": d["status"], "stage": stage,
                      "q": q, "positions_estimated": estimated, "offers_made": offers_made, "p": round(p, 3),
                      "expected": round(p * q, 2), "stale": stale, "last_activity": last.isoformat(),
                      "days_since_confirmed": (today - (_day(d.get("confirmed_at")) or today)).days})
    items.sort(key=lambda i: -i["expected"])
    return items, probs


def _area(family: str) -> str:
    from app.demand import projects

    label = projects.label(family)
    return label[:1].upper() + label[1:]


def recommendations(today: date, items: list[dict]) -> list[dict]:
    """What to do about the gap, from our own records only."""
    from app.demand import settings
    from app.demand.command_center import overview

    mdb = _mdb()
    out = []
    trig = mdb["demand_triggers"]
    open_flt = {"status": {"$in": list(settings.OPEN_STATUSES)}, "excluded_reason": None}

    past = list(trig.find({**open_flt, "signal_types": "demand_recurrence"}, {"company": 1}).sort("score", -1).limit(5))
    n_past = trig.count_documents({**open_flt, "signal_types": "demand_recurrence"})
    if n_past:
        out.append({"kind": "past_clients", "count": n_past,
                    "title": f"Ask {n_past} past client{'s' if n_past != 1 else ''} hiring again for their current requirements",
                    "detail": ", ".join(t.get("company") or "" for t in past),
                    "link": "/opportunities?rel=past_client"})

    not_contacted = {**open_flt, "status": "prioritized", "outcome_stage": None}
    n_new = trig.count_documents(not_contacted)
    if n_new:
        top = list(trig.find(not_contacted, {"company": 1}).sort("score", -1).limit(5))
        out.append({"kind": "contact_prioritized", "count": n_new,
                    "title": f"Contact {n_new} prioritized opportunit{'ies' if n_new != 1 else 'y'} nobody has contacted yet",
                    "detail": "Best first: " + ", ".join(t.get("company") or "" for t in top),
                    "link": "/opportunities?status=prioritized&sales=none"})

    no_supply = [i for i in items if i["stage"] == "confirmed" and i["days_since_confirmed"] > NO_SUPPLY_DAYS]
    if no_supply:
        pos = sum(i["q"] for i in no_supply)
        out.append({"kind": "candidate_supply", "count": len(no_supply),
                    "title": f"Candidate supply: {len(no_supply)} confirmed requirement{'s' if len(no_supply) != 1 else ''} "
                             f"({pos} position{'s' if pos != 1 else ''}) with no profiles after {NO_SUPPLY_DAYS} days",
                    "detail": ", ".join(f"{i['company']}: {i['title']}" for i in no_supply[:4]),
                    "link": "/requirements?status=active"})

    stale = [i for i in items if i["stale"]]
    if stale:
        out.append({"kind": "requalify", "count": len(stale),
                    "title": f"Re-qualify {len(stale)} requirement{'s' if len(stale) != 1 else ''} with no activity for "
                             f"{STALE_DAYS}+ days (counted at half)",
                    "detail": ", ".join(f"{i['company']}: {i['title']}" for i in stale[:4]),
                    "link": "/requirements?status=active"})

    pending = mdb["requirements"].count_documents({"status": "pending_review"})
    if pending:
        out.append({"kind": "review", "count": pending,
                    "title": f"Admins: review {pending} requirement{'s' if pending != 1 else ''} waiting (they are not "
                             f"counted until confirmed)", "detail": "", "link": "/requirements?status=pending_review"})

    cc = overview(30, today=today)
    low = [f for f in cc["by_role_family"] if f["role_family"] not in ("unknown", "tech_other")
           and f["openings"] >= LOW_FIT_MIN_OPENINGS and 100.0 * f["offshore_fits"] / f["openings"] < LOW_FIT_PCT]
    best = sorted((f for f in cc["by_role_family"] if f["role_family"] not in ("unknown", "tech_other")
                   and f["offshore_fits"] > 0), key=lambda f: -f["offshore_fits"])[:3]
    if best:
        out.append({"kind": "focus_areas", "count": len(best),
                    "title": "Focus on the skill areas with the most offshore fits (last 30 days)",
                    "detail": ", ".join(f"{_area(f['role_family'])} {f['offshore_fits']}" for f in best),
                    "link": "/command-center?offshore=fits"})
    if low:
        out.append({"kind": "low_fit", "count": len(low),
                    "title": "Spend less time where volume is high but offshore fit is low",
                    "detail": ", ".join(f"{_area(f['role_family'])}: {f['offshore_fits']} of {f['openings']}"
                                        for f in low[:4]),
                    "link": "/command-center"})
    return out


def month_view(today: date | None = None, target: int | None = None) -> dict:
    from app.config import get_settings

    today = today or datetime.now(timezone.utc).date()
    target = get_settings().offer_target_monthly if target is None else target
    start = today.replace(day=1)
    next_month = (start + timedelta(days=32)).replace(day=1)
    steps = _steps()
    achieved = count_offers(steps, start, today)
    items, probs = pipeline(today, steps)
    exp, low, high = expected(items)
    forecast = round(achieved + exp, 1)
    gap = max(0.0, round(target - forecast, 1))
    p_new = probs["confirmed"]["p"]
    resolved = probs["confirmed"]["resolved"]
    return {
        "month": start.strftime("%Y-%m"), "today": today.isoformat(), "days_left": (next_month - today).days - 1,
        "target": target, "achieved": achieved, "expected_from_pipeline": exp, "range": [low, high],
        "forecast": forecast, "gap": gap,
        # plan 12: openings needed = gap / chance that a new confirmed opening becomes an offer
        "openings_needed": math.ceil(gap / p_new) if gap and p_new else 0,
        "p_new_opening": p_new,
        "calibration": {"resolved_requirements": resolved,
                        "state": "assumptions" if resolved < PRIOR_WEIGHT else "learning",
                        "note": (f"Chances are starting assumptions ({resolved} of {PRIOR_WEIGHT} finished requirements "
                                 f"so far); they move to real results as requirements finish.")
                        if resolved < PRIOR_WEIGHT else
                        f"Chances come from {resolved} finished requirements, smoothed towards the starting assumptions."},
        "probabilities": probs,
        "pipeline": items,
        "positions_open": sum(i["q"] for i in items),
        "positions_estimated": sum(1 for i in items if i["positions_estimated"]),
        "recommendations": recommendations(today, items),
        "timing_note": "The pipeline number has no timing yet: it is what the open requirements are expected to give, "
                       "not only this month.",
    }
