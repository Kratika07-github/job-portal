"""
Agent 3 eligibility memory: what a company told us about delivery from India, kept at the scope it was said for
(Kratika, 1 Dec; scopes and expiry 2 Dec, plan 3.4 "eligibility memory").

    company_eligibility    one document per company (_id = its entity key, app/companies/entities.py), live:
        company            the name as last given
        answers            list, each: id, answer ("yes" / "no"), scope, role_family, job_ids, requirement_id,
                           source ("manual" / "requirement"), note, by_user, at, expires_on
        history            the last HISTORY_MAX changes (added / removed answers)

Scopes, most specific first (plan: "a company accepting offshore contractors for one project does not automatically
mean all its future roles are eligible"):
    jobs        these jobs only (a buyer-confirmed requirement: its jobs; or "only this job" on the job page)
    skill_area  every job of the company in one Agent 2 role family ("only ServiceNow roles")
    company     every job of the company

Every answer has an effective date (at) and an expiry (expires_on: EXPIRY_DAYS after it was given). An expired answer
no longer changes a label: the job page shows it as "ask again". A job uses the most specific answer that is still
valid (newest first within a scope). Documents written before 2 Dec (one company-wide answer in top-level fields)
are read as one company answer.

How Agent 3 uses the answer it picked (apply(), after the rules have labelled the job):
    "yes"  Likely / Unconfirmed / Location limited -> Eligible ("company told us India is OK on <date>"), unless the
           engagement is a written no or there is a legal review: a written restriction in the post always wins, and
           a Restricted job stays Restricted (the reason says the company said yes, so a person can ask again)
    "no"   any label that is not Restricted -> Restricted ("company told us: no delivery from India"), except jobs
           located in India
The picked answer (id, answer, expiry) is part of the assessment hash, so a new, removed or expired answer
re-assesses the job (set_answer / the daily expiry check do it at once for the stored jobs; K1 for new ones).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

COLLECTION = "company_eligibility"
ANSWERS = ("yes", "no")
SCOPES = ("jobs", "skill_area", "company")  # most specific first
SCOPE_RANK = {"jobs": 3, "skill_area": 2, "company": 1}
EXPIRY_DAYS = {"yes": 180, "no": 365}  # ask again after this (a "yes" depends on projects and changes sooner)
NOTICE_DAYS = 14  # admins get a bell this long before a company-wide or skill-area answer expires
HISTORY_MAX = 20
LIFTS = ("Likely", "Unconfirmed", "Location limited")


def key_of(company: str | None) -> str | None:
    from app.companies.entities import company_key  # the entity: one company under its different names (2 Dec)

    key = company_key(company) if company else ""
    return key or None


def _col():
    from app.mongo.client import main_db

    return main_db()[COLLECTION]


def _aware(dt):
    return dt.replace(tzinfo=timezone.utc) if isinstance(dt, datetime) and dt.tzinfo is None else dt


def _today(today: date | None) -> date:
    return today or datetime.now(timezone.utc).date()


def get(company: str | None) -> dict | None:
    key = key_of(company)
    return _col().find_one({"_id": key}) if key else None


def get_many(keys) -> dict[str, dict]:
    keys = sorted({k for k in keys if k})
    if not keys:
        return {}
    return {d["_id"]: d for d in _col().find({"_id": {"$in": keys}})}


# ---------------------------------------------------------------- answers (pure)

def answers_of(doc: dict | None) -> list[dict]:
    """The document's answers; a pre-2-Dec document (top-level answer) is one company answer."""
    if not doc:
        return []
    if "answers" in doc:
        return [a for a in doc.get("answers") or [] if a.get("answer") in ANSWERS]
    if doc.get("answer") not in ANSWERS:
        return []
    at = _aware(doc.get("at"))
    expires = at + timedelta(days=EXPIRY_DAYS[doc["answer"]]) if isinstance(at, datetime) else None
    return [{"id": "legacy", "answer": doc["answer"], "scope": "company", "role_family": None, "job_ids": [],
             "requirement_id": None, "source": "manual", "note": doc.get("note"), "by_user": doc.get("by_user"),
             "at": at, "expires_on": expires}]


def is_active(answer: dict, today: date | None = None) -> bool:
    exp = _aware(answer.get("expires_on"))
    return exp is None or exp.date() >= _today(today)


def covers(answer: dict, job_id: int | None, role_family: str | None) -> bool:
    scope = answer.get("scope") or "company"
    if scope == "jobs":
        return job_id is not None and job_id in (answer.get("job_ids") or [])
    if scope == "skill_area":
        return role_family is not None and answer.get("role_family") == role_family
    return True


def pick(doc: dict | None, job_id: int | None = None, role_family: str | None = None,
         today: date | None = None) -> tuple[dict | None, dict | None]:
    """(the answer that applies to this job, the most specific expired one that would have applied or None)."""
    mine = [a for a in answers_of(doc) if covers(a, job_id, role_family)]

    def order(a):
        at = _aware(a.get("at"))
        return SCOPE_RANK.get(a.get("scope") or "company", 1), at.timestamp() if isinstance(at, datetime) else 0

    active = sorted((a for a in mine if is_active(a, today)), key=order, reverse=True)
    expired = sorted((a for a in mine if not is_active(a, today)), key=order, reverse=True)
    best = active[0] if active else None
    stale = expired[0] if expired and (best is None or order(expired[0]) > order(best)) else None
    return best, stale


def _day(answer: dict) -> str:
    at = answer.get("at")
    return at.date().isoformat() if isinstance(at, datetime) else "earlier"


def scope_text(answer: dict) -> str:
    from app.demand import projects

    scope = answer.get("scope") or "company"
    if scope == "skill_area":
        return f" for {projects.label(answer.get('role_family') or '')} roles"
    if scope == "jobs":
        req = answer.get("requirement_id")
        return f" for requirement {req}" if req else " for this job"
    return ""


def apply(label: str, reasons: list[str], dims: dict, answer: dict | None) -> tuple[str, list[str], dict | None]:
    """The label after the picked answer (pure). Returns (label, reasons, what was applied or None)."""
    if not answer or answer.get("answer") not in ANSWERS:
        return label, reasons, None
    value, when, where = answer["answer"], _day(answer), scope_text(answer)
    note = f" ({answer['note']})" if answer.get("note") else ""
    exp = _aware(answer.get("expires_on"))
    used = {"answer": value, "on": when, "note": answer.get("note"), "scope": answer.get("scope") or "company",
            "role_family": answer.get("role_family"), "requirement_id": answer.get("requirement_id"),
            "expires_on": exp.date().isoformat() if isinstance(exp, datetime) else None}
    if value == "yes":
        if label == "Restricted":
            return label, reasons + [f"company memory: the company said India is OK{where} on {when}{note}, but the "
                                     f"post has a written restriction"], used
        legal = dims.get("legal", {}).get("status")
        engagement = dims.get("engagement", {}).get("status")
        if label in LIFTS and engagement != "confirmed_no" and legal not in ("confirmed_no", "review"):
            return "Eligible", [f"company memory: the company told us delivery from India is OK{where} on "
                                f"{when}{note}"], used
        return label, reasons, None
    if label == "Restricted" or dims.get("geography", {}).get("india_based"):
        return label, reasons, None
    return "Restricted", [f"company memory: the company told us no delivery from India{where} on {when}{note}"], used


def fingerprint(answer: dict | None) -> str:
    """Goes into the assessment hash: a new, changed, removed or expired answer re-assesses the job."""
    if not answer or answer.get("answer") not in ANSWERS:
        return ""
    at, exp = _aware(answer.get("at")), _aware(answer.get("expires_on"))
    iso = lambda v: v.isoformat() if isinstance(v, datetime) else v  # noqa: E731
    return f"memory:{answer.get('id', '')}:{answer['answer']}:{iso(at)}:{iso(exp)}:{answer.get('scope') or 'company'}"


def said_no(doc: dict | None, today: date | None = None) -> date | None:
    """The date of the newest valid company-wide "no" (Agent 4's R is capped by it), else None."""
    nos = [a for a in answers_of(doc) if a["answer"] == "no" and (a.get("scope") or "company") == "company"
           and is_active(a, today) and isinstance(a.get("at"), datetime)]
    return max(_aware(a["at"]) for a in nos).date() if nos else None


def _same_slot(a: dict, scope: str, role_family, job_ids, requirement_id) -> bool:
    """A new answer replaces the one given for the same scope (same skill area / requirement / jobs)."""
    if (a.get("scope") or "company") != scope:
        return False
    if scope == "skill_area":
        return a.get("role_family") == role_family
    if scope == "jobs":
        if requirement_id is not None or a.get("requirement_id") is not None:
            return a.get("requirement_id") == requirement_id
        return sorted(a.get("job_ids") or []) == sorted(job_ids or [])
    return True


# ---------------------------------------------------------------- writing

def set_answer(company: str, answer: str | None, note: str | None, user_id: int | None,
               now: datetime | None = None, scope: str = "company", role_family: str | None = None,
               job_ids: list[int] | None = None, requirement_id: int | None = None, source: str = "manual",
               expires_days: int | None = None) -> dict | None:
    """Save an answer for one scope (replacing the one given before for the same scope), or remove it (answer None).
    Returns the stored document."""
    key = key_of(company)
    if not key:
        raise ValueError("no company")
    if answer is not None and answer not in ANSWERS:
        raise ValueError("answer must be yes, no or empty")
    if scope not in SCOPES:
        raise ValueError(f"scope must be one of {', '.join(SCOPES)}")
    if scope == "skill_area" and not role_family:
        raise ValueError("a skill-area answer needs the skill area (role family)")
    if scope == "jobs" and not job_ids and requirement_id is None:
        raise ValueError("a jobs answer needs the jobs or the requirement")
    now = now or datetime.now(timezone.utc)
    note = (note or "").strip()[:500] or None
    col = _col()
    doc = col.find_one({"_id": key})
    kept = [a for a in answers_of(doc) if not _same_slot(a, scope, role_family, job_ids, requirement_id)]
    entry = {"action": "removed" if answer is None else "added", "answer": answer, "scope": scope,
             "role_family": role_family, "requirement_id": requirement_id, "note": note, "by_user": user_id, "at": now}
    if answer is not None:
        days = expires_days or EXPIRY_DAYS[answer]
        kept.append({"id": f"a{int(now.timestamp() * 1000)}", "answer": answer, "scope": scope,
                     "role_family": role_family if scope == "skill_area" else None,
                     "job_ids": sorted(set(job_ids or [])) if scope == "jobs" else [],
                     "requirement_id": requirement_id, "source": source, "note": note, "by_user": user_id,
                     "at": now, "expires_on": now + timedelta(days=days)})
    col.update_one({"_id": key},
                   {"$set": {"company": company, "answers": kept, "updated_at": now},
                    "$unset": {"answer": "", "note": "", "by_user": "", "at": ""},  # the pre-2-Dec fields
                    "$push": {"history": {"$each": [entry], "$slice": -HISTORY_MAX}}},
                   upsert=True)
    return col.find_one({"_id": key})


def remove_requirement(company: str | None, requirement_id: int, user_id: int | None) -> dict | None:
    """A cancelled / rejected requirement takes its answer away."""
    doc = get(company)
    if not doc or not any(a.get("requirement_id") == requirement_id for a in answers_of(doc)):
        return None
    return set_answer(company, None, "requirement cancelled or rejected", user_id, scope="jobs",
                      requirement_id=requirement_id)


def jobs_of(company: str) -> list[int]:
    """Stored job ids of this company (every spelling that normalises to the same key)."""
    from app.mongo.client import main_db

    key = key_of(company)
    jobs = main_db()["jobs"]
    names = [n for n in jobs.distinct("company") if n and key_of(n) == key]
    return [d["_id"] for d in jobs.find({"company": {"$in": names}}, {"_id": 1})] if names else []


def reassess_company(company: str, log=lambda *_: None) -> dict:
    """Re-assess every stored job of the company (after an answer changed). Returns Agent 3's counts."""
    from app.eligibility import store

    ids = jobs_of(company)
    counts = store.assess_ids(None, ids, log=log) if ids else {}
    return {"jobs": len(ids), "changed": counts.get("classification_changed", 0), "by_class": counts.get("by_class", {})}


# ---------------------------------------------------------------- daily: expired answers and reminders

_expiry_state = {"day": None}  # the UTC day the check last ran in this process


def expiry_daily(log=print, now: datetime | None = None) -> dict | None:
    """Once a UTC day (after a fetch): re-assess the jobs of companies whose answer expired in the last 3 days (their
    labels fall back to the rules), and ring the admins' bell for company / skill-area answers expiring within
    NOTICE_DAYS (one bell per answer)."""
    from app import notify

    now = now or datetime.now(timezone.utc)
    if _expiry_state["day"] == now.date():
        return None
    _expiry_state["day"] = now.date()
    expired, reminded = [], 0
    for doc in _col().find({"answers.expires_on": {"$lte": now + timedelta(days=NOTICE_DAYS)}}):
        company = doc.get("company") or doc["_id"]
        for a in answers_of(doc):
            exp = _aware(a.get("expires_on"))
            if not isinstance(exp, datetime):
                continue
            if now - timedelta(days=3) < exp <= now:
                expired.append(company)
            elif now < exp and (a.get("scope") or "company") != "jobs":
                said = "India OK" if a["answer"] == "yes" else "no India delivery"
                if notify.notify("eligibility.expiring", f"Ask {company} again: {said}{scope_text(a)}",
                                 f"Their answer from {_day(a)} expires on {exp.date().isoformat()}.",
                                 key=f"memory-expiry:{doc['_id']}:{a.get('id')}", dedupe_hours=NOTICE_DAYS * 24):
                    reminded += 1
    for company in sorted(set(expired)):
        reassess_company(company, log=log)
    out = {"expired_companies": len(set(expired)), "reminders": reminded}
    if expired or reminded:
        log(f"[memory] expired answers: {out}")
    return out


# ---------------------------------------------------------------- reading (job page)

def _public_answer(a: dict, today: date | None = None) -> dict:
    exp = _aware(a.get("expires_on"))
    return {"id": a.get("id"), "answer": a["answer"], "scope": a.get("scope") or "company",
            "role_family": a.get("role_family"), "job_ids": a.get("job_ids") or [],
            "requirement_id": a.get("requirement_id"), "source": a.get("source") or "manual", "note": a.get("note"),
            "by_user": a.get("by_user"), "at": _aware(a.get("at")), "expires_on": exp,
            "expired": not is_active(a, today)}


def public(doc: dict | None, job_id: int | None = None, role_family: str | None = None,
           today: date | None = None) -> dict | None:
    """For one job: the answer that applies (or the expired one to ask about again) and every answer of the company."""
    answers = answers_of(doc)
    if not answers:
        return None
    best, stale = pick(doc, job_id, role_family, today)
    shown = best or stale
    head = _public_answer(shown, today) if shown else {"answer": None, "scope": None, "expired": False}
    return {"company": doc.get("company"), **head, "applies": best is not None,
            "answers": [_public_answer(a, today) for a in answers]}
