"""
Agent 3 step 3.3: store the assessments. Reads jobs + job_intel, writes job_assessments, job_events
(offshore.assessed) and Agent 2's lifecycle (mark_classified). Never changes jobs.

    assess_ids(db, job_ids)                         # for the fetch chain: fetch -> process_ids -> assess_ids
    run(db, limit=1000, refresh=False, dry_run=False, tech_only=False, source=None)
    stats(db)

A job is assessed again only when its inputs change: Agent 2's input hash or rules version, ASSESS_VERSION, or the
business settings (record.assessment_hash). Jobs without job_intel are skipped (Agent 2 runs first).
"""

from __future__ import annotations

import time
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, func, inspect, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.db import Base
from app.eligibility import record
from app.eligibility.assess import assess
from app.eligibility.settings import DEFAULT, Business
from app.intel.store import JobIntel
from app.models import Job, JobEvent, JSONType

JOB_FIELDS = ("title", "company", "description", "location_raw", "countries_allowed", "country", "workplace_type",
              "job_type", "employment_type", "seniority", "salary_min", "salary_max", "currency", "salary_period",
              "tags", "posted_at")


class JobAssessment(Base):
    """Agent 3's latest assessment of one job. The full result is in `data`; a few fields are columns for filters."""

    __tablename__ = "job_assessments"

    job_id: Mapped[int] = mapped_column(Integer, ForeignKey("jobs.id", ondelete="CASCADE"), primary_key=True)
    classification: Mapped[str] = mapped_column(String(20), nullable=False, index=True)  # Eligible|Restricted|Review|Unconfirmed
    india_based: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    geography_status: Mapped[str | None] = mapped_column(String(30))
    engagement_status: Mapped[str | None] = mapped_column(String(30))
    legal_status: Mapped[str | None] = mapped_column(String(30))
    next_question: Mapped[str | None] = mapped_column(Text)
    assess_version: Mapped[str] = mapped_column(String(20), nullable=False)
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    data: Mapped[dict] = mapped_column(JSONType, nullable=False)
    assessed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)  # classification last changed


def _missing_table(db: Session) -> str | None:
    insp = inspect(db.get_bind())
    for name in ("job_intel", "job_assessments"):
        if not insp.has_table(name):
            return f"{name} table does not exist (run alembic upgrade head)"
    return None


def _write_events(db: Session, events: list[dict], log=print) -> int:
    """Insert offshore.assessed events (same idempotency key = no-op) in a savepoint: never undoes the assessments."""
    if not events:
        return 0
    postgres = db.get_bind().dialect.name == "postgresql"
    if postgres:
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.dialects.sqlite import insert
    now = datetime.now(timezone.utc)

    def write() -> None:
        for i in range(0, len(events), 200):
            batch = [{**e, "created_at": now} for e in events[i:i + 200]]
            db.execute(insert(JobEvent).values(batch).on_conflict_do_nothing(index_elements=["idempotency_key"]))

    try:
        if postgres:  # savepoint: a failed insert never undoes the assessments
            with db.begin_nested():
                write()
        else:  # SQLite (tests): pysqlite savepoints are unreliable
            write()
        return len(events)
    except Exception as exc:  # the events are a notification; the assessments stay
        log(f"[offshore] events not written ({len(events)}): {exc.__class__.__name__}: {str(exc)[:200]}")
        return 0


def assess_ids(db: Session, job_ids, refresh: bool = False, dry_run: bool = False, business: Business | None = None,
               batch: int = 500, log=print) -> dict:
    """
    Assess these jobs and store the results. Only jobs with job_intel are assessed; unchanged inputs are skipped
    unless refresh. Commits per batch (not in dry_run). Never raises because a table is missing.
    """
    started = time.perf_counter()
    biz = business or DEFAULT
    ids = sorted({int(i) for i in job_ids or [] if i is not None})
    counts = {"seen": len(ids), "new": 0, "updated": 0, "unchanged": 0, "no_intel": 0, "classification_changed": 0,
              "events": 0, "marked_classified": 0, "by_class": {}}
    if not ids:
        counts["seconds"] = 0.0
        return counts
    missing = _missing_table(db)
    if missing:
        return {"skipped": missing}
    from app.intel import lifecycle

    cols = [getattr(Job, f) for f in JOB_FIELDS]
    for i in range(0, len(ids), batch):
        chunk = ids[i:i + batch]
        rows = db.execute(select(Job.id, Job.source, Job.source_job_id, *cols, JobIntel.data, JobIntel.input_hash,
                                 JobIntel.rules_version).join(JobIntel, JobIntel.job_id == Job.id)
                          .where(Job.id.in_(chunk))).all()
        counts["no_intel"] += len(chunk) - len(rows)
        existing = {a.job_id: a for a in db.scalars(select(JobAssessment).where(JobAssessment.job_id.in_(chunk)))}
        now = datetime.now(timezone.utc)
        events, assessed = [], []
        for row in rows:
            m = row._mapping
            h = record.assessment_hash(m["input_hash"], m["rules_version"], biz)
            old = existing.get(row.id)
            if old is not None and old.input_hash == h and not refresh:
                counts["unchanged"] += 1
                counts["by_class"][old.classification] = counts["by_class"].get(old.classification, 0) + 1
                continue
            result = assess({f: m[f] for f in JOB_FIELDS}, intel=m["data"], business=biz)
            values = record.row_values(result)
            label = values["classification"]
            counts["by_class"][label] = counts["by_class"].get(label, 0) + 1
            previous = old.classification if old is not None else None
            if old is None or previous != label:
                if old is not None:
                    counts["classification_changed"] += 1
                events.append(record.event(row.id, m["source"], m["source_job_id"], m["company"], m["title"],
                                           result, previous, h))
            counts["updated" if old is not None else "new"] += 1
            assessed.append(row.id)
            if dry_run:
                continue
            if old is None:
                db.add(JobAssessment(job_id=row.id, input_hash=h, data=result, assessed_at=now, changed_at=now, **values))
            else:
                if previous != label:
                    old.changed_at = now
                for k, v in values.items():
                    setattr(old, k, v)
                old.input_hash, old.data, old.assessed_at = h, result, now
        if dry_run:
            counts["events"] += len(events)
        else:
            db.flush()
            counts["events"] += _write_events(db, events, log=log)
            db.commit()
            if assessed:
                counts["marked_classified"] += lifecycle.mark_classified(db, assessed)  # commits itself
        log(f"[offshore] {min(i + batch, len(ids))}/{len(ids)} jobs: {counts['new']} new, {counts['updated']} updated, "
            f"{counts['unchanged']} unchanged" + (" (dry run, nothing written)" if dry_run else ""))
    if dry_run:
        db.rollback()
    counts["seconds"] = round(time.perf_counter() - started, 2)
    return counts


def run(db: Session, limit: int | None = 1000, refresh: bool = False, dry_run: bool = False, tech_only: bool = False,
        source: str | None = None, log=print) -> dict:
    """Assess the newest jobs that have job_intel (limit=None: all of them)."""
    missing = _missing_table(db)
    if missing:
        return {"skipped": missing}
    q = select(JobIntel.job_id).join(Job, Job.id == JobIntel.job_id)
    if tech_only:
        q = q.where(JobIntel.is_tech.is_(True))
    if source:
        q = q.where(Job.source == source)
    q = q.order_by(JobIntel.job_id.desc())
    if limit:
        q = q.limit(limit)
    ids = list(db.scalars(q))
    counts = assess_ids(db, ids, refresh=refresh, dry_run=dry_run, log=log)
    log(f"[offshore] done: {counts}")
    return counts


def stats(db: Session) -> dict:
    missing = _missing_table(db)
    if missing:
        return {"skipped": missing}
    total = db.scalar(select(func.count()).select_from(JobAssessment)) or 0
    with_intel = db.scalar(select(func.count()).select_from(JobIntel)) or 0

    def by(col, tech: bool | None = None):
        q = select(col, func.count()).group_by(col).order_by(func.count().desc())
        if tech is not None:
            q = q.join(JobIntel, JobIntel.job_id == JobAssessment.job_id).where(JobIntel.is_tech.is_(tech))
        return {str(k): n for k, n in db.execute(q).all()}

    return {
        "assessed": total,
        "with_job_intel": with_intel,
        "classification": by(JobAssessment.classification),
        "classification_tech_jobs": by(JobAssessment.classification, tech=True),
        "india_based": by(JobAssessment.india_based),
        "assess_version": by(JobAssessment.assess_version),
        "last_assessed_at": (lambda v: v.isoformat() if v else None)(db.scalar(select(func.max(JobAssessment.assessed_at)))),
    }
