"""Jobs page API on MongoDB (queries in app/mongo/web.py). Same paths, parameters and answers as before."""

import math

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app import auth

from app import jobs_intel
from app.ingest.apply_email import apply_emails
from app.mongo import web
from app.schemas import JobDetail, JobEligibility, JobInsights, JobList, JobSummary, JobTags, NameCount

router = APIRouter(prefix="/v1/jobs", tags=["jobs"])


def _model(model, doc):
    """Build an API model from a MongoDB document; a field the document does not have is None (like NULL)."""
    data = {name: doc.get(name) for name in model.model_fields if name in doc}
    data.setdefault("id", doc.get("id", doc.get("_id")))
    for name, field in model.model_fields.items():
        if name not in data and field.is_required():
            data[name] = None
    data["has_apply_email"] = bool(doc.get("apply_emails"))
    return model.model_validate(data)


@router.get("", response_model=JobList)
def list_jobs(
    q: str | None = Query(None, description="Search in title, company and skills/tags (spaces and hyphens ignored)"),
    source: str | None = Query(None, description="jobicy | himalayas | remoteok"),
    location: str | None = Query(None, description="Text match on location or allowed countries"),
    country: str | None = Query(None, description="Country name as listed by /v1/jobs/countries; 'unknown' = not known"),
    has_salary: bool = Query(False),
    job_type: str | None = Query(None, description="comma-separated: full_time, contract, contract_to_hire, part_time, "
                                                   "internship, none (= not specified)"),
    posted_within_days: int | None = Query(None, ge=1, le=60, description="posted in the last N days (1 = today)"),
    remote: bool = Query(False, description="only remote jobs (workplace field, or 'remote' in location or title)"),
    apply_email: bool = Query(False, description="only jobs whose post gives an e-mail to send a resume to"),
    vendor: bool = Query(False, description="only jobs of vendors in the contact sheet (Contact vendor button)"),
    tech: bool = Query(False, description="Agent 2: only tech jobs"),
    role_family: str | None = Query(None, max_length=400, description="Agent 2, comma-separated: sap, salesforce, ..."),
    work_model: str | None = Query(None, max_length=100, description="Agent 2 from the post, comma-separated: remote, hybrid, onsite"),
    engagement: str | None = Query(None, max_length=200, description="Agent 2, comma-separated: contract, contract_to_hire, permanent, ..."),
    seniority: str | None = Query(None, max_length=200, description="Agent 2, comma-separated: junior, mid, senior, lead, ..."),
    unique: bool = Query(True, description="one posting per opening (the main posting, jobs.dup_of unset); false = every posting"),
    eligibility: str | None = Query(None, max_length=200, description="Agent 3, comma-separated: Eligible, Likely, "
                                                                     "Review, Unconfirmed, Location limited, Restricted"),
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
) -> JobList:
    _, vendor_names = web.vendor_companies()
    if vendor and not vendor_names:
        return JobList(items=[], total=0, page=page, page_size=page_size, pages=1)
    flt = web.job_filter(q=q, source=source, location=location, country=country, has_salary=has_salary,
                         job_type=job_type, posted_within_days=posted_within_days, remote=remote,
                         apply_email=apply_email, vendor_names=vendor_names if vendor else None, tech=tech,
                         role_family=role_family, work_model=work_model, engagement=engagement,
                         seniority=seniority, unique=unique, eligibility=eligibility)
    total, rows = web.find_jobs(flt, page, page_size)

    vendor_set = set(vendor_names)
    intel = web.page_intel([r.id for r in rows])
    labels = web.page_eligibility([r.id for r in rows])
    items = []
    for r in rows:
        item = _model(JobSummary, r)
        item.has_vendor_contact = r.company in vendor_set
        if r.id in intel:
            rec, dups = intel[r.id]
            item.intel = JobTags(**jobs_intel.tags_from(rec, dups))
        item.eligibility = labels.get(r.id)
        items.append(item)
    return JobList(items=items, total=total, page=page, page_size=page_size,
                   pages=max(1, math.ceil(total / page_size)))


@router.get("/intel-facets")
def intel_facets() -> dict:
    """Agent 2 filter values with counts: role families (tech jobs), work models, engagements, seniority levels;
    and Agent 3 labels (eligibility)."""
    return web.intel_facets()


@router.get("/countries", response_model=list[NameCount])
def job_countries() -> list[NameCount]:
    """Countries of the stored jobs with their counts, biggest first ("unknown" = location does not say)."""
    return [NameCount(name=name or "unknown", count=n) for name, n in web.countries()]


@router.get("/job-types", response_model=list[NameCount])
def job_types() -> list[NameCount]:
    """Job types of the stored jobs with their counts ("none" = not specified)."""
    rows, remote = web.job_types()
    return [NameCount(name=name or "none", count=n) for name, n in rows] + [NameCount(name="remote", count=remote)]


@router.get("/{job_id}", response_model=JobDetail)
def get_job(job_id: int) -> JobDetail:
    job, rec, dups = web.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    out = _model(JobDetail, job)
    out.apply_emails = apply_emails(job.description, job.apply_url)
    if rec is not None:
        out.insights = JobInsights(**jobs_intel.insights_from(rec, dups))
    detail = web.eligibility_detail(job_id)
    if detail is not None:
        from app.eligibility import memory

        family = rec.get("role_family") if rec is not None else None
        detail["company_memory"] = memory.public(memory.get(job.company), job_id, family)
        out.eligibility = detail["label"]
        out.eligibility_detail = JobEligibility(**detail)
    return out


class CompanyAnswer(BaseModel):
    answer: Literal["yes", "no"] | None = Field(None, description="yes = India OK, no = no India, empty = forget")
    note: str | None = Field(None, max_length=500)
    scope: Literal["company", "skill_area", "job"] = Field(
        "company", description="company = every job; skill_area = this job's skill area only; job = this job only")


@router.post("/{job_id}/company-eligibility")
def set_company_eligibility(job_id: int, body: CompanyAnswer, user=Depends(auth.require_user)) -> dict:
    """Agent 3 eligibility memory: save what this job's company told us about delivery from India, for the whole
    company, this job's skill area or this job only, then re-assess every stored job of that company at once (any
    signed-in user; the answer, who gave it and when it expires are kept)."""
    from app.eligibility import memory

    job, rec, _ = web.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    if not memory.key_of(job.company):
        raise HTTPException(status_code=422, detail="This job has no company name")
    family = rec.get("role_family") if rec is not None else None
    if body.scope == "skill_area" and not family:
        raise HTTPException(status_code=422, detail="This job has no skill area yet (Agent 2 has not read it)")
    scope = {"company": "company", "skill_area": "skill_area", "job": "jobs"}[body.scope]
    doc = memory.set_answer(job.company, body.answer, body.note, getattr(user, "id", None), scope=scope,
                            role_family=family if scope == "skill_area" else None,
                            job_ids=[job_id] if scope == "jobs" else None)
    counts = memory.reassess_company(job.company)
    from app import audit

    audit.record("eligibility.answer", user, "company", memory.key_of(job.company),
                 changes={"answer": [None, body.answer], "scope": [None, body.scope],
                          "skill_area": [None, family if scope == "skill_area" else None]},
                 note=(body.note or "").strip() or f"from job {job_id}" + ("" if body.answer else " (removed)"))
    return {"company_memory": memory.public(doc, job_id, family), **counts}
