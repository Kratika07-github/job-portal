"""Company contacts for a job ("Contact vendor" / "Contact recruiter" button) and for a target company (Targets page). Every signed-in user. Stored in MongoDB."""

from fastapi import APIRouter, HTTPException

from app.schemas import VendorContactOut
from app.targets.contacts import is_staffing, rank, vendor_keys_for_company

router = APIRouter(tags=["contacts"])

FIELDS = ("vendor", "name", "title", "role", "tech", "location", "priority", "work_email", "personal_email",
          "phone", "company_phone", "linkedin_url")


def _db():
    from app.mongo.client import main_db

    return main_db()


def _as_dict(v: dict) -> dict:
    return {"id": v.get("id", v["_id"]), **{f: v.get(f) for f in FIELDS}}


def _with_kind(contacts: list[dict], rows: list[dict]) -> list[VendorContactOut]:
    """Adds staffing = the person's company is a staffing firm (from the target list's company type)."""
    tids = sorted({r.get("target_id") for r in rows if r.get("target_id")})
    kinds = {t["id"]: t.get("company_type") for t in _db()["target_companies"].find({"id": {"$in": tids}},
                                                                                     {"id": 1, "company_type": 1})} if tids else {}
    by_id = {r.get("id", r["_id"]): r.get("target_id") for r in rows}
    return [VendorContactOut(**c, staffing=is_staffing(kinds.get(by_id.get(c["id"])))) for c in contacts]


@router.get("/v1/jobs/{job_id}/vendor-contacts", response_model=list[VendorContactOut])
def job_vendor_contacts(job_id: int) -> list[VendorContactOut]:
    db = _db()
    job = db["jobs"].find_one({"_id": job_id}, {"company": 1, "title": 1, "country": 1})
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    keys, target_ids = vendor_keys_for_company(None, job.get("company"))
    if not keys:
        return []
    conds = [{"vendor_key": {"$in": sorted(keys)}}]
    if target_ids:
        conds.append({"target_id": {"$in": sorted(target_ids)}})
    rows = list(db["vendor_contacts"].find({"$or": conds}))
    if not rows:
        return []
    intel = db["job_intel"].find_one({"_id": job_id}, {"role_family": 1})
    ranked = rank([_as_dict(r) for r in rows], role_family=(intel or {}).get("role_family"), title=job.get("title"),
                  country=job.get("country"))
    return _with_kind(ranked, rows)


@router.get("/v1/targets/{target_id}/contacts", response_model=list[VendorContactOut])
def target_contacts(target_id: int) -> list[VendorContactOut]:
    db = _db()
    t = db["target_companies"].find_one({"id": target_id}, {"name_key": 1})
    if t is None:
        raise HTTPException(status_code=404, detail="Target not found")
    rows = list(db["vendor_contacts"].find({"$or": [{"target_id": target_id}, {"vendor_key": t.get("name_key")}]}))
    return _with_kind(rank([_as_dict(r) for r in rows]), rows)
