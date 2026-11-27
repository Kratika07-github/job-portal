"""
K3: Agent 2's Job Intelligence on the Jobs page (read only; Agent 2 writes job_intel).

    tags(rows)              -> {job_id: JobTags}  short labels for the list (role family, level, work model, ...)
    insights(intel, dups)   -> JobInsights        the "Job insights" block of one job
    intel_filters(...)      -> SQL conditions on Job.id for the Jobs page filters

Pure helpers have no database code and are tested in tests/test_jobs_intel.py.
"""

from __future__ import annotations

CURRENCY_SIGN = {"USD": "$", "GBP": "£", "EUR": "€", "INR": "₹", "CAD": "C$", "AUD": "A$", "NZD": "NZ$", "SGD": "S$",
                 "HKD": "HK$"}
PERIOD_SHORT = {"hour": "/hr", "day": "/day", "week": "/wk", "month": "/mo", "year": "/yr"}
RESTRICTION_LABELS = {
    "us_citizenship": "US citizens only", "green_card_or_citizen": "Green card or citizen",
    "security_clearance": "Security clearance", "work_authorization": "Work authorization required",
    "no_sponsorship": "No visa sponsorship", "w2_only": "W2 only", "no_c2c": "No C2C",
    "no_agencies": "No agencies", "local_only": "Local candidates only", "onsite_required": "Onsite required",
}
OPEN_LABELS = {"c2c_accepted": "C2C accepted", "vendors_welcome": "Vendors welcome", "contractors_welcome": "Contractors welcome",
               "1099_accepted": "1099 accepted"}


def _value(field):
    """Agent 2 fields are {"value", "source", "evidence"} (or a plain value)."""
    return field.get("value") if isinstance(field, dict) else field


def _evidence(field) -> str | None:
    return field.get("evidence") if isinstance(field, dict) else None


def _amount(n: float, currency: str | None) -> str:
    if currency == "INR" and n >= 100_000:
        return f"{n / 100_000:g}L"  # lakh
    if n >= 1000:
        return f"{n / 1000:g}k"
    return f"{n:g}"


def rate_text(commercial) -> str | None:
    """'$70–80/hr', '₹25–28L/yr', '€55.5k/yr' from Agent 2's commercial field; None when there is no rate."""
    v = _value(commercial)
    if not isinstance(v, dict) or v.get("min") is None:
        return None
    cur = (v.get("currency") or "").upper() or None
    sign = CURRENCY_SIGN.get(cur or "", f"{cur} " if cur else "")
    lo, hi = float(v["min"]), v.get("max")
    low = _amount(lo, cur)
    if hi is not None and float(hi) != lo:
        high = _amount(float(hi), cur)
        if low[-1:] in ("k", "L") and low[-1:] == high[-1:]:
            low = low[:-1]  # "120–150k", not "120k–150k"
        text = f"{sign}{low}–{high}"
    else:
        text = sign + low
    return text + PERIOD_SHORT.get(v.get("period") or "", "")


def labelled(items: dict | None, labels: dict) -> list[dict]:
    """{"w2_only": {...evidence}} -> [{"key", "label", "evidence"}]."""
    out = []
    for key, field in (items or {}).items():
        if _value(field) in (False, None):
            continue
        out.append({"key": key, "label": labels.get(key, key.replace("_", " ").capitalize()), "evidence": _evidence(field)})
    return out


def skill_labels(skills, level: str) -> list[str]:
    return [s.get("label") or s.get("id") for s in ((skills or {}).get(level) or []) if isinstance(s, dict)]


def tags_from(rec, duplicates: int = 0) -> dict:
    """List-card labels from a job_intel row (columns + data)."""
    data = rec.data or {}
    return {"role_family": rec.role_family, "is_tech": rec.is_tech, "seniority": rec.seniority,
            "work_model": rec.work_model, "engagement": rec.engagement, "rate": rate_text(data.get("commercial")),
            "duplicates": duplicates, "restricted": bool(rec.has_restriction)}


def insights_from(rec, duplicates: list[dict]) -> dict:
    """The "Job insights" block of one job (labels + the JD line behind each value)."""
    data = rec.data or {}
    exp = _value(data.get("experience_years")) or {}
    dur = _value(data.get("duration")) or {}
    countries = [str(_value(c)) for c in (data.get("eligible_countries") or []) if _value(c)]
    return {
        "role_family": rec.role_family, "is_tech": rec.is_tech,
        "seniority": rec.seniority, "seniority_evidence": _evidence(data.get("seniority")),
        "work_model": rec.work_model, "work_model_evidence": _evidence(data.get("work_model")),
        "engagement": rec.engagement, "engagement_evidence": _evidence(data.get("engagement")),
        "experience_min": exp.get("min") if isinstance(exp, dict) else None,
        "experience_max": exp.get("max") if isinstance(exp, dict) else None,
        "duration": f"{dur.get('value')} {dur.get('unit')}s" if isinstance(dur, dict) and dur.get("value") else None,
        "positions": rec.positions_explicit,
        "skills_mandatory": skill_labels(data.get("skills"), "mandatory"),
        "skills_preferred": skill_labels(data.get("skills"), "preferred"),
        "certifications": [c.get("label") for c in (data.get("certifications") or []) if isinstance(c, dict)],
        "rate": rate_text(data.get("commercial")), "rate_evidence": _evidence(data.get("commercial")),
        "restrictions": labelled(data.get("restrictions"), RESTRICTION_LABELS),
        "open_to": labelled(data.get("contracting_open"), OPEN_LABELS),
        "countries": [c.replace("only:", "only ") for c in countries],
        "duplicates": duplicates,
        "rules_version": rec.rules_version,
    }


def split(value: str | None) -> list[str]:
    return [v.strip() for v in (value or "").split(",") if v.strip()]


def intel_conditions(tech: bool, role_family, work_model, engagement, seniority) -> list:
    """Conditions on job_intel for the Jobs page filters (empty when no Agent 2 filter is on)."""
    from app.intel.store import JobIntel

    conds = []
    if tech:
        conds.append(JobIntel.is_tech.is_(True))
    for column, value in ((JobIntel.role_family, role_family), (JobIntel.work_model, work_model),
                          (JobIntel.engagement, engagement), (JobIntel.seniority, seniority)):
        wanted = split(value)
        if wanted:
            conds.append(column.in_(wanted))
    return conds
