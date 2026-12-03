"""
job_assessments (Agent 3's India labels) in the last cluster (3 Dec, storage plan step 3).

New and changed assessments are written to the last cluster (router.MOVING); documents written before the move stay
in cluster 1 until `python -m app.mongo.move_history --collection job_assessments --apply` moves them. Every reader
goes through this module, so it sees both clusters. One copy per job: writing to the last cluster deletes the same
ids from cluster 1 (save()), so counts are not doubled. A document in both (a crash between the two writes) counts
twice in count() / counts() for that moment only; by_ids() / find_one() return the last cluster's copy.

    write_collection()                 where to write (bulk_write / replace)
    after_write(ids)                   delete cluster 1 copies of these ids
    find_one(job_id) / by_ids(ids, projection) / ids_where(filter)
    count(filter) / counts(field, match) / newest(filter, projection, sort_field, limit)
    delete_ids(ids)
"""

from __future__ import annotations

from app.mongo import router

COLLECTION = "job_assessments"


def _cols() -> list:
    return router.collections_for_read(COLLECTION)


def write_collection():
    return router.collection_for_write(COLLECTION)


def after_write(ids) -> int:
    """Delete cluster 1 copies of ids just written to the last cluster (nothing to do with one cluster)."""
    cols = _cols()
    if len(cols) < 2 or not ids:
        return 0
    ids = list(ids)
    return sum(cols[-1].delete_many({"_id": {"$in": ids[i:i + 1000]}}).deleted_count
               for i in range(0, len(ids), 1000))


def find_one(job_id, projection=None) -> dict | None:
    for col in _cols():
        doc = col.find_one({"_id": job_id}, projection)
        if doc is not None:
            return doc
    return None


def by_ids(ids, projection=None) -> dict:
    """{_id: doc}; the last cluster's copy wins."""
    ids = list(ids)
    out: dict = {}
    for col in reversed(_cols()):  # cluster 1 first, the last cluster overwrites
        for i in range(0, len(ids), 1000):
            for d in col.find({"_id": {"$in": ids[i:i + 1000]}}, projection):
                out[d["_id"]] = d
    return out


def ids_where(flt: dict) -> list:
    seen: set = set()
    out = []
    for col in _cols():
        for d in col.find(flt, {"_id": 1}):
            if d["_id"] not in seen:
                seen.add(d["_id"])
                out.append(d["_id"])
    return out


def count(flt: dict | None = None) -> int:
    return sum(col.count_documents(flt or {}) for col in _cols())


def counts(field: str, match: dict | None = None) -> dict:
    """{value: n} of one field over both clusters."""
    out: dict = {}
    for col in _cols():
        for r in col.aggregate([{"$match": match or {}}, {"$group": {"_id": f"${field}", "n": {"$sum": 1}}}]):
            out[r["_id"]] = out.get(r["_id"], 0) + r["n"]
    return out


def newest(flt: dict | None = None, projection=None, sort_field: str = "assessed_at", limit: int = 0) -> list:
    """Documents sorted by sort_field (newest first) over both clusters; limit 0 = all."""
    rows: list = []
    for col in _cols():
        cur = col.find(flt or {}, projection).sort(sort_field, -1)
        rows += list(cur.limit(limit) if limit else cur)
    from datetime import datetime, timezone

    def key(d):
        v = d.get(sort_field)
        if isinstance(v, datetime) and v.tzinfo is None:
            v = v.replace(tzinfo=timezone.utc)
        return (v is not None, v if v is not None else 0)

    rows.sort(key=key, reverse=True)
    return rows[:limit] if limit else rows


def delete_ids(ids) -> int:
    ids = list(ids)
    return sum(col.delete_many({"_id": {"$in": ids[i:i + 1000]}}).deleted_count
               for col in _cols() for i in range(0, len(ids), 1000))
