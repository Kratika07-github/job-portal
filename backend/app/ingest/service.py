"""Runs connectors and stores the results in the database."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete as sql_delete, func, select, update
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import SessionLocal
from app.ats.providers import NORMALISERS as ATS_NORMALISERS
from app.ats.providers import PROVIDERS as ATS_PROVIDERS
from app.ingest.countries import country_of
from app.ingest.job_types import classify as job_type_of
from app.ats import adeccogroup, amazon, apple, atlassian, avionte, collabera, gem, gdkn, haley, paylocity, personio, teamtailor, breezy, bamboohr, rippling, kpmg, techmahindra, careerpage, cybercoders, dayforce, healthcaresupport, judge, eightfold, jibe, oracle, phenom, radancy, recruitee, sitemap, workable_board, smartrecruiters, successfactors, workday
from app.ats.feed_boards import Blocked, BoardGone
from app.ats.providers import BoardNotFound, fetch_board_conditional, posted_at
from app.ingest.connectors import CONNECTORS, FetchOptions, make_session
from app.ingest.polite import polite_session
from app.ingest.rawstore import cleanup_raw, write_raw
from app.models import AtsBoard, Job, Source, SyncRun

_sync_lock = threading.Lock()
FEEDS = {"recruitee": recruitee, "workable_board": workable_board, "gem": gem, "haley": haley,
         "personio": personio, "teamtailor": teamtailor, "breezy": breezy}  # one request per company lists every job
BIG_FEEDS = ("personio", "teamtailor", "breezy", "bamboohr", "rippling")  # thousands of boards (Common Crawl): see _feed_due
SITES = {"oracle": oracle, "eightfold": eightfold, "jibe": jibe, "phenom": phenom,
         "successfactors": successfactors, "radancy": radancy, "careerpage": careerpage,
         "sitemap": sitemap, "dayforce": dayforce, "cybercoders": cybercoders,
         "healthcaresupport": healthcaresupport, "adeccogroup": adeccogroup, "judge": judge, "avionte": avionte, "amazon": amazon, "kpmg": kpmg, "techmahindra": techmahindra, "gdkn": gdkn, "apple": apple, "paylocity": paylocity, "atlassian": atlassian, "collabera": collabera,
         "bamboohr": bamboohr, "rippling": rippling}  # careers sites read newest first, page by page
ALL_ATS = (*ATS_PROVIDERS, "workday", "smartrecruiters", *SITES, *FEEDS)  # boards in ats_boards, fetched board by board
INCREMENTAL = ("workday", "smartrecruiters", *SITES, *FEEDS)  # stored jobs are recognised by ID (only new ones are stored)
REMEMBERING = ("careerpage", "sitemap", "kpmg", "techmahindra", "gdkn", "atlassian", "collabera", "bamboohr", "rippling")  # boards that keep the job IDs they decided (ats_boards.seen_ids)
DAY_FILTERED = (*FEEDS, "oracle", "successfactors", "radancy", "careerpage", "sitemap", "dayforce",
                "cybercoders", "healthcaresupport", "adeccogroup", "judge", "avionte", "amazon", "kpmg", "techmahindra", "gdkn", "apple", "paylocity", "atlassian", "collabera", "bamboohr", "rippling")  # filtered by date inside the fetch (most of these dates have no time)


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


def _upsert_jobs(db: Session, source: str, rows: list[dict], now: datetime,
                 run_id: int | None = None) -> tuple[int, int, int]:
    """
    Insert new jobs, update existing ones (matched on source + source_job_id), and write the events:
    job.discovered for new jobs, job.changed for stored jobs that came back different.
    Returns (new, updated, changed).
    """
    from app.ingest import events
    from app.ingest.apply_email import apply_emails_text

    if not rows:
        return 0, 0, 0

    ids = [r["source_job_id"] for r in rows]
    before = events.snapshot(db, source, ids)  # stored values, to see what changed
    existing: set[str] = set(before)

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
                  "apply_emails": apply_emails_text(r.get("description"), r.get("apply_url")),
                  "source": source, "first_seen_at": now, "last_seen_at": now} for r in rows[i : i + 200]]
        stmt = insert(Job).values(batch)
        update_cols = {f: getattr(stmt.excluded, f) for f in JOB_FIELDS + ["raw"]}
        update_cols["last_seen_at"] = stmt.excluded.last_seen_at
        update_cols["job_type"] = stmt.excluded.job_type
        update_cols["apply_emails"] = stmt.excluded.apply_emails
        stmt = stmt.on_conflict_do_update(index_elements=["source", "source_job_id"], set_=update_cols)
        db.execute(stmt)

    new = sum(1 for r in rows if r["source_job_id"] not in existing)
    found = [events.discovered(source, r, run_id) for r in rows if r["source_job_id"] not in existing]
    edits = []
    for r in rows:
        if r["source_job_id"] in existing:
            diff = events.changes(before[r["source_job_id"]], r)
            if diff:
                edits.append(events.changed(source, r, diff, run_id))
    if found or edits:
        try:
            ids_of = events.job_ids(db, source, [e["source_job_id"] for e in found + edits])
        except Exception:
            ids_of = {}
        events.write_safely(db, found + edits, ids_of)
    return new, len(rows) - new, len(edits)


def _known_ids(db: Session, provider: str) -> dict[str, set[str]]:
    """slug -> IDs of the jobs already stored for this provider (source_job_id is 'slug:ID')."""
    from app.models import SkippedJob

    known: dict[str, set[str]] = {}
    for (sid,) in db.execute(select(Job.source_job_id).where(Job.source == provider)).all():
        slug, _, key = sid.partition(":")
        if key:
            known.setdefault(slug, set()).add(key)
    try:  # jobs left out by the English-only filter count as known: their pages are not opened again
        with db.begin_nested():
            skipped = db.execute(select(SkippedJob.source_job_id).where(SkippedJob.source == provider)).all()
        for (sid,) in skipped:
            slug, _, key = sid.partition(":")
            if key:
                known.setdefault(slug, set()).add(key)
    except Exception:
        pass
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


def _feed_due(db: Session, provider: str, boards: list, opts: FetchOptions, log) -> list:
    """
    Personio/Teamtailor/Breezy/BambooHR/Rippling have thousands of boards (most found through Common Crawl). To keep each run light:
    boards of target companies every run; the others only when last fetched FEED_OTHERS_HOURS ago or more
    (default 12), and at most FEED_MAX_BOARDS of them per run (least recently fetched first, so all take turns).
    """
    from app.models import TargetCompany

    targets = {s.lower() for (s,) in db.execute(
        select(TargetCompany.ats_slug).where(TargetCompany.ats_provider == provider,
                                             TargetCompany.ats_slug.is_not(None))).all()}
    wait = timedelta(hours=max(0, opts.feed_others_hours))
    now = datetime.now(timezone.utc)
    mine = [b for b in boards if b.slug.lower() in targets]
    others = [b for b in boards if b.slug.lower() not in targets
              and (not b.last_synced_at or now - b.last_synced_at >= wait)]
    waiting = 0
    if opts.feed_max_boards > 0 and len(others) > opts.feed_max_boards:
        waiting = len(others) - opts.feed_max_boards
        others = others[:opts.feed_max_boards]  # boards come least recently fetched first
    log(f"[{provider}] {len(mine) + len(others)} of {len(boards)} boards due: {len(mine)} target companies "
        f"(every run), {len(others)} others (every {opts.feed_others_hours} hours"
        + (f", {waiting} wait for the next run)" if waiting else ")"))
    return mine + others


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
            smartrecruiters.check_robots(make_session(opts.user_agent))  # own strict check, plain session
        except smartrecruiters.RobotsDisallowed as exc:
            log(f"[{provider}] {exc}: nothing fetched this run")
            return [], 0, [], []
    if provider in BIG_FEEDS and boards:
        boards = _feed_due(db, provider, boards, opts, log)
    if not boards:
        log(f"[{provider}] no verified boards yet (run: python -m app.ats.import_seeds or python -m app.ats.discover)"
            if provider not in ("smartrecruiters", *BIG_FEEDS) else f"[{provider}] no boards due this run")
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
            local.session = polite_session(opts.user_agent, log)  # robots.txt + Crawl-delay (app/ingest/polite.py)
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
        elif provider == "personio":
            row = personio.norm_personio(job, board.get("company") or "", board.get("slug") or "")
        elif provider == "teamtailor":
            row = teamtailor.norm_teamtailor(job, board.get("company") or "", board.get("slug") or "")
        elif provider == "breezy":
            row = breezy.norm_breezy(job, board.get("company") or "", board.get("slug") or "")
        elif provider == "bamboohr":
            row = bamboohr.norm_bamboohr(job, board.get("company") or "", board.get("slug") or "")
        elif provider == "rippling":
            row = rippling.norm_rippling(job, board.get("company") or "", board.get("slug") or "")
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


def _english_only(db: Session, name: str, rows: dict[str, dict], log) -> dict[str, dict]:
    """Drop the jobs not written in English (app/ingest/language.py) and remember them in skipped_jobs."""
    from app.ingest.language import detect
    from app.models import SkippedJob

    kept: dict[str, dict] = {}
    skipped: list[dict] = []
    langs: dict[str, int] = {}
    for key, row in rows.items():
        lang = detect(row.get("title"), row.get("description"))
        if lang in ("en", None):
            kept[key] = row
        else:
            langs[lang] = langs.get(lang, 0) + 1
            skipped.append({"source": name, "source_job_id": row["source_job_id"], "reason": f"language:{lang}",
                            "created_at": datetime.now(timezone.utc)})
    if skipped:
        top = ", ".join(f"{k} {v}" for k, v in sorted(langs.items(), key=lambda kv: -kv[1])[:5])
        log(f"[{name}] skipped {len(skipped)} jobs not in English ({top})")
        try:
            with db.begin_nested():
                dialect = db.get_bind().dialect.name
                if dialect == "postgresql":
                    from sqlalchemy.dialects.postgresql import insert
                else:
                    from sqlalchemy.dialects.sqlite import insert
                for i in range(0, len(skipped), 500):
                    db.execute(insert(SkippedJob).values(skipped[i:i + 500])
                               .on_conflict_do_nothing(index_elements=["source", "source_job_id"]))
        except Exception as exc:
            log(f"[{name}] skipped jobs not remembered: {exc.__class__.__name__}")
    return kept


def _sync_event(db: Session, name: str, run: SyncRun, log) -> None:
    from app.ingest import events

    events.write_safely(db, [events.sync_completed(name, run)], log=log)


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
            raw, jobs = fetch(polite_session(opts.user_agent, log), opts)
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
        english_only = {s.strip() for s in (settings.english_only_sources or "").split(",") if s.strip()}
        if settings.jobs_english_only and rows and (name in english_only or "*" in english_only):
            rows = _english_only(db, name, rows, log)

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
        new, updated, changed = _upsert_jobs(db, name, list(rows.values()), now, run_id=run.id)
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
        run._changed = changed
        _sync_event(db, name, run, log)
        db.commit()
        log(f"[{name}] {len(rows)} jobs ({new} new, {updated} updated" + (f", {changed} changed)" if changed else ")"))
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
        _sync_event(db, name, run, log)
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
            feed_others_hours=settings.feed_others_hours,
            feed_max_boards=settings.feed_max_boards,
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
                    db.scalars(select(Source.name).where(Source.enabled.is_(True), Source.access_status == "approved")
                               .order_by(Source.id)).all()
                )
            access = dict(db.execute(select(Source.name, Source.access_status)).all())
            for name in source_names:
                if name not in CONNECTORS and name not in ALL_ATS:
                    log(f"[{name}] unknown source, skipped")
                    continue
                if (access.get(name) or "approved") != "approved":  # paused / blocked in the Source Registry
                    log(f"[{name}] {access.get(name)} in the Source Registry, skipped")
                    continue
                run = _sync_one(db, name, opts, log)
                results.append(
                    {"source": name, "status": run.status, "jobs_fetched": run.jobs_fetched,
                     "jobs_new": run.jobs_new, "jobs_updated": run.jobs_updated, "error": run.error}
                )
            try:  # K1: Agent 2 + Agent 3 on new / changed jobs (own session, never raises)
                from app.ingest.auto_intel import after_fetch

                after_fetch(log)
            except Exception as exc:
                log(f"[auto-intel] not run: {exc}")
            try:  # Agent 4, once a day: ledger + snapshots + velocity triggers (before the cleanup deletes jobs)
                from app.ingest.demand_daily import after_fetch as demand_after_fetch

                demand_after_fetch(log)
            except Exception as exc:
                log(f"[demand] not run: {exc}")
            keep_days = settings.jobs_keep_days
            if keep_days > 0:  # jobs posted more than JOBS_KEEP_DAYS days ago are removed after every run
                try:
                    from app.ingest.cleanup import delete_old_jobs

                    delete_old_jobs(db, keep_days, log=log)
                except Exception as exc:
                    db.rollback()
                    log(f"[cleanup] failed: {exc}")
            try:  # jobs left out by the English-only filter: remembered for SKIPPED_KEEP_DAYS
                from app.ingest.language import SKIPPED_KEEP_DAYS
                from app.models import SkippedJob

                db.execute(sql_delete(SkippedJob).where(
                    SkippedJob.created_at < datetime.now(timezone.utc) - timedelta(days=SKIPPED_KEEP_DAYS)),
                    execution_options={"synchronize_session": False})
                db.commit()
            except Exception as exc:
                db.rollback()
                log(f"[skipped jobs] cleanup failed: {exc}")
            try:  # events are kept longer than jobs (EVENTS_KEEP_DAYS, default 14)
                from app.ingest.events import delete_old_events

                delete_old_events(db, settings.events_keep_days, log=log)
            except Exception as exc:
                db.rollback()
                log(f"[events] cleanup failed: {exc}")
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
