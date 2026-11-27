"""
Agent 4 tables (migration 0052) and the run that records openings. Reads jobs, job_intel (Agent 2),
job_assessments (Agent 3) and target_companies; writes only the demand tables.

    record_openings(db, today=None, force=False) -> counts     PR 1: ledger + daily snapshots
    score_day(db, today) -> counts                             PR 2: velocity signals + triggers (no commit)
    run_daily(db, today=None, force=False, dry_run=False)      record + score, the daily job

Kratika calls it right before delete_old_jobs() in the fetch and once a day, after K1 / K2 are live
(design doc, Decisions). It writes nothing while Agent 2 coverage is under settings.MIN_COVERAGE_PCT.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from sqlalchemy import (Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint, case,
                        delete, func, or_, select)
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.db import Base
from app.demand import ledger, projects, score, settings
from app.eligibility.store import JobAssessment
from app.intel.rules import RULES_VERSION
from app.intel.store import JobIntel
from app.models import Job, JobEvent, JSONType, TargetCompany, utcnow

CHUNK = 1000


class OpeningLedger(Base):
    """One unique opening (one Agent 2 cluster_key), kept LEDGER_KEEP_DAYS after it was last seen."""

    __tablename__ = "opening_ledger"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    cluster_key: Mapped[str] = mapped_column(String(300), nullable=False, unique=True)
    company_key: Mapped[str] = mapped_column(String(200), nullable=False)
    company: Mapped[str] = mapped_column(Text, nullable=False)
    role_family: Mapped[str] = mapped_column(String(40), nullable=False)
    first_seen_on: Mapped[date] = mapped_column(Date, nullable=False)
    last_seen_on: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    posting_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    positions_explicit: Mapped[int | None] = mapped_column(Integer)
    sources: Mapped[str | None] = mapped_column(Text)
    offshore_class: Mapped[str | None] = mapped_column(String(20))
    job_ids: Mapped[list | None] = mapped_column(JSONType)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class DemandCompany(Base):
    """One company (normalize_company key): when its history starts, and its target list match."""

    __tablename__ = "demand_companies"

    company_key: Mapped[str] = mapped_column(String(200), primary_key=True)
    company: Mapped[str] = mapped_column(Text, nullable=False)
    history_start: Mapped[date] = mapped_column(Date, nullable=False)
    target_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("target_companies.id", ondelete="SET NULL"))
    company_type: Mapped[str | None] = mapped_column(String(50))
    is_staffing: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class DemandSnapshot(Base):
    """Day x company x role family: new and open unique openings (only non-zero rows)."""

    __tablename__ = "demand_snapshots"

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    company_key: Mapped[str] = mapped_column(String(200), primary_key=True)
    role_family: Mapped[str] = mapped_column(String(40), primary_key=True)
    new_openings: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    open_openings: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    postings: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    eligible: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    unconfirmed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    review: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    restricted: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    coverage_pct: Mapped[float | None] = mapped_column(Float)  # Agent 2 coverage on that day's run
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class DemandRun(Base):
    """One recorded day: record_openings writes it once a day; later calls that day skip (unless forced)."""

    __tablename__ = "demand_runs"

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    coverage_pct: Mapped[float | None] = mapped_column(Float)
    counts: Mapped[dict | None] = mapped_column(JSONType)


class DemandSignal(Base):
    """One observed fact on one day (v1: hiring velocity). Filled from PR 2 on."""

    __tablename__ = "demand_signals"
    __table_args__ = (UniqueConstraint("signal_type", "company_key", "role_family", "observed_on",
                                       name="uq_demand_signals_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    signal_type: Mapped[str] = mapped_column(String(40), nullable=False)
    company_key: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    role_family: Mapped[str] = mapped_column(String(40), nullable=False)
    observed_on: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    metrics: Mapped[dict | None] = mapped_column(JSONType)
    evidence: Mapped[dict | None] = mapped_column(JSONType)
    credibility: Mapped[float | None] = mapped_column(Float)
    freshness: Mapped[float | None] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class DemandTrigger(Base):
    """One opportunity hypothesis per company x role family. Filled from PR 2 on; status set through the API (PR 3)."""

    __tablename__ = "demand_triggers"
    __table_args__ = (UniqueConstraint("company_key", "role_family", name="uq_demand_triggers_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company_key: Mapped[str] = mapped_column(String(200), nullable=False)
    company: Mapped[str] = mapped_column(Text, nullable=False)
    role_family: Mapped[str] = mapped_column(String(40), nullable=False)
    target_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("target_companies.id", ondelete="SET NULL"))
    demand_kind: Mapped[str] = mapped_column(String(20), nullable=False, default="own")  # own | client_demand
    signal_types: Mapped[list | None] = mapped_column(JSONType)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="detected", index=True)
    signal_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, index=True)
    h: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    f: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    c: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    p: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    r: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    f_provisional: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    metrics: Mapped[dict | None] = mapped_column(JSONType)
    why: Mapped[str | None] = mapped_column(Text)
    next_action: Mapped[str | None] = mapped_column(Text)
    skills: Mapped[list | None] = mapped_column(JSONType)
    excluded_reason: Mapped[str | None] = mapped_column(Text)
    version: Mapped[str] = mapped_column(String(20), nullable=False)
    first_detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    last_scored_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    status_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status_changed_by: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"))


class DemandTriggerHistory(Base):
    """One status change of a trigger (audit)."""

    __tablename__ = "demand_trigger_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    trigger_id: Mapped[int] = mapped_column(Integer, ForeignKey("demand_triggers.id", ondelete="CASCADE"),
                                            nullable=False, index=True)
    from_status: Mapped[str | None] = mapped_column(String(30))
    to_status: Mapped[str] = mapped_column(String(30), nullable=False)
    by_user: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    note: Mapped[str | None] = mapped_column(Text)


TABLES = [OpeningLedger, DemandCompany, DemandSnapshot, DemandRun, DemandSignal, DemandTrigger, DemandTriggerHistory]


def _today() -> date:
    return datetime.now(timezone.utc).date()


def _chunks(items: list, size: int = CHUNK):
    for i in range(0, len(items), size):
        yield items[i:i + size]


def coverage(db: Session) -> tuple[int, int, float]:
    """(live jobs, jobs with job_intel on the current rules, percent)."""
    live = db.scalar(select(func.count()).select_from(Job)) or 0
    done = db.scalar(select(func.count()).select_from(JobIntel).where(JobIntel.rules_version == RULES_VERSION)) or 0
    return live, done, ledger.coverage_pct(live, done)


def read_postings(db: Session) -> list[ledger.Posting]:
    """Live tech jobs with a job_intel row on the current rules (Agent 3 class when it has run)."""
    q = (select(Job.id, Job.company, Job.source, Job.posted_at, Job.first_seen_at, JobIntel.cluster_key,
                JobIntel.role_family, JobIntel.positions_explicit, JobAssessment.classification,
                JobAssessment.assessed_at)
         .join(JobIntel, JobIntel.job_id == Job.id)
         .outerjoin(JobAssessment, JobAssessment.job_id == Job.id)
         .where(JobIntel.rules_version == RULES_VERSION, JobIntel.is_tech.is_(True), JobIntel.cluster_key.is_not(None)))
    return [ledger.Posting(job_id=r[0], company=r[1], source=r[2], posted_at=r[3], first_seen_at=r[4], cluster_key=r[5],
                           role_family=r[6], positions_explicit=r[7], offshore_class=r[8], assessed_at=r[9])
            for r in db.execute(q)]


def _upsert_ledger(db: Session, openings: dict, today: date, now: datetime) -> tuple[int, int]:
    existing: dict[str, OpeningLedger] = {}
    for chunk in _chunks(list(openings)):
        for row in db.scalars(select(OpeningLedger).where(OpeningLedger.cluster_key.in_(chunk))):
            existing[row.cluster_key] = row
    new = updated = 0
    for cluster_key, opening in openings.items():
        row = existing.get(cluster_key)
        if row is None:
            db.add(OpeningLedger(cluster_key=cluster_key, created_at=now, updated_at=now,
                                 **ledger.merge(None, opening, today)))
            new += 1
            continue
        known = {"first_seen_on": row.first_seen_on, "last_seen_on": row.last_seen_on, "posting_count": row.posting_count,
                 "positions_explicit": row.positions_explicit, "sources": row.sources,
                 "offshore_class": row.offshore_class}
        for name, value in ledger.merge(known, opening, today).items():
            setattr(row, name, value)
        row.updated_at = now
        updated += 1
    db.flush()
    return new, updated


def _first_record_day(db: Session, today: date) -> date:
    """The day recording began: every company of the first run starts on it (snapshot days can be older: posting days)."""
    first = db.scalar(select(func.min(DemandCompany.history_start)))
    return min(first, today) if first else today


def _upsert_companies(db: Session, openings: dict, today: date, now: datetime) -> int:
    """New companies get history_start = their first fetch day, never before recording began (design, Decisions)."""
    fetched: dict[str, tuple[str, date]] = {}
    for o in openings.values():
        name, day = fetched.get(o.company_key, (o.company, o.fetched_on))
        fetched[o.company_key] = (name, min(day, o.fetched_on))
    if not fetched:
        return 0
    index = ledger.target_index(db.execute(select(TargetCompany.id, TargetCompany.name, TargetCompany.board_company,
                                                  TargetCompany.company_type)).all())
    start = _first_record_day(db, today)
    existing: dict[str, DemandCompany] = {}
    for chunk in _chunks(list(fetched)):
        for row in db.scalars(select(DemandCompany).where(DemandCompany.company_key.in_(chunk))):
            existing[row.company_key] = row
    new = 0
    for key, (name, day) in fetched.items():
        target_id, company_type = ledger.match_target(name, index)
        row = existing.get(key)
        if row is None:
            db.add(DemandCompany(company_key=key, company=name, history_start=max(day, start), target_id=target_id,
                                 company_type=company_type, is_staffing=ledger.is_staffing(company_type),
                                 updated_at=now))
            new += 1
        elif target_id is not None and row.target_id != target_id:  # the target list changed: follow it
            row.target_id, row.company_type = target_id, company_type
            row.is_staffing = ledger.is_staffing(company_type)
            row.updated_at = now
    db.flush()
    return new


def _rebuild_snapshots(db: Session, today: date, coverage_today: float, now: datetime) -> int:
    lo = ledger.window_start(today)
    days = [lo + timedelta(days=i) for i in range((today - lo).days + 1)]
    kept = dict(db.execute(select(DemandSnapshot.day, func.max(DemandSnapshot.coverage_pct))
                           .where(DemandSnapshot.day >= lo, DemandSnapshot.day <= today)
                           .group_by(DemandSnapshot.day)).all())
    kept[today] = coverage_today  # a past day keeps the coverage of the run made on that day
    items = db.execute(select(OpeningLedger.company_key, OpeningLedger.role_family, OpeningLedger.first_seen_on,
                              OpeningLedger.last_seen_on, OpeningLedger.posting_count, OpeningLedger.offshore_class)
                       .where(or_(OpeningLedger.first_seen_on >= lo, OpeningLedger.last_seen_on >= lo))).all()
    rows = ledger.snapshot_rows(list(items), days, kept)
    db.execute(delete(DemandSnapshot).where(DemandSnapshot.day >= lo, DemandSnapshot.day <= today))
    db.add_all(DemandSnapshot(computed_at=now, **r) for r in rows)
    db.flush()
    return len(rows)


def _retention(db: Session, today: date) -> dict[str, int]:
    out = {}
    for name, model, column, days in (("ledger", OpeningLedger, OpeningLedger.last_seen_on, settings.LEDGER_KEEP_DAYS),
                                      ("snapshots", DemandSnapshot, DemandSnapshot.day, settings.SNAPSHOT_KEEP_DAYS),
                                      ("signals", DemandSignal, DemandSignal.observed_on, settings.SIGNAL_KEEP_DAYS),
                                      ("runs", DemandRun, DemandRun.day, settings.SNAPSHOT_KEEP_DAYS)):
        result = db.execute(delete(model).where(column < today - timedelta(days=days)),
                            execution_options={"synchronize_session": False})
        out[name] = result.rowcount or 0
    return out


def record_openings(db: Session, today: date | None = None, force: bool = False, log=print) -> dict:
    """
    Save today's unique tech openings into opening_ledger, rebuild the last SNAPSHOT_REBUILD_DAYS of
    demand_snapshots and apply retention. Runs once a day: the hourly fetch calls it, and every later call that day
    skips (Kratika, 27 Nov). Writes nothing while Agent 2 coverage is under MIN_COVERAGE_PCT. force=True records
    anyway (tests, or a manual re-run); the same input gives the same rows.
    """
    today = today or _today()
    now = utcnow()
    done_today = db.get(DemandRun, today)
    if done_today is not None and not force:
        log(f"[demand] {today} already recorded at {done_today.recorded_at:%H:%M} UTC; skipped")
        return {"day": today.isoformat(), "skipped": True, "reason": "already_recorded"}
    live, done, pct = coverage(db)
    counts = {"day": today.isoformat(), "live_jobs": live, "with_intel": done, "coverage_pct": pct}
    if pct < settings.MIN_COVERAGE_PCT and not force:
        log(f"[demand] skipped: Agent 2 coverage {pct}% is under {settings.MIN_COVERAGE_PCT}% "
            f"(start after K1 / K2); nothing written")
        return {**counts, "skipped": True, "reason": "low_coverage"}
    openings = ledger.group_openings(read_postings(db), today)
    new, updated = _upsert_ledger(db, openings, today, now)
    companies_new = _upsert_companies(db, openings, today, now)
    snapshot_rows = _rebuild_snapshots(db, today, pct, now)
    deleted = _retention(db, today)
    counts.update({"skipped": False, "openings": len(openings), "openings_new": new, "openings_seen_again": updated,
                   "companies_new": companies_new, "snapshot_rows": snapshot_rows,
                   "deleted": deleted})
    db.merge(DemandRun(day=today, recorded_at=now, coverage_pct=pct, counts=counts))
    db.commit()
    log(f"[demand] {today}: {len(openings)} unique tech openings ({new} new, {updated} seen again), "
        f"{companies_new} new companies, {snapshot_rows} snapshot rows, coverage {pct}%")
    return counts


def stats(db: Session) -> dict:
    live, done, pct = coverage(db)
    first, last, days = db.execute(select(func.min(DemandSnapshot.day), func.max(DemandSnapshot.day),
                                          func.count(func.distinct(DemandSnapshot.day)))).one()
    return {
        "version": settings.VERSION,
        "live_jobs": live, "with_intel": done, "coverage_pct": pct, "min_coverage_pct": settings.MIN_COVERAGE_PCT,
        "ledger_openings": db.scalar(select(func.count()).select_from(OpeningLedger)) or 0,
        "companies": db.scalar(select(func.count()).select_from(DemandCompany)) or 0,
        "companies_on_target_list": db.scalar(select(func.count()).select_from(DemandCompany)
                                              .where(DemandCompany.target_id.is_not(None))) or 0,
        "snapshot_first_day": first.isoformat() if first else None,
        "snapshot_last_day": last.isoformat() if last else None,
        "snapshot_days": days or 0,
        "last_recorded_day": _iso_or_none(db.scalar(select(func.max(DemandRun.day)))),
    }


def _iso_or_none(value) -> str | None:
    return value.isoformat() if value is not None else None


# ---- PR 2: velocity signals, triggers, opportunity.prioritized -------------------------------------------------


def _windows(today: date) -> tuple[date, date]:
    recent_lo = today - timedelta(days=settings.RECENT_DAYS - 1)
    return recent_lo, recent_lo - timedelta(days=settings.BASELINE_DAYS)


def compute_signals(db: Session, today: date) -> list[dict]:
    """Trigger C for every company x role family with MIN_RECENT+ new openings in the last 14 days; writes the fired
    ones to demand_signals (one row per key and day, replaced on a re-run)."""
    recent_lo, base_lo = _windows(today)
    recent = lambda col: func.sum(case((DemandSnapshot.day >= recent_lo, col), else_=0))  # noqa: E731
    rows = db.execute(
        select(DemandSnapshot.company_key, DemandSnapshot.role_family, recent(DemandSnapshot.new_openings),
               func.sum(case((DemandSnapshot.day < recent_lo, DemandSnapshot.new_openings), else_=0)),
               recent(DemandSnapshot.eligible), recent(DemandSnapshot.unconfirmed), recent(DemandSnapshot.review),
               recent(DemandSnapshot.restricted))
        .where(DemandSnapshot.day >= base_lo, DemandSnapshot.day <= today)
        .group_by(DemandSnapshot.company_key, DemandSnapshot.role_family)).all()
    candidates = [r for r in rows if (r[2] or 0) >= settings.MIN_RECENT]
    starts = {c.company_key: c.history_start for c in db.scalars(
        select(DemandCompany).where(DemandCompany.company_key.in_(sorted({r[0] for r in candidates}) or [""])))}
    db.execute(delete(DemandSignal).where(DemandSignal.signal_type == "hiring_velocity", DemandSignal.observed_on == today))
    out = []
    for key, family, r, b, el, un, rv, rs in candidates:
        if score.excluded_from_triggers(key, family):  # aggregators, tech_other: kept in the ledger, no trigger
            continue
        r, b = int(r or 0), int(b or 0)
        start = starts.get(key)
        history = (today - start).days + 1 if start else 0
        ev = score.evaluate(r, b, history)
        if not ev["fires"]:
            continue
        ledger_rows = db.execute(select(OpeningLedger.cluster_key, OpeningLedger.first_seen_on, OpeningLedger.sources,
                                        OpeningLedger.job_ids)
                                 .where(OpeningLedger.company_key == key, OpeningLedger.role_family == family,
                                        OpeningLedger.first_seen_on >= recent_lo)
                                 .order_by(OpeningLedger.first_seen_on.desc())).all()
        sources = {s for row in ledger_rows for s in (row.sources or "").split(",") if s}
        newest = max((row.first_seen_on for row in ledger_rows), default=recent_lo)
        cred, fresh = score.credibility(sources), score.freshness((today - newest).days)
        classes = {"Eligible": int(el or 0), "Unconfirmed": int(un or 0), "Review": int(rv or 0),
                   "Restricted": int(rs or 0)}
        metrics = {"recent": r, "baseline": b, "velocity": ev["velocity"], "low_history": ev["low_history"],
                   "history_days": history, "classes": classes, "newest_on": newest.isoformat(),
                   "sources": sorted(sources)}
        evidence = {"cluster_keys": [row.cluster_key for row in ledger_rows][:50],
                    "job_ids": sorted({j for row in ledger_rows for j in (row.job_ids or [])})[:50]}
        db.add(DemandSignal(signal_type="hiring_velocity", company_key=key, role_family=family, observed_on=today,
                            metrics=metrics, evidence=evidence, credibility=cred, freshness=fresh))
        out.append({"company_key": key, "role_family": family, "metrics": metrics, "credibility": cred,
                    "freshness": fresh})
    db.flush()
    return out


def update_triggers(db: Session, today: date, signals: list[dict], now: datetime) -> dict:
    """One trigger per company x role family. Agent 4 creates (detected) and prioritizes; it never moves a status a
    person set. Writes opportunity.prioritized to job_events when a trigger is prioritized."""
    keys = sorted({s["company_key"] for s in signals}) or [""]
    companies = {c.company_key: c for c in db.scalars(select(DemandCompany).where(DemandCompany.company_key.in_(keys)))}
    existing = {(t.company_key, t.role_family): t for t in db.scalars(
        select(DemandTrigger).where(DemandTrigger.company_key.in_(keys)))}
    counts = {"triggers_new": 0, "triggers_updated": 0, "prioritized": 0, "excluded": 0}
    for s in signals:
        key, family, m = s["company_key"], s["role_family"], s["metrics"]
        comp = companies.get(key)
        kind = "client_demand" if comp is not None and comp.is_staffing else "own"
        name = comp.company if comp is not None else key
        h = score.h_score(m["velocity"], m["recent"], m["low_history"])
        f = score.f_score(m["recent"], m["classes"])
        c = score.c_score(s["credibility"], s["freshness"])
        t_score = score.total(h, f, c)
        excluded = score.excluded_reason(m["recent"], m["classes"].get("Restricted", 0))
        trig = existing.get((key, family))
        if trig is None:
            trig = DemandTrigger(company_key=key, company=name, role_family=family, status="detected",
                                 version=settings.VERSION, first_detected_at=now, last_scored_at=now)
            db.add(trig)
            db.flush()
            db.add(DemandTriggerHistory(trigger_id=trig.id, from_status=None, to_status="detected", by_user=None,
                                        at=now, note="auto: hiring velocity signal"))
            counts["triggers_new"] += 1
        else:
            counts["triggers_updated"] += 1
        trig.company, trig.target_id, trig.demand_kind = name, comp.target_id if comp is not None else None, kind
        trig.signal_types = ["hiring_velocity"]
        trig.signal_active, trig.h, trig.f, trig.c, trig.p, trig.r = True, h, f, c, 0.0, 0.0
        trig.score, trig.f_provisional, trig.metrics = t_score, True, m
        trig.why = score.why(family, m["recent"], m["baseline"], m, m["classes"], kind)
        trig.next_action = score.next_action(name, family, kind)
        trig.skills = projects.for_family(family)
        trig.excluded_reason, trig.version, trig.last_scored_at = excluded, settings.VERSION, now
        if excluded:
            counts["excluded"] += 1
        if trig.status == "detected" and not excluded and t_score >= settings.PRIORITIZED_SCORE:
            db.add(DemandTriggerHistory(trigger_id=trig.id, from_status="detected", to_status="prioritized",
                                        by_user=None, at=now, note=f"auto: score {t_score}"))
            trig.status, trig.status_changed_at = "prioritized", now
            _prioritized_event(db, trig, today)
            counts["prioritized"] += 1
    # triggers with no signal for SIGNAL_ACTIVE_DAYS: the hiring burst is over (the trigger and its history stay)
    quiet_since = today - timedelta(days=settings.SIGNAL_ACTIVE_DAYS)
    recent_keys = set(db.execute(select(DemandSignal.company_key, DemandSignal.role_family)
                                 .where(DemandSignal.observed_on > quiet_since)).all())
    stale = 0
    for trig in db.scalars(select(DemandTrigger).where(DemandTrigger.signal_active.is_(True))):
        if (trig.company_key, trig.role_family) not in recent_keys:
            trig.signal_active = False
            stale += 1
    counts["signal_inactive"] = stale
    db.flush()
    return counts


def _prioritized_event(db: Session, trig: DemandTrigger, today: date) -> None:
    db.add(JobEvent(event_type="opportunity.prioritized", source=settings.EVENT_SOURCE, source_job_id=None, job_id=None,
                    company=trig.company,
                    payload={"trigger_id": trig.id, "company_key": trig.company_key, "role_family": trig.role_family,
                             "score": trig.score, "h": trig.h, "f": trig.f, "c": trig.c, "demand_kind": trig.demand_kind,
                             "target_id": trig.target_id, "why": trig.why, "f_provisional": True},
                    idempotency_key=f"agent4:opportunity.prioritized:{trig.id}:{today.isoformat()}",
                    producer_version=settings.VERSION))


def score_day(db: Session, today: date | None = None, log=print) -> dict:
    """Signals + triggers for one day from the snapshots (no commit: run_daily commits or rolls back)."""
    today = today or _today()
    signals = compute_signals(db, today)
    counts = {"signals": len(signals), **update_triggers(db, today, signals, utcnow())}
    log(f"[demand] {today}: {counts['signals']} velocity signals, {counts['triggers_new']} new triggers, "
        f"{counts['prioritized']} prioritized, {counts['excluded']} excluded")
    return counts


def run_daily(db: Session, today: date | None = None, force: bool = False, dry_run: bool = False, log=print) -> dict:
    """The daily job: record openings, then signals and triggers. dry_run scores the existing snapshots and rolls
    everything back (needs the 0052 tables and a writable connection)."""
    today = today or _today()
    if dry_run:
        counts = score_day(db, today, log=log)
        out = {"dry_run": True, **counts, "queue": queue(db, limit=20)}
        db.rollback()
        return out
    rec = record_openings(db, today=today, force=force, log=log)
    if rec.get("skipped") and rec.get("reason") != "already_recorded":  # low coverage: no scoring on partial data
        return {"record": rec, "skipped": True}
    counts = score_day(db, today, log=log)
    db.commit()
    return {"record": rec, **counts}


def queue(db: Session, limit: int = 50, include_excluded: bool = False) -> list[dict]:
    """Open triggers, highest score first (read only)."""
    q = select(DemandTrigger).where(DemandTrigger.status.in_(settings.OPEN_STATUSES))
    if not include_excluded:
        q = q.where(DemandTrigger.excluded_reason.is_(None))
    q = q.order_by(DemandTrigger.score.desc(), DemandTrigger.id).limit(limit)
    return [{"id": t.id, "company": t.company, "role_family": t.role_family, "score": t.score, "h": t.h, "f": t.f,
             "c": t.c, "status": t.status, "demand_kind": t.demand_kind, "target_id": t.target_id,
             "low_history": bool((t.metrics or {}).get("low_history")), "signal_active": t.signal_active,
             "why": t.why, "next_action": t.next_action} for t in db.scalars(q)]
