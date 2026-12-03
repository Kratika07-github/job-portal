"""
Move history out of a full cluster (3 Dec: cluster 1 reached its 512 MB quota and every write failed).

History collections (app/mongo/router.py HISTORY: job_events, audit_log, sync_runs, agent_runs, ...) are read from every
cluster, so their documents may sit in any of them. Once history goes to cluster 2, the history written to cluster 1
before the switch still uses cluster 1's quota, which live data (jobs, job_intel, job_assessments) needs. This copies it
to the active history cluster and deletes it from cluster 1. Reads see the same documents before and after.

    python -m app.mongo.move_history                    # dry run: what is in cluster 1, nothing changes
    python -m app.mongo.move_history --apply            # move every history collection
    python -m app.mongo.move_history --apply --only job_events
    python -m app.mongo.move_history --collection job_assessments            # dry run (3 Dec: to the last cluster)
    python -m app.mongo.move_history --collection job_assessments --apply

--collection moves a collection that is moving to the last cluster (router.MOVING: job_assessments). There the copy
already in the last cluster is the newer one (Agent 3 writes there), so the cluster 1 copy is deleted either way.
The storage guard (app/mongo/guard.py) runs the history move by itself when cluster 1 passes 75%.

A collection left empty in cluster 1 is dropped and its indexes made again, empty (3 Dec: job_events in cluster 1 held
8 documents and 26 MB of indexes, because MongoDB does not shrink an index when documents are deleted). Only when
cluster 1 does not take its writes: history while it goes to another cluster, router.MOVING always.

Safe to stop and run again: a batch is copied first and deleted from cluster 1 only once the same document is in the
target. A document whose _id already sits in the target with other content is left in cluster 1 (reported "kept").
Stops before the target goes over --max-pct (default 90) of MONGO_CLUSTER_LIMIT_MB.
"""

from __future__ import annotations

import argparse

from app.mongo import client, router
from app.mongo.indexes import ensure_indexes

BATCH = 1000
MAX_PCT = 90.0


def _mb(n) -> float:
    return round(float(n or 0) / 1_048_576, 1)


def plan(dbs, names=None) -> list[dict]:
    """History collections (or `names`) with documents in cluster 1: [{collection, docs, mb}], biggest first."""
    src = dbs[0]
    out = []
    for name in sorted(names or router.HISTORY):
        n = src[name].estimated_document_count()
        if not n:
            continue
        try:
            st = src.command("collStats", name)
            mb = _mb(float(st.get("size", 0)) + float(st.get("totalIndexSize", 0)))
        except Exception:
            mb = None
        out.append({"collection": name, "docs": n, "mb": mb})
    return sorted(out, key=lambda r: -(r["mb"] or 0))


def move_collection(dbs, name: str, target: int, batch: int = BATCH, max_pct: float = MAX_PCT,
                    usage=None, log=print, target_wins: bool = False, max_docs: int = 0) -> dict:
    """target_wins: a document already in the target is the newer copy, so the source copy goes (router.MOVING).
    max_docs: stop after about this many (0 = all; the storage guard moves in steps)."""
    usage = usage or router.usage_pct
    src, dst = dbs[0][name], dbs[target][name]
    from pymongo.errors import BulkWriteError

    moved = kept = 0
    last = None
    stopped = None
    while True:
        flt = {"_id": {"$gt": last}} if last is not None else {}
        docs = list(src.find(flt).sort("_id", 1).limit(batch))
        if not docs:
            break
        pct = usage(dbs[target])
        if pct >= max_pct:
            stopped = f"cluster {target + 1} at {pct:.0f}% (limit {max_pct:.0f}%)"
            break
        last = docs[-1]["_id"]
        try:
            dst.insert_many(docs, ordered=False)
        except BulkWriteError as exc:
            other = [e for e in exc.details.get("writeErrors", []) if e.get("code") != 11000]
            if other:
                raise
        ids = [d["_id"] for d in docs]
        there = {d["_id"]: d for d in dst.find({"_id": {"$in": ids}})}
        same = [d["_id"] for d in docs if (d["_id"] in there if target_wins else there.get(d["_id"]) == d)]
        if same:
            src.delete_many({"_id": {"$in": same}})
        moved += len(same)
        kept += len(docs) - len(same)
        if max_docs and moved + kept >= max_docs:
            break
    log(f"  {name}: moved {moved:,}" + (f", kept {kept:,} (same _id, other content)" if kept else "")
        + (f"; stopped: {stopped}" if stopped else ""))
    return {"moved": moved, "kept": kept, "stopped": stopped}


def reclaim(dbs, name: str, log=print) -> bool:
    """Drop `name` in cluster 1 if it is empty and nothing writes there now, then make its indexes again (empty).
    Frees the index space MongoDB keeps after deletes."""
    src = dbs[0]
    if len(dbs) < 2 or name not in src.list_collection_names():
        return False
    if router.is_history(name):
        state = src["router"].find_one({"_id": "history"}) or {}
        if int(state.get("active", 0)) == 0:  # history is written to cluster 1 now
            return False
    elif name not in router.MOVING:
        return False  # live data stays in cluster 1
    if src[name].count_documents({}, limit=1):
        return False
    src[name].drop()
    ensure_indexes(dbs, log=lambda *_: None)
    log(f"  {name}: empty in cluster 1, dropped (its index space is free again)")
    return True


def history_target(dbs, usage=None) -> int:
    """The cluster after cluster 1 with the most room (cluster 2 when there are two)."""
    usage = usage or router.usage_pct
    return min(range(1, len(dbs)), key=lambda i: usage(dbs[i]))


def move(dbs, only: list[str] | None = None, max_pct: float = MAX_PCT, usage=None, log=print,
         max_docs: int = 0) -> dict:
    """History out of cluster 1. max_docs: at most about this many documents in all (0 = everything)."""
    if len(dbs) < 2:
        log("Only one cluster is configured (MONGODB_URI_OVERFLOW not set): nothing to move to.")
        return {}
    target = history_target(dbs, usage)
    ensure_indexes(dbs, log=lambda *_: None)  # the target's indexes exist before documents arrive
    out = {}
    left = max_docs
    for row in plan(dbs):
        name = row["collection"]
        if only and name not in only:
            continue
        out[name] = move_collection(dbs, name, target, max_pct=max_pct, usage=usage, log=log, max_docs=left)
        out[name]["dropped"] = reclaim(dbs, name, log=log)
        if max_docs:
            left -= out[name]["moved"] + out[name]["kept"]
        if out[name]["stopped"] or (max_docs and left <= 0):
            break
    return out


def move_to_last(dbs, name: str, max_pct: float = MAX_PCT, usage=None, log=print, max_docs: int = 0) -> dict:
    """A router.MOVING collection from cluster 1 to the last cluster (its new home)."""
    if len(dbs) < 2:
        log("Only one cluster is configured: nothing to move.")
        return {}
    ensure_indexes(dbs, log=lambda *_: None)
    out = move_collection(dbs, name, len(dbs) - 1, max_pct=max_pct, usage=usage, log=log, target_wins=True,
                          max_docs=max_docs)
    out["dropped"] = reclaim(dbs, name, log=log)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="move (default: dry run)")
    ap.add_argument("--only", nargs="+", help="these history collections only")
    ap.add_argument("--max-pct", type=float, default=MAX_PCT, help="stop before the target cluster passes this %%")
    ap.add_argument("--collection", choices=sorted(router.MOVING),
                    help="move this collection to the last cluster instead of history")
    a = ap.parse_args(argv)
    if a.collection:
        dbs = client.cluster_dbs()
        print("Usage: " + ", ".join(router.report(dbs)))
        for r in plan(dbs, [a.collection]) or [{"collection": a.collection, "docs": 0, "mb": 0}]:
            print(f"  {r['collection']} in cluster 1: {r['docs']:,} docs, {r['mb'] if r['mb'] is not None else '?'} MB")
        if not a.apply:
            print("Dry run: add --apply to move.")
            return 0
        move_to_last(dbs, a.collection, max_pct=a.max_pct)
        print("Usage now: " + ", ".join(router.report(dbs)))
        return 0
    unknown = sorted(set(a.only or []) - router.HISTORY)
    if unknown:
        print(f"Not history collections (they stay in cluster 1): {', '.join(unknown)}")
        return 2
    dbs = client.cluster_dbs()
    print("Usage: " + ", ".join(router.report(dbs)))
    print("History in cluster 1:")
    for r in plan(dbs):
        if not a.only or r["collection"] in a.only:
            print(f"  {r['collection']:<24} {r['docs']:>9,} docs  {r['mb'] if r['mb'] is not None else '?':>7} MB")
    if not a.apply:
        print("Dry run: add --apply to move.")
        return 0
    move(dbs, only=a.only, max_pct=a.max_pct)
    print("Usage now: " + ", ".join(router.report(dbs)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
