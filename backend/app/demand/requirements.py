"""
Confirmed Requirements (System 1 plan, object 3 of 3; 2 Dec): what an authorized buyer told us they need.

    Hiring Signal           a company is hiring (jobs, opening_ledger, demand_signals)        Agent 1 / 2
    Opportunity Hypothesis  evidence suggests it may need offshore capacity (demand_triggers)  Agent 4
    Confirmed Requirement   a buyer gave the resource need and accepted the engagement model   THIS (people only)

A requirement is only ever entered by a person, never made by an agent. Any signed-in user (sales) adds one; it
waits in `pending_review` until an admin confirms it. Only confirmed ones count as buyer-confirmed openings.

    validate(values, today) -> clean values or raises RequirementError       pure, no database
    can_confirm(doc) -> None or the reason it cannot be confirmed yet         pure
    create(values, user) / update(id, values, user) / change_status(id, to, note, user)
    get(id) / list_requirements(...) / summary()

Collection `requirements` (live: cluster 1, statuses change in place). Each document keeps its own `history` (newest
last, at most HISTORY_MAX): created, edited (which fields), every status change, with user and note.

Rules:
  - Facts are what the buyer said: what was not said stays null / "unknown", never a guess. positions = null means
    "buyer did not give a number" (the page shows it as unknown, never as 1).
  - India delivery and vendor acceptance are two questions (plan 3.3), each yes / no / unknown.
  - Confirm (admin only) needs both "yes": a buyer who said no is a rejection, an unknown is still pending.
  - Confirming writes one `requirement.confirmed` event (job_events outbox, idempotent per requirement) for the next
    systems (candidate sourcing). Adding one notifies the admins (bell, kind "requirement").
  - Agent 4's trigger status is never changed here: after a confirm the answer offers suggest_trigger_status
    ("confirmed") when the trigger is in buyer_qualification, and the page asks the admin.
  - Sales steps (opportunity_outcomes) can name a requirement_id: submitted / interview / placed per requirement.
  - Agent 3 eligibility memory (app/eligibility/memory.py): a confirm with India delivery "yes" stores "India OK"
    for this requirement's jobs only (scope jobs, expires like any answer); cancel / reject removes it.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timezone

from app.companies.entities import company_key as company_key_of

COLLECTION = "requirements"
EVENT_TYPE = "requirement.confirmed"
SCHEMA_VERSION = "1.0"
PRODUCER = "requirements/1.0"

STATUSES = ("pending_review", "confirmed", "sourcing", "submitted", "on_hold", "filled", "cancelled", "rejected")
TRANSITIONS: dict[str, set[str]] = {
    "pending_review": {"confirmed", "rejected"},
    "confirmed": {"sourcing", "on_hold", "filled", "cancelled"},
    "sourcing": {"submitted", "on_hold", "filled", "cancelled"},
    "submitted": {"sourcing", "on_hold", "filled", "cancelled"},
    "on_hold": {"sourcing", "cancelled"},
    "filled": set(),
    "cancelled": set(),
    "rejected": set(),
}
ADMIN_ONLY = {"confirmed", "rejected", "cancelled"}
ACTIVE = ("confirmed", "sourcing", "submitted", "on_hold")  # buyer-confirmed and still open
FINAL = ("filled", "cancelled", "rejected")

ANSWERS = ("yes", "no", "unknown")
ENGAGEMENT_MODELS = ("offshore_subcontract", "staff_augmentation", "contract", "contract_to_hire",
                     "fixed_scope_project", "permanent_placement", "other")
CHANNELS = ("email", "linkedin", "phone", "vendor_portal", "meeting", "referral", "other")
HISTORY_MAX = 50
NOTE_MAX = 2000
MAX_POSITIONS = 500
MAX_SKILLS = 30
EDITABLE = ("title", "role_family", "skills_mandatory", "skills_preferred", "other_skills", "positions",
            "engagement_model", "india_delivery", "vendor_accepted", "rate", "start_date", "duration_months",
            "delivery_note", "buyer_contact_id", "buyer_name", "buyer_role", "confirmed_via", "buyer_said_on",
            "job_ids", "note")
SIGNAL_FIELDS = ("score", "h", "f", "c", "p", "r", "status", "demand_kind")


class RequirementError(ValueError):
    """Breaks a rule (the API answers 422)."""


class StatusError(ValueError):
    """A status step that is not allowed now (the API answers 409; 403 when admin_only)."""

    def __init__(self, message: str, admin_only: bool = False):
        super().__init__(message)
        self.admin_only = admin_only


# ---------------------------------------------------------------- validation (pure)

def _text(values: dict, key: str, max_len: int, out: dict, required: bool = False, min_len: int = 1) -> None:
    if key not in values:
        if required:
            raise RequirementError(f"{key} is required")
        return
    raw = values.get(key)
    text = re.sub(r"\s+", " ", str(raw)).strip() if raw is not None else ""
    if not text:
        if required:
            raise RequirementError(f"{key} is required")
        out[key] = None
        return
    if len(text) < min_len or len(text) > max_len:
        raise RequirementError(f"{key} must be {min_len}-{max_len} characters")
    out[key] = text


def _day(value, key: str) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise RequirementError(f"{key} must be a date (YYYY-MM-DD), got {value!r}") from exc


def _int(value, key: str, low: int, high: int) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise RequirementError(f"{key} must be a whole number {low}-{high} (or empty when not given)")
    return value


def _skills(value, key: str) -> list[str]:
    from app.intel.ontology import BY_ID

    if value is None:
        return []
    if not isinstance(value, (list, tuple)) or len(value) > MAX_SKILLS:
        raise RequirementError(f"{key}: a list of at most {MAX_SKILLS} skill ids")
    unknown = [s for s in value if not isinstance(s, str) or s not in BY_ID]
    if unknown:
        raise RequirementError(f"{key}: not in the ontology: {', '.join(map(str, unknown[:5]))} "
                               "(put other skills in other_skills)")
    return list(dict.fromkeys(value))


def validate(values: dict, today: date, partial: bool = False) -> dict:
    """Check the buyer's facts; returns only the given fields (all of them when not partial). Pure: no database.
    Company, trigger and ids are handled by create(); this checks what the person typed."""
    from app.demand import outcomes
    from app.intel.golden import ROLE_FAMILIES

    out: dict = {}
    has = (lambda k: k in values) if partial else (lambda k: True)

    if has("title"):
        _text(values, "title", 200, out, required=True, min_len=2)
    if has("role_family"):
        fam = values.get("role_family") or None
        if fam is not None and fam not in ROLE_FAMILIES:
            raise RequirementError(f"role_family must be one of {', '.join(ROLE_FAMILIES)}")
        out["role_family"] = fam

    if has("skills_mandatory"):
        out["skills_mandatory"] = _skills(values.get("skills_mandatory"), "skills_mandatory")
    if has("skills_preferred"):
        out["skills_preferred"] = _skills(values.get("skills_preferred"), "skills_preferred")
    if "skills_mandatory" in out and "skills_preferred" in out:  # a skill is mandatory or preferred, not both
        out["skills_preferred"] = [s for s in out["skills_preferred"] if s not in out["skills_mandatory"]]
    if has("other_skills"):
        other = values.get("other_skills") or []
        if not isinstance(other, (list, tuple)) or len(other) > 20:
            raise RequirementError("other_skills: a list of at most 20 short names")
        clean = [re.sub(r"\s+", " ", str(s)).strip() for s in other]
        if any(len(s) > 60 for s in clean):
            raise RequirementError("other_skills: each at most 60 characters")
        out["other_skills"] = list(dict.fromkeys(s for s in clean if s))

    if has("positions"):
        out["positions"] = _int(values.get("positions"), "positions", 1, MAX_POSITIONS)
    if has("engagement_model"):
        model = values.get("engagement_model") or None
        if model is not None and model not in ENGAGEMENT_MODELS:
            raise RequirementError(f"engagement_model must be one of {', '.join(ENGAGEMENT_MODELS)}")
        out["engagement_model"] = model
    for key in ("india_delivery", "vendor_accepted"):
        if has(key):
            answer = values.get(key) or "unknown"
            if answer not in ANSWERS:
                raise RequirementError(f"{key} must be yes, no or unknown")
            out[key] = answer

    if has("rate"):
        rate = values.get("rate")
        out["rate"] = outcomes.clean_rate(rate, RequirementError) if rate is not None else None
    if has("start_date"):
        start = values.get("start_date")
        out["start_date"] = _day(start, "start_date") if start else None
    if has("duration_months"):
        out["duration_months"] = _int(values.get("duration_months"), "duration_months", 1, 60)
    if has("delivery_note"):
        _text(values, "delivery_note", 500, out)

    # who said it, how and when
    if has("buyer_contact_id"):
        out["buyer_contact_id"] = _int(values.get("buyer_contact_id"), "buyer_contact_id", 1, 10**12)
    if has("buyer_name"):
        _text(values, "buyer_name", 200, out)
    if has("buyer_role"):
        _text(values, "buyer_role", 200, out)
    if not partial and not out.get("buyer_contact_id") and not out.get("buyer_name"):
        raise RequirementError("who confirmed it? give buyer_contact_id (a contact) or buyer_name")
    if has("confirmed_via"):
        via = values.get("confirmed_via") or None
        if via is not None and via not in CHANNELS:
            raise RequirementError(f"confirmed_via must be one of {', '.join(CHANNELS)}")
        out["confirmed_via"] = via
    if has("buyer_said_on"):
        said = _day(values.get("buyer_said_on") or today, "buyer_said_on")
        if said > today:
            raise RequirementError("buyer_said_on cannot be in the future")
        out["buyer_said_on"] = said

    if has("job_ids"):
        job_ids = values.get("job_ids") or []
        if not isinstance(job_ids, (list, tuple)) or not all(
                isinstance(j, int) and not isinstance(j, bool) and j > 0 for j in job_ids):
            raise RequirementError("job_ids must be job ids (numbers)")
        out["job_ids"] = sorted(set(job_ids))[:50]
    if has("note"):
        _text(values, "note", NOTE_MAX, out)
    return out


def can_confirm(doc: dict) -> str | None:
    """None when an admin may confirm it; else what is missing (pure)."""
    if not (doc.get("buyer_contact_id") or doc.get("buyer_name")):
        return "Who confirmed it is missing (buyer contact or name)"
    if doc.get("india_delivery") == "no" or doc.get("vendor_accepted") == "no":
        return "The buyer said no to India delivery or to a vendor: reject it instead"
    if doc.get("india_delivery") != "yes":
        return "India delivery is not confirmed by the buyer yet"
    if doc.get("vendor_accepted") != "yes":
        return "Working through a vendor (Ziventra) is not confirmed by the buyer yet"
    return None


def allowed_steps(status: str, is_admin: bool) -> list[str]:
    return sorted(s for s in TRANSITIONS.get(status, set()) if is_admin or s not in ADMIN_ONLY)


# ---------------------------------------------------------------- database

def _mdb():
    from app.mongo.client import main_db

    return main_db()


def _D(day: date | None) -> datetime | None:
    return datetime(day.year, day.month, day.day, tzinfo=timezone.utc) if day else None


def _store_dates(values: dict) -> dict:
    return {k: (_D(v) if k in ("start_date", "buyer_said_on") and isinstance(v, date) else v) for k, v in values.items()}


def _hist(action: str, user_id, at: datetime, **extra) -> dict:
    return {"action": action, "by_user": user_id, "at": at, **{k: v for k, v in extra.items() if v is not None}}


def _company_from_jobs(mdb, job_ids: list[int]) -> tuple[str | None, str | None]:
    for j in mdb["jobs"].find({"_id": {"$in": job_ids}}, {"company": 1}):
        if j.get("company"):
            return company_key_of(j["company"]) or None, j["company"]
    return None, None


def _check_contact(mdb, contact_id: int | None) -> None:
    if contact_id and mdb["vendor_contacts"].find_one({"_id": contact_id}, {"_id": 1}) is None:
        raise RequirementError("buyer_contact_id: no such contact")


def create(values: dict, user, today: date | None = None) -> dict:
    """Store a new requirement (status pending_review). Company from the trigger, else company / company_key, else
    the jobs. Returns the stored requirement."""
    from app.mongo import ids

    today = today or datetime.now(timezone.utc).date()
    clean = validate(values, today)
    mdb = _mdb()

    trigger = None
    if values.get("trigger_id") is not None:
        trigger = mdb["demand_triggers"].find_one({"_id": values["trigger_id"]})
        if trigger is None:
            raise RequirementError("trigger_id: no such opportunity")
    company = (values.get("company") or "").strip() or None
    company_key = company_key_of(values.get("company_key") or company or "") or None
    if trigger is not None:
        if company_key and company_key != trigger["company_key"]:
            raise RequirementError("the company does not match the opportunity's company")
        company_key, company = trigger["company_key"], trigger.get("company") or company
        if not clean.get("role_family"):
            clean["role_family"] = trigger.get("role_family")
    if not company_key and clean.get("job_ids"):
        company_key, company = _company_from_jobs(mdb, clean["job_ids"])
    if not company_key:
        raise RequirementError("give the company (company or company_key), an opportunity (trigger_id) or its jobs")
    _check_contact(mdb, clean.get("buyer_contact_id"))

    now = datetime.now(timezone.utc)
    rid = ids.next_id(mdb, COLLECTION)
    doc = {"_id": rid, "id": rid, "company_key": company_key, "company": company or company_key,
           "trigger_id": trigger["_id"] if trigger else None, **_store_dates(clean),
           # the signal as it was when the buyer confirmed (like the sales steps): Agent 4 / 5 learn from this
           "signal": ({k: trigger.get(k) for k in SIGNAL_FIELDS} if trigger else None),
           "status": "pending_review", "created_by": user.id, "created_at": now, "updated_at": now,
           "confirmed_by": None, "confirmed_at": None, "status_changed_at": now,
           "history": [_hist("created", user.id, now, to="pending_review")]}
    mdb[COLLECTION].insert_one(doc)

    from app import notify

    size = f"{doc['positions']} position{'s' if doc['positions'] != 1 else ''}" if doc.get("positions") else \
        "positions not given"
    notify.notify("requirement", f"Requirement to review: {doc['company']}", f"{doc['title']} · {size}",
                  link=f"/requirements?open={rid}")
    from app import audit

    audit.record("requirement.created", user, "requirement", rid,
                 changes={"company": [None, doc["company"]], "title": [None, doc.get("title")],
                          "positions": [None, doc.get("positions")]}, note=f"from opportunity {doc['trigger_id']}"
                 if doc.get("trigger_id") else None)
    return public(doc)


def _get_raw(rid: int) -> dict:
    doc = _mdb()[COLLECTION].find_one({"_id": rid})
    if doc is None:
        raise LookupError(f"requirement {rid} not found")
    return doc


def update(rid: int, values: dict, user, today: date | None = None) -> dict:
    """Correct the facts. Anyone while pending_review; admins only once it is confirmed; never when final."""
    today = today or datetime.now(timezone.utc).date()
    doc = _get_raw(rid)
    if doc["status"] in FINAL:
        raise StatusError(f"a {doc['status']} requirement cannot be edited")
    if doc["status"] != "pending_review" and not user.is_admin:
        raise StatusError("only an admin can edit a confirmed requirement", admin_only=True)
    given = {k: v for k, v in values.items() if k in EDITABLE}
    clean = validate(given, today, partial=True)
    if "skills_preferred" in clean and "skills_mandatory" not in clean:
        clean["skills_preferred"] = [s for s in clean["skills_preferred"]
                                    if s not in (doc.get("skills_mandatory") or [])]
    elif "skills_mandatory" in clean and "skills_preferred" not in clean:
        clean["skills_preferred"] = [s for s in doc.get("skills_preferred") or [] if s not in clean["skills_mandatory"]]
    merged = {**doc, **_store_dates(clean)}
    if not (merged.get("buyer_contact_id") or merged.get("buyer_name")):
        raise RequirementError("who confirmed it? give buyer_contact_id (a contact) or buyer_name")
    if doc["status"] != "pending_review" and can_confirm(merged):  # a confirmed one must stay confirmable
        raise RequirementError(f"cannot save this on a confirmed requirement: {can_confirm(merged)}")
    mdb = _mdb()
    _check_contact(mdb, clean.get("buyer_contact_id"))
    changed = sorted(k for k, v in _store_dates(clean).items() if doc.get(k) != v)
    if not changed:
        return public(doc)
    now = datetime.now(timezone.utc)
    history = (doc.get("history") or []) + [_hist("edited", user.id, now, fields=changed)]
    res = mdb[COLLECTION].update_one({"_id": rid, "status": doc["status"]},
                                     {"$set": {**_store_dates(clean), "updated_at": now,
                                               "history": history[-HISTORY_MAX:]}})
    if res.modified_count != 1:
        raise StatusError("the requirement was changed a moment ago: reload and try again")
    from app import audit

    after = _get_raw(rid)
    audit.record("requirement.edited", user, "requirement", rid, changes=audit.diff(doc, after, changed))
    return public(after)


def _event(doc: dict) -> dict:
    return {
        "event_type": EVENT_TYPE, "schema_version": SCHEMA_VERSION, "source": "sales", "source_job_id": None,
        "job_id": None, "company": doc.get("company"),
        "payload": {"requirement_id": doc["_id"], "company_key": doc["company_key"], "trigger_id": doc.get("trigger_id"),
                    "title": doc.get("title"), "role_family": doc.get("role_family"),
                    "skills_mandatory": doc.get("skills_mandatory") or [], "positions": doc.get("positions"),
                    "engagement_model": doc.get("engagement_model"), "india_delivery": doc.get("india_delivery"),
                    "vendor_accepted": doc.get("vendor_accepted"), "rate": doc.get("rate"),
                    "start_date": _iso_day(doc.get("start_date")), "duration_months": doc.get("duration_months"),
                    "job_ids": doc.get("job_ids") or [], "confirmed_by": doc.get("confirmed_by")},
        "run_id": None, "correlation_id": f"requirement:{doc['_id']}",
        "idempotency_key": f"{EVENT_TYPE}:{doc['_id']}", "producer_version": PRODUCER,
    }


def change_status(rid: int, to: str, note: str | None, user) -> dict:
    """One status step. Returns the requirement (+ suggest_trigger_status after a confirm)."""
    if to not in STATUSES:
        raise StatusError(f"status must be one of {', '.join(STATUSES)}")
    if to in ADMIN_ONLY and not user.is_admin:
        raise StatusError(f"only an admin can set {to}", admin_only=True)
    doc = _get_raw(rid)
    if to not in TRANSITIONS.get(doc["status"], set()):
        raise StatusError(f"cannot move from {doc['status']} to {to}")
    if to == "confirmed" and can_confirm(doc):
        raise StatusError(can_confirm(doc))
    note = (note or "").strip()[:NOTE_MAX] or None
    if to in ("rejected", "cancelled") and not note:
        raise RequirementError(f"say why it is {to} (note)")
    now = datetime.now(timezone.utc)
    change = {"status": to, "status_changed_at": now, "updated_at": now}
    if to == "confirmed":
        change |= {"confirmed_by": user.id, "confirmed_at": now}
    history = (doc.get("history") or []) + [_hist("status", user.id, now, **{"from": doc["status"]}, to=to, note=note)]
    mdb = _mdb()
    res = mdb[COLLECTION].update_one({"_id": rid, "status": doc["status"]},
                                     {"$set": {**change, "history": history[-HISTORY_MAX:]}})
    if res.modified_count != 1:
        raise StatusError("the status was changed a moment ago: reload and try again")
    doc = _get_raw(rid)

    _remember(doc, to, user)
    from app import audit

    audit.record("requirement.status", user, "requirement", rid, changes={"status": [history[-1]["from"], to]},
                 note=note)
    suggest = None
    if to == "confirmed":
        from app.mongo import radar

        radar.write_events([_event(doc)])
        if doc.get("trigger_id") is not None:
            t = mdb["demand_triggers"].find_one({"_id": doc["trigger_id"]}, {"status": 1})
            if t and t.get("status") == "buyer_qualification":
                suggest = "confirmed"  # offered on the page; Agent 4's status is never moved from here
    return {**public(doc), "suggest_trigger_status": suggest}


def _remember(doc: dict, to: str, user) -> None:
    """Agent 3 eligibility memory at the requirement's scope (plan 3.4): a confirm stores "India OK" for this
    requirement's jobs only (never for the whole company); a cancel / reject takes it away. Never breaks the step."""
    from app.eligibility import memory

    try:
        if to == "confirmed" and doc.get("india_delivery") == "yes":
            memory.set_answer(doc["company"], "yes", f"requirement {doc['_id']}: {doc.get('title') or ''}".strip(),
                              user.id, scope="jobs", job_ids=doc.get("job_ids") or [], requirement_id=doc["_id"],
                              source="requirement")
        elif to in ("cancelled", "rejected"):
            if memory.remove_requirement(doc["company"], doc["_id"], user.id) is None:
                return
        else:
            return
        if doc.get("job_ids"):
            from app.eligibility import store

            store.assess_ids(None, doc["job_ids"], log=lambda *_: None)
    except Exception as exc:  # the status change itself is done; the memory is a convenience
        print(f"[requirements] eligibility memory not updated for {doc['_id']}: {exc}")


# ---------------------------------------------------------------- reading

def _iso_day(value) -> str | None:
    return value.date().isoformat() if isinstance(value, datetime) else value.isoformat() if isinstance(value, date) else None


def _iso(value) -> str | None:
    return value.isoformat() if isinstance(value, datetime) else None


def public(doc: dict) -> dict:
    out = {k: v for k, v in doc.items() if k not in ("_id", "history")}
    out["id"] = doc["_id"]
    for k in ("start_date", "buyer_said_on"):
        out[k] = _iso_day(doc.get(k))
    for k in ("created_at", "updated_at", "confirmed_at", "status_changed_at"):
        out[k] = _iso(doc.get(k))
    out["counts_as_confirmed"] = doc["status"] in ACTIVE or (doc["status"] == "filled" and bool(doc.get("confirmed_at")))
    out["confirm_blocker"] = can_confirm(doc) if doc["status"] == "pending_review" else None
    return out


def get(rid: int) -> dict:
    from app.demand import outcomes

    doc = _get_raw(rid)
    hist = [{**{k: v for k, v in h.items() if k != "at"}, "at": _iso(h.get("at"))} for h in doc.get("history") or []]
    contact = None
    if doc.get("buyer_contact_id"):
        c = _mdb()["vendor_contacts"].find_one({"_id": doc["buyer_contact_id"]},
                                               {"name": 1, "title": 1, "role": 1, "vendor": 1})
        if c:
            contact = {"id": c["_id"], "name": c.get("name"), "title": c.get("title"), "role": c.get("role"),
                       "vendor": c.get("vendor")}
    return {**public(doc), "history": hist, "buyer_contact": contact, "outcomes": outcomes.for_requirement(rid)}


def list_requirements(status: str | None = None, role_family: str | None = None, company: str | None = None,
                      trigger_id: int | None = None, page: int = 1, page_size: int = 25) -> dict:
    """status: one status, "open" (pending + active), "active" or None (all). Pending first, then newest."""
    flt: dict = {}
    if status == "open":
        flt["status"] = {"$in": ["pending_review", *ACTIVE]}
    elif status == "active":
        flt["status"] = {"$in": list(ACTIVE)}
    elif status:
        flt["status"] = status
    if role_family:
        flt["role_family"] = role_family
    if company:
        flt["company"] = {"$regex": re.escape(company.strip()), "$options": "i"}
    if trigger_id is not None:
        flt["trigger_id"] = trigger_id
    col = _mdb()[COLLECTION]
    total = col.count_documents(flt)
    rows = sorted(col.find(flt, {"history": 0}),
                  key=lambda r: (r["status"] != "pending_review", -(r["created_at"].timestamp())))
    start = (page - 1) * page_size
    pages = max(1, -(-total // page_size))
    return {"items": [public(r) for r in rows[start:start + page_size]], "total": total, "page": page,
            "page_size": page_size, "pages": pages}


def summary(today: date | None = None) -> dict:
    """The numbers System 1 is judged on: buyer-confirmed requirements and positions (known / not given)."""
    today = today or datetime.now(timezone.utc).date()
    by_status = {s: 0 for s in STATUSES}
    active = {"requirements": 0, "positions_known": 0, "positions_unknown": 0}
    filled = {"requirements": 0, "positions": 0}
    by_family: dict[str, dict] = {}
    by_month: dict[str, int] = {}
    for r in _mdb()[COLLECTION].find({}, {"history": 0}):
        s = r["status"]
        by_status[s] = by_status.get(s, 0) + 1
        if s in ACTIVE:
            active["requirements"] += 1
            if r.get("positions"):
                active["positions_known"] += r["positions"]
            else:
                active["positions_unknown"] += 1
            fam = by_family.setdefault(r.get("role_family") or "none", {"requirements": 0, "positions_known": 0})
            fam["requirements"] += 1
            fam["positions_known"] += r.get("positions") or 0
        if s == "filled":
            filled["requirements"] += 1
            filled["positions"] += r.get("positions") or 0
        if r.get("confirmed_at") and s != "cancelled":  # a cancelled one (wrong entry, work stopped) is not counted
            month = r["confirmed_at"].strftime("%Y-%m")
            by_month[month] = by_month.get(month, 0) + 1
    this_month = today.strftime("%Y-%m")
    return {"by_status": by_status, "pending_review": by_status["pending_review"], "buyer_confirmed": active,
            "filled": filled, "by_role_family": dict(sorted(by_family.items())),
            "confirmed_by_month": dict(sorted(by_month.items())), "confirmed_this_month": by_month.get(this_month, 0)}
