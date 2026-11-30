"""
Agent 2 read-only API (Job Intelligence). Reads job_intel and jobs in MongoDB; never writes.

    GET /v1/intel/stats            -> coverage and counts for the dashboard
    GET /v1/intel/jobs/{job_id}    -> the Job Intelligence Object of one job (404 if not built yet)
"""

from fastapi import APIRouter, HTTPException

from app.intel.rules import RULES_VERSION

router = APIRouter(prefix="/v1/intel", tags=["intel"])

# Fields counted in /stats (name in the response = field of job_intel)
GROUP_COLUMNS = ("lifecycle_state", "role_family", "is_tech", "seniority", "engagement", "work_model", "rules_version")


def _db():
    from app.mongo.client import main_db

    return main_db()


def _counts(col, field: str) -> list[dict]:
    rows = col.aggregate([{"$group": {"_id": f"${field}", "n": {"$sum": 1}}}, {"$sort": {"n": -1}}])
    return [{"value": r["_id"], "count": r["n"]} for r in rows]


@router.get("/stats")
def intel_stats() -> dict:
    db = _db()
    intel = db["job_intel"]
    total_jobs = db["jobs"].count_documents({})
    with_intel = intel.count_documents({})
    keys = [k for k in intel.distinct("cluster_key") if k is not None]
    last = list(intel.find({}, {"processed_at": 1}).sort("processed_at", -1).limit(1))
    last_at = last[0].get("processed_at") if last else None
    return {
        "rules_version": RULES_VERSION,
        "total_jobs": total_jobs,
        "with_intel": with_intel,
        "coverage_pct": round(100 * with_intel / total_jobs, 1) if total_jobs else 0.0,
        "on_current_rules": intel.count_documents({"rules_version": RULES_VERSION}),
        "with_restriction": intel.count_documents({"has_restriction": True}),
        "postings_with_company_and_title": intel.count_documents({"cluster_key": {"$ne": None}}),
        "unique_openings": len(keys),
        "last_processed_at": last_at.isoformat() if last_at else None,
        "by": {name: _counts(intel, name) for name in GROUP_COLUMNS},
    }


@router.get("/jobs/{job_id}")
def intel_job(job_id: int) -> dict:
    from app.mongo.web import intel_doc

    col = _db()["job_intel"]
    rec = intel_doc(col.find_one({"_id": job_id}))
    if rec is None:
        raise HTTPException(status_code=404, detail="No job intelligence for this job yet")
    duplicates = 0
    if rec.cluster_key:
        duplicates = max(0, col.count_documents({"cluster_key": rec.cluster_key}) - 1)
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
