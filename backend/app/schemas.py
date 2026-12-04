from datetime import datetime

from pydantic import BaseModel, ConfigDict, field_validator


class JobTags(BaseModel):
    """Agent 2 (Job Intelligence) labels for a job card."""

    role_family: str | None = None
    is_tech: bool | None = None
    seniority: str | None = None
    work_model: str | None = None
    engagement: str | None = None
    rate: str | None = None  # from the description ("$70–80/hr"), when the source gave no salary
    duplicates: int = 0  # other postings of the same opening (Agent 2 dedup)
    restricted: bool = False  # the post states a restriction (citizenship, W2 only, local only, ...)


class LabelledLine(BaseModel):
    key: str
    label: str
    evidence: str | None = None


class DuplicatePosting(BaseModel):
    id: int
    source: str
    title: str | None = None
    company: str | None = None
    url: str | None = None


class JobInsights(BaseModel):
    """Agent 2's reading of one job; every *_evidence is the line of the post the value comes from."""

    role_family: str | None = None
    is_tech: bool | None = None
    seniority: str | None = None
    seniority_evidence: str | None = None
    work_model: str | None = None
    work_model_evidence: str | None = None
    engagement: str | None = None
    engagement_evidence: str | None = None
    experience_min: int | None = None
    experience_max: int | None = None
    duration: str | None = None
    positions: int | None = None
    skills_mandatory: list[str] = []
    skills_preferred: list[str] = []
    certifications: list[str] = []
    rate: str | None = None
    rate_evidence: str | None = None
    restrictions: list[LabelledLine] = []
    open_to: list[LabelledLine] = []
    countries: list[str] = []
    duplicates: list[DuplicatePosting] = []
    rules_version: str | None = None


class EligibilityCheck(BaseModel):
    """One Agent 3 check: geography, engagement or legal, with the lines of the post behind it."""

    name: str
    status: str | None = None  # confirmed_yes / confirmed_no / unknown / conflicting_evidence / review
    lines: list[str] = []
    notes: list[str] = []


class CompanyMemoryAnswer(BaseModel):
    """One answer a company gave, with the scope it was given for and when it expires."""

    id: str | None = None
    answer: str  # yes / no
    scope: str = "company"  # company / skill_area / jobs
    role_family: str | None = None
    job_ids: list[int] = []
    requirement_id: int | None = None
    source: str = "manual"  # manual / requirement
    note: str | None = None
    by_user: int | None = None
    at: datetime | None = None
    expires_on: datetime | None = None
    expired: bool = False


class CompanyMemory(BaseModel):
    """What the company told us about delivery from India (Agent 3 eligibility memory), for one job: the answer that
    applies (or the expired one to ask about again; answer None when none covers this job) and all of them."""

    company: str | None = None
    answer: str | None = None
    scope: str | None = None
    role_family: str | None = None
    requirement_id: int | None = None
    source: str | None = None
    note: str | None = None
    at: datetime | None = None
    by_user: int | None = None
    expires_on: datetime | None = None
    expired: bool = False
    applies: bool = False  # this answer changes this job's label (valid and covers it)
    answers: list[CompanyMemoryAnswer] = []


class JobEligibility(BaseModel):
    """Agent 3 (Offshore Feasibility) for one job: can Ziventra supply it from India?"""

    label: str  # Eligible / Likely / Review / Unconfirmed / Location limited / Restricted
    india_based: bool = False
    reasons: list[str] = []
    question: str | None = None  # what to ask the company (None for Eligible / Restricted)
    checks: list[EligibilityCheck] = []
    notes: list[str] = []  # delivery (travel, time zone) and rate notes
    version: str | None = None
    assessed_at: datetime | None = None
    company_memory: CompanyMemory | None = None  # the company's answer, applied to this job's label


class JobSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source: str
    title: str | None
    company: str | None
    location_raw: str | None
    countries_allowed: str | None
    country: str | None
    employment_type: str | None
    job_type: str | None = None
    workplace_type: str | None = None
    salary_min: float | None
    salary_max: float | None
    currency: str | None
    salary_period: str | None
    posted_at: datetime | None
    has_apply_email: bool = False  # the post gives an e-mail to apply (jobs.apply_emails)
    has_vendor_contact: bool = False  # the company is a vendor in the contact sheet (Contact vendor button)
    intel: JobTags | None = None  # Agent 2 labels (None while the job has no job_intel yet)
    eligibility: str | None = None  # Agent 3 label (None while the job is not assessed yet)


class JobDetail(JobSummary):
    source_job_id: str
    timezones: str | None
    seniority: str | None
    tags: str | None
    description: str | None
    job_url: str | None
    apply_url: str | None
    first_seen_at: datetime
    last_seen_at: datetime
    apply_emails: list[str] = []  # addresses the post gives for applying (app.ingest.apply_email), worked out on read
    insights: JobInsights | None = None  # Agent 2 (None while the job has no job_intel yet)
    eligibility_detail: JobEligibility | None = None  # Agent 3 (None while the job is not assessed yet)

    @field_validator("apply_emails", mode="before")
    @classmethod
    def _split_stored(cls, v):
        """jobs.apply_emails is stored as text ("a@x.com, b@y.com") or NULL; the API gives a list."""
        if v is None:
            return []
        if isinstance(v, str):
            return [e.strip() for e in v.split(",") if e.strip()]
        return v


class JobList(BaseModel):
    items: list[JobSummary]
    total: int
    page: int
    page_size: int
    pages: int


class SourceCount(BaseModel):
    source: str
    display_name: str
    count: int


class Completeness(BaseModel):
    source: str
    display_name: str
    total: int
    fields: dict[str, int]  # field name -> % filled (0-100)


class NameCount(BaseModel):
    name: str
    count: int


class Stats(BaseModel):
    total_jobs: int
    unique_companies: int
    active_sources: int
    cross_source_duplicates: int
    last_sync_at: datetime | None
    by_source: list[SourceCount]
    completeness: list[Completeness]
    top_locations: list[NameCount]
    top_companies: list[NameCount]


class SourceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    display_name: str
    base_url: str
    access_method: str
    enabled: bool
    status: str
    last_sync_at: datetime | None
    last_job_count: int | None
    last_error: str | None
    failure_count: int
    priority: str = "normal"  # high|normal|low
    access_status: str = "approved"  # approved|paused|blocked
    last_new_jobs: int | None = None  # jobs added by the last finished run
    schedule_hours: float | None = None  # automatic fetch interval (None = by hand only)
    next_run_at: datetime | None = None


class SourcesResponse(BaseModel):
    sync_running: bool
    sync_stopping: bool = False  # Stop was pressed; the source being fetched is finishing
    scheduler_on: bool = False
    sources: list[SourceOut]


class SyncStarted(BaseModel):
    started: bool
    message: str


class AtsBoardOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    provider: str
    slug: str
    company_name: str
    board_name: str | None
    status: str
    verify_reason: str | None
    discovered_via: str
    enabled: bool
    open_jobs: int | None
    last_checked_at: datetime | None = None
    discovered_at: datetime
    last_synced_at: datetime | None


class AtsSummary(BaseModel):
    companies_checked: int
    companies_found: int
    hit_rate: float  # percent
    companies_left: int
    boards_by_provider: dict[str, int]
    boards_by_status: dict[str, int]
    live_by_provider: dict[str, int]  # verified + enabled boards (the ones that are fetched)
    live_open_jobs: int  # open jobs on those boards at the last check
    seed_boards_checked: int  # boards checked from the seed lists


class TargetOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    ext_id: str | None
    name: str
    company_type: str | None
    industry: str | None
    priority: str | None
    website: str | None
    career_url: str | None
    tech_domains: str | None
    expertise: str | None
    lists: str | None
    ats_provider: str | None
    ats_slug: str | None
    board_company: str | None
    ats_match: str
    ats_note: str | None
    jobs_total: int
    jobs_7d: int
    jobs_2d: int
    last_posted_at: datetime | None
    top_titles: str | None
    job_sources: str | None
    matched_at: datetime | None
    contacts: int = 0  # people in the vendor contact sheet
    career_ats: str | None = None
    career_page: str | None = None


class TargetSummary(BaseModel):
    total: int
    by_type: dict[str, int]
    by_match: dict[str, int]  # confirmed | likely | possible | none
    by_provider: dict[str, int]
    hiring_7d: int  # targets with at least one job posted in the last 7 days
    jobs_7d: int
    matched_at: datetime | None


class VendorContactOut(BaseModel):
    """One person at a vendor. channel: how to reach first (work_email | personal_email | linkedin | None = phone only)."""

    id: int
    vendor: str
    name: str | None = None
    title: str | None = None
    role: str | None = None
    tech: str | None = None
    location: str | None = None
    priority: str | None = None
    work_email: str | None = None
    personal_email: str | None = None
    phone: str | None = None
    company_phone: str | None = None
    linkedin_url: str | None = None
    channel: str | None = None
    tech_match: bool = False
    staffing: bool = False  # the company is a staffing firm ("Contact vendor"); else "Contact recruiter"
