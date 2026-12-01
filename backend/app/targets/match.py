"""
Load Ziventra's target lists and connect each company to its ATS board and jobs.

  python -m app.targets.match               # load data/targets/, match to boards and jobs (no requests)
  python -m app.targets.match --discover    # also look for boards of unmatched targets on Greenhouse/Lever/Ashby
  python -m app.targets.match --discover --workers 4
  python -m app.targets.match --discover --skip lever   # leave out a provider that is not answering

The match also runs automatically after every fetch, so job counts stay current. Stored in MongoDB
(target_companies, ats_boards; jobs are read only).
"""

from __future__ import annotations

import argparse
import threading
import time
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime, timezone

from app.ats.providers import PROVIDERS, probe
from app.ats.seeds import slug_key
from app.ats.slugs import name_similarity, slug_candidates
from app.config import get_settings
from app.ingest.connectors import make_session
from app.mongo.docs import Doc
from app.targets.keys import MIN_DOMAIN, best_board, build_board_index, compact, domain_key, job_stats, target_keys
from app.targets.lists import FIELDS, read_targets_dir

REMOTE_BOARD_SOURCES = ("himalayas", "jobicy", "remoteok", "workable", "weworkremotely", "workingnomads", "hnhiring")  # matched to targets by company name

# Targets whose jobs are listed on their parent company's careers site (stored under the parent's name).
# Such a target takes the parent's board when it has none of its own; the board and its jobs are not renamed.
PARENT_SITES = {
    "Optum": "UnitedHealth Group",  # Optum jobs are on careers.unitedhealthgroup.com
}


def _mdb():
    from app.mongo.client import main_db

    return main_db()


def _save_targets(targets: list[Doc]) -> int:
    from pymongo import UpdateOne

    ops = [UpdateOne({"_id": t["_id"]}, {"$set": {k: t[k] for k in t._dirty}}) for t in targets if t._dirty]
    col = _mdb()["target_companies"]
    for i in range(0, len(ops), 1000):
        col.bulk_write(ops[i:i + 1000], ordered=False)
    for t in targets:
        t._dirty.clear()
    return len(ops)


def load_targets(db, log=print) -> int:
    """Insert or update targets from data/targets/. Match results are kept."""
    from app.mongo import ids

    settings = get_settings()
    rows = read_targets_dir(settings.targets_path, log)
    col = _mdb()["target_companies"]
    existing = {t["name_key"]: Doc(t, col) for t in col.find()}
    added, changed = [], []
    for row in rows:
        target = existing.get(row["name_key"])
        values = {f: row.get(f) for f in (*FIELDS, "lists")}
        if target is None:
            added.append({"name_key": row["name_key"], "ats_match": "none", "jobs_7d": 0, "jobs_2d": 0, "jobs_total": 0, **values})
            continue
        for f, v in values.items():
            if target.get(f) != v:
                setattr(target, f, v)
        changed.append(target)
    _save_targets(changed)
    if added:
        first = ids.next_id(_mdb(), "target_companies", len(added))
        col.insert_many([{"_id": first + i, "id": first + i, **t} for i, t in enumerate(added)])
    added = len(added)
    log(f"Targets: {len(rows)} in the lists ({added} new)")
    return len(rows)


def refresh_targets(db, log=print) -> dict:
    """Match every target to its best ATS board and count its jobs. No network."""
    mdb = _mdb()
    targets = [Doc(t, mdb["target_companies"]) for t in mdb["target_companies"].find()]
    if not targets:
        return {}
    fields = ("provider", "slug", "company_name", "board_name", "status", "open_jobs", "discovered_via")
    boards = [
        {f: b.get(f) for f in fields}
        # only boards we fetch: switched-off boards (dead, wrong company, not verified) are no target's board
        for b in mdb["ats_boards"].find({"status": {"$ne": "not_found"}, "enabled": True}, {f: 1 for f in fields})
    ]
    index = build_board_index(boards)

    by_board: dict[tuple[str, str], list] = {}
    by_company: dict[str, list] = {}
    for j in mdb["jobs"].find({}, {"source": 1, "source_job_id": 1, "company": 1, "title": 1, "posted_at": 1, "_id": 0}):
        source, source_job_id, company, title, posted = (j.get("source"), j.get("source_job_id") or "", j.get("company"),
                                                         j.get("title"), j.get("posted_at"))
        item = (source, title, posted)
        if source in PROVIDERS or source in ("workday", "smartrecruiters", "recruitee", "oracle", "eightfold", "jibe", "phenom", "successfactors", "radancy", "careerpage", "sitemap", "workable_board", "dayforce", "cybercoders", "healthcaresupport", "adeccogroup", "judge", "avionte", "amazon", "gem", "kpmg", "techmahindra", "gdkn", "haley", "apple", "paylocity", "atlassian", "collabera", "personio", "teamtailor", "breezy", "bamboohr", "rippling"):
            by_board.setdefault((source, source_job_id.split(":", 1)[0].lower()), []).append(item)
        elif source in REMOTE_BOARD_SOURCES and company:
            by_company.setdefault(compact(company), []).append(item)

    now = datetime.now(timezone.utc)
    counts: Counter = Counter()
    for t in targets:
        board, quality, note, _ = best_board(t.name, t.website, boards, index)
        parent = PARENT_SITES.get(t.name)
        if board is None and parent:
            board, quality, note, _ = best_board(parent, None, boards, index)
            if board is not None:
                note = f"jobs on the parent company's careers site ({parent})" + (f"; {note}" if note else "")
        t.ats_provider = board["provider"] if board else None
        t.ats_slug = board["slug"] if board else None
        t.board_company = board["company_name"] if board else None
        t.ats_match, t.ats_note = quality, note
        jobs = list(by_board.get((board["provider"], board["slug"].lower()), [])) if board else []
        name_keys, _ = target_keys(t.name, t.website)
        for k in name_keys:  # same company on Himalayas / Jobicy / RemoteOK
            jobs.extend(by_company.get(k, []))
        for field, value in job_stats(jobs, now).items():
            setattr(t, field, value)
        t.matched_at = now
        counts[quality] += 1
        counts["with_jobs_7d"] += (t.jobs_7d or 0) > 0
    _save_targets(targets)
    log(f"Targets matched: {dict(counts)}")
    return dict(counts)


def _probe(provider: str, slug: str, user_agent: str, delay: float, local: threading.local):
    if not hasattr(local, "session"):
        local.session = make_session(user_agent)
    try:
        return probe(local.session, provider, slug, with_name=(provider == "greenhouse"))
    finally:
        time.sleep(delay)


def _record(db, stats: Counter, target: Doc, provider: str, slug: str, future,
            now: datetime, log) -> None:
    """Save one probe result as an ats_boards row (errors and rate limits are not saved, so they are retried)."""
    try:
        result = future.result()
    except Exception:
        stats["error"] += 1
        return
    if not result.found and result.status_code == 429:
        stats["rate_limited"] += 1
        return
    if not result.found and result.status_code not in (404, 200):
        stats["error"] += 1
        return
    if result.found and result.job_count > 0:
        dom = domain_key(target.website)
        confirmed = bool(result.board_name) and name_similarity(target.name, result.board_name) >= 0.85
        confirmed = confirmed or (slug == dom and len(slug) >= MIN_DOMAIN)
        status = "verified" if confirmed else "unverified"
        stats[f"found_{status}"] += 1
        log(f"  FOUND {provider}/{slug} for {target.name}: {result.job_count} open jobs [{status}]")
    elif result.found:
        status = "empty"
        stats["empty"] += 1
    else:
        status = "not_found"
        stats["not_found"] += 1
    from pymongo.errors import DuplicateKeyError

    from app.mongo import ids

    new_id = ids.next_id(_mdb(), "ats_boards")
    try:
        _mdb()["ats_boards"].insert_one({
            "_id": new_id, "id": new_id, "provider": provider, "slug": slug, "company_name": target.name,
            "board_name": result.board_name, "status": status, "verify_reason": "target list: " + (
                "board name or website domain matches" if status == "verified" else "check by hand"),
            "discovered_via": "target_list", "enabled": status == "verified",
            "open_jobs": result.job_count if result.found else None, "discovered_at": now, "last_checked_at": now,
            "last_synced_at": None, "etag": None, "etag_at": None, "seen_ids": None, "url_pattern": None})
    except DuplicateKeyError:  # already in the registry (found by another tool meanwhile)
        pass


def discover(db, workers: int = 6, skip: tuple[str, ...] = (), log=print) -> Counter:
    """For targets without any board, try likely slugs on Greenhouse, Lever and Ashby (1 request each)."""
    settings = get_settings()
    mdb = _mdb()
    known = {slug_key(b["provider"], b["slug"]) for b in mdb["ats_boards"].find({}, {"provider": 1, "slug": 1})}
    targets = [Doc(t, mdb["target_companies"]) for t in mdb["target_companies"].find({"ats_match": "none"})]

    tasks: list[tuple[Doc, str, str]] = []
    queued: set[tuple[str, str]] = set()
    for t in targets:
        dom = domain_key(t.website)
        candidates = slug_candidates(t.name, max_candidates=2)
        if dom and dom not in candidates:
            candidates.append(dom)
        for provider in PROVIDERS:
            if provider in skip:
                continue
            for slug in candidates:
                key = slug_key(provider, slug)
                if key in known or key in queued:
                    continue
                queued.add(key)
                tasks.append((t, provider, slug))
    # Mix providers (gh, lever, ashby, gh, ...) so parallel requests are spread over the three APIs
    order = Counter()
    ranked = []
    for task in tasks:
        ranked.append((order[task[1]], PROVIDERS.index(task[1]), task))
        order[task[1]] += 1
    tasks = [task for _, _, task in sorted(ranked, key=lambda r: (r[0], r[1]))]
    skipped = f", skipping {', '.join(skip)}" if skip else ""
    log(f"Discover: {len(targets)} targets without a board, {len(tasks)} slugs to try ({workers} at a time{skipped})")

    stats: Counter = Counter()
    local = threading.local()
    now = datetime.now(timezone.utc)
    started = time.time()
    finished = False
    pool = ThreadPoolExecutor(max_workers=max(1, workers))
    futures = {pool.submit(_probe, p, s, settings.user_agent, settings.ats_delay_seconds, local): (t, p, s)
               for t, p, s in tasks}
    pending = set(futures)
    done_count = 0
    try:
        while pending:
            done, pending = wait(pending, timeout=30, return_when=FIRST_COMPLETED)
            if not done:
                log(f"  ... still waiting ({done_count}/{len(tasks)} done, {time.time() - started:.0f}s). "
                    "The APIs are slow or rate-limiting; Ctrl+C is safe.")
                continue
            for future in done:
                done_count += 1
                target, provider, slug = futures.pop(future)
                _record(db, stats, target, provider, slug, future, now, log)
                if done_count % 50 == 0:
                    log(f"  {done_count}/{len(tasks)} tried | {dict(stats)} | {time.time() - started:.0f}s")
        finished = True
    except KeyboardInterrupt:
        log("\nStopping ... saving what was found so far (run again to continue)")
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    if stats.get("rate_limited"):
        log(f"  {stats['rate_limited']} requests were rate-limited (HTTP 429): wait 15-30 minutes and run again.")
    if not finished:
        log(f"Discover stopped: {dict(stats)}")
        return stats
    if skip:  # not fully checked yet: the skipped providers are tried on the next run
        log(f"Discover done (without {', '.join(skip)}): {dict(stats)}")
        return stats
    for t in targets:
        t.discover_checked_at = now
    _save_targets(targets)
    log(f"Discover done: {dict(stats)}")
    return stats


def main() -> int:
    parser = argparse.ArgumentParser(description="Load target lists and match them to ATS boards and jobs.")
    parser.add_argument("--discover", action="store_true", help="probe Greenhouse/Lever/Ashby for unmatched targets")
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--skip", action="append", choices=PROVIDERS, default=[],
                        help="leave out a provider, e.g. --skip lever (repeatable)")
    args = parser.parse_args()

    db = None
    load_targets(db)
    refresh_targets(db)
    if args.discover:
        stats = discover(db, workers=args.workers, skip=tuple(args.skip))
        if stats.get("found_verified") or stats.get("found_unverified"):
            refresh_targets(db)
            print("New boards found. Fetch their jobs with: python -m app.ingest.cli greenhouse lever ashby")

    rows = [Doc(t) for t in _mdb()["target_companies"].find()]
    by_type: dict[str, Counter] = {}
    for t in rows:
        c = by_type.setdefault(t.company_type or "Unknown", Counter())
        c["total"] += 1
        c["matched"] += t.ats_match != "none"
        c["jobs_7d"] += (t.jobs_7d or 0) > 0
    print("\nBy company type          total  ATS matched  hiring (7 days)")
    for kind, c in sorted(by_type.items(), key=lambda kv: -kv[1]["total"]):
        print(f"  {kind:<24}{c['total']:>5}{c['matched']:>13}{c['jobs_7d']:>17}")
    top = sorted(rows, key=lambda t: (-(t.jobs_7d or 0), t.name or ""))[:15]
    print("\nMost recent jobs (7 days)")
    for t in top:
        if t.jobs_7d:
            print(f"  {t.name:<28} {t.priority or '':<3} {t.ats_provider or '-':<11} {t.jobs_7d:>4}  {t.top_titles or ''}"[:150])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
