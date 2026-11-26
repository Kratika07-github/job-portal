"""
Agent 2 read-only API (Job Intelligence). Reads job_intel and jobs; never writes.

    GET /v1/intel/stats            -> coverage and counts for the dashboard
    GET /v1/intel/jobs/{job_id}    -> the Job Intelligence Object of one job (404 if not built yet)

main.py needs one line:  app.include_router(intel.router, dependencies=signed_in)
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import distinct, func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.intel.rules import RULES_VERSION
from app.intel.store import JobIntel
from app.models import Job

router = APIRouter(prefix="/v1/intel", tags=["intel"])

# Columns counted in /stats: name in the response -> job_intel column
GROUP_COLUMNS = {
    "lifecycle_state": JobIntel.lifecycle_state,
    "role_family": JobIntel.role_family,
    "is_tech": JobIntel.is_tech,
    "seniority": JobIntel.seniority,
    "engagement": JobIntel.engagement,
    "work_model": JobIntel.work_model,
    "rules_version": JobIntel.rules_version,
}


def _counts(db: Session, col) -> list[dict]:
    rows = db.execute(select(col, func.count()).group_by(col).order_by(func.count().desc())).all()
    return [{"value": value, "count": n} for value, n in rows]


@router.get("/stats")
def intel_stats(db: Session = Depends(get_db)) -> dict:
    total_jobs = db.scalar(select(func.count()).select_from(Job)) or 0
    with_intel = db.scalar(select(func.count()).select_from(JobIntel)) or 0
    current = db.scalar(select(func.count()).select_from(JobIntel).where(JobIntel.rules_version == RULES_VERSION)) or 0
    restricted = db.scalar(select(func.count()).select_from(JobIntel).where(JobIntel.has_restriction.is_(True))) or 0
    postings = db.scalar(select(func.count()).select_from(JobIntel).where(JobIntel.cluster_key.is_not(None))) or 0
    openings = db.scalar(select(func.count(distinct(JobIntel.cluster_key)))) or 0
    last = db.scalar(select(func.max(JobIntel.processed_at)))
    return {
        "rules_version": RULES_VERSION,
        "total_jobs": total_jobs,
        "with_intel": with_intel,
        "coverage_pct": round(100 * with_intel / total_jobs, 1) if total_jobs else 0.0,
        "on_current_rules": current,
        "with_restriction": restricted,
        "postings_with_company_and_title": postings,
        "unique_openings": openings,
        "last_processed_at": last.isoformat() if last else None,
        "by": {name: _counts(db, col) for name, col in GROUP_COLUMNS.items()},
    }


@router.get("/jobs/{job_id}")
def intel_job(job_id: int, db: Session = Depends(get_db)) -> dict:
    rec = db.get(JobIntel, job_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="No job intelligence for this job yet")
    duplicates = 0
    if rec.cluster_key:
        duplicates = (db.scalar(select(func.count()).select_from(JobIntel).where(JobIntel.cluster_key == rec.cluster_key)) or 1) - 1
    return {
        "job_id": rec.job_id,
        "rules_version": rec.rules_version,
        "lifecycle_state": rec.lifecycle_state,
        "role_family": rec.role_family,
        "is_tech": rec.is_tech,
        "seniority": rec.seniority,
        "work_model": rec.work_model,
        "engagement": rec.engagement,
        "experience_min": rec.experience_min,
        "experience_max": rec.experience_max,
        "positions_explicit": rec.positions_explicit,
        "has_restriction": rec.has_restriction,
        "mandatory_skills": rec.mandatory_skills,
        "cluster_key": rec.cluster_key,
        "other_postings_same_opening": duplicates,
        "processed_at": rec.processed_at.isoformat() if rec.processed_at else None,
        "data": rec.data,
    }
