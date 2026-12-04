"""Runs connectors and stores the results in MongoDB (app/mongo/radar.py; the Postgres version is on main)."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone

from app.config import get_settings
from app.mongo import radar
from app.ats.providers import NORMALISERS as ATS_NORMALISERS
from app.ats.providers import PROVIDERS as ATS_PROVIDERS
from app.ingest.countries import country_of
from app.ingest.job_types import classify as job_type_of
from app.ats import adeccogroup, amazon, apple, atlassian, avionte, collabera, gem, gdkn, haley, paylocity, personio, teamtailor, breezy, bamboohr, rippling, kpmg, techmahindra, careerpage, cybercoders, dayforce, healthcaresupport, judge, eightfold, jibe, oracle, phenom, radancy, recruitee, sitemap, workable_board, smartrecruiters, successfactors, workday
from app.ats import feed_boards
from app.ats.feed_boards import Blocked, BoardGone
from app.ats.providers import BoardNotFound, fetch_board_conditional, posted_at
from app.ingest.connectors import CONNECTORS, FetchOptions, make_session
from app.ingest.polite import polite_session
from app.ingest.rawstore import cleanup_raw, write_raw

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
INCREMENTAL = ("workday", "smartrecruiters", *SITES, *FEEDS)
LAST_LISTINGS: dict[str, dict[str, set[str]]] = {}  # provider -> board slug -> every job id listed (job index)  # stored jobs are recognised by ID (only new ones are stored)
REMEMBERING = ("careerpage", "sitemap", "kpmg", "techmahindra", "gdkn", "atlassian", "collabera", "bamboohr", "rippling")  # boards that keep the job IDs they decided (ats_boards.seen_ids)
DAY_FILTERED = (*FEEDS, "oracle", "successfactors", "radancy", "careerpage", "sitemap", "dayforce",
                "cybercoders", "healthcaresupport", "adeccogroup", "judge", "avionte", "amazon", "kpmg", "techmahindra", "gdkn", "apple", "paylocity", "atlassian", "collabera", "bamboohr", "rippling")  # filtered by date inside the fetch (most of these dates have no time)


SEARCH_SOURCES = ("workable",)  # site-wide searches that stop paging at jobs already stored


class _Skipped(RuntimeError):
    """Not asked this run: the site blocked an earlier request, or the source's time limit (FETCH_MAX_MINUTES) passed."""


def max_minutes(text: str | None) -> dict[str, float]:
    """'smartrecruiters=20, phenom=30' -> {'smartrecruiters': 20.0, 'phenom': 30.0} (bad parts ignored)."""
    out: dict[str, float] = {}
    for part in (text or "").split(","):
        name, sep, value = part.partition("=")
        try:
            minutes = float(value) if sep else 0.0
        except ValueError:
            continue
        if name.strip() and minutes > 0:
            out[name.strip().lower()] = minutes
    return out

JOB_FIELDS = [
    "title", "company", "location_raw", "countries_allowed", "country", "timezones", "employment_type",
    "seniority", "salary_min", "salary_max", "currency", "salary_period", "workplace_type", "tags", "description", "job_url",
    "apply_url", "posted_at",
]


def is_sync_running() -> bool:
    return _sync_lock.locked()


_stop = threading.Event()  # "Stop" pressed: the source being fetched finishes and saves, the rest wait for the next run


def request_stop() -> bool:
    """Ask the running fetch to stop. False when no fetch is running."""
    if not is_sync_running():
        return False
    _stop.set()
    return True


def is_stopping() -> bool:
    return is_sync_running() and _stop.is_set()


def _upsert_jobs(source: str, rows: list[dict], now: datetime, run_id: int | None = None,
                 log=print) -> tuple[int, int, int]:
    """
    Insert new jobs, update existing ones (matched on source + source_job_id), and write the events:
    job.discovered for new jobs, job.changed for stored jobs that came back different.
    Returns (new, updated, changed). See radar.upsert_jobs.
    """
    return radar.upsert_jobs(source, rows, now, run_id, log=log)


def _known_ids(provider: str) -> dict[str, set[str]]:
    """slug -> IDs of the jobs already stored for this provider (source_job_id is 'slug:ID')."""
    return radar.known_ids(provider)


def _smartrecruiters_due(boards: list, opts: FetchOptions, log) -> list:
    """
    SmartRecruiters is read from careers pages (heavier than an API): boards of target companies every run,
    the other boards only when last fetched SMARTRECRUITERS_OTHERS_HOURS ago or more (default 12: twice a day).
    """
    targets = radar.target_slugs("smartrecruiters")
    wait = timedelta(hours=max(0, opts.smartrecruiters_others_hours))
    now = datetime.now(timezone.utc)
    due = [b for b in boards if b.slug.lower() in targets or not b.last_synced_at or now - b.last_synced_at >= wait]
    n_targets = sum(b.slug.lower() in targets for b in due)
    log(f"[smartrecruiters] {len(due)} of {len(boards)} boards due: {n_targets} target companies (every run), "
        f"{len(due) - n_targets} others (every {opts.smartrecruiters_others_hours} hours)")
    return due


def _feed_due(provider: str, boards: list, opts: FetchOptions, log) -> list:
    """
    Personio/Teamtailor/Breezy/BambooHR/Rippling have thousands of boards (most found through Common Crawl). To keep each run light:
    boards of target companies every run; the others only when last fetched FEED_OTHERS_HOURS ago or more
    (default 12), and at most FEED_MAX_BOARDS of them per run (least recently fetched first, so all take turns).
    """
    targets = radar.target_slugs(provider)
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


def _fetch_ats(provider: str, opts: FetchOptions, log,
               cutoff: datetime | None) -> tuple[list[dict], int, list[str], list[str], list]:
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
    slugs of unchanged boards, the boards: saved by _sync_one only when the run's jobs are stored).
    """
    import time

    LAST_LISTINGS[provider] = {}  # nothing listed yet: an early return must not leave an old run's listings
    boards = radar.due_boards(provider, opts.ats_max_boards)
    all_boards = boards
    if provider == "smartrecruiters" and boards:
        boards = _smartrecruiters_due(boards, opts, log)
        try:
            smartrecruiters.check_robots(make_session(opts.user_agent))  # own strict check, plain session
        except smartrecruiters.RobotsDisallowed as exc:
            log(f"[{provider}] {exc}: nothing fetched this run")
            return [], 0, [], [], []
    if provider in BIG_FEEDS and boards:
        boards = _feed_due(provider, boards, opts, log)
    if not boards:
        log(f"[{provider}] no verified boards yet (run: python -m app.ats.import_seeds or python -m app.ats.discover)"
            if provider not in ("smartrecruiters", *BIG_FEEDS) else f"[{provider}] no boards due this run")
        return [], 0, [], [], []

    local = threading.local()
    start = datetime.now(timezone.utc)
    etag_limit = timedelta(hours=opts.ats_etag_max_age_hours) if opts.ats_etag_max_age_hours > 0 else None
    etags = {
        b.slug: b.etag for b in boards
        if etag_limit and b.etag and b.etag_at and start - b.etag_at < etag_limit
    }
    known = _known_ids(provider) if provider in INCREMENTAL else {}
    recent = {b.slug for b in boards if b.last_synced_at and start - b.last_synced_at < timedelta(hours=24)}
    memory = {b.slug: set((b.seen_ids or "").split()) for b in boards} if provider in REMEMBERING else {}
    patterns = {b.slug: b.url_pattern for b in boards} if provider == "sitemap" else {}
    blocked = threading.Event()  # set when the site refuses us (Cloudflare 403): stop asking it this run
    limit = max_minutes(opts.fetch_max_minutes).get(provider)
    deadline = time.monotonic() + limit * 60 if limit else None
    timed_out = threading.Event()  # the time limit passed: boards not started yet wait for the next run

    def work(slug: str) -> tuple[list, int, list, str | None, bool, set[str] | None]:
        """(jobs, open total, stored ids seen again, etag, not modified, EVERY id the board listed or None)."""
        if blocked.is_set() or _stop.is_set():
            raise _Skipped(slug)
        if deadline is not None and time.monotonic() > deadline:
            timed_out.set()
            raise _Skipped(slug)
        if not hasattr(local, "session"):
            local.session = polite_session(opts.user_agent, log)  # robots.txt + Crawl-delay (app/ingest/polite.py)
        try:
            if provider in FEEDS:  # every job in one request; the date filter runs on the list
                max_age = opts.ats_posted_within_days if opts.ats_posted_within_days > 0 else None
                feed_boards.LISTED.ids = None
                company_jobs, total, seen = FEEDS[provider].fetch_company(
                    local.session, slug, max_age_days=max_age, known_ids=known.get(slug, set()),
                    max_new=opts.workday_max_new or None,
                )
                return company_jobs, total, seen, None, False, getattr(feed_boards.LISTED, "ids", None)
            if provider == "workday":  # newest first: stops at the age limit or at jobs we already have
                max_age = opts.ats_posted_within_days if opts.ats_posted_within_days > 0 else None
                site_jobs, total, seen = workday.fetch_site(
                    local.session, slug, max_age_days=max_age, known_ids=known.get(slug, set()),
                    stop_at_known=slug in recent, max_new=opts.workday_max_new or None,
                )
                return site_jobs, total, seen, None, False, None
            if provider in SITES:  # newest first, like Workday: stops at old or stored jobs
                max_age = opts.ats_posted_within_days if opts.ats_posted_within_days > 0 else None
                extra = {"remembered": memory.get(slug, set())} if provider in REMEMBERING else {}
                if provider == "sitemap":
                    extra["pattern"] = patterns.get(slug)
                site_jobs, total, seen = SITES[provider].fetch_site(
                    local.session, slug, max_age_days=max_age, known_ids=known.get(slug, set()),
                    max_new=opts.workday_max_new or None, **extra,
                )
                return site_jobs, total, seen, None, False, None
            if provider == "smartrecruiters":  # careers pages: only new jobs get a page request
                max_age = opts.ats_posted_within_days if opts.ats_posted_within_days > 0 else None
                company_jobs, total, seen = smartrecruiters.fetch_company(
                    local.session, slug, max_age_days=max_age, known_ids=known.get(slug, set()),
                    max_new=opts.workday_max_new or None,
                )
                return company_jobs, total, seen, None, False, None
            result = fetch_board_conditional(local.session, provider, slug, etags.get(slug))
            if result.not_modified:
                return [], 0, [], result.etag, True, None
            listed = {str(j["id"]).strip() for j in result.jobs if isinstance(j, dict) and j.get("id") not in (None, "")}
            return result.jobs, len(result.jobs), [], result.etag, False, listed
        finally:
            time.sleep(opts.ats_delay_seconds)

    by_slug = {b.slug: b for b in boards}
    jobs: list[dict] = []
    seen_again: list[str] = []
    unchanged: list[str] = []
    listings: dict[str, set[str]] = {}
    LAST_LISTINGS[provider] = listings  # read by _sync_one for the job index (FULL_LIST sources)
    failures = gone = too_old = skipped = 0
    now = datetime.now(timezone.utc)
    workers = max(1, opts.smartrecruiters_workers if provider == "smartrecruiters" else opts.ats_workers)
    log(f"[{provider}] fetching {len(boards)} boards, {workers} at a time ...")
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(work, slug): slug for slug in by_slug}
        for done, future in enumerate(as_completed(futures), start=1):
            board = by_slug[futures.pop(future)]  # pop: let the board payload be freed
            try:
                board_jobs, open_total, seen_ids, new_etag, not_modified, listed = future.result()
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
            if listed is not None:
                listings[board.slug] = listed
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
    if skipped and timed_out.is_set():
        log(f"[{provider}] time limit of {limit:g} minutes reached: {skipped} boards not asked this run; "
            f"they go first next run")
    elif skipped:
        log(f"[{provider}] {skipped} boards not asked after the block; they go first next run")
    if unchanged:
        log(f"[{provider}] {len(unchanged)} of {len(boards)} boards unchanged since the last fetch (not downloaded)")
    return jobs, too_old, seen_again, unchanged, all_boards


FILL_FIELDS = ("title", "company", "location_raw", "description", "job_url", "posted_at")


def field_fill(rows) -> dict[str, float]:
    """Share of this run's jobs with each main field filled (0-1). A source that changes its format shows here first:
    the jobs still come, but e.g. the location or the description is suddenly empty."""
    rows = list(rows)
    if not rows:
        return {}
    return {f: round(sum(1 for r in rows if r.get(f)) / len(rows), 3) for f in FILL_FIELDS}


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


def _english_only(name: str, rows: dict[str, dict], log) -> dict[str, dict]:
    """Drop the jobs not written in English (app/ingest/language.py) and remember them in skipped_jobs."""
    from app.ingest.language import detect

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
            radar.remember_skipped(skipped)
        except Exception as exc:
            log(f"[{name}] skipped jobs not remembered: {exc.__class__.__name__}")
    return kept


def _sync_event(name: str, run, log) -> None:
    from app.ingest import events

    radar.write_events([events.sync_completed(name, run)], log=log)


def _sync_one(name: str, opts: FetchOptions, log):
    settings = get_settings()
    is_ats = name in ALL_ATS
    if is_ats:
        normalise = _normalise_ats(name)
    else:
        fetch, normalise = CONNECTORS[name]

    from app.mongo.docs import save

    source = radar.get_source(name)
    if source is None:
        raise RuntimeError(f"Source '{name}' is not in the sources collection (copy it from Postgres: mongo_copy.py)")

    run = radar.start_run(name, datetime.now(timezone.utc))
    source.status = "running"
    save(source)
    boards: list = []

    try:
        log(f"[{name}] fetching ...")
        cutoff = None  # ATS_POSTED_WITHIN_DAYS applies to every source
        if opts.ats_posted_within_days > 0:
            cutoff = datetime.now(timezone.utc) - timedelta(days=opts.ats_posted_within_days)
        too_old = 0
        seen_again: list[str] = []
        unchanged: list[str] = []
        if is_ats:
            jobs, too_old, seen_again, unchanged, boards = _fetch_ats(name, opts, log, cutoff)
            raw = None  # built below from the jobs we keep
        else:
            if name in SEARCH_SOURCES:  # newest first: paging stops at jobs stored in the last weeks
                since = datetime.now(timezone.utc) - timedelta(days=30)
                opts.known_ids = radar.recent_job_ids(name, since)
            raw, jobs = fetch(polite_session(opts.user_agent, log), opts)
        now = datetime.now(timezone.utc)

        rows: dict[str, dict] = {}
        bad_rows = 0
        for job in jobs:
            try:
                row = normalise(job)
            except Exception as exc:  # one bad job must not stop the run
                bad_rows += 1
                if bad_rows <= 3:
                    log(f"[{name}] skipped one job: {exc}")
                continue
            if row.get("posted_at") and row["posted_at"] > now:
                row["posted_at"] = now  # a source sent a future date: never show a job as newer than our fetch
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
            rows = _english_only(name, rows, log)

        if is_ats:
            raw = {}
            for row in rows.values():
                raw.setdefault((row["raw"].get("_board") or {}).get("slug", ""), []).append(row["raw"])
        raw_dir = settings.raw_data_path / name
        raw_path = write_raw(raw_dir, now, raw)
        cleanup_raw(raw_dir, settings.raw_keep_days)

        for row in rows.values():  # 30 Nov: the original JSON is not stored in MongoDB (raw files keep it a few days)
            row.pop("raw", None)
        run.field_fill = field_fill(rows.values())  # format-change check (app/ingest/health.py)
        run.normalise_errors = bad_rows
        new, updated, changed = _upsert_jobs(name, list(rows.values()), now, run_id=run.id, log=log)
        if is_ats and seen_again:  # stored jobs still listed: mark them as still open
            radar.mark_seen(name, seen_again, now)
            log(f"[{name}] {len(seen_again)} stored jobs are still open")
        if is_ats and unchanged:  # unchanged boards: their stored jobs are all still open
            radar.mark_boards_seen(name, unchanged, now)
        if boards:  # last fetched / etag / gone: saved only now that the jobs are stored (like the old commit)
            radar.save_boards(boards)
        if is_ats:  # job index: open / closed dates for time-to-fill (full-list sources only, never breaks the run)
            listings = LAST_LISTINGS.pop(name, {})
            try:
                from app.ingest import job_index

                job_index.after_fetch(name, [r["source_job_id"] for r in rows.values()], listings, unchanged, now,
                                      run_id=run.id, log=log)
            except Exception as exc:
                log(f"[job-index] {name}: not updated: {exc.__class__.__name__}: {str(exc)[:200]}")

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
        save(run)
        save(source)
        _sync_event(name, run, log)
        log(f"[{name}] {len(rows)} jobs ({new} new, {updated} updated" + (f", {changed} changed)" if changed else ")"))
    except Exception as exc:
        message = f"{exc.__class__.__name__}: {exc}"[:500]
        run.status = "failed"
        run.finished_at = datetime.now(timezone.utc)
        run.error = message
        source.status = "failed"
        source.last_error = message
        source.failure_count = (source.failure_count or 0) + 1
        try:
            save(run)
            save(source)
        except Exception as save_exc:  # e.g. the database itself is unreachable
            log(f"[{name}] run status not saved: {save_exc.__class__.__name__}")
        _sync_event(name, run, log)
        log(f"[{name}] FAILED: {message}")
    return run


def run_sync(source_names: list[str] | None = None, log=print, overrides: dict | None = None) -> list[dict]:
    """
    Fetch the given sources (all enabled ones by default). Only one sync runs at a time.
    overrides: FetchOptions fields to change for this run only, e.g. {"ats_posted_within_days": 0}.
    """
    from app.mongo import guard

    if guard.fetch_paused():  # a cluster is nearly full: the guard frees room first (app/mongo/guard.py)
        raise RuntimeError("Fetching is paused: the database is nearly full (see Agents Health, Database space)")
    if not _sync_lock.acquire(blocking=False):
        raise RuntimeError("A sync is already running")
    _stop.clear()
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
            fetch_max_minutes=settings.fetch_max_minutes,
        )
        for key, value in (overrides or {}).items():
            if value is not None:
                setattr(opts, key, value)
        results = []
        started = datetime.now(timezone.utc)
        try:  # for the "target companies hiring again" notification
            from app.notify import targets_snapshot

            targets_before = targets_snapshot()
        except Exception:
            targets_before = {}
        if source_names is None:
            source_names = radar.enabled_source_names()
        access = radar.source_access()
        for name in source_names:
            if _stop.is_set():
                log(f"[sync] stopped by hand: {name} and the sources after it wait for the next fetch")
                break
            if name not in CONNECTORS and name not in ALL_ATS:
                log(f"[{name}] unknown source, skipped")
                continue
            if (access.get(name) or "approved") != "approved":  # paused / blocked in the Source Registry
                log(f"[{name}] {access.get(name)} in the Source Registry, skipped")
                continue
            run = _sync_one(name, opts, log)
            results.append(
                {"source": name, "status": run.status, "jobs_fetched": run.jobs_fetched,
                 "jobs_new": run.jobs_new, "jobs_updated": run.jobs_updated, "error": run.error}
            )
        if results:  # Agent Run trace: one record per fetch (app/agent_runs.py)
            from app.agent_runs import record

            bad = sum(r["status"] != "ok" for r in results)
            record("1", "fetch", "ok" if not bad else "failed" if bad == len(results) else "partial", started,
                   summary={"sources": len(results), "failed": bad,
                            "jobs_fetched": sum(r["jobs_fetched"] or 0 for r in results),
                            "jobs_new": sum(r["jobs_new"] or 0 for r in results)},
                   error=", ".join(r["source"] for r in results if r["status"] != "ok")[:300] or None)
        with _post_lock:
            _after_steps(started, targets_before, log)
            _post_state["at"] = datetime.now(timezone.utc)
        return results
    finally:
        _stop.clear()
        _sync_lock.release()


_post_lock = threading.Lock()  # the after-steps never run twice at the same time (fetch end / maintenance)
_post_state = {"at": datetime.now(timezone.utc)}  # when they last finished (process start counts as a start)


def _after_steps(started: datetime, targets_before: dict, log) -> None:
    """
    What runs after the fetch of a run (each step on its own, none breaks the others): K1 (Agent 2 + 3), eligibility
    memory expiry, job index,
    Agent 4 daily record, cleanup (+ S3 archive), skipped jobs, old events, target counts, admin notifications.
    """
    from app.agent_runs import traced

    settings = get_settings()
    try:  # K1: Agent 2 + Agent 3 on new / changed jobs (MongoDB, never raises)
        from app.ingest.auto_intel import after_fetch

        traced("2", "intel + offshore labels (K1)", after_fetch, log)
    except Exception as exc:
        log(f"[auto-intel] not run: {exc}")
    try:  # Agent 3 eligibility memory: expired company answers fall back to the rules; reminders (once a day)
        from app.eligibility.memory import expiry_daily

        traced("3", "company answers expiry", expiry_daily, log)
    except Exception as exc:
        log(f"[memory] expiry check not run: {exc}")
    try:  # job index: tech / non-tech from Agent 2, and rows not listed for JOB_INDEX_KEEP_DAYS removed
        from app.ingest import job_index

        if settings.job_index_enabled:
            job_index.fill_tech()
            job_index.prune(settings.job_index_keep_days, datetime.now(timezone.utc))
    except Exception as exc:
        log(f"[job-index] not run: {exc}")
    try:  # company entities, once a day: merges with evidence, then stored data moved to the entity keys
        from app.companies.rekey import daily as companies_daily

        traced("1", "company names (entities)", companies_daily, log)
    except Exception as exc:
        log(f"[companies] not run: {exc}")
    try:  # Agent 4, once a day: ledger + snapshots + velocity triggers (before the cleanup deletes jobs)
        from app.ingest.demand_daily import after_fetch as demand_after_fetch

        traced("4", "daily record + triggers", demand_after_fetch, log)
    except Exception as exc:
        log(f"[demand] not run: {exc}")
    try:  # Agent 4 news (SEC EDGAR): once a day, only while EDGAR_STORE_ENABLED is on (off until sir approves)
        traced("4", "news: SEC EDGAR", _edgar_daily, log)
    except Exception as exc:
        log(f"[edgar] not run: {exc}")
    try:  # Agent 4 news (USAspending.gov contract awards): once a day, only while USASPENDING_ENABLED is on
        from app.demand.usaspending import run_daily as usaspending_daily

        traced("4", "news: USAspending", usaspending_daily, log)
    except Exception as exc:
        log(f"[usaspending] not run: {exc}")
    now = datetime.now(timezone.utc)
    keep_days = settings.jobs_keep_days
    if keep_days > 0:  # jobs posted more than JOBS_KEEP_DAYS days ago are removed after every run
        try:
            from app.ingest.cleanup import delete_old_jobs

            delete_old_jobs(None, keep_days, log=log)
        except Exception as exc:
            log(f"[cleanup] failed: {exc}")
    try:  # jobs left out by the English-only filter: remembered for SKIPPED_KEEP_DAYS
        from app.ingest.language import SKIPPED_KEEP_DAYS

        radar.delete_old_skipped(SKIPPED_KEEP_DAYS, now)
    except Exception as exc:
        log(f"[skipped jobs] cleanup failed: {exc}")
    try:  # events: EVENTS_KEEP_DAYS (default 2; the storage guard makes it 1 day over 90% full)
        from app.ingest.events import delete_old_events

        delete_old_events(None, settings.events_keep_days, log=log)
    except Exception as exc:
        log(f"[events] cleanup failed: {exc}")
    try:  # keep the target companies' job counts current
        from app.targets.match import refresh_targets

        refresh_targets(None, log)
    except Exception as exc:
        log(f"[targets] not refreshed: {exc}")
    try:  # quality gates (plan section 10): the automatic ones, once an ISO week
        from app.quality import weekly_if_due

        weekly_if_due(log)
    except Exception as exc:
        log(f"[quality] not run: {exc}")
    try:  # new data: the heavy pages' cache starts again (app/cache.py)
        from app import cache

        cache.clear()
    except Exception:
        pass
    try:  # admin bell: Eligible jobs, opportunities, targets hiring, problems, storage (app/notify.py)
        from app.notify import after_fetch as notify_after_fetch

        notify_after_fetch(started, targets_before, log)
    except Exception as exc:
        log(f"[notify] not run: {exc}")


_edgar_state = {"day": None}  # the UTC day EDGAR last ran in this process


def _edgar_daily(log) -> dict | None:
    """SEC 8-K filings of the companies Agent 4 tracks, once a UTC day per process (restarts may read again: saving is
    idempotent by accession number). Nothing at all, not even a request, while the flag is off."""
    from app.demand import edgar

    if not edgar.store_enabled():
        return None
    today = datetime.now(timezone.utc).date()
    if _edgar_state["day"] == today:
        return None
    from app.demand.store import recorded_on

    if recorded_on(today) is None:  # after Agent 4's daily record: its company list is the one to match
        return None
    _edgar_state["day"] = today
    out = edgar.run_daily(log=log)
    log(f"[edgar] daily: {out}")
    return out


def run_maintenance(log=print, now: datetime | None = None) -> bool:
    """
    Safety net, called by the scheduler: when no run has finished its after-steps for MAINTENANCE_AFTER_MINUTES
    (a very long fetch, or restarts that cut runs off before their end), run them now. Same steps, same rules as
    after a fetch; a fetch that is going on is not touched. Returns True when it ran.
    """
    settings = get_settings()
    minutes = settings.maintenance_after_minutes
    now = now or datetime.now(timezone.utc)
    if minutes <= 0 or now - _post_state["at"] < timedelta(minutes=minutes):
        return False
    if not _post_lock.acquire(blocking=False):  # a fetch is finishing its own after-steps right now
        return False
    try:
        since = _post_state["at"]
        log(f"[maintenance] no fetch finished its after-steps since {since:%H:%M} UTC: "
            f"running K1, Agent 4, cleanup ... now")
        _after_steps(since, {}, log)  # {}: no "targets hiring again" check (needs the counts before a fetch)
        _post_state["at"] = datetime.now(timezone.utc)
        return True
    finally:
        _post_lock.release()


STUCK_AFTER = timedelta(hours=3)


def mark_interrupted_runs(log=print) -> int:
    """
    Runs still marked "running" that started more than 3 hours ago were cut off (a restart, a closed
    laptop): mark them (and their sources) as failed so the pages stop showing "Running".
    Younger runs are left alone: the database is shared, so a run that is "running" may be going on
    on another machine (the Mac while the server restarts). Called at backend start and every hour.
    """
    try:
        n = radar.mark_interrupted(STUCK_AFTER, datetime.now(timezone.utc))
        if n:
            log(f"[runs] {n} fetch run(s) stuck in 'running' for 3+ hours marked as interrupted")
        return n
    except Exception as exc:  # never block the backend start
        log(f"[startup] could not check old runs: {exc}")
        return 0
