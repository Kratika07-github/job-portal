"""
One-time / safe-to-repeat setup of the MongoDB data after the copy from Postgres:
- indexes (app/mongo/indexes.py)
- jobs.board_slug (part of source_job_id before ":"), used to mark the jobs of unchanged ATS boards
- jobs.desc_hash (hash of the description words), used to see job.changed without reading every description
- jobs.search_key (title + tags without spaces / hyphens), used by the Jobs page search
Only jobs missing a field are touched, so running it again is quick.

  python -m app.mongo.setup            # from backend/
  python -m app.mongo.setup --add-source NAME "Display name" BASE_URL [--off]
        # a new source for a new connector (was an alembic migration on Postgres); --off = added switched off
"""

from __future__ import annotations

from app.mongo import codec, router
from app.mongo import client  # client.cluster_dbs() looked up at call time (tests patch it)
from app.mongo.indexes import ensure_indexes

BATCH = 1000


def backfill(dbs, log=print) -> dict[str, int]:
    from pymongo import UpdateOne

    from app.ingest.events import text_hash
    from app.mongo.radar import board_slug

    jobs = dbs[0]["jobs"]
    texts = router.collections_for_read("job_texts", dbs=dbs)
    done = {"board_slug": 0, "desc_hash": 0, "search_key": 0}

    ops = [UpdateOne({"_id": d["_id"]}, {"$set": {"board_slug": board_slug(d.get("source_job_id"))}})
           for d in jobs.find({"board_slug": {"$exists": False}}, {"source_job_id": 1})]
    for i in range(0, len(ops), BATCH):
        jobs.bulk_write(ops[i:i + BATCH], ordered=False)
    done["board_slug"] = len(ops)

    from app.mongo.web import search_key

    ops = [UpdateOne({"_id": d["_id"]}, {"$set": {"search_key": search_key(d.get("title"), d.get("tags"))}})
           for d in jobs.find({"search_key": {"$exists": False}}, {"title": 1, "tags": 1})]
    for i in range(0, len(ops), BATCH):
        jobs.bulk_write(ops[i:i + BATCH], ordered=False)
    done["search_key"] = len(ops)

    missing = [d["_id"] for d in jobs.find({"desc_hash": {"$exists": False}}, {"_id": 1})]
    for i in range(0, len(missing), BATCH):
        chunk = missing[i:i + BATCH]
        hashes = {cid: None for cid in chunk}
        for col in texts:
            for t in col.find({"_id": {"$in": chunk}}):
                hashes[t["_id"]] = text_hash(codec.unpack_text(t.get("z")))
        jobs.bulk_write([UpdateOne({"_id": k}, {"$set": {"desc_hash": v}}) for k, v in hashes.items()], ordered=False)
        done["desc_hash"] += len(chunk)
    log(f"[mongo] backfill: board_slug on {done['board_slug']:,} jobs, desc_hash on {done['desc_hash']:,} jobs, "
        f"search_key on {done['search_key']:,} jobs")
    return done


SOURCE_DEFAULTS = {"access_method": "public_api", "enabled": True, "status": "never_run", "last_sync_at": None,
                   "last_job_count": None, "last_error": None, "failure_count": 0, "priority": "normal",
                   "access_status": "approved"}


def add_source(name: str, display_name: str, base_url: str, enabled: bool = True, dbs=None) -> dict | None:
    """Insert a source document like the old Postgres row (numeric id from the counter). None if it exists."""
    from app.mongo import ids

    db = (dbs or client.cluster_dbs())[0]
    if db["sources"].find_one({"name": name}, {"_id": 1}):
        return None
    new_id = ids.next_id(db, "sources")
    doc = {"_id": new_id, "id": new_id, "name": name, "display_name": display_name, "base_url": base_url,
           **SOURCE_DEFAULTS, "enabled": enabled}
    db["sources"].insert_one(doc)
    return doc


def main() -> int:
    import sys

    args = sys.argv[1:]
    if args and args[0] == "--add-source":
        if len(args) < 4:
            sys.exit('usage: python -m app.mongo.setup --add-source NAME "Display name" BASE_URL [--off]')
        doc = add_source(args[1], args[2], args[3], enabled="--off" not in args)
        print(f"Source {args[1]}: " + (f"added (id {doc['id']}, {'on' if doc['enabled'] else 'off'})" if doc
                                       else "already there, nothing changed"))
        return 0
    dbs = client.cluster_dbs()
    ensure_indexes(dbs)
    backfill(dbs)
    print("Usage: " + ", ".join(router.report(dbs)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
