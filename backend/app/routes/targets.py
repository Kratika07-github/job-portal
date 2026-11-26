from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import TargetCompany, VendorContact
from app.schemas import TargetOut, TargetSummary

router = APIRouter(prefix="/v1/targets", tags=["targets"])

SORTS = {
    "jobs": (TargetCompany.jobs_7d.desc(), TargetCompany.jobs_total.desc(), TargetCompany.name),
    "priority": (TargetCompany.priority.asc().nulls_last(), TargetCompany.jobs_7d.desc(), TargetCompany.name),
    "name": (TargetCompany.name,),
}


@router.get("/summary", response_model=TargetSummary)
def targets_summary(db: Session = Depends(get_db)) -> TargetSummary:
    def grouped(col):
        return {k or "Unknown": n for k, n in db.execute(select(col, func.count()).group_by(col)).all()}

    return TargetSummary(
        total=db.scalar(select(func.count()).select_from(TargetCompany)) or 0,
        by_type=grouped(TargetCompany.company_type),
        by_match=grouped(TargetCompany.ats_match),
        by_provider={k: v for k, v in grouped(TargetCompany.ats_provider).items() if k != "Unknown"},
        hiring_7d=db.scalar(select(func.count()).select_from(TargetCompany).where(TargetCompany.jobs_7d > 0)) or 0,
        jobs_7d=db.scalar(select(func.coalesce(func.sum(TargetCompany.jobs_7d), 0))) or 0,
        matched_at=db.scalar(select(func.max(TargetCompany.matched_at))),
    )


@router.get("", response_model=list[TargetOut])
def list_targets(
    q: str | None = Query(None, description="Search company name"),
    company_type: str | None = Query(None),
    priority: str | None = Query(None, description="P1 | P2 | P3"),
    match: str | None = Query(None, description="matched | none | confirmed | likely | possible"),
    hiring: bool = Query(False, description="only targets with jobs posted in the last 7 days"),
    sort: str = Query("jobs", description="jobs | priority | name"),
    db: Session = Depends(get_db),
) -> list[TargetOut]:
    query = select(TargetCompany)
    if q:
        like = f"%{q.strip()}%"
        query = query.where(or_(TargetCompany.name.ilike(like), TargetCompany.ext_id.ilike(like)))
    if company_type:
        query = query.where(TargetCompany.company_type == company_type)
    if priority:
        query = query.where(TargetCompany.priority == priority)
    if match == "matched":
        query = query.where(TargetCompany.ats_match != "none")
    elif match:
        query = query.where(TargetCompany.ats_match == match)
    if hiring:
        query = query.where(TargetCompany.jobs_7d > 0)
    rows = db.scalars(query.order_by(*SORTS.get(sort, SORTS["jobs"]))).all()
    by_target = dict(db.execute(select(VendorContact.target_id, func.count()).where(VendorContact.target_id.is_not(None))
                                .group_by(VendorContact.target_id)).all())
    by_key = dict(db.execute(select(VendorContact.vendor_key, func.count()).where(VendorContact.target_id.is_(None))
                             .group_by(VendorContact.vendor_key)).all())
    out = []
    for r in rows:
        t = TargetOut.model_validate(r)
        t.contacts = by_target.get(r.id, 0) + by_key.get(r.name_key, 0)
        out.append(t)
    return out
