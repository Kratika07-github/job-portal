"""
Agent 3 eligibility memory (Kratika, 1 Dec): what a company told us about delivery from India, remembered per company
and applied to every job of that company, now and later.

    company_eligibility    one document per company (_id = normalize_company(name)), live collection:
        answer             "yes" = they take delivery / contractors from India, "no" = they do not
        note, company, by_user, at, history (the last 20 answers)

How Agent 3 uses it (apply(), after the rules have labelled the job):
    "yes"  Likely / Unconfirmed / Location limited -> Eligible ("company told us India is OK on <date>"), unless the
           engagement is a written no or there is a legal review: a written restriction in the post always wins, and
           a Restricted job stays Restricted (the reason says the company said yes, so a person can ask again)
    "no"   any label that is not Restricted -> Restricted ("company told us: no delivery from India"), except jobs
           located in India
The answer is part of the assessment hash, so a new answer re-assesses the company's jobs (set_answer does it at
once for the stored jobs; K1 does it for new ones).
"""

from __future__ import annotations

from datetime import datetime, timezone

COLLECTION = "company_eligibility"
ANSWERS = ("yes", "no")
HISTORY_MAX = 20
LIFTS = ("Likely", "Unconfirmed", "Location limited")


def key_of(company: str | None) -> str | None:
    from app.intel.dedup import normalize_company

    key = normalize_company(company) if company else ""
    return key or None


def _col():
    from app.mongo.client import main_db

    return main_db()[COLLECTION]


def get(company: str | None) -> dict | None:
    key = key_of(company)
    return _col().find_one({"_id": key}) if key else None


def get_many(keys) -> dict[str, dict]:
    keys = sorted({k for k in keys if k})
    if not keys:
        return {}
    return {d["_id"]: d for d in _col().find({"_id": {"$in": keys}})}


def fingerprint(doc: dict | None) -> str:
    """Goes into the assessment hash: a new or changed answer re-assesses the job."""
    if not doc or doc.get("answer") not in ANSWERS:
        return ""
    at = doc.get("at")
    return f"memory:{doc['answer']}:{at.isoformat() if isinstance(at, datetime) else at}"


def _day(doc: dict) -> str:
    at = doc.get("at")
    return at.date().isoformat() if isinstance(at, datetime) else "earlier"


def apply(label: str, reasons: list[str], dims: dict, doc: dict | None) -> tuple[str, list[str], dict | None]:
    """The label after the company's answer (pure). Returns (label, reasons, what was applied or None)."""
    if not doc or doc.get("answer") not in ANSWERS:
        return label, reasons, None
    answer, when = doc["answer"], _day(doc)
    note = f" ({doc['note']})" if doc.get("note") else ""
    used = {"answer": answer, "on": when, "note": doc.get("note")}
    if answer == "yes":
        if label == "Restricted":
            return label, reasons + [f"company memory: the company said India is OK on {when}{note}, but the post "
                                     f"has a written restriction"], used
        legal = dims.get("legal", {}).get("status")
        engagement = dims.get("engagement", {}).get("status")
        if label in LIFTS and engagement != "confirmed_no" and legal not in ("confirmed_no", "review"):
            return "Eligible", [f"company memory: the company told us delivery from India is OK on {when}{note}"], used
        return label, reasons, None
    if label == "Restricted" or dims.get("geography", {}).get("india_based"):
        return label, reasons, None
    return "Restricted", [f"company memory: the company told us no delivery from India on {when}{note}"], used


def set_answer(company: str, answer: str | None, note: str | None, user_id: int | None,
               now: datetime | None = None) -> dict | None:
    """Save (answer "yes" / "no") or clear (answer None) a company's answer. Returns the stored document or None."""
    key = key_of(company)
    if not key:
        raise ValueError("no company")
    if answer is not None and answer not in ANSWERS:
        raise ValueError("answer must be yes, no or empty")
    now = now or datetime.now(timezone.utc)
    note = (note or "").strip()[:500] or None
    entry = {"answer": answer, "note": note, "by_user": user_id, "at": now}
    col = _col()
    col.update_one({"_id": key},
                   {"$set": {"company": company, "answer": answer, "note": note, "by_user": user_id, "at": now},
                    "$push": {"history": {"$each": [entry], "$slice": -HISTORY_MAX}}},
                   upsert=True)
    return col.find_one({"_id": key})


def jobs_of(company: str) -> list[int]:
    """Stored job ids of this company (every spelling that normalises to the same key)."""
    from app.mongo.client import main_db

    key = key_of(company)
    jobs = main_db()["jobs"]
    names = [n for n in jobs.distinct("company") if n and key_of(n) == key]
    return [d["_id"] for d in jobs.find({"company": {"$in": names}}, {"_id": 1})] if names else []


def public(doc: dict | None) -> dict | None:
    if not doc or doc.get("answer") not in ANSWERS:
        return None
    return {"company": doc.get("company"), "answer": doc["answer"], "note": doc.get("note"),
            "at": doc.get("at"), "by_user": doc.get("by_user")}
