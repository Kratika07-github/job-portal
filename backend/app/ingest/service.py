"""Runs connectors and stores the results in the database."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import SessionLocal
from app.ats.providers import NORMALISERS as ATS_NORMALISERS
from app.ats.providers import PROVIDERS as ATS_PROVIDERS
from app.ingest.countries import country_of
from app.ingest.job_types import classify as job_type_of
from app.ats import adeccogroup, amazon, apple, atlassian, avionte, collabera, gem, gdkn, haley, paylocity, kpmg, techmahindra, careerpage, cybercoders, dayforce, healthcaresupport, judge, eightfold, jibe, oracle, phenom, radancy, recruitee, sitemap, workable_board, smartrecruiters, successfactors, workday
from app.ats.feed_boards import Blocked, BoardGone
from app.ats.providers import BoardNotFound, fetch_board_conditional, posted_at
from app.ingest.connectors import CONNECTORS, FetchOptions, make_session
from app.ingest.rawstore import cleanup_raw, write_raw
from app.models import AtsBoard, Job, Source, SyncRun

_sync_lock = threading.Lock()
FEEDS = {"recruitee": recruitee, "workable_board": workable_board, "gem": gem, "haley": haley}  # one request per company lists every job
SITES = {"oracle": oracle, "eightfold": eightfold, "jibe": jibe, "phenom": phenom,
         "successfactors": successfactors, "radancy": radancy, "careerpage": careerpage,
         "sitemap": sitemap, "dayforce": dayforce, "cybercoders": cybercoders,
         "healthcaresupport": healthcaresupport, "adeccogroup": adeccogroup, "judge": judge, "avionte": avionte, "amazon": amazon, "kpmg": kpmg, "techmahindra": techmahindra, "gdkn": gdkn, "apple": apple, "paylocity": paylocity, "atlassian": atlassian, "collabera": collabera}  # careers sites read newest first, page by page
ALL_ATS = (*ATS_PROVIDERS, "workday", "smartrecruiters", *SITES, *FEEDS)  # boards in ats_boards, fetched board by board
INCREMENTAL = ("workday", "smartrecruiters", *SITES, *FEEDS)  # stored jobs are recognised by ID (only new ones are stored)
REMEMBERING = ("careerpage", "sitemap", "kpmg", "techmahindra", "gdkn", "atlassian", "collabera")  # boards that keep the job IDs they decided (ats_boards.seen_ids)
DAY_FILTERED = (*FEEDS, "oracle", "successfactors", "radancy", "careerpage", "sitemap", "dayforce",
                "cybercoders", "healthcaresupport", "adeccogroup", "judge", "avionte", "amazon", "kpmg", "techmahindra", "gdkn", "apple", "paylocity", "atlassian", "collabera")  # filtered by date inside the fetch (most of these dates have no time)


SEARCH_SOURCES = ("workable",)  # site-wide searches that stop paging at jobs already stored


class _Skipped(RuntimeError):
    """Not asked this run because the site blocked an earlier request."""

JOB_FIELDS = [
    "title", "company", "location_raw", "countries_allowed", "country", "timezones", "employment_type",
    "seniority", "salary_min", "salary_max", "currency", "salary_period", "workplace_type", "tags", "description", "job_url",
    "apply_url", "posted_at",
]


def is_sync_running() -> bool:
    return _sync_lock.locked()


def _upsert_jobs(db: Session, source: str, rows: list[dict], now: datetime) -> tuple[int, int]:
    """Insert new jobs, update existing ones (matched on source + source_job_id)."""
    if not rows:
        return 0, 0

    ids = [r["source_job_id"] for r in rows]
    existing: set[str] = set()
    for i in range(0, len(ids), 500):
        chunk = ids[i : i + 500]
        existing.update(
            db.scalars(select(Job.source_job_id).where(Job.source == source, Job.source_job_id.in_(chunk))).all()
        )

    dialect = db.get_bind().dialect.name
    if dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    elif dialect == "sqlite":
        from sqlalchemy.dialects.sqlite import insert
    else:
        raise RuntimeError(f"Unsupported database: {dialect}")

    for i in range(0, len(rows), 200):
        batch = [{**r, "country": country_of(r.get("location_raw"), r.get("countries_allowed")),
                  "job_type": job_type_of(r.get("employment_type"), r.get("title"), r.get("description")),
                  "source": source, "first_seen_at": now, "last_seen_at": now} for r in rows[i : i + 200]]
        stmt = insert(Job).values(batch)
        update_cols = {f: getattr(stmt.excluded, f) for f in JOB_FIELDS + ["raw"]}
        update_cols["last_seen_at"] = stmt.excluded.last_seen_at
        update_cols["job_type"] = stmt.excluded.job_type
        stmt = stmt.on_conflict_do_update(index_elements=["source", "source_job_id"], set_=update_cols)
        db.execute(stmt)

    new = sum(1 for r in rows if r["source_job_id"] not in existing)
    return new, len(rows) - new


def _known_ids(db: Session, provider: str) -> dict[str, set[str]]:
    """slug -> IDs of the jobs already stored for this provider (source_job_id is 'slug:ID')."""
    known: dict[str, set[str]] = {}
    for (sid,) in db.execute(select(Job.source_job_id).where(Job.source == provider)).all():
        slug, _, key = sid.partition(":")
        if key:
            known.setdefault(slug, set()).add(key)
    return known


def _smartrecruiters_due(db: Session, boards: list, opts: FetchOptions, log) -> list:
    """
    SmartRecruiters is read from careers pages (heavier than an API): boards of target companies every run,
    the other boards only when last fetched SMARTRECRUITERS_OTHERS_HOURS ago or more (default 12: twice a day).
    """
    from app.models import TargetCompany

    targets = {s.lower() for (s,) in db.execute(
        select(TargetCompany.ats_slug).where(TargetCompany.ats_provider == "smartrecruiters",
                                             TargetCompany.ats_slug.is_not(None))).all()}
    wait = timedelta(hours=max(0, opts.smartrecruiters_others_hours))
    now = datetime.now(timezone.utc)
    due = [b for b in boards if b.slug.lower() in targets or not b.last_synced_at or now - b.last_synced_at >= wait]
    n_targets = sum(b.slug.lower() in targets for b in due)
    log(f"[smartrecruiters] {len(due)} of {len(boards)} boards due: {n_targets} target companies (every run), "
        f"{len(due) - n_targets} others (every {opts.smartrecruiters_others_hours} hours)")
    return due


def _fetch_ats(db: Session, provider: str, opts: FetchOptions, log,
               cutoff: datetime | None) -> tuple[list[dict], int, list[str], list[str]]:
    """
    Jobs from the verified, enabled boards of one ATS provider, several boards at a time.
    Least recently fetched boards go first, so a board limit still rotates through all boards.
    One failing board does not stop the rest; a board that is gone (404) is switched off.
    Jobs posted before `cutoff` are dropped as each board arrives, so memory stays small.
    Workday is incremental: jobs already stored get no detail request, and paging stops at them
    when the site was fetched in the last 24 hours.
    Greenhouse/Lever/Ashby send the board's last ETag: an unchanged board answers 304 and is not
    downloaded (every board is still asked every run, so new jobs are never missed). A board is
    downloaded in full at least every ATS_ETAG_MAX_AGE_HOURS anyway.
    Returns (kept jobs, number dropped as too old, source_job_ids of stored jobs seen again,
    slugs of unchanged boards).
    """
    import time

    query = (
        select(AtsBoard)
        .where(AtsBoard.provider == provider, AtsBoard.status == "verified", AtsBoard.enabled.is_(True))
        .order_by(AtsBoard.last_synced_at.asc().nulls_first(), AtsBoard.id)
    )
    if opts.ats_max_boards > 0:
        query = query.limit(opts.ats_max_boards)
    boards = db.scalars(query).all()
    if provider == "smartrecruiters" and boards:
        boards = _smartrecruiters_due(db, boards, opts, log)
        try:
            smartrecruiters.check_robots(make_session(opts.user_agent))
        except smartrecruiters.RobotsDisallowed as exc:
            log(f"[{provider}] {exc}: nothing fetched this run")
            return [], 0, [], []
    if not boards:
        log(f"[{provider}] no verified boards yet (run: python -m app.ats.import_seeds or python -m app.ats.discover)"
            if provider != "smartrecruiters" else f"[{provider}] no boards due this run")
        return [], 0, [], []

    local = threading.local()
    start = datetime.now(timezone.utc)
    etag_limit = timedelta(hours=opts.ats_etag_max_age_hours) if opts.ats_etag_max_age_hours > 0 else None
    etags = {
        b.slug: b.etag for b in boards
        if etag_limit and b.etag and b.etag_at and start - b.etag_at < etag_limit
    }
    known = _known_ids(db, provider) if provider in INCREMENTAL else {}
    recent = {b.slug for b in boards if b.last_synced_at and start - b.last_synced_at < timedelta(hours=24)}
    memory = {b.slug: set((b.seen_ids or "").split()) for b in boards} if provider in REMEMBERING else {}
    patterns = {b.slug: b.url_pattern for b in boards} if provider == "sitemap" else {}
    blocked = threading.Event()  # set when the site refuses us (Cloudflare 403): stop asking it this run

    def work(slug: str) -> tuple[list, int, list, str | None, bool]:
        if blocked.is_set():
            raise _Skipped(slug)
        if not hasattr(local, "session"):
            local.session = make_session(opts.user_agent)
        try:
            if provider in FEEDS:  # every job in one request; the date filter runs on the list
                max_age = opts.ats_posted_within_days if opts.ats_posted_within_days > 0 else None
                company_jobs, total, seen = FEEDS[provider].fetch_company(
                    local.session, slug, max_age_days=max_age, known_ids=known.get(slug, set()),
                    max_new=opts.workday_max_new or None,
                )
                return company_jobs, total, seen, None, False
            if provider == "workday":  # newest first: stops at the age limit or at jobs we already have
                max_age = opts.ats_posted_within_days if opts.ats_posted_within_days > 0 else None
                site_jobs, total, seen = workday.fetch_site(
                    local.session, slug, max_age_days=max_age, known_ids=known.get(slug, set()),
                    stop_at_known=slug in recent, max_new=opts.workday_max_new or None,
                )
                return site_jobs, total, seen, None, False
            if provider in SITES:  # newest first, like Workday: stops at old or stored jobs
                max_age = opts.ats_posted_within_days if opts.ats_posted_within_days > 0 else None
                extra = {"remembered": memory.get(slug, set())} if provider in REMEMBERING else {}
                if provider == "sitemap":
                    extra["pattern"] = patterns.get(slug)
                site_jobs, total, seen = SITES[provider].fetch_site(
                    local.session, slug, max_age_days=max_age, known_ids=known.get(slug, set()),
                    max_new=opts.workday_max_new or None, **extra,
                )
                return site_jobs, total, seen, None, False
            if provider == "smartrecruiters":  # careers pages: only new jobs get a page request
                max_age = opts.ats_posted_within_days if opts.ats_posted_within_days > 0 else None
                company_jobs, total, seen = smartrecruiters.fetch_company(
                    local.session, slug, max_age_days=max_age, known_ids=known.get(slug, set()),
                    max_new=opts.workday_max_new or None,
                )
                return company_jobs, total, seen, None, False
            result = fetch_board_conditional(local.session, provider, slug, etags.get(slug))
            if result.not_modified:
                return [], 0, [], result.etag, True
            return result.jobs, len(result.jobs), [], result.etag, False
        finally:
            time.sleep(opts.ats_delay_seconds)

    by_slug = {b.slug: b for b in boards}
    jobs: list[dict] = []
    seen_again: list[str] = []
    unchanged: list[str] = []
    failures = gone = too_old = skipped = 0
    now = datetime.now(timezone.utc)
    workers = max(1, opts.smartrecruiters_workers if provider == "smartrecruiters" else opts.ats_workers)
    log(f"[{provider}] fetching {len(boards)} boards, {workers} at a time ...")
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(work, slug): slug for slug in by_slug}
        for done, future in enumerate(as_completed(futures), start=1):
            board = by_slug[futures.pop(future)]  # pop: let the board payload be freed
            try:
                board_jobs, open_total, seen_ids, new_etag, not_modified = future.result()
            except (BoardNotFound, workday.SiteNotFound, smartrecruiters.CompanyNotFound, BoardGone,
                    oracle.SiteNotFound, eightfold.SiteNotFound, jibe.SiteNotFound,
                    phenom.SiteNotFound, successfactors.SiteNotFound, radancy.SiteNotFound, careerpage.SiteNotFound,
                    sitemap.SiteNotFound, dayforce.SiteNotFound, cybercoders.SiteNotFound,
                    healthcaresupport.SiteNotFound, adeccogroup.SiteNotFound,
                    judge.SiteNotFound, avionte.SiteNotFound, amazon.SiteNotFound, kpmg.SiteNotFound, techmahindra.SiteNotFound,
                    gdkn.SiteNotFound, apple.SiteNotFound, paylocity.SiteNotFound,
                    atlassian.SiteNotFound, collabera.SiteNotFound):
                board.status, board.enabled = "not_found", False
                board.last_checked_at = now
                gone += 1
                log(f"[{provider}] {board.slug}: board is gone (404), switched off")
                continue
            except _Skipped:
                skipped += 1  # not marked as fetched: it goes first next run
                continue
            except Blocked as exc:
                failures += 1
                if not blocked.is_set():
                    blocked.set()
                    log(f"[{provider}] {exc}: the site is blocking us, the remaining boards wait for the next run")
                continue
            except Exception as exc:
                failures += 1
                log(f"[{provider}] {board.slug} failed: {exc}")
                continue
            if not_modified:  # same as last time: nothing new on this board
                unchanged.append(board.slug)
                board.last_synced_at = now
                if done % 100 == 0 or done == len(boards):
                    log(f"[{provider}] {done}/{len(boards)} boards done, {len(jobs)} jobs kept so far, "
                        f"{len(unchanged)} unchanged")
                continue
            if provider not in INCREMENTAL:
                board.etag, board.etag_at = new_etag, (now if new_etag else None)
            for job in board_jobs:
                if not isinstance(job, dict):
                    continue
                if cutoff is not None and provider not in DAY_FILTERED:  # those were filtered by day already
                    try:
                        if provider == "workday":
                            when = workday.posted_at(job)
                        elif provider == "smartrecruiters":
                            when = smartrecruiters.released(job)
                        elif provider == "eightfold":
                            when = eightfold.posted_at(job)
                        elif provider == "jibe":
                            when = jibe.posted_at(job)
                        elif provider == "phenom":
                            when = phenom.posted_at(job)
                        else:
                            when = posted_at(provider, job)
                    except Exception:
                        when = None
                    if when is None or when < cutoff:
                        too_old += 1
                        continue
                jobs.append({**job, "_board": {"slug": board.slug, "company": board.company_name}})
            seen_again.extend(f"{board.slug}:{k}" for k in seen_ids)
            if provider in REMEMBERING:
                listed_now = SITES[provider].LAST_LISTED.pop(board.slug, None)
                if listed_now is not None:
                    board.seen_ids = "\n".join(listed_now)[:600000]
            board.open_jobs = open_total
            board.last_synced_at = now
            if provider in INCREMENTAL and len(boards) <= 100:  # few, big boards: one line each
                log(f"[{provider}] {done}/{len(boards)} {board.company_name}: {len(board_jobs)} new, "
                    f"{len(seen_ids)} already stored, {open_total} open")
            elif done % 100 == 0 or done == len(boards):
                log(f"[{provider}] {done}/{len(boards)} boards done, {len(jobs)} jobs kept so far, "
                    f"{len(unchanged)} unchanged")

    if failures and failures + gone + skipped == len(boards):
        raise RuntimeError(f"all {len(boards)} boards failed" + (" (blocked by the site)" if blocked.is_set() else ""))
    if failures or gone:
        log(f"[{provider}] {failures} boards failed, {gone} boards gone")
    if skipped:
        log(f"[{provider}] {skipped} boards not asked after the block; they go first next run")
    if unchanged:
        log(f"[{provider}] {len(unchanged)} of {len(boards)} boards unchanged since the last fetch (not downloaded)")
    return jobs, too_old, seen_again, unchanged


def _normalise_ats(provider: str):
    def normalise(job: dict) -> dict:
        board = job.get("_board") or {}
        if provider == "workday":
            row = workday.norm_workday(job, board.get("company") or "", board.get("slug") or "")
        elif provider == "smartrecruiters":
            row = smartrecruiters.norm_smartrecruiters(job, board.get("company") or "", board.get("slug") or "")
        elif provider == "techmahindra":
            row = techmahindra.norm_techmahindra(job, board.get("company") or "Tech Mahindra", board.get("slug") or "")
        elif provider == "collabera":
            row = collabera.norm_collabera(job, board.get("company") or "Collabera", board.get("slug") or "")
        elif provider == "atlassian":
            row = atlassian.norm_atlassian(job, board.get("company") or "Atlassian", board.get("slug") or "")
        elif provider == "paylocity":
            row = paylocity.norm_paylocity(job, board.get("company") or "", board.get("slug") or "")
        elif provider == "apple":
            row = apple.norm_apple(job, board.get("company") or "Apple", board.get("slug") or "")
        elif provider == "gdkn":
            row = gdkn.norm_gdkn(job, board.get("company") or "GDKN", board.get("slug") or "")
        elif provider == "kpmg":
            row = kpmg.norm_kpmg(job, board.get("company") or "KPMG", board.get("slug") or "")
        elif provider == "careerpage":
            row = careerpage.norm_careerpage(job, board.get("company") or "", board.get("slug") or "")
        elif provider == "sitemap":
            row = sitemap.norm_sitemap(job, board.get("company") or "", board.get("slug") or "")
        elif provider == "radancy":
            row = radancy.norm_radancy(job, board.get("company") or "", board.get("slug") or "")
        elif provider == "successfactors":
            row = successfactors.norm_successfactors(job, board.get("company") or "", board.get("slug") or "")
        elif provider == "phenom":
            row = phenom.norm_phenom(job, board.get("company") or "", board.get("slug") or "")
        elif provider == "jibe":
            row = jibe.norm_jibe(job, board.get("company") or "", board.get("slug") or "")
        elif provider == "eightfold":
            row = eightfold.norm_eightfold(job, board.get("company") or "", board.get("slug") or "")
        elif provider == "oracle":
            row = oracle.norm_oracle(job, board.get("company") or "", board.get("slug") or "")
        elif provider == "dayforce":
            row = dayforce.norm_dayforce(job, board.get("company") or "", board.get("slug") or "")
        elif provider == "cybercoders":
            row = cybercoders.norm_cybercoders(job, board.get("company") or "CyberCoders", board.get("slug") or "")
        elif provider == "healthcaresupport":
            row = healthcaresupport.norm_healthcaresupport(job, board.get("company") or "HealthCare Support",
                                                           board.get("slug") or "")
        elif provider == "adeccogroup":
            row = adeccogroup.norm_adeccogroup(job, board.get("company") or "", board.get("slug") or "")
        elif provider == "judge":
            row = judge.norm_judge(job, board.get("company") or "The Judge Group", board.get("slug") or "")
        elif provider == "avionte":
            row = avionte.norm_avionte(job, board.get("company") or "", board.get("slug") or "")
        elif provider == "amazon":
            row = amazon.norm_amazon(job, board.get("company") or "Amazon", board.get("slug") or "")
        elif provider == "gem":
            row = gem.norm_gem(job, board.get("company") or "", board.get("slug") or "")
        elif provider == "haley":
            row = haley.norm_haley(job, board.get("company") or "", board.get("slug") or "")
        elif provider == "workable_board":
            row = workable_board.norm_workable_board(job, board.get("company") or "", board.get("slug") or "")
        elif provider == "recruitee":
            row = recruitee.norm_recruitee(job, board.get("company") or "", board.get("slug") or "")
        else:
            row = ATS_NORMALISERS[provider](job, board.get("company") or "")
        if row.get("source_job_id"):
            row["source_job_id"] = f"{board.get('slug')}:{row['source_job_id']}"
        return row

    return normalise


def _sync_one(db: Session, name: str, opts: FetchOptions, log) -> SyncRun:
    settings = get_settings()
    is_ats = name in ALL_ATS
    if is_ats:
        normalise = _normalise_ats(name)
    else:
        fetch, normalise = CONNECTORS[name]

    source = db.scalar(select(Source).where(Source.name == name))
    if source is None:
        raise RuntimeError(f"Source '{name}' is not in the sources table. Run: alembic upgrade head")

    run = SyncRun(source=name, status="running", started_at=datetime.now(timezone.utc))
    source.status = "running"
    db.add(run)
    db.commit()

    try:
        log(f"[{name}] fetching ...")
        cutoff = None  # ATS_POSTED_WITHIN_DAYS applies to every source
        if opts.ats_posted_within_days > 0:
            cutoff = datetime.now(timezone.utc) - timedelta(days=opts.ats_posted_within_days)
        too_old = 0
        seen_again: list[str] = []
        unchanged: list[str] = []
        if is_ats:
            jobs, too_old, seen_again, unchanged = _fetch_ats(db, name, opts, log, cutoff)
            raw = None  # built below from the jobs we keep
        else:
            if name in SEARCH_SOURCES:  # newest first: paging stops at jobs stored in the last weeks
                since = datetime.now(timezone.utc) - timedelta(days=30)
                opts.known_ids = set(db.scalars(select(Job.source_job_id).where(
                    Job.source == name, Job.last_seen_at >= since)).all())
            raw, jobs = fetch(make_session(opts.user_agent), opts)
        now = datetime.now(timezone.utc)

        rows: dict[str, dict] = {}
        for job in jobs:
            try:
                row = normalise(job)
            except Exception as exc:  # one bad job must not stop the run
                log(f"[{name}] skipped one job: {exc}")
                continue
            key = row.get("source_job_id") or f"{row.get('company') or ''}|{row.get('title') or ''}".lower()
            if key == "|":
                continue
            if not is_ats and cutoff is not None and row.get("posted_at") and row["posted_at"] < cutoff:
                too_old += 1  # job boards list older jobs too (RemoteOK, Jobicy, Himalayas)
                continue
            row["source_job_id"] = key[:300]
            row["raw"] = job
            rows[key] = row  # de-duplicate within this run
        if cutoff is not None:
            log(f"[{name}] kept {len(rows)} jobs posted in the last {opts.ats_posted_within_days} days, skipped {too_old} older")

        if is_ats:
            raw = {}
            for row in rows.values():
                raw.setdefault((row["raw"].get("_board") or {}).get("slug", ""), []).append(row["raw"])
        raw_dir = settings.raw_data_path / name
        raw_path = write_raw(raw_dir, now, raw)
        cleanup_raw(raw_dir, settings.raw_keep_days)

        if not settings.store_job_raw:  # the raw files above keep it for a few days; the database does not
            for row in rows.values():
                row["raw"] = None
        new, updated = _upsert_jobs(db, name, list(rows.values()), now)
        if is_ats and seen_again:  # stored jobs still listed: mark them as still open
            for i in range(0, len(seen_again), 1000):
                db.execute(
                    update(Job).where(Job.source == name, Job.source_job_id.in_(seen_again[i:i + 1000]))
                    .values(last_seen_at=now)
                )
            log(f"[{name}] {len(seen_again)} stored jobs are still open")
        if is_ats and unchanged:  # unchanged boards: their stored jobs are all still open
            board_of_job = func.split_part(Job.source_job_id, ":", 1)
            for i in range(0, len(unchanged), 1000):
                db.execute(
                    update(Job).where(Job.source == name, board_of_job.in_(unchanged[i:i + 1000]))
                    .values(last_seen_at=now), execution_options={"synchronize_session": False}
                )

        run.status = "ok"
        run.error = None  # e.g. "interrupted" written by another machine's restart while this run went on
        run.finished_at = datetime.now(timezone.utc)
        run.jobs_fetched = len(rows)
        run.jobs_new = new
        run.jobs_updated = updated
        run.raw_file = str(raw_path)
        source.status = "ok"
        source.last_sync_at = run.finished_at
        source.last_job_count = len(rows)
        source.last_error = None
        source.failure_count = 0
        db.commit()
        log(f"[{name}] {len(rows)} jobs ({new} new, {updated} updated)")
    except Exception as exc:
        db.rollback()
        run = db.merge(run)
        source = db.merge(source)
        message = f"{exc.__class__.__name__}: {exc}"[:500]
        run.status = "failed"
        run.finished_at = datetime.now(timezone.utc)
        run.error = message
        source.status = "failed"
        source.last_error = message
        source.failure_count = (source.failure_count or 0) + 1
        db.commit()
        log(f"[{name}] FAILED: {message}")
    return run


def run_sync(source_names: list[str] | None = None, log=print, overrides: dict | None = None) -> list[dict]:
    """
    Fetch the given sources (all enabled ones by default). Only one sync runs at a time.
    overrides: FetchOptions fields to change for this run only, e.g. {"ats_posted_within_days": 0}.
    """
    if not _sync_lock.acquire(blocking=False):
        raise RuntimeError("A sync is already running")
    try:
        settings = get_settings()
        opts = FetchOptions(
            user_agent=settings.user_agent,
            jobicy_count=settings.jobicy_count,
            himalayas_limit=settings.himalayas_limit,
            himalayas_delay_seconds=settings.himalayas_delay_seconds,
            ats_delay_seconds=settings.ats_delay_seconds,
            ats_workers=settings.ats_fetch_workers,
            ats_posted_within_days=settings.ats_posted_within_days,
            ats_max_boards=settings.ats_max_boards,
            workday_max_new=settings.workday_max_new_per_site,
            ats_etag_max_age_hours=settings.ats_etag_max_age_hours,
            smartrecruiters_workers=settings.smartrecruiters_workers,
            smartrecruiters_others_hours=settings.smartrecruiters_others_hours,
            workable_locations=settings.workable_locations,
            workable_delay_seconds=settings.workable_delay_seconds,
        )
        for key, value in (overrides or {}).items():
            if value is not None:
                setattr(opts, key, value)
        results = []
        with SessionLocal() as db:
            if source_names is None:
                source_names = list(
                    db.scalars(select(Source.name).where(Source.enabled.is_(True)).order_by(Source.id)).all()
                )
            for name in source_names:
                if name not in CONNECTORS and name not in ALL_ATS:
                    log(f"[{name}] unknown source, skipped")
                    continue
                run = _sync_one(db, name, opts, log)
                results.append(
                    {"source": name, "status": run.status, "jobs_fetched": run.jobs_fetched,
                     "jobs_new": run.jobs_new, "jobs_updated": run.jobs_updated, "error": run.error}
                )
            keep_days = settings.jobs_keep_days
            if keep_days > 0:  # jobs posted more than JOBS_KEEP_DAYS days ago are removed after every run
                try:
                    from app.ingest.cleanup import delete_old_jobs

                    delete_old_jobs(db, keep_days, log=log)
                except Exception as exc:
                    db.rollback()
                    log(f"[cleanup] failed: {exc}")
            try:  # keep the target companies' job counts current
                from app.targets.match import refresh_targets

                refresh_targets(db, log)
            except Exception as exc:
                db.rollback()
                log(f"[targets] not refreshed: {exc}")
        return results
    finally:
        _sync_lock.release()


STUCK_AFTER = timedelta(hours=3)


def mark_interrupted_runs(log=print) -> int:
    """
    Runs still marked "running" that started more than 3 hours ago were cut off (a restart, a closed
    laptop): mark them (and their sources) as failed so the pages stop showing "Running".
    Younger runs are left alone: the database is shared, so a run that is "running" may be going on
    on another machine (the Mac while the server restarts). Called at backend start and every hour.
    """
    try:
        with SessionLocal() as db:
            now = datetime.now(timezone.utc)
            old = now - STUCK_AFTER
            runs = db.scalars(select(SyncRun).where(SyncRun.status == "running", SyncRun.started_at < old)).all()
            for run in runs:
                run.status, run.finished_at = "failed", now
                run.error = "interrupted (backend restarted)"
            busy = set(db.scalars(select(SyncRun.source).where(SyncRun.status == "running",
                                                               SyncRun.started_at >= old)).all())
            for src in db.scalars(select(Source).where(Source.status == "running")).all():
                if src.name not in busy:
                    src.status, src.last_error = "failed", "interrupted (backend restarted)"
            db.commit()
            if runs:
                log(f"[runs] {len(runs)} fetch run(s) stuck in 'running' for 3+ hours marked as interrupted")
            return len(runs)
    except Exception as exc:  # never block the backend start
        log(f"[startup] could not check old runs: {exc}")
        return 0
