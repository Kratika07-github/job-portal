"""
Agent 1 (Market Radar) storage on MongoDB: sources, fetch runs, ATS boards, jobs (+ descriptions in job_texts),
skipped jobs, events, cleanup. Same behaviour as the Postgres version it replaces (service.py, events.py,
cleanup.py, scheduler.py), written with bulk operations so a fetch stays fast:
- jobs are matched on (source, source_job_id); new ones get numeric ids from the counters (ids.py)
- every job keeps desc_hash (text_hash of its description, for job.changed), board_slug (the part of
  source_job_id before ":", so "board unchanged" marks its jobs as still open with one update) and search_key
  (title + tags without spaces / hyphens, for the Jobs page search: web.py)
- descriptions are written compressed to job_texts (cluster 2); a job deleted by the cleanup takes its
  description, job_intel and job_assessments with it (Postgres did this with ON DELETE CASCADE)
"""

from __future__ import annotations

import heapq
from datetime import datetime, timedelta, timezone

from app.mongo import codec, ids, router
from app.mongo.docs import Doc, save, wrap

BATCH = 1000
DUPLICATE_KEY = 11000


def _dbs():
    from app.mongo.client import cluster_dbs

    return cluster_dbs()


def _main():
    return _dbs()[0]


def _chunks(items: list, size: int = BATCH):
    for i in range(0, len(items), size):
        yield items[i:i + size]


def board_slug(source_job_id: str | None) -> str:
    return (source_job_id or "").partition(":")[0]


# ---------------------------------------------------------------- sources and fetch runs

def get_source(name: str) -> Doc | None:
    col = _main()["sources"]
    d = col.find_one({"name": name})
    return Doc(d, col) if d else None


def enabled_source_names() -> list[str]:
    """Enabled and approved sources, in id order (like the Postgres query)."""
    cur = _main()["sources"].find({"enabled": True, "access_status": "approved"}, {"name": 1}).sort("id", 1)
    return [d["name"] for d in cur]


def source_access() -> dict[str, str | None]:
    return {d["name"]: d.get("access_status") for d in _main()["sources"].find({}, {"name": 1, "access_status": 1})}


def start_run(name: str, now: datetime) -> Doc:
    col = router.collection_for_write("sync_runs")
    rid = ids.next_id(_main(), "sync_runs")
    data = {"_id": rid, "id": rid, "source": name, "status": "running", "started_at": now, "finished_at": None,
            "jobs_fetched": 0, "jobs_new": 0, "jobs_updated": 0, "raw_file": None, "error": None}
    col.insert_one(dict(data))
    return Doc(data, col)


def recent_runs(source: str, limit: int) -> list[dict]:
    """The newest `limit` runs of a source, newest first, from every cluster."""
    found = []
    for col in router.collections_for_read("sync_runs"):
        found.extend(col.find({"source": source}, {"started_at": 1, "status": 1}).sort("started_at", -1).limit(limit))
    return heapq.nlargest(limit, found, key=lambda d: d["started_at"])


def mark_interrupted(stuck_after: timedelta, now: datetime) -> int:
    """Runs 'running' for longer than stuck_after -> failed; sources 'running' with no young run -> failed."""
    old = now - stuck_after
    n, busy = 0, set()
    for col in router.collections_for_read("sync_runs"):
        res = col.update_many({"status": "running", "started_at": {"$lt": old}},
                              {"$set": {"status": "failed", "finished_at": now,
                                        "error": "interrupted (backend restarted)"}})
        n += res.modified_count
        busy |= {d["source"] for d in col.find({"status": "running", "started_at": {"$gte": old}}, {"source": 1})}
    _main()["sources"].update_many({"status": "running", "name": {"$nin": sorted(busy)}},
                                   {"$set": {"status": "failed", "last_error": "interrupted (backend restarted)"}})
    return n


# ---------------------------------------------------------------- ATS boards

def due_boards(provider: str, max_boards: int = 0) -> list[Doc]:
    """Verified, enabled boards, least recently fetched first (never fetched = first), then by id."""
    col = _main()["ats_boards"]
    cur = col.find({"provider": provider, "status": "verified", "enabled": True}).sort([("last_synced_at", 1), ("id", 1)])
    if max_boards > 0:
        cur = cur.limit(max_boards)
    return wrap(cur, col)


def save_boards(boards: list[Doc]) -> int:
    from pymongo import UpdateOne

    ops = [UpdateOne({"_id": b["_id"]}, {"$set": {k: b[k] for k in b._dirty}}) for b in boards if b._dirty]
    for chunk in _chunks(ops):
        boards[0]._col.bulk_write(chunk, ordered=False)
    for b in boards:
        b._dirty.clear()
    return len(ops)


def target_slugs(provider: str) -> set[str]:
    cur = _main()["target_companies"].find({"ats_provider": provider, "ats_slug": {"$ne": None}}, {"ats_slug": 1})
    return {d["ats_slug"].lower() for d in cur if d.get("ats_slug")}


def known_ids(provider: str) -> dict[str, set[str]]:
    """slug -> IDs already stored (jobs) or left out by the English-only filter (skipped_jobs)."""
    known: dict[str, set[str]] = {}

    def add(sid):
        slug, _, key = (sid or "").partition(":")
        if key:
            known.setdefault(slug, set()).add(key)

    for d in _main()["jobs"].find({"source": provider}, {"source_job_id": 1, "_id": 0}):
        add(d.get("source_job_id"))
    for col in router.collections_for_read("skipped_jobs"):
        for d in col.find({"source": provider}, {"source_job_id": 1, "_id": 0}):
            add(d.get("source_job_id"))
    return known


def recent_job_ids(source: str, since: datetime) -> set[str]:
    cur = _main()["jobs"].find({"source": source, "last_seen_at": {"$gte": since}}, {"source_job_id": 1, "_id": 0})
    return {d["source_job_id"] for d in cur}


# ---------------------------------------------------------------- jobs

def snapshot(source: str, sids: list[str]) -> dict[str, dict]:
    """source_job_id -> {"_id": job id, tracked field: comparable value} for the jobs already stored."""
    from app.ingest import events

    jobs, out, need_hash = _main()["jobs"], {}, []
    fields = [f for f in events.TRACKED if f != "description"]
    proj = {f: 1 for f in fields} | {"source_job_id": 1, "desc_hash": 1}
    for chunk in _chunks(sids):
        for d in jobs.find({"source": source, "source_job_id": {"$in": chunk}}, proj):
            snap = {f: events._comparable(f, d.get(f)) for f in fields}
            snap["_id"] = d["_id"]
            if "desc_hash" in d:
                snap["description"] = d["desc_hash"]
            else:
                need_hash.append(d["_id"])
            out[d["source_job_id"]] = snap
    if need_hash:  # copied from Postgres before desc_hash existed: read the description once
        hashes = description_hashes(need_hash)
        for snap in out.values():
            if snap["_id"] in hashes:
                snap["description"] = hashes[snap["_id"]]
            snap.setdefault("description", None)
    return out


def description_hashes(job_ids: list[int]) -> dict[int, str | None]:
    from app.ingest import events

    out = {}
    for col in router.collections_for_read("job_texts"):
        for chunk in _chunks(job_ids):
            for t in col.find({"_id": {"$in": chunk}}):
                out[t["_id"]] = events.text_hash(codec.unpack_text(t.get("z")))
    return out


def upsert_jobs(source: str, rows: list[dict], now: datetime, run_id: int | None = None,
                log=print) -> tuple[int, int, int]:
    """
    Insert new jobs, update stored ones (matched on source + source_job_id), store descriptions in job_texts,
    and write job.discovered / job.changed events. Returns (new, updated, changed). Same rules as Postgres:
    every listed field is overwritten with the new value (also an empty one), first_seen_at only on insert.
    """
    from pymongo import DeleteOne, InsertOne, UpdateOne
    from pymongo.errors import BulkWriteError

    from app.ingest import events
    from app.ingest.apply_email import apply_emails_text
    from app.ingest.countries import country_of
    from app.ingest.job_types import classify as job_type_of
    from app.mongo.web import search_key

    if not rows:
        return 0, 0, 0
    jobs = _main()["jobs"]
    before = snapshot(source, [r["source_job_id"] for r in rows])
    new_rows = [r for r in rows if r["source_job_id"] not in before]
    first = ids.next_id(_main(), "jobs", len(new_rows)) if new_rows else 0
    id_of = {sid: snap["_id"] for sid, snap in before.items()}
    for i, r in enumerate(new_rows):
        id_of[r["source_job_id"]] = first + i

    def fields(r: dict) -> dict:
        desc = r.get("description")
        out = {k: v for k, v in r.items() if k not in ("description", "raw", "source", "source_job_id")}
        out.update(country=country_of(r.get("location_raw"), r.get("countries_allowed")),
                   job_type=job_type_of(r.get("employment_type"), r.get("title"), desc),
                   apply_emails=apply_emails_text(desc, r.get("apply_url")),
                   desc_hash=events.text_hash(desc), board_slug=board_slug(r["source_job_id"]),
                   search_key=search_key(r.get("title"), r.get("tags")), last_seen_at=now)
        return out

    ops = []
    for r in rows:
        sid = r["source_job_id"]
        if sid in before:
            ops.append(UpdateOne({"_id": id_of[sid]}, {"$set": fields(r)}))
        else:
            jid = id_of[sid]
            ops.append(InsertOne({"_id": jid, "id": jid, "source": source, "source_job_id": sid,
                                  "first_seen_at": now, **fields(r)}))
    for chunk in _chunks(ops):
        try:
            jobs.bulk_write(chunk, ordered=False)
        except BulkWriteError as exc:  # another writer stored the same job a moment ago: update it instead
            for err in exc.details.get("writeErrors", []):
                if err.get("code") != DUPLICATE_KEY:
                    raise
                doc = err["op"]
                jobs.update_one({"source": source, "source_job_id": doc["source_job_id"]},
                                {"$set": {k: v for k, v in doc.items() if k not in ("_id", "id", "first_seen_at")}})
                stored = jobs.find_one({"source": source, "source_job_id": doc["source_job_id"]}, {"_id": 1})
                id_of[doc["source_job_id"]] = stored["_id"]
                before[doc["source_job_id"]] = {"_id": stored["_id"]}  # counted as updated, no discovered event

    texts = router.collection_for_write("job_texts")
    text_ops = []
    for r in rows:
        jid, desc = id_of[r["source_job_id"]], r.get("description")
        if desc is None:
            text_ops.append(DeleteOne({"_id": jid}))
        else:
            text_ops.append(UpdateOne({"_id": jid}, {"$set": {"z": codec.pack_text(desc)}}, upsert=True))
    for chunk in _chunks(text_ops):
        texts.bulk_write(chunk, ordered=False)

    new = sum(1 for r in rows if r["source_job_id"] not in before)
    found = [events.discovered(source, r, run_id) for r in rows if r["source_job_id"] not in before]
    edits = []
    for r in rows:
        snap = before.get(r["source_job_id"])
        if snap and len(snap) > 1:
            diff = events.changes(snap, r)
            if diff:
                edits.append(events.changed(source, r, diff, run_id))
    write_events(found + edits, id_of, log=log)
    return new, len(rows) - new, len(edits)


def mark_seen(source: str, sids: list[str], now: datetime) -> None:
    jobs = _main()["jobs"]
    for chunk in _chunks(sids):
        jobs.update_many({"source": source, "source_job_id": {"$in": chunk}}, {"$set": {"last_seen_at": now}})


def mark_boards_seen(source: str, slugs: list[str], now: datetime) -> None:
    """Unchanged boards: every stored job of those boards is still open."""
    jobs = _main()["jobs"]
    for chunk in _chunks(slugs):
        jobs.update_many({"source": source, "board_slug": {"$in": chunk}}, {"$set": {"last_seen_at": now}})


def insert_new(col, docs: list[dict]) -> int:
    """Insert, skipping documents that break a unique index (already written). Returns how many were inserted."""
    from pymongo.errors import BulkWriteError, DuplicateKeyError

    written = 0
    for chunk in _chunks(docs):
        try:
            written += len(col.insert_many(chunk, ordered=False).inserted_ids)
        except BulkWriteError as exc:
            if any(e.get("code") != DUPLICATE_KEY for e in exc.details.get("writeErrors", [])):
                raise
            written += exc.details.get("nInserted", 0)
        except DuplicateKeyError:  # some drivers / test doubles stop at the first duplicate: go one by one
            for d in chunk:
                try:
                    col.insert_one(d)
                    written += 1
                except DuplicateKeyError:
                    pass
    return written


def remember_skipped(rows: list[dict]) -> int:
    """English-only filter: remember the jobs left out (a job already remembered is skipped)."""
    if not rows:
        return 0
    col = router.collection_for_write("skipped_jobs")
    first = ids.next_id(_main(), "skipped_jobs", len(rows))
    return insert_new(col, [{"_id": first + i, "id": first + i, **r} for i, r in enumerate(rows)])


def delete_old_skipped(keep_days: int, now: datetime) -> int:
    cutoff = now - timedelta(days=keep_days)
    return sum(col.delete_many({"created_at": {"$lt": cutoff}}).deleted_count
               for col in router.collections_for_read("skipped_jobs"))


# ---------------------------------------------------------------- events

SCHEMA_VERSION = "1.0"  # job_events schema (bump when a payload changes shape)


def write_events(evts: list[dict], job_ids: dict[str, int] | None = None, log=print) -> int:
    """Insert events; one already written (same idempotency key) is skipped. Never raises."""
    from app.ingest.events import PRODUCER

    if not evts:
        return 0
    try:
        col = router.collection_for_write("job_events")
        now = datetime.now(timezone.utc)
        first = ids.next_id(_main(), "job_events", len(evts))
        docs = [{**e, "_id": first + i, "id": first + i,
                 # plan 7: every event carries a schema version and a correlation id (the fetch run when there is one)
                 "schema_version": e.get("schema_version") or SCHEMA_VERSION,
                 "correlation_id": e.get("correlation_id") or (f"run:{e['run_id']}" if e.get("run_id") else None),
                 "job_id": e["job_id"] if e.get("job_id") is not None else (job_ids or {}).get(e.get("source_job_id") or ""),
                 "producer_version": e.get("producer_version") or PRODUCER, "created_at": now}
                for i, e in enumerate(evts)]
        return insert_new(col, docs)
    except Exception as exc:
        log(f"[events] not written ({len(evts)}): {exc.__class__.__name__}: {str(exc)[:200]}")
        return 0


def delete_old_events(keep_days: int, now: datetime) -> int:
    if keep_days <= 0:
        return 0
    cutoff = now - timedelta(days=keep_days)
    return sum(col.delete_many({"created_at": {"$lt": cutoff}}).deleted_count
               for col in router.collections_for_read("job_events"))


# ---------------------------------------------------------------- cleanup

def _too_old(cutoff: datetime) -> dict:
    """Posted before the cutoff, or no posting date and first seen before it (same rule as Postgres)."""
    return {"$or": [{"posted_at": {"$lt": cutoff}}, {"posted_at": None, "first_seen_at": {"$lt": cutoff}}]}


def count_old_jobs(keep_days: int, now: datetime) -> dict[str, int]:
    cutoff = now - timedelta(days=keep_days)
    rows = _main()["jobs"].aggregate([{"$match": _too_old(cutoff)}, {"$group": {"_id": "$source", "n": {"$sum": 1}}}])
    return {r["_id"]: r["n"] for r in rows}


def delete_old_jobs(keep_days: int, now: datetime) -> int:
    """Delete old jobs with their description, Agent 2 intel and Agent 3 assessment."""
    if keep_days <= 0:
        return 0
    cutoff = now - timedelta(days=keep_days)
    return delete_jobs([d["_id"] for d in _main()["jobs"].find(_too_old(cutoff), {"_id": 1})])


def delete_jobs(ids: list[int]) -> int:
    """Delete these jobs with their description, Agent 2 intel and Agent 3 assessment."""
    main = _main()
    deleted = 0
    now = datetime.now(timezone.utc)
    for chunk in _chunks(list(ids)):
        try:  # lifecycle "archived": the job index row outlives the job (plan 2.4)
            from app.ingest import job_index

            job_index._col().update_many({"job_id": {"$in": chunk}, "archived_at": None}, {"$set": {"archived_at": now}})
        except Exception:
            pass
        deleted += main["jobs"].delete_many({"_id": {"$in": chunk}}).deleted_count
        # copies of a deleted main posting show again until the next dedup picks a new main one
        main["jobs"].update_many({"dup_of": {"$in": chunk}}, {"$unset": {"dup_of": ""}})
        for col in router.collections_for_read("job_texts"):
            col.delete_many({"_id": {"$in": chunk}})
        main["job_intel"].delete_many({"_id": {"$in": chunk}})
        from app.mongo import assessments

        assessments.delete_ids(chunk)
    return deleted
