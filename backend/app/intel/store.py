"""
job_intel table (Agent 2's own table) and the run that fills it. Reads jobs, writes only job_intel.

    process(db, limit=..., refresh=False, dry_run=False) -> counts
"""

from __future__ import annotations

import hashlib
import time
from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, column, inspect, select, table, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.db import Base
from app.intel import dedup, lifecycle
from app.intel.rules import RULES_VERSION, JobInput, extract
from app.models import Job

JSONType = JSON().with_variant(JSONB(), "postgresql")


class JobIntel(Base):
    """Agent 2's Job Intelligence Object for one job. The full object is in `data`; a few fields are columns for filters."""

    __tablename__ = "job_intel"

    job_id: Mapped[int] = mapped_column(Integer, ForeignKey("jobs.id", ondelete="CASCADE"), primary_key=True)
    rules_version: Mapped[str] = mapped_column(String(20), nullable=False)
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False)  # title + description + key fields: re-run when it changes
    lifecycle_state: Mapped[str] = mapped_column(String(20), nullable=False)  # normalized | updated | classified | active
    role_family: Mapped[str | None] = mapped_column(String(40), index=True)
    is_tech: Mapped[bool | None] = mapped_column(Boolean, index=True)
    seniority: Mapped[str | None] = mapped_column(String(30))
    work_model: Mapped[str | None] = mapped_column(String(20))
    engagement: Mapped[str | None] = mapped_column(String(30))
    experience_min: Mapped[int | None] = mapped_column(Integer)
    experience_max: Mapped[int | None] = mapped_column(Integer)
    positions_explicit: Mapped[int | None] = mapped_column(Integer)
    has_restriction: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    mandatory_skills: Mapped[list | None] = mapped_column(JSONType)
    cluster_key: Mapped[str | None] = mapped_column(String(300), index=True)
    data: Mapped[dict] = mapped_column(JSONType, nullable=False)
    processed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


_FIELDS = (Job.id, Job.title, Job.company, Job.description, Job.location_raw, Job.countries_allowed, Job.country,
           Job.workplace_type, Job.job_type, Job.employment_type, Job.seniority, Job.salary_min, Job.salary_max,
           Job.currency, Job.salary_period, Job.tags, Job.posted_at, Job.source)


def input_hash(row) -> str:
    parts = [row.title, row.company, row.description, row.location_raw, row.countries_allowed, row.workplace_type,
             row.job_type, row.employment_type, row.seniority, row.salary_min, row.salary_max,
             getattr(row, "country", None)]  # rules-21: a bare "$" takes the country's dollar
    return hashlib.sha256("\x1f".join("" if p is None else str(p) for p in parts).encode()).hexdigest()


def cluster_key(row) -> str | None:
    """First key for a new row (company + normalized title); recluster() then merges by requisition ID and fuzzy title."""
    c, t = dedup.normalize_company(row.company), dedup.normalize_title(row.title)
    return f"{c}|{t}"[:300] if c and t else None


def to_input(row) -> JobInput:
    return JobInput(title=row.title, company=row.company, description=row.description, location_raw=row.location_raw,
                    countries_allowed=row.countries_allowed, workplace_type=row.workplace_type, job_type=row.job_type,
                    employment_type=row.employment_type, seniority=row.seniority, salary_min=row.salary_min,
                    salary_max=row.salary_max, currency=row.currency, salary_period=row.salary_period, tags=row.tags,
                    posted_at=row.posted_at, source=row.source, country=getattr(row, "country", None))


def build_row(row, obj: dict, existing: JobIntel | None, now: datetime, reason: str = "") -> JobIntel:
    """Fill a job_intel row from the object; a rebuilt row keeps its lifecycle history and moves to "updated"."""
    rec = existing or JobIntel(job_id=row.id)
    rec.rules_version = obj["rules_version"]
    rec.input_hash = input_hash(row)
    if existing is None:
        state, why = lifecycle.next_state(None, "extracted"), reason or "first extraction"
        obj = lifecycle.record(obj, state, why, now)
    else:
        state = lifecycle.next_state(existing.lifecycle_state, "rebuilt")
        obj = lifecycle.record({**obj, "lifecycle": (existing.data or {}).get("lifecycle", [])}, state, reason or "rebuilt", now)
    rec.lifecycle_state = state
    rec.role_family = obj["role_family"]["value"]
    rec.is_tech = obj["is_tech"]
    rec.seniority = obj["seniority"]["value"]
    rec.work_model = obj["work_model"]["value"]
    rec.engagement = obj["engagement"]["value"]
    exp = obj["experience_years"]["value"] or {}
    rec.experience_min, rec.experience_max = exp.get("min"), exp.get("max")
    rec.positions_explicit = obj["positions_explicit"]["value"]
    rec.has_restriction = bool(obj["restrictions"])
    rec.mandatory_skills = [s["id"] for s in obj["skills"]["mandatory"]]
    if existing is None or rec.cluster_key is None:
        rec.cluster_key = cluster_key(row)  # recluster() then sets the final key
    rec.data = obj
    rec.processed_at = now
    return rec


def changed_by_events(db: Session) -> set[int]:
    """
    Job ids with a job.changed event (Agent 1's job_events table, read only) newer than our last build of that job.
    Empty when the table does not exist (an older database or a local test database).
    """
    if not inspect(db.get_bind()).has_table("job_events"):
        return set()
    ev = table("job_events", column("job_id", Integer), column("event_type", String), column("created_at", DateTime(timezone=True)))
    q = (select(ev.c.job_id).distinct()
         .join(JobIntel, JobIntel.job_id == ev.c.job_id)
         .where(ev.c.event_type == "job.changed", ev.c.created_at > JobIntel.processed_at))
    return set(db.scalars(q))


def _build(db: Session, ids: list[int], event_ids: set[int], dry_run: bool, batch: int, log) -> tuple[dict, set[str]]:
    """Build / rebuild job_intel for these job ids, one commit per batch. Returns (counts, affected normalized companies)."""
    counts = {"seen": 0, "new": 0, "updated": 0, "unchanged": 0}
    affected: set[str] = set()
    now = datetime.now(timezone.utc)
    for i in range(0, len(ids), batch):
        chunk = ids[i:i + batch]
        rows = db.execute(select(*_FIELDS).where(Job.id.in_(chunk))).all()
        existing = {r.job_id: r for r in db.scalars(select(JobIntel).where(JobIntel.job_id.in_(chunk)))}
        for row in rows:
            counts["seen"] += 1
            old = existing.get(row.id)
            if old is not None and old.input_hash == input_hash(row) and old.rules_version == RULES_VERSION:
                counts["unchanged"] += 1
                if row.id in event_ids and not dry_run:
                    old.processed_at = now  # the job.changed event is handled: not picked again on the next run
                continue
            obj = extract(to_input(row))
            counts["updated" if old is not None else "new"] += 1
            if old is None:
                reason = "first extraction"
            elif old.rules_version != RULES_VERSION:
                reason = f"rules {old.rules_version} -> {RULES_VERSION}"
            else:
                reason = "job.changed event" if row.id in event_ids else "JD text changed"
            affected.add(dedup.normalize_company(row.company))
            if not dry_run:
                db.add(build_row(row, obj, old, now, reason))
        if dry_run:
            db.rollback()
        else:
            db.commit()
        if len(ids) > batch:
            log(f"[intel] {min(i + batch, len(ids))}/{len(ids)} jobs checked: {counts['new']} new, {counts['updated']} updated"
                + (" (dry run, nothing written)" if dry_run else ""))
    affected.discard("")
    return counts, affected


def process(db: Session, limit: int = 0, refresh: bool = False, dry_run: bool = False, source: str | None = None,
            batch: int = 200, log=print) -> dict:
    """
    Build the Job Intelligence Object for:
      - jobs that have none yet,
      - jobs with a job.changed event since our last build (rebuilt only if their text really changed),
      - refresh=True: every job whose text or rules version changed.
    dry_run: extract and count, write nothing. Afterwards: dedup for the affected companies, then lifecycle refresh.
    """
    started = time.perf_counter()
    q = select(Job.id).outerjoin(JobIntel, JobIntel.job_id == Job.id)
    if not refresh:
        q = q.where(JobIntel.job_id.is_(None))
    if source:
        q = q.where(Job.source == source)
    q = q.order_by(Job.id.desc())
    if limit:
        q = q.limit(limit)
    ids = list(db.scalars(q))  # ids first: each batch is read, written and committed on its own
    event_ids = set() if refresh else changed_by_events(db)
    if source and event_ids:
        event_ids = set(db.scalars(select(Job.id).where(Job.id.in_(event_ids), Job.source == source)))
    seen_ids = set(ids)
    ids += sorted(event_ids - seen_ids)
    counts, affected = _build(db, ids, event_ids, dry_run, batch, log)
    counts["from_events"] = len(event_ids - seen_ids)
    if not dry_run:
        if affected:
            recluster(db, companies=affected, log=log)
        lifecycle.refresh_active(db, log=log)
    counts["seconds"] = round(time.perf_counter() - started, 1)
    return counts


def process_ids(db: Session, job_ids, log=print, batch: int = 200) -> dict:
    """
    For the fetch / scheduler (Agent 1 calls this after a fetch with the job ids it added or changed):
    build or update job_intel for exactly these jobs, re-group duplicates of their companies only, and move
    classified -> active for these jobs. Jobs whose text and rules version are unchanged are skipped (cheap).
    Ids that no longer exist are ignored. Safe to call twice with the same ids. Returns counts and seconds.
    Commits its own work (one commit per batch of 200, then the dedup and the lifecycle step).
    Never raises because job_intel is missing: returns {"skipped": "..."} instead.
    """
    started = time.perf_counter()
    ids = sorted({int(i) for i in job_ids or [] if i is not None})
    if not ids:
        return {"seen": 0, "new": 0, "updated": 0, "unchanged": 0, "seconds": 0.0}
    if not inspect(db.get_bind()).has_table("job_intel"):
        return {"skipped": "job_intel table does not exist (run alembic upgrade head)"}
    event_ids = set(ids)  # a caller passes changed jobs: an unchanged one still gets processed_at = now
    counts, affected = _build(db, ids, event_ids, dry_run=False, batch=batch, log=log)
    t_build = time.perf_counter() - started
    if affected:
        recluster(db, companies=affected, log=log)
    lifecycle.refresh_active(db, job_ids=ids, log=log)
    counts["companies_reclustered"] = len(affected)
    counts["seconds_extract_write"] = round(t_build, 2)
    counts["seconds"] = round(time.perf_counter() - started, 2)
    log(f"[intel] process_ids: {counts}")
    return counts


def load_items(db: Session, companies: set[str] | None = None) -> list[dedup.Item]:
    """
    Dedup input. companies (normalized names): only those companies' rows; None = every row.
    Light path for process_ids: the distinct raw company names are read once, the ones that normalize to the wanted
    companies are kept, and only those companies' rows are loaded (no full scan of job_intel x jobs).
    """
    q = select(JobIntel.job_id, Job.company, Job.title, JobIntel.positions_explicit,
               JobIntel.data["requisition_id"]["value"].as_string(), JobIntel.mandatory_skills,
               Job.location_raw, Job.country, JobIntel.data["text_simhash"].as_string(),
               JobIntel.data["multi_location"]["value"].as_boolean(), Job.source).join(Job, Job.id == JobIntel.job_id)

    def items(rows) -> list[dedup.Item]:
        return [dedup.Item(job_id=r[0], company=r[1], title=r[2], positions=r[3], requisition_id=r[4],
                           skills=tuple(r[5] or ()), location_raw=r[6], country=r[7], text_simhash=r[8],
                           multi_location=bool(r[9]), source=r[10]) for r in rows]

    if companies is None:
        return items(db.execute(q))
    names = [c for c in db.scalars(select(Job.company).distinct().where(Job.company.is_not(None)))
             if dedup.normalize_company(c) in companies]
    out: list[dedup.Item] = []
    for i in range(0, len(names), 500):
        out += items(db.execute(q.where(Job.company.in_(names[i:i + 500]))))
    return out


def recluster(db: Session, companies: set[str] | None = None, log=print) -> dict:
    """
    Re-assign cluster_key (requisition ID -> title -> fuzzy title). companies = normalized company names whose
    jobs were new or changed in this run (only they can change); None = every company. Writes only changed keys.
    """
    items = load_items(db, companies)
    keys = dedup.cluster(items)
    ids = [it.job_id for it in items]
    current: dict[int, str | None] = {}
    for i in range(0, len(ids), 1000):
        current.update(db.execute(select(JobIntel.job_id, JobIntel.cluster_key).where(JobIntel.job_id.in_(ids[i:i + 1000]))).all())
    changed = [(jid, key) for jid, key in keys.items() if current.get(jid) != key]
    # one executemany per 1,000 rows (ORM bulk UPDATE by primary key), not one round trip per row:
    # a change of the key format re-keys every row, which made a 1,000-job refresh 3x slower on a remote database
    for i in range(0, len(changed), 1000):
        db.execute(update(JobIntel), [{"job_id": jid, "cluster_key": key} for jid, key in changed[i:i + 1000]])
        db.commit()
    counts = dedup.opening_counts(items, keys)
    summary = {
        "companies": "all" if companies is None else len(companies),
        "postings": sum(c["posting_count"] for c in counts.values()),
        "unique_openings": len(counts),
        "clusters_with_duplicates": sum(1 for c in counts.values() if c["posting_count"] > 1),
        "openings_with_stated_headcount": sum(1 for c in counts.values() if c["resource_opening_count"]),
        "keys_changed": len(changed),
    }
    log(f"[intel] dedup: {summary}")
    return summary
