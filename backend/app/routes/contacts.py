"""Vendor contacts for a job ("Contact vendor" button) and for a target company (Targets page). Every signed-in user."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Job, TargetCompany, VendorContact
from app.schemas import VendorContactOut
from app.targets.contacts import rank, vendor_keys_for_company

router = APIRouter(tags=["contacts"])

FIELDS = ("vendor", "name", "title", "role", "tech", "location", "priority", "work_email", "personal_email",
          "phone", "company_phone", "linkedin_url")


def _as_dict(v: VendorContact) -> dict:
    return {"id": v.id, **{f: getattr(v, f) for f in FIELDS}}


@router.get("/v1/jobs/{job_id}/vendor-contacts", response_model=list[VendorContactOut])
def job_vendor_contacts(job_id: int, db: Session = Depends(get_db)) -> list[VendorContactOut]:
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    keys, target_ids = vendor_keys_for_company(db, job.company)
    if not keys:
        return []
    conds = [VendorContact.vendor_key.in_(keys)]
    if target_ids:
        conds.append(VendorContact.target_id.in_(target_ids))
    rows = db.scalars(select(VendorContact).where(or_(*conds))).all()
    if not rows:
        return []
    role_family = None
    try:
        from app.intel.store import JobIntel

        role_family = db.scalar(select(JobIntel.role_family).where(JobIntel.job_id == job_id))
    except Exception:  # intel table missing on an old database: rank without it
        db.rollback()
    ranked = rank([_as_dict(r) for r in rows], role_family=role_family, title=job.title, country=job.country)
    return [VendorContactOut(**c) for c in ranked]


@router.get("/v1/targets/{target_id}/contacts", response_model=list[VendorContactOut])
def target_contacts(target_id: int, db: Session = Depends(get_db)) -> list[VendorContactOut]:
    t = db.get(TargetCompany, target_id)
    if t is None:
        raise HTTPException(status_code=404, detail="Target not found")
    rows = db.scalars(select(VendorContact).where(
        or_(VendorContact.target_id == target_id, VendorContact.vendor_key == t.name_key))).all()
    return [VendorContactOut(**c) for c in rank([_as_dict(r) for r in rows])]
