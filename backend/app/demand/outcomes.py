"""
Sales outcomes (design doc "Sales outcomes on opportunities", 1 Dec; Kratika's notes a-f): every sales step on a
company is one append-only record in `opportunity_outcomes` (a history collection: may spread to cluster 2). It is
the record until a CRM exists, and Agent 5's training data.

    validate(values, today) -> clean values or raises OutcomeError        pure, no database
    add(values, user_id) -> the stored record (+ suggest_status)          writes one record (+ the trigger's summary)
    for_trigger(trigger_id) / for_requirement(id) / for_company(company_key) -> records, oldest first
    summary() -> counts per stage, per skill area, per month
    export_rows() -> every record as flat rows (CSV export, admin only)

Rules:
  - requirement_id (optional, 2 Dec) ties a step to a buyer-confirmed requirement (app/demand/requirements.py);
    it must be the same company as the trigger.
  - company_key is required; trigger_id and job_ids are optional (Kratika a: outreach from the Jobs page's contact
    buttons may have no Agent 4 trigger). Given only job_ids or a trigger, the company comes from them.
  - Stages can be skipped; placed / lost close the track and a new "contacted" reopens it.
  - lost needs a lost_reason (incl. no_candidate, Kratika c); no future dates; candidates is a count, never names.
  - Each record copies the trigger's signal as it was (score, H / F / C, velocity, status; Kratika d).
  - Agent 4's status is never changed here (Kratika e): a first "contacted" on a detected / prioritized trigger only
    returns suggest_status = "buyer_qualification" for the page to offer.
  - No edit or delete: a correction is a new record with a note.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timezone

from app.companies.entities import company_key as company_key_of

COLLECTION = "opportunity_outcomes"
STAGES = ("contacted", "reply", "meeting", "submitted", "interview", "offer", "placed", "lost")  # offer: 2 Dec (Agent 5)
CLOSING = ("placed", "lost")
CHANNELS = ("email", "linkedin", "phone", "vendor_portal", "referral", "other")
LOST_REASONS = ("no_reply", "no_offshore", "rate", "filled_elsewhere", "on_hold", "not_a_fit", "no_candidate", "other")
RATE_UNITS = ("hour", "day", "week", "month", "year")
NOTE_MAX = 2000
SUGGEST_FROM = ("detected", "corroborated", "prioritized")  # a first contact on these: offer "Start qualifying?"
SIGNAL_FIELDS = ("score", "h", "f", "c", "p", "r", "status", "demand_kind", "excluded_reason")


class OutcomeError(ValueError):
    """A record that breaks the rules (the API answers 422 with the message)."""


def _day(value) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise OutcomeError(f"happened_on must be a date (YYYY-MM-DD), got {value!r}") from exc


def clean_rate(rate, error=None) -> dict:
    """{amount, currency, unit} checked and normalised (also used by app/demand/requirements.py)."""
    error = error or OutcomeError
    try:
        amount = float(rate.get("amount"))
    except (TypeError, ValueError, AttributeError) as exc:
        raise error("rate needs amount, currency and unit") from exc
    currency = str(rate.get("currency") or "").upper()
    unit = rate.get("unit")
    if amount <= 0 or not re.fullmatch(r"[A-Z]{3}", currency) or unit not in RATE_UNITS:
        raise error(f"rate: amount > 0, a 3-letter currency, unit one of {', '.join(RATE_UNITS)}")
    return {"amount": amount, "currency": currency, "unit": unit}


def validate(values: dict, today: date) -> dict:
    """Check one step and return its clean fields (without ids, company or signal). Pure: no database."""
    stage = values.get("stage")
    if stage not in STAGES:
        raise OutcomeError(f"stage must be one of {', '.join(STAGES)}")
    happened = _day(values.get("happened_on") or today)
    if happened > today:
        raise OutcomeError("happened_on cannot be in the future")
    out: dict = {"stage": stage, "happened_on": happened}

    channel = values.get("channel")
    if channel is not None:
        if channel not in CHANNELS:
            raise OutcomeError(f"channel must be one of {', '.join(CHANNELS)}")
        out["channel"] = channel

    reason = values.get("lost_reason")
    if stage == "lost":
        if reason not in LOST_REASONS:
            raise OutcomeError(f"a lost step needs lost_reason: one of {', '.join(LOST_REASONS)}")
        out["lost_reason"] = reason
    elif reason is not None:
        raise OutcomeError("lost_reason is only for a lost step")

    candidates = values.get("candidates")
    if candidates is not None:
        if isinstance(candidates, bool) or not isinstance(candidates, int) or candidates < 0 or candidates > 1000:
            raise OutcomeError("candidates is a count of profiles sent (0-1000), never names")
        out["candidates"] = candidates

    rate = values.get("rate")
    if rate is not None:
        out["rate"] = clean_rate(rate)

    job_ids = values.get("job_ids")
    if job_ids:
        if not all(isinstance(j, int) and not isinstance(j, bool) and j > 0 for j in job_ids):
            raise OutcomeError("job_ids must be job ids (numbers)")
        out["job_ids"] = sorted(set(job_ids))[:50]

    contact_id = values.get("contact_id")
    if contact_id is not None:
        if isinstance(contact_id, bool) or not isinstance(contact_id, int) or contact_id <= 0:
            raise OutcomeError("contact_id must be a vendor contact id")
        out["contact_id"] = contact_id

    requirement_id = values.get("requirement_id")
    if requirement_id is not None:
        if isinstance(requirement_id, bool) or not isinstance(requirement_id, int) or requirement_id <= 0:
            raise OutcomeError("requirement_id must be a requirement id")
        out["requirement_id"] = requirement_id

    note =(values.get("note") or "").strip()
    if len(note) > NOTE_MAX:
        raise OutcomeError(f"note is at most {NOTE_MAX} characters")
    if note:
        out["note"] = note
    return out


def furthest_index(stages_in_order: list[str]) -> int | None:
    """Index of the step that sets the trigger's summary stage (steps oldest first): the furthest step of the current
    track; a closing stage ends a track and a later "contacted" starts a new one. Its date is outcome_at (Kratika,
    1 Dec: not the date of whichever step was entered last)."""
    current: int | None = None
    for i, s in enumerate(stages_in_order):
        cur = stages_in_order[current] if current is not None else None
        if s in CLOSING:
            current = i if cur not in CLOSING else current
        elif cur in CLOSING:
            current = i if s == "contacted" else current
        elif cur is None or STAGES.index(s) > STAGES.index(cur):
            current = i
    return current


def furthest(stages_in_order: list[str]) -> str | None:
    i = furthest_index(stages_in_order)
    return stages_in_order[i] if i is not None else None


# ---------------------------------------------------------------- MongoDB


def _mdb():
    from app.mongo.client import main_db

    return main_db()


def _D(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=timezone.utc)


def _company_from_jobs(job_ids: list[int]) -> tuple[str | None, str | None]:
    for j in _mdb()["jobs"].find({"_id": {"$in": job_ids}}, {"company": 1}):
        key = company_key_of(j.get("company"))
        if key:
            return key, j.get("company")
    return None, None


def add(values: dict, user_id: int | None, today: date | None = None) -> dict:
    """Validate and store one step; returns it (with suggest_status when the page should offer "Start qualifying?")."""
    from app.mongo import ids
    from app.mongo import router as storage

    today = today or datetime.now(timezone.utc).date()
    clean = validate(values, today)
    mdb = _mdb()

    trigger = None
    if values.get("trigger_id") is not None:
        trigger = mdb["demand_triggers"].find_one({"_id": values["trigger_id"]})
        if trigger is None:
            raise OutcomeError("trigger_id: no such opportunity")
    company_key = company_key_of(values.get("company_key")) if values.get("company_key") else None
    company = values.get("company")
    if trigger is not None:
        if company_key and company_key != trigger["company_key"]:
            raise OutcomeError("company_key does not match the opportunity's company")
        company_key, company = trigger["company_key"], trigger.get("company")
    requirement = None
    if "requirement_id" in clean:  # a step on a buyer-confirmed requirement (app/demand/requirements.py)
        requirement = mdb["requirements"].find_one({"_id": clean["requirement_id"]})
        if requirement is None:
            raise OutcomeError("requirement_id: no such requirement")
        if company_key and company_key != requirement["company_key"]:
            raise OutcomeError("requirement_id: the requirement is for another company")
        company_key, company = requirement["company_key"], company or requirement.get("company")
    if not company_key and clean.get("job_ids"):
        company_key, company = _company_from_jobs(clean["job_ids"])
    if not company_key:
        raise OutcomeError("give the company (company_key), an opportunity (trigger_id) or its jobs (job_ids)")
    if "contact_id" in clean and mdb["vendor_contacts"].find_one({"_id": clean["contact_id"]}, {"_id": 1}) is None:
        raise OutcomeError("contact_id: no such vendor contact")

    now = datetime.now(timezone.utc)
    oid = ids.next_id(mdb, COLLECTION)
    record = {"_id": oid, "id": oid, "trigger_id": trigger["_id"] if trigger else None, "company_key": company_key,
              "company": company or company_key,
              "role_family": (trigger.get("role_family") if trigger
                              else requirement.get("role_family") if requirement else None),
              **clean, "happened_on": _D(clean["happened_on"]),
              # the signal as it was when the step happened (Kratika d): Agent 5 learns from this, not today's score
              "signal": ({k: trigger.get(k) for k in SIGNAL_FIELDS}
                         | {"velocity": (trigger.get("metrics") or {}).get("velocity"),
                            "low_history": bool((trigger.get("metrics") or {}).get("low_history"))}
                         if trigger else None),
              "by_user": user_id, "at": now, "external_id": None}
    storage.collection_for_write(COLLECTION).insert_one(record)

    suggest = None
    if trigger is not None:
        steps = _find({"trigger_id": trigger["_id"]})  # oldest first
        i = furthest_index([s["stage"] for s in steps])
        mdb["demand_triggers"].update_one({"_id": trigger["_id"]},
                                          {"$set": {"outcome_stage": steps[i]["stage"] if i is not None else None,
                                                    "outcome_at": steps[i]["happened_on"] if i is not None else None}})
        if clean["stage"] == "contacted" and trigger.get("status") in SUGGEST_FROM:
            suggest = "buyer_qualification"  # offered on the page, never set here (Kratika e)
    return {**_out(record), "suggest_status": suggest}


def _out(r: dict) -> dict:
    out = {k: v for k, v in r.items() if k != "_id"}
    out["id"] = r["_id"]
    for k in ("happened_on", "at"):
        if isinstance(out.get(k), datetime):
            out[k] = out[k].date().isoformat() if k == "happened_on" else out[k].isoformat()
    return out


def _find(flt: dict) -> list[dict]:
    from app.mongo import router as storage

    rows = [r for col in storage.collections_for_read(COLLECTION) for r in col.find(flt)]
    return sorted(rows, key=lambda r: (r["happened_on"], r["_id"]))


def for_trigger(trigger_id: int) -> list[dict]:
    return [_out(r) for r in _find({"trigger_id": trigger_id})]


def for_requirement(requirement_id: int) -> list[dict]:
    return [_out(r) for r in _find({"requirement_id": requirement_id})]


def for_company(company_key: str) -> list[dict]:
    return [_out(r) for r in _find({"company_key": company_key_of(company_key)})]


def summary() -> dict:
    """Counts per stage, per stage x skill area, per stage x month (YYYY-MM); lost reasons."""
    by_stage = {s: 0 for s in STAGES}
    by_family: dict[str, dict[str, int]] = {}
    by_month: dict[str, dict[str, int]] = {}
    lost: dict[str, int] = {}
    for r in _find({}):
        s = r["stage"]
        by_stage[s] += 1
        fam = r.get("role_family") or "none"
        by_family.setdefault(fam, {}).setdefault(s, 0)
        by_family[fam][s] += 1
        month = r["happened_on"].strftime("%Y-%m")
        by_month.setdefault(month, {}).setdefault(s, 0)
        by_month[month][s] += 1
        if s == "lost":
            lost[r.get("lost_reason") or "other"] = lost.get(r.get("lost_reason") or "other", 0) + 1
    return {"by_stage": by_stage, "by_role_family": by_family, "by_month": dict(sorted(by_month.items())),
            "lost_reasons": lost}


EXPORT_COLUMNS = ("id", "happened_on", "stage", "company_key", "company", "trigger_id", "requirement_id", "role_family", "channel",
                  "contact_id", "job_ids", "candidates", "rate_amount", "rate_currency", "rate_unit", "lost_reason",
                  "note", "signal_score", "signal_status", "by_user", "at", "external_id")


def csv_safe(value):
    """A text cell that Excel would run as a formula (=, +, -, @, tab, CR at the start) gets a leading quote."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def export_rows() -> list[dict]:
    rows = []
    for r in (_out(x) for x in _find({})):
        rate, sig = r.get("rate") or {}, r.get("signal") or {}
        rows.append({"id": r["id"], "happened_on": r["happened_on"], "stage": r["stage"],
                     "company_key": r["company_key"], "company": r.get("company"), "trigger_id": r.get("trigger_id"),
                     "requirement_id": r.get("requirement_id"), "role_family": r.get("role_family"), "channel": r.get("channel"),
                     "contact_id": r.get("contact_id"), "job_ids": " ".join(str(j) for j in r.get("job_ids") or []),
                     "candidates": r.get("candidates"), "rate_amount": rate.get("amount"),
                     "rate_currency": rate.get("currency"), "rate_unit": rate.get("unit"),
                     "lost_reason": r.get("lost_reason"), "note": r.get("note"), "signal_score": sig.get("score"),
                     "signal_status": sig.get("status"), "by_user": r.get("by_user"), "at": r.get("at"),
                     "external_id": r.get("external_id")})
    return [{k: csv_safe(v) for k, v in row.items()} for row in rows]
