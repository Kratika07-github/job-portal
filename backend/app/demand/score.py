"""
Agent 4 velocity (Trigger C) and the trigger score: pure functions, no database (store.py applies them).

    V = (R/14 + k) / (B/56 + k)                      R = new openings in 14 days, B = in the 56 days before, k = 0.05
    T = 0.30P + 0.25H + 0.20R + 0.15F + 0.10C        P from news (project.py, 2 Dec; 0 while no news source is
                                                      on: max 70); R from our own records (relationship.py); F provisional
"""

from __future__ import annotations

from app.demand import projects, settings
from app.companies.entities import raw_key

_EXCLUDED_KEYS = {raw_key(name) for name in settings.EXCLUDED_COMPANIES}


def excluded_from_triggers(company_key: str, family: str | None) -> bool:
    """Aggregators and the vague tech_other family never become triggers (settings.EXCLUDED_*)."""
    return company_key in _EXCLUDED_KEYS or family in settings.EXCLUDED_FAMILIES


def velocity(recent: int, baseline: int, baseline_days: int | None = None) -> float:
    """Daily rate of the last 14 days over the daily rate of the baseline. baseline_days = days the baseline really
    covers (recorded days since the company's history began, at most BASELINE_DAYS): dividing a 2-week baseline by 56
    days would make the old rate 4x too low and every company look like it is accelerating."""
    k = settings.SMOOTHING_PER_DAY
    days = settings.BASELINE_DAYS if baseline_days is None else max(1, min(baseline_days, settings.BASELINE_DAYS))
    return (recent / settings.RECENT_DAYS + k) / (baseline / days + k)


def evaluate(recent: int, baseline: int, history_days: int, baseline_days: int | None = None,
             min_recent: int | None = None, acceleration_v: float | None = None) -> dict:
    """Does Trigger C fire? Under MIN_HISTORY_DAYS, or with fewer than MIN_BASELINE_DAYS recorded baseline days
    (young history, days without a record), only a burst counts (low_history)."""
    v = velocity(recent, baseline, baseline_days)
    low = history_days < settings.MIN_HISTORY_DAYS or (
        baseline_days is not None and baseline_days < settings.MIN_BASELINE_DAYS)
    # min_recent / acceleration_v: other thresholds for the tuning report's "what if" (tuning.py); None = settings
    if recent < (settings.MIN_RECENT if min_recent is None else min_recent):
        fires = False
    elif low:
        fires = recent >= settings.LOW_HISTORY_MIN_RECENT
    else:
        fires = v >= (settings.ACCELERATION_V if acceleration_v is None else acceleration_v)
    return {"velocity": round(v, 2), "low_history": low, "fires": fires}


def h_score(v: float, recent: int, low_history: bool) -> float:
    """Hiring activity 0-100: acceleration (60, not under low history) + volume (40)."""
    accel = 0.0 if low_history else 60.0 * min(1.0, max(0.0, (v - 1.0) / 3.0))
    volume = 40.0 * min(1.0, recent / 20.0)
    return round(accel + volume, 1)


def f_score(recent: int, classes: dict) -> float:
    """Offshore feasibility 0-100 (provisional): average of the recent openings' Agent 3 class points."""
    if recent <= 0:
        return 0.0
    counted = sum(classes.get(c, 0) for c in settings.F_POINTS)
    points = sum(settings.F_POINTS[c] * classes.get(c, 0) for c in settings.F_POINTS)
    points += settings.F_UNASSESSED * max(0, recent - counted)
    return round(points / max(recent, counted), 1)


def credibility(sources) -> float:
    own = [s for s in sources if s and s not in settings.BOARD_SOURCES]
    return settings.CREDIBILITY_OWN if own else settings.CREDIBILITY_BOARD


def freshness(days_since_newest: int) -> float:
    for limit, points in settings.FRESHNESS:
        if days_since_newest <= limit:
            return points
    return settings.FRESHNESS_OLD


def c_score(cred: float, fresh: float) -> float:
    return round((cred + fresh) / 2.0, 1)


def total(h: float, f: float, c: float, p: float = 0.0, r: float = 0.0) -> float:
    w = settings.WEIGHTS
    return round(w["p"] * p + w["h"] * h + w["r"] * r + w["f"] * f + w["c"] * c, 1)


def excluded_reason(recent: int, restricted: int) -> str | None:
    if recent > 0 and restricted / recent >= settings.EXCLUDE_RESTRICTED_SHARE:
        return f"{restricted} of {recent} recent openings Restricted"
    return None


def why(family: str, recent: int, baseline: int, metrics: dict, classes: dict, demand_kind: str,
        recurrence: list | None = None, relationship: dict | None = None, project: dict | None = None) -> str:
    """One plain line for the card. recurrence: Trigger E's past demand items (newest first)."""
    from app.demand import relationship as rel_mod

    name = projects.label(family)
    if recurrence:
        past = recurrence[0]
        head = (f"Past client: {rel_mod.LABELS.get(past['kind'], past['kind'])} on {past['on']}; now {recent} new "
                f"{name} opening{'s' if recent != 1 else ''} in {settings.RECENT_DAYS} days")
    elif metrics.get("low_history"):  # Kratika, 27 Nov: say plainly that this is volume, not acceleration
        head = (f"{recent} new {name} openings in {settings.RECENT_DAYS} days. Hiring volume, not acceleration: "
                f"the first ~4 weeks have no history to compare with")
    else:
        head = (f"{recent} new {name} openings in {settings.RECENT_DAYS} days vs {baseline} in the "
                f"{settings.BASELINE_DAYS} days before (rate x{metrics['velocity']:.1f})")
    parts = [f"{classes.get(c, 0)} {c}" for c in settings.F_POINTS if classes.get(c)]
    tail = f"; {', '.join(parts)}" if parts else ""
    note = "; staffing firm: demand of its clients" if demand_kind == "client_demand" else ""
    line = rel_mod.describe(relationship or {}) if not recurrence else None
    if recurrence and (relationship or {}).get("said_no_on"):
        line = f"but they said no to offshore on {relationship['said_no_on']}"
    from app.demand import project as project_mod

    news = project_mod.describe(project or {})
    return head + tail + note + (f"; {line[0].lower() + line[1:]}" if line else "") + (f"; {news}" if news else "")


def next_action(company: str, family: str, demand_kind: str, recurring: bool = False) -> str:
    name = projects.label(family)
    if recurring:  # Trigger E (plan 4.1): the account owner asks the known buyer first
        return f"Account owner: ask your contact at {company} for current {name} requirements"
    if demand_kind == "client_demand":
        return f"Ask {company} which client needs {name} capacity and whether offshore delivery is accepted"
    return f"Qualify whether {company} is open to offshore subcontract capacity for {name}"
