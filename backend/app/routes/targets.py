"""Ziventra target companies (Targets page). Stored in MongoDB."""

import re

from fastapi import APIRouter, Query

from app.mongo.docs import to_model
from app.schemas import TargetOut, TargetSummary

router = APIRouter(prefix="/v1/targets", tags=["targets"])


def _db():
    from app.mongo.client import main_db

    return main_db()


def _sort_key(sort: str):
    """Same order as before: jobs (7d desc, total desc, name), priority (P1 first, none last), name."""
    def name(t):  # like Postgres' en_US order: case does not decide first
        n = t.get("name") or ""
        return (n.casefold(), n)

    if sort == "name":
        return lambda t: (name(t),)
    if sort == "priority":
        return lambda t: (t.get("priority") is None, t.get("priority") or "", -(t.get("jobs_7d") or 0), name(t))
    return lambda t: (-(t.get("jobs_7d") or 0), -(t.get("jobs_total") or 0), name(t))


@router.get("/summary", response_model=TargetSummary)
def targets_summary() -> TargetSummary:
    col = _db()["target_companies"]

    def grouped(field):
        return {r["_id"] or "Unknown": r["n"] for r in col.aggregate([{"$group": {"_id": f"${field}", "n": {"$sum": 1}}}])}

    totals = list(col.aggregate([{"$group": {"_id": None, "jobs_7d": {"$sum": {"$ifNull": ["$jobs_7d", 0]}},
                                             "matched_at": {"$max": "$matched_at"}}}]))
    return TargetSummary(
        total=col.count_documents({}),
        by_type=grouped("company_type"),
        by_match=grouped("ats_match"),
        by_provider={k: v for k, v in grouped("ats_provider").items() if k != "Unknown"},
        hiring_7d=col.count_documents({"jobs_7d": {"$gt": 0}}),
        jobs_7d=totals[0]["jobs_7d"] if totals else 0,
        matched_at=totals[0]["matched_at"] if totals else None,
    )


@router.get("", response_model=list[TargetOut])
def list_targets(
    q: str | None = Query(None, description="Search company name"),
    company_type: str | None = Query(None),
    priority: str | None = Query(None, description="P1 | P2 | P3"),
    match: str | None = Query(None, description="matched | none | confirmed | likely | possible"),
    hiring: bool = Query(False, description="only targets with jobs posted in the last 7 days"),
    sort: str = Query("jobs", description="jobs | priority | name"),
) -> list[TargetOut]:
    db = _db()
    flt: dict = {}
    if q:
        rx = {"$regex": re.escape(q.strip()), "$options": "i"}
        flt["$or"] = [{"name": rx}, {"ext_id": rx}]
    if company_type:
        flt["company_type"] = company_type
    if priority:
        flt["priority"] = priority
    if match == "matched":
        flt["ats_match"] = {"$ne": "none"}
    elif match:
        flt["ats_match"] = match
    if hiring:
        flt["jobs_7d"] = {"$gt": 0}
    rows = sorted(db["target_companies"].find(flt), key=_sort_key(sort))  # about 300 targets: sorted here
    contacts = db["vendor_contacts"]
    by_target = {r["_id"]: r["n"] for r in contacts.aggregate([{"$match": {"target_id": {"$ne": None}}},
                                                               {"$group": {"_id": "$target_id", "n": {"$sum": 1}}}])}
    by_key = {r["_id"]: r["n"] for r in contacts.aggregate([{"$match": {"target_id": None}},
                                                            {"$group": {"_id": "$vendor_key", "n": {"$sum": 1}}}])}
    out = []
    for r in rows:
        t = to_model(TargetOut, r)
        t.contacts = by_target.get(r.get("id"), 0) + by_key.get(r.get("name_key"), 0)
        out.append(t)
    return out
