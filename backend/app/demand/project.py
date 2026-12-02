"""
Agent 4 project evidence: P in the score (0-100) and corroboration (plan 4.2 / 4.4; 2 Dec). From news signals in
demand_signals (company-wide rows, role_family None, e.g. SEC EDGAR 8-K; later contract awards and press releases,
which may name a skill area).

    p_score(signals, family, today) -> {"p", "signals": [...]}       pure
    corroborated(types, p) -> bool                                    pure

Strength per kind of news (a starting heuristic, like the plan's weights; tune against buyer responses):

    contract_award 90   material_agreement 80   migration 80   expansion 60   acquisition 60
    product_launch 50   funding 50   leadership_change 40

weighed by age (full for 30 days, x0.75 up to 60, x0.5 up to NEWS_DAYS = 90, then not counted) and by fit: news
that names this skill area counts in full, company-wide news (no skill area) at COMPANY_WIDE (0.75): a contract tells
us work is coming, not which stack. Several pieces combine like independent evidence: P = 100 x (1 - product of
(1 - s/100)), so two 80s give 96, never above 100; at most PER_KIND (2) pieces of one kind count.

Corroboration (plan 4.2: "a single announcement is weak evidence; multiple independent signals can justify higher
investigation priority"): a trigger with a hiring signal (velocity or a past client hiring again) AND project evidence
(P > 0) is corroborated: Agent 4 moves a "detected" trigger to "corroborated" and writes signal.correlated.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

STRENGTH = {"contract_award": 90.0, "material_agreement": 80.0, "migration": 80.0, "expansion": 60.0,
            "acquisition": 60.0, "product_launch": 50.0, "funding": 50.0, "leadership_change": 40.0}
NEWS_DAYS = 90
COMPANY_WIDE = 0.75
PER_KIND = 2  # at most two pieces of one kind count (ten filings about one deal are not ten deals)
HIRING_TYPES = ("hiring_velocity", "demand_recurrence")
LABELS = {"contract_award": "contract award", "material_agreement": "major agreement signed",
          "migration": "technology migration", "expansion": "expansion", "acquisition": "acquisition",
          "product_launch": "product launch", "funding": "funding", "leadership_change": "leadership change"}
SOURCE_LABELS = {"sec_edgar": "SEC 8-K", "usaspending": "US federal contract, USAspending.gov"}


def _day(v) -> date | None:
    if isinstance(v, datetime):
        return v.date()
    return v if isinstance(v, date) else None


def age_factor(days: int) -> float:
    if days < 0 or days > NEWS_DAYS:
        return 0.0
    return 1.0 if days <= 30 else 0.75 if days <= 60 else 0.5


def p_score(signals: list[dict], family: str | None, today: date) -> dict:
    """signals: demand_signals rows of one company (any kind; non-news kinds are ignored). Pure."""
    used, rest = [], 1.0
    per_kind: dict[str, int] = {}
    # strongest first, so the two kept per kind are the best ones
    signals = sorted(signals, key=lambda s: -STRENGTH.get(s.get("signal_type"), 0) * age_factor(
        (today - (_day(s.get("observed_on")) or today)).days))
    for s in signals:
        kind = s.get("signal_type")
        if kind not in STRENGTH:
            continue
        fam = s.get("role_family")
        if fam is not None and fam != family:  # news about another skill area
            continue
        on = _day(s.get("observed_on"))
        f = age_factor((today - on).days) if on else 0.0
        if f <= 0:
            continue
        if per_kind.get(kind, 0) >= PER_KIND:  # the same kind again is not independent evidence
            continue
        per_kind[kind] = per_kind.get(kind, 0) + 1
        strength = STRENGTH[kind] * f * (1.0 if fam == family and fam is not None else COMPANY_WIDE)
        rest *= 1.0 - strength / 100.0
        urls = ((s.get("evidence") or {}).get("urls") or [])[:2]
        heads = [h for h in ((s.get("metrics") or {}).get("headlines") or []) if h]
        used.append({"type": kind, "on": on.isoformat(), "source": s.get("source"), "urls": urls,
                     "headline": heads[0] if heads else None, "points": round(strength, 1)})
    used.sort(key=lambda u: (-u["points"], u["on"]))
    return {"p": round(100.0 * (1.0 - rest), 1) if used else 0.0, "signals": used[:5]}


def corroborated(signal_types, p: float) -> bool:
    return p > 0 and any(t in HIRING_TYPES for t in (signal_types or []))


def describe(project: dict) -> str | None:
    """"news: major agreement signed (SEC 8-K, 2026-11-28)" for the card; with the press release's headline when read:
    'news: contract award: "Acme wins $40M cloud contract" (SEC 8-K, 2026-11-28)'."""
    sig = (project or {}).get("signals") or []
    if not sig:
        return None
    top = sig[0]
    src = SOURCE_LABELS.get(top.get("source") or "", top.get("source") or "news")
    more = f" and {len(sig) - 1} more" if len(sig) > 1 else ""
    what = LABELS.get(top["type"], top["type"])
    if top.get("headline"):
        what = f"{what}: \"{top['headline'][:120]}\""
    return f"news: {what} ({src}, {top['on']}){more}"


def load(company_keys, today: date) -> dict[str, list[dict]]:
    """News signals of these companies in the last NEWS_DAYS days (read only)."""
    from app.mongo import router as storage

    keys = sorted(set(company_keys))
    if not keys:
        return {}
    since = datetime(today.year, today.month, today.day, tzinfo=timezone.utc) - timedelta(days=NEWS_DAYS)
    out: dict[str, list[dict]] = {}
    for col in storage.collections_for_read("demand_signals"):
        for s in col.find({"company_key": {"$in": keys}, "signal_type": {"$in": list(STRENGTH)},
                           "observed_on": {"$gte": since}},
                          {"company_key": 1, "signal_type": 1, "role_family": 1, "observed_on": 1, "source": 1,
                           "evidence.urls": 1, "metrics.headlines": 1}):
            out.setdefault(s["company_key"], []).append(s)
    return out


def news_enabled() -> bool:
    """Is any news source switched on (the score's maximum is 100 then, else 70)."""
    try:
        from app.demand import edgar, usaspending

        return edgar.store_enabled() or usaspending.enabled()
    except Exception:
        return False
