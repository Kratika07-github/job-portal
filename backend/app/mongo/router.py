"""
The switch rule. Live collections: always cluster 1. Side collections (job_texts, job_index, job_assessments): always the
last cluster. History collections: the active cluster. Once the active cluster reaches MONGO_SWITCH_PCT (70), new
history goes to the cluster with the most room that is still under it, which may be an earlier one again (3 Dec:
rotation; the cleanup and the storage guard empty a cluster, so it can take history again). When every cluster is at
or over it, history stays where it is and a warning is logged (app/mongo/guard.py frees room then).
The active index is stored in cluster 1 (`router` collection) so every worker and every restart agrees.
Usage = (dataSize + indexSize) / MONGO_CLUSTER_LIMIT_MB from dbStats: Atlas Free / Flex count the UNCOMPRESSED
size this way (compression on disk does not help). Checked at most every 10 minutes.
"""

import time

from app.config import get_settings

# Append-only collections that may spread over clusters. Everything else is "live" and stays in cluster 1.
HISTORY = {"audit_log", "quality_reports", "job_events", "sync_runs", "skipped_jobs", "ats_company_checks", "demand_trigger_history", "opportunity_outcomes", "forecasts", "demand_tuning", "jobs_archive",
           "archive_runs", "agent_runs", "analysis_reports"}
CHECK_EVERY_SECONDS = 600

# Fixed home in the LAST cluster (cluster 2 when it exists): big, read by id only (30 Nov decision).
# job_texts = one compressed description per live job; cleanup deletes it with the job, so it does not grow.
SIDE = {"job_texts", "job_index"}  # job_index: open / closed dates per job, updated in place (app/ingest/job_index.py)
# Moving to the last cluster (3 Dec): written there, read from the last cluster AND cluster 1 (copies written before
# the move; app/mongo/move_history.py --collection moves them). One copy per document: writers delete the cluster 1
# copy of what they write (app/mongo/assessments.py), so a reader never sees a document twice for long.
MOVING = {"job_assessments"}

_cache = {"at": 0.0, "active": None}


def is_history(collection: str) -> bool:
    return collection in HISTORY


def usage_pct(db) -> float:
    """How full a cluster is, in % of MONGO_CLUSTER_LIMIT_MB."""
    st = db.command("dbStats")
    used = float(st.get("dataSize", 0)) + float(st.get("indexSize", 0))  # how Atlas Free counts the quota
    return 100.0 * used / (get_settings().mongo_cluster_limit_mb * 1_048_576)


def active_index(dbs, usage=None, now=time.time, log=print) -> int:
    """Index of the cluster that takes new history writes (0 = cluster 1)."""
    usage = usage or usage_pct  # looked up at call time (so it can be replaced in tests)
    if _cache["active"] is not None and now() - _cache["at"] < CHECK_EVERY_SECONDS:
        return _cache["active"]
    s = get_settings()
    state = dbs[0]["router"].find_one({"_id": "history"}) or {}
    active = min(int(state.get("active", 0)), len(dbs) - 1)
    pct = usage(dbs[active])
    if pct >= s.mongo_switch_pct and len(dbs) > 1:
        room = sorted((usage(db), i) for i, db in enumerate(dbs) if i != active)
        free = [(p, i) for p, i in room if p < s.mongo_switch_pct]
        if free:
            to_pct, to = free[0]
            log(f"[mongo] cluster {active + 1} at {pct:.0f}% (>= {s.mongo_switch_pct:.0f}%): history now goes to "
                f"cluster {to + 1} ({to_pct:.0f}%)")
            active = to
            dbs[0]["router"].update_one({"_id": "history"}, {"$set": {"active": active}}, upsert=True)
        else:
            log(f"[mongo] WARNING: every cluster at {s.mongo_switch_pct:.0f}% or more (cluster {active + 1} at "
                f"{pct:.0f}%): the storage guard frees room")
    _cache.update(at=now(), active=active)
    return active


def collection_for_write(collection: str, dbs=None):
    """Where to insert into `collection` now."""
    if dbs is None:
        from app.mongo.client import cluster_dbs
        dbs = cluster_dbs()
    if collection in SIDE or collection in MOVING:
        return dbs[-1][collection]
    if not is_history(collection):
        return dbs[0][collection]
    return dbs[active_index(dbs)][collection]


def collections_for_read(collection: str, dbs=None) -> list:
    """Every place `collection` may have documents (history: all clusters, newest cluster last)."""
    if dbs is None:
        from app.mongo.client import cluster_dbs
        dbs = cluster_dbs()
    if collection in SIDE:
        return [dbs[-1][collection]]
    if collection in MOVING:  # the new home first
        return [dbs[-1][collection]] + ([dbs[0][collection]] if len(dbs) > 1 else [])
    return [db[collection] for db in dbs] if is_history(collection) else [dbs[0][collection]]


def report(dbs=None, usage=None) -> list[str]:
    """'cluster 1: 64%' lines for logs / the admin page."""
    if dbs is None:
        from app.mongo.client import cluster_dbs
        dbs = cluster_dbs()
    usage = usage or usage_pct
    return [f"cluster {i}: {usage(db):.0f}%" for i, db in enumerate(dbs, 1)]


def reset_cache() -> None:
    _cache.update(at=0.0, active=None)
