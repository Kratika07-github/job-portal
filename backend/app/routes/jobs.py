import math
import re
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import exists, func, or_, select
from sqlalchemy.orm import Session, aliased

from app.db import get_db
from app.ingest.apply_email import apply_emails
from app.models import Job
from app import jobs_intel
from app.schemas import JobDetail, JobInsights, JobList, JobSummary, JobTags, NameCount
from app.targets.contacts import vendor_companies

router = APIRouter(prefix="/v1/jobs", tags=["jobs"])


_SQUASH = r"[\s_/-]+"  # spaces, hyphens, underscores, slashes: "service now" = "ServiceNow" = "Service-Now"


def _squashed(column):
    """The column in lower case without spaces, hyphens, underscores and slashes (SQL side)."""
    return func.regexp_replace(func.lower(func.coalesce(column, "")), _SQUASH, "", "g")


def _search_condition(q: str):
    """Title, company or skills/tags contain the words, written with or without spaces or hyphens."""
    text = q.strip()
    like = f"%{text}%"
    squashed = re.sub(_SQUASH, "", text.lower())
    conditions = [Job.title.ilike(like), Job.company.ilike(like), Job.tags.ilike(like)]
    if squashed:
        conditions += [func.strpos(_squashed(Job.title), squashed) > 0,
                       func.strpos(_squashed(Job.tags), squashed) > 0]
    return or_(*conditions)


def _remote_condition():
    """A job counts as remote when its source says so, or its location or title says "remote"."""
    return or_(Job.workplace_type == "remote", Job.location_raw.ilike("%remote%"),
               Job.countries_allowed.ilike("%remote%"), Job.title.ilike("%remote%"))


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
    unique: bool = Query(False, description="one posting per opening (Agent 2 dedup): the newest one"),
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
    db: Session = Depends(get_db),
) -> JobList:
    filters = []
    if q and q.strip():
        filters.append(_search_condition(q))
    if source:
        filters.append(Job.source == source)
    if location:
        like = f"%{location.strip()}%"
        filters.append(or_(Job.location_raw.ilike(like), Job.countries_allowed.ilike(like)))
    if country:
        filters.append(Job.country.is_(None) if country.strip().lower() == "unknown" else Job.country == country.strip())
    if has_salary:
        filters.append(or_(Job.salary_min.is_not(None), Job.salary_max.is_not(None)))
    if job_type:
        wanted = [t.strip() for t in job_type.split(",") if t.strip()]
        kinds = [t for t in wanted if t != "none"]
        conds = ([Job.job_type.in_(kinds)] if kinds else []) + ([Job.job_type.is_(None)] if "none" in wanted else [])
        if conds:
            filters.append(or_(*conds))
    if remote:
        filters.append(_remote_condition())
    if apply_email:
        filters.append(Job.apply_emails.is_not(None))
    _, vendor_names = vendor_companies(db)
    if vendor:
        if not vendor_names:
            return JobList(items=[], total=0, page=page, page_size=page_size, pages=1)
        filters.append(Job.company.in_(vendor_names))
    if posted_within_days:
        filters.append(Job.posted_at >= datetime.now(timezone.utc) - timedelta(days=posted_within_days))
    if tech or role_family or work_model or engagement or seniority or unique:
        from app.intel.store import JobIntel

        conds = jobs_intel.intel_conditions(tech, role_family, work_model, engagement, seniority)
        if conds:
            filters.append(Job.id.in_(select(JobIntel.job_id).where(*conds)))
        if unique:  # the newest posting of every opening: hide a job when its opening has a newer posting;
            # jobs without intel or without a cluster stay. NOT EXISTS uses the indexes (job_id, cluster_key).
            own, newer = aliased(JobIntel), aliased(JobIntel)
            filters.append(~exists(select(1).select_from(own)
                                   .join(newer, newer.cluster_key == own.cluster_key)
                                   .where(own.job_id == Job.id, newer.job_id > own.job_id)))

    total = db.scalar(select(func.count()).select_from(Job).where(*filters)) or 0
    rows = db.scalars(
        select(Job)
        .where(*filters)
        .order_by(Job.posted_at.desc().nulls_last(), Job.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    vendor_set = set(vendor_names)
    intel = _page_intel(db, [r.id for r in rows])
    items = []
    for r in rows:
        item = JobSummary.model_validate(r)
        item.has_vendor_contact = r.company in vendor_set
        item.intel = intel.get(r.id)
        items.append(item)
    return JobList(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        pages=max(1, math.ceil(total / page_size)),
    )


def _page_intel(db: Session, ids: list[int]) -> dict[int, JobTags]:
    """Agent 2 labels for the jobs of one page (one query + one for the duplicate counts); {} if no job_intel table."""
    if not ids:
        return {}
    try:
        from app.intel.store import JobIntel

        recs = db.scalars(select(JobIntel).where(JobIntel.job_id.in_(ids))).all()
        keys = {r.cluster_key for r in recs if r.cluster_key}
        sizes = dict(db.execute(select(JobIntel.cluster_key, func.count()).where(JobIntel.cluster_key.in_(keys))
                                .group_by(JobIntel.cluster_key)).all()) if keys else {}
    except Exception:  # older database without job_intel: the page still works
        db.rollback()
        return {}
    return {r.job_id: JobTags(**jobs_intel.tags_from(r, max(0, sizes.get(r.cluster_key, 1) - 1))) for r in recs}


@router.get("/intel-facets")
def intel_facets(db: Session = Depends(get_db)) -> dict:
    """Agent 2 filter values with counts: role families (tech jobs), work models, engagements, seniority levels."""
    from app.intel.store import JobIntel

    def counts(column, *where):
        rows = db.execute(select(column, func.count()).where(column.is_not(None), *where)
                          .group_by(column).order_by(func.count().desc())).all()
        return [{"name": n, "count": c} for n, c in rows]

    return {"role_family": counts(JobIntel.role_family, JobIntel.is_tech.is_(True)),
            "work_model": counts(JobIntel.work_model), "engagement": counts(JobIntel.engagement),
            "seniority": counts(JobIntel.seniority),
            "tech": db.scalar(select(func.count()).select_from(JobIntel).where(JobIntel.is_tech.is_(True))) or 0}


@router.get("/countries", response_model=list[NameCount])
def job_countries(db: Session = Depends(get_db)) -> list[NameCount]:
    """Countries of the stored jobs with their counts, biggest first ("unknown" = location does not say)."""
    rows = db.execute(select(Job.country, func.count()).group_by(Job.country).order_by(func.count().desc())).all()
    return [NameCount(name=name or "unknown", count=n) for name, n in rows]


@router.get("/job-types", response_model=list[NameCount])
def job_types(db: Session = Depends(get_db)) -> list[NameCount]:
    """Job types of the stored jobs with their counts ("none" = not specified)."""
    rows = db.execute(select(Job.job_type, func.count()).group_by(Job.job_type).order_by(func.count().desc())).all()
    remote = db.scalar(select(func.count()).select_from(Job).where(_remote_condition())) or 0
    return [NameCount(name=name or "none", count=n) for name, n in rows] + [NameCount(name="remote", count=remote)]


@router.get("/{job_id}", response_model=JobDetail)
def get_job(job_id: int, db: Session = Depends(get_db)) -> JobDetail:
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    out = JobDetail.model_validate(job)
    out.apply_emails = apply_emails(job.description, job.apply_url)
    try:
        from app.intel.store import JobIntel

        rec = db.get(JobIntel, job_id)
        if rec is not None:
            dups = []
            if rec.cluster_key:
                for d in db.execute(select(Job.id, Job.source, Job.title, Job.company, Job.job_url, Job.apply_url)
                                    .join(JobIntel, JobIntel.job_id == Job.id)
                                    .where(JobIntel.cluster_key == rec.cluster_key, Job.id != job_id).limit(10)):
                    dups.append({"id": d.id, "source": d.source, "title": d.title, "company": d.company,
                                 "url": d.job_url or d.apply_url})
            out.insights = JobInsights(**jobs_intel.insights_from(rec, dups))
    except Exception:  # no job_intel table (older database): the job still opens
        db.rollback()
    return out
