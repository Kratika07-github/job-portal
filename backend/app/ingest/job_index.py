"""
Job index: when a job opened and when it left its board (time-to-fill), kept after the 4-day cleanup.

The cleanup deletes a job a few days after its posting date (the job itself goes to S3), so the `jobs` collection
never shows when a job really closed. This small collection keeps, per job, only ids and dates:

    _id            "<source>:<source_job_id>"   (source_job_id = "<board slug>:<id on the board>")
    source, board, sid, job_id, company, is_tech + role_family (filled from Agent 2 after K1)
    posted_at, first_seen_at        from the job
    last_listed_at                  last fetch that still found the job on its board
    status         "open" | "closed"
    closed_at      first fetch that did NOT find it any more (the board itself answered fine)
    open_days      closed_at - (posted_at or first_seen_at), in days

Only sources that list EVERY open job of a board in one answer can tell that a job is gone (FULL_LIST below).
Sources that stop at the newest jobs (Workday, SmartRecruiters, Phenom, job boards ...) are not indexed: their
closing day cannot be known, and their first-seen day is in the S3 archive anyway. Details (title, skills, ...)
are in the S3 archive too, joined on source + source_job_id.

Safety: a board that answered with no jobs, or where 80%+ of the open indexed jobs (5 or more) vanished at once,
closes nothing that run (a site problem looks like that). A failed board is not looked at.

Every closing writes a `job.expired` event (job_events, kept EVENTS_KEEP_DAYS). Index rows are kept
JOB_INDEX_KEEP_DAYS (90) after their last listing. The collection lives in the last cluster (router SIDE).

    python -m app.ingest.job_index stats
    python -m app.ingest.job_index backfill          # index the stored jobs of the FULL_LIST sources (once)
    python -m app.ingest.job_index closed --days 7   # recent closings (time-to-fill)
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone

COLLECTION = "job_index"
FULL_LIST = ("greenhouse", "lever", "ashby",  # Greenhouse / Lever / Ashby API: the whole board in one answer
             "recruitee", "workable_board", "gem", "haley", "personio", "teamtailor", "breezy")  # feeds (FEEDS)
EVENT_TYPE = "job.expired"
DROP_SHARE = 0.8  # this share (or more) of a board's open jobs gone at once = a site problem, close nothing
DROP_MIN = 5
BATCH = 1000


def _col(dbs=None):
    from app.mongo import router

    return router.collection_for_write(COLLECTION, dbs)


def _jobs():
    from app.mongo.client import cluster_dbs

    return cluster_dbs()[0]["jobs"]


def _chunks(items: list, size: int = BATCH):
    for i in range(0, len(items), size):
        yield items[i:i + size]


def key(source: str, sid: str) -> str:
    return f"{source}:{sid}"


def board_of(sid: str) -> str:
    return sid.split(":", 1)[0]


def _aware(value: datetime | None) -> datetime | None:
    if isinstance(value, datetime) and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _doc(source: str, j: dict, now: datetime) -> dict:
    sid = j["source_job_id"]
    return {"_id": key(source, sid), "source": source, "board": board_of(sid), "sid": sid, "job_id": j.get("_id"),
            "company": (j.get("company") or "")[:120] or None, "is_tech": None, "role_family": None,
            "posted_at": j.get("posted_at"), "first_seen_at": j.get("first_seen_at") or now,
            "last_listed_at": now, "status": "open", "closed_at": None, "open_days": None,
            "archived_at": None}


def add_jobs(source: str, sids: list[str], now: datetime) -> int:
    """Index these stored jobs (new ones only: a job already indexed keeps its first dates). Returns how many."""
    from app.mongo import radar

    if source not in FULL_LIST or not sids:
        return 0
    col, added = _col(), 0
    proj = {"source_job_id": 1, "company": 1, "posted_at": 1, "first_seen_at": 1}
    for chunk in _chunks(list(dict.fromkeys(sids))):
        have = {d["_id"] for d in col.find({"_id": {"$in": [key(source, s) for s in chunk]}}, {"_id": 1})}
        missing = [s for s in chunk if key(source, s) not in have]
        if not missing:
            continue
        docs = [_doc(source, j, now) for j in _jobs().find({"source": source, "source_job_id": {"$in": missing}}, proj)]
        if docs:
            added += radar.insert_new(col, docs)  # one written meanwhile (same _id) is skipped
    return added


def update_listings(source: str, listings: dict[str, set[str]], unchanged: list[str], now: datetime,
                    run_id: int | None = None, log=print) -> dict:
    """
    After a fetch of a FULL_LIST source. listings = board slug -> every job id the board listed this run
    (the id on the board, without the slug); unchanged = boards that answered "not modified" (all still listed).
    Open index rows of those boards that are listed get last_listed_at = now; the others are closed.
    """
    from pymongo import UpdateOne

    out = {"still_listed": 0, "closed": 0, "boards_skipped": 0, "events": 0}
    if source not in FULL_LIST:
        return out
    col = _col()
    for chunk in _chunks(list(unchanged)):
        out["still_listed"] += col.update_many({"source": source, "board": {"$in": chunk}, "status": "open"},
                                               {"$set": {"last_listed_at": now}}).modified_count
    boards = list(listings)
    open_rows: dict[str, list[dict]] = {}
    for chunk in _chunks(boards):
        for row in col.find({"source": source, "board": {"$in": chunk}, "status": "open"},
                            {"sid": 1, "board": 1, "job_id": 1, "company": 1, "posted_at": 1, "first_seen_at": 1,
                             "last_listed_at": 1}):
            open_rows.setdefault(row["board"], []).append(row)
    listed_keys: list[str] = []
    closing: list[dict] = []
    for slug, rows in open_rows.items():
        ids = listings.get(slug) or set()
        present = [r for r in rows if r["sid"].split(":", 1)[-1] in ids]
        gone = [r for r in rows if r["sid"].split(":", 1)[-1] not in ids]
        listed_keys += [r["_id"] for r in present]
        if not gone:
            continue
        if not ids or (len(gone) >= DROP_MIN and len(gone) >= DROP_SHARE * len(rows)):
            out["boards_skipped"] += 1
            log(f"[job-index] {source}/{slug}: {len(gone)} of {len(rows)} open jobs missing at once"
                f"{' (empty answer)' if not ids else ''}: nothing closed this run")
            continue
        closing += gone
    for chunk in _chunks(listed_keys):
        out["still_listed"] += col.update_many({"_id": {"$in": chunk}}, {"$set": {"last_listed_at": now}}).modified_count
    ops, events = [], []
    for r in closing:
        start = _aware(r.get("posted_at")) or _aware(r.get("first_seen_at")) or now
        open_days = round(max(0.0, (now - start).total_seconds() / 86400), 1)
        ops.append(UpdateOne({"_id": r["_id"], "status": "open"},
                             {"$set": {"status": "closed", "closed_at": now, "open_days": open_days}}))
        events.append({
            "event_type": EVENT_TYPE, "source": source, "source_job_id": r["sid"], "job_id": r.get("job_id"),
            "company": r.get("company"),
            "payload": {"board": r.get("board"), "posted_at": _iso(r.get("posted_at")),
                        "first_seen_at": _iso(r.get("first_seen_at")), "last_listed_at": _iso(r.get("last_listed_at")),
                        "closed_at": now.isoformat(), "open_days": open_days},
            "run_id": run_id, "idempotency_key": f"{EVENT_TYPE}:{source}:{r['sid']}"[:300],
        })
    for chunk in _chunks(ops):
        res = col.bulk_write(chunk, ordered=False)
        out["closed"] += getattr(res, "modified_count", len(chunk))
    if events:
        from app.mongo import radar

        out["events"] = radar.write_events(events, log=log)
    ids = [r["job_id"] for r in closing if r.get("job_id") is not None]
    if ids:  # Agent 2 lifecycle: expired (never "filled": the board just stopped listing it)
        try:
            from app.intel.lifecycle import mark_expired

            out["expired_state"] = mark_expired(ids)
        except Exception as exc:
            log(f"[job-index] lifecycle not updated: {exc}")
    return out


def _iso(value) -> str | None:
    value = _aware(value)
    return value.isoformat() if isinstance(value, datetime) else None


def after_fetch(source: str, new_sids: list[str], listings: dict[str, set[str]], unchanged: list[str],
                now: datetime, run_id: int | None = None, log=print) -> dict | None:
    """Called by the fetch for a FULL_LIST source: index the jobs stored this run, then read the listings."""
    from app.config import get_settings

    if source not in FULL_LIST or not get_settings().job_index_enabled:
        return None
    added = add_jobs(source, new_sids, now)
    out = update_listings(source, listings, unchanged, now, run_id=run_id, log=log)
    out["added"] = added
    if out["closed"] or out["boards_skipped"]:
        log(f"[job-index] {source}: {added} added, {out['still_listed']} still listed, {out['closed']} closed"
            + (f", {out['boards_skipped']} boards skipped (sudden drop)" if out["boards_skipped"] else ""))
    return out


def fill_tech(now: datetime | None = None, limit: int = 20000) -> int:
    """is_tech + role_family (skill area) from Agent 2 (job_intel) on index rows of the last 7 days that do not have
    them yet. Run after K1. role_family lets Agent 5 give time-to-fill per skill area."""
    from pymongo import UpdateOne

    from app.mongo.client import cluster_dbs

    col = _col()
    since = (now or datetime.now(timezone.utc)) - timedelta(days=7)
    rows = list(col.find({"is_tech": None, "job_id": {"$ne": None}, "first_seen_at": {"$gte": since}},
                         {"job_id": 1}).limit(limit))
    if not rows:
        return 0
    by_job = {r["job_id"]: r["_id"] for r in rows}
    ops = []
    for chunk in _chunks(list(by_job)):
        for d in cluster_dbs()[0]["job_intel"].find({"_id": {"$in": chunk}}, {"is_tech": 1, "role_family": 1}):
            if d.get("is_tech") is not None:
                ops.append(UpdateOne({"_id": by_job[d["_id"]]}, {"$set": {"is_tech": bool(d["is_tech"]),
                                                                          "role_family": d.get("role_family")}}))
    done = 0
    for chunk in _chunks(ops):
        res = col.bulk_write(chunk, ordered=False)
        done += getattr(res, "modified_count", len(chunk))
    return done


def prune(keep_days: int, now: datetime) -> int:
    """Delete rows not listed for keep_days (closed or not: a source that is no longer fetched)."""
    if keep_days <= 0:
        return 0
    return _col().delete_many({"last_listed_at": {"$lt": now - timedelta(days=keep_days)}}).deleted_count


def backfill(now: datetime | None = None, log=print) -> int:
    """Index every stored job of the FULL_LIST sources (first run; later runs add new jobs themselves)."""
    now = now or datetime.now(timezone.utc)
    total = 0
    for source in FULL_LIST:
        sids = [d["source_job_id"] for d in _jobs().find({"source": source}, {"source_job_id": 1})
                if d.get("source_job_id")]
        n = add_jobs(source, sids, now)
        total += n
        if sids:
            log(f"[job-index] {source}: {n} of {len(sids)} stored jobs indexed")
    return total


def closed_between(start: datetime, end: datetime, tech: bool | None = None) -> list[dict]:
    """Closed rows in [start, end) (for Agent 4 / Agent 5): ids, company, dates, open_days."""
    flt: dict = {"status": "closed", "closed_at": {"$gte": start, "$lt": end}}
    if tech is not None:
        flt["is_tech"] = tech
    return list(_col().find(flt))


def stats() -> dict:
    col = _col()
    by = {(r["_id"]["s"], r["_id"]["st"]): r["n"] for r in col.aggregate(
        [{"$group": {"_id": {"s": "$source", "st": "$status"}, "n": {"$sum": 1}}}])}
    days = [r["open_days"] for r in col.find({"status": "closed", "open_days": {"$ne": None}}, {"open_days": 1})]
    days.sort()
    median = days[len(days) // 2] if days else None
    return {"rows": sum(by.values()), "by_source_status": {f"{s} {st}": n for (s, st), n in sorted(by.items())},
            "closed": len(days), "median_open_days": median}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Job index: open / closed dates (time-to-fill)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("stats")
    sub.add_parser("backfill")
    c = sub.add_parser("closed")
    c.add_argument("--days", type=int, default=7)
    c.add_argument("--tech", action="store_true")
    args = parser.parse_args(argv)
    if args.cmd == "stats":
        for k, v in stats().items():
            print(f"{k}: {v}")
    elif args.cmd == "backfill":
        print(f"indexed: {backfill()}")
    else:
        end = datetime.now(timezone.utc)
        rows = closed_between(end - timedelta(days=args.days), end, tech=True if args.tech else None)
        print(f"{len(rows)} jobs closed in the last {args.days} days")
        for r in sorted(rows, key=lambda r: r["closed_at"], reverse=True)[:30]:
            print(f"  {r['closed_at']:%d %b %H:%M}  {r['source']:<12} {(r.get('company') or '')[:30]:<30} "
                  f"open {r.get('open_days')} days")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
