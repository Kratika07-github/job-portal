from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base

# JSONB on Postgres, plain JSON elsewhere
JSONType = JSON().with_variant(JSONB(), "postgresql")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Source(Base):
    """One row per data source (jobicy, himalayas, remoteok)."""

    __tablename__ = "sources"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(100), nullable=False)
    base_url: Mapped[str] = mapped_column(String(500), nullable=False)
    access_method: Mapped[str] = mapped_column(String(50), nullable=False, default="public_api")
    enabled: Mapped[bool] = mapped_column(default=True, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="never_run")  # never_run|running|ok|failed
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_job_count: Mapped[int | None] = mapped_column(Integer)
    last_error: Mapped[str | None] = mapped_column(Text)
    failure_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    priority: Mapped[str] = mapped_column(String(10), nullable=False, default="normal")  # high|normal|low
    # approved = fetched; paused = kept but not fetched (by hand or schedule); blocked = not allowed to fetch
    access_status: Mapped[str] = mapped_column(String(20), nullable=False, default="approved")


class SyncRun(Base):
    """History of every fetch run per source."""

    __tablename__ = "sync_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="running")  # running|ok|failed
    jobs_fetched: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    jobs_new: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    jobs_updated: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    raw_file: Mapped[str | None] = mapped_column(String(500))
    error: Mapped[str | None] = mapped_column(Text)


class Job(Base):
    """One job posting from one source. Missing fields stay NULL; nothing is invented."""

    __tablename__ = "jobs"
    __table_args__ = (
        UniqueConstraint("source", "source_job_id", name="uq_jobs_source_job_id"),
        Index("ix_jobs_posted_at", "posted_at"),
        Index("ix_jobs_company", "company"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    source_job_id: Mapped[str] = mapped_column(String(300), nullable=False)

    title: Mapped[str | None] = mapped_column(Text)
    company: Mapped[str | None] = mapped_column(Text)
    location_raw: Mapped[str | None] = mapped_column(Text)
    countries_allowed: Mapped[str | None] = mapped_column(Text)
    country: Mapped[str | None] = mapped_column(String(60), index=True)  # one country read from the location, or "Multiple"
    timezones: Mapped[str | None] = mapped_column(Text)
    employment_type: Mapped[str | None] = mapped_column(String(200))
    seniority: Mapped[str | None] = mapped_column(String(200))
    salary_min: Mapped[float | None] = mapped_column(Float)
    salary_max: Mapped[float | None] = mapped_column(Float)
    currency: Mapped[str | None] = mapped_column(String(10))
    salary_period: Mapped[str | None] = mapped_column(String(10))  # hour|day|week|month|year, None = not given
    workplace_type: Mapped[str | None] = mapped_column(String(20))  # remote|hybrid|onsite, None = not given
    # full_time|contract|contract_to_hire|part_time|internship, None = not given (app.ingest.job_types)
    job_type: Mapped[str | None] = mapped_column(String(20), index=True)
    tags: Mapped[str | None] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    job_url: Mapped[str | None] = mapped_column(Text)
    apply_url: Mapped[str | None] = mapped_column(Text)
    # e-mails the post gives for applying, comma-separated (app.ingest.apply_email); NULL = none. Set on every fetch.
    apply_emails: Mapped[str | None] = mapped_column(Text)
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    raw: Mapped[dict | None] = mapped_column(JSONType)

    @property
    def has_apply_email(self) -> bool:
        """The post gives an e-mail to apply (for JobSummary)."""
        return bool(self.apply_emails)


class AtsBoard(Base):
    """A company's public job board on Greenhouse, Lever or Ashby (the board registry)."""

    __tablename__ = "ats_boards"
    __table_args__ = (UniqueConstraint("provider", "slug", name="uq_ats_boards_provider_slug"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider: Mapped[str] = mapped_column(String(20), nullable=False, index=True)  # greenhouse|lever|ashby
    slug: Mapped[str] = mapped_column(String(200), nullable=False)
    company_name: Mapped[str] = mapped_column(Text, nullable=False)  # company name as seen in our jobs
    board_name: Mapped[str | None] = mapped_column(Text)  # name the ATS reports, when it has one
    # verified (fetched) | unverified (needs review) | empty (no open jobs) | not_found (no board / gone)
    status: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    verify_reason: Mapped[str | None] = mapped_column(Text)  # why it was (not) verified
    discovered_via: Mapped[str] = mapped_column(String(50), nullable=False, default="our_jobs")  # our_jobs|seed:<list>
    enabled: Mapped[bool] = mapped_column(default=True, nullable=False)
    open_jobs: Mapped[int | None] = mapped_column(Integer)
    discovered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # last existence check
    etag: Mapped[str | None] = mapped_column(Text)  # fingerprint of the last full download (HTTP ETag)
    etag_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # when that download happened
    seen_ids: Mapped[str | None] = mapped_column(Text)  # careerpage/sitemap: job IDs already decided (one per line)
    url_pattern: Mapped[str | None] = mapped_column(Text)  # sitemap: shape of the site's job page addresses (regex)


class AtsCompanyCheck(Base):
    """One row per company we already probed, so discovery never checks it twice."""

    __tablename__ = "ats_company_checks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company_name: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    result: Mapped[str] = mapped_column(String(20), nullable=False)  # found|not_found|skipped
    slugs_tried: Mapped[str | None] = mapped_column(Text)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class TargetCompany(Base):
    """A company from Ziventra's target lists (data/targets/), with what we know about its hiring."""

    __tablename__ = "target_companies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name_key: Mapped[str] = mapped_column(String(200), unique=True, nullable=False)  # normalised name, used to merge lists
    ext_id: Mapped[str | None] = mapped_column(String(50))  # ID in the source list, e.g. US-0001 / VND-041
    name: Mapped[str] = mapped_column(Text, nullable=False)
    company_type: Mapped[str | None] = mapped_column(String(50))  # End Client / Product | Staffing Prime | ...
    industry: Mapped[str | None] = mapped_column(String(100))
    priority: Mapped[str | None] = mapped_column(String(5))  # P1 | P2 | P3
    website: Mapped[str | None] = mapped_column(Text)
    career_url: Mapped[str | None] = mapped_column(Text)
    tech_domains: Mapped[str | None] = mapped_column(Text)
    groups: Mapped[str | None] = mapped_column(Text)
    expertise: Mapped[str | None] = mapped_column(Text)
    lists: Mapped[str | None] = mapped_column(Text)  # which target lists name this company

    # Filled by: python -m app.targets.match
    ats_provider: Mapped[str | None] = mapped_column(String(20))
    ats_slug: Mapped[str | None] = mapped_column(String(200))
    board_company: Mapped[str | None] = mapped_column(Text)  # company name on the matched board's jobs
    ats_match: Mapped[str] = mapped_column(String(20), nullable=False, default="none")  # confirmed|likely|possible|none
    ats_note: Mapped[str | None] = mapped_column(Text)
    jobs_total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    jobs_7d: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    jobs_2d: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    top_titles: Mapped[str | None] = mapped_column(Text)
    job_sources: Mapped[str | None] = mapped_column(Text)
    matched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    discover_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Filled by: python -m app.targets.ats_detect (job system linked from the company's careers pages)
    career_ats: Mapped[str | None] = mapped_column(String(30))  # workday | oracle | icims | ... | jsonld
    career_ats_ref: Mapped[str | None] = mapped_column(Text)  # board reference on that system, when found
    career_page: Mapped[str | None] = mapped_column(Text)  # page where it was seen
    career_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class VendorContact(Base):
    """A person at a vendor / target company, from Ziventra's contact sheet (python -m app.targets.contacts import).

    Shown on the vendor's jobs ("Contact vendor") and on the Targets page. One way to reach them is used, in this
    order: work email, personal email, LinkedIn; phone numbers are shown when present.
    """

    __tablename__ = "vendor_contacts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    contact_key: Mapped[str] = mapped_column(String(300), unique=True, nullable=False)  # linkedin url / email / vendor+name
    vendor: Mapped[str] = mapped_column(Text, nullable=False)  # company name as written in the sheet
    vendor_key: Mapped[str] = mapped_column(String(200), nullable=False, index=True)  # normalize_name(vendor)
    target_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("target_companies.id", ondelete="SET NULL"), index=True)
    name: Mapped[str | None] = mapped_column(Text)
    title: Mapped[str | None] = mapped_column(Text)
    role: Mapped[str | None] = mapped_column(String(60))  # Recruiter / HR | Vendor management | Account / BD | ...
    tech: Mapped[str | None] = mapped_column(String(100))
    location: Mapped[str | None] = mapped_column(Text)
    priority: Mapped[str | None] = mapped_column(String(5))
    work_email: Mapped[str | None] = mapped_column(String(254))
    personal_email: Mapped[str | None] = mapped_column(String(254))
    phone: Mapped[str | None] = mapped_column(String(60))
    company_phone: Mapped[str | None] = mapped_column(String(60))
    linkedin_url: Mapped[str | None] = mapped_column(Text)
    source_file: Mapped[str | None] = mapped_column(Text)
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class User(Base):
    """Someone who can sign in to the portal (email + password). Admins also see the Admin pages."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(254), nullable=False, unique=True)  # stored lower-case
    name: Mapped[str | None] = mapped_column(String(120))
    password_hash: Mapped[str] = mapped_column(String(300), nullable=False)  # scrypt, see app.auth
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # last time the password was entered
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # last request (kept to ~5 minutes)
    is_admin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)  # set with python -m app.admin


class UserSession(Base):
    """A signed-in browser. The cookie holds a random token; only its SHA-256 is stored."""

    __tablename__ = "user_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    user_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class JobEvent(Base):
    """
    Events for the next agents (outbox): job.discovered, job.changed, source.sync.completed.
    Kept EVENTS_KEEP_DAYS days (14), longer than the jobs themselves; job_id is not a foreign key
    because jobs are deleted after JOBS_KEEP_DAYS. idempotency_key makes a repeated write a no-op.
    """

    __tablename__ = "job_events"
    __table_args__ = (
        Index("ix_job_events_type_created", "event_type", "created_at"),
        Index("ix_job_events_source_job", "source", "source_job_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_type: Mapped[str] = mapped_column(String(40), nullable=False)
    source: Mapped[str] = mapped_column(String(50), nullable=False)
    source_job_id: Mapped[str | None] = mapped_column(String(300))
    job_id: Mapped[int | None] = mapped_column(Integer)
    company: Mapped[str | None] = mapped_column(Text)
    payload: Mapped[dict | None] = mapped_column(JSONType)
    run_id: Mapped[int | None] = mapped_column(Integer, index=True)  # correlation: the fetch run (sync_runs.id)
    idempotency_key: Mapped[str] = mapped_column(String(300), nullable=False, unique=True)
    producer_version: Mapped[str] = mapped_column(String(40), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, index=True)


class SkippedJob(Base):
    """
    Jobs not stored because of the English-only filter (JOBS_ENGLISH_ONLY): remembered so the next runs treat
    them as known and do not open their pages again. Kept SKIPPED_KEEP_DAYS days (14).
    """

    __tablename__ = "skipped_jobs"
    __table_args__ = (UniqueConstraint("source", "source_job_id", name="uq_skipped_jobs_source_job"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(50), nullable=False)
    source_job_id: Mapped[str] = mapped_column(String(300), nullable=False)
    reason: Mapped[str] = mapped_column(String(40), nullable=False)  # e.g. "language:de"
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, index=True)


class PasswordReset(Base):
    """A "forgot password" link. The email holds a random token; only its SHA-256 is stored. One use, short life."""

    __tablename__ = "password_resets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    user_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
