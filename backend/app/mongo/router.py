"""
The 80% rule. Live collections: always cluster 1. Side collections (job_texts): always the last cluster. History collections: the active cluster, which moves to the
next cluster once its usage reaches MONGO_SWITCH_PCT. The active index is stored in cluster 1 (`router` collection)
so every worker and every restart agrees, and it never moves back.
Usage = (dataSize + indexSize) / MONGO_CLUSTER_LIMIT_MB from dbStats: Atlas Free / Flex count the UNCOMPRESSED
size this way (compression on disk does not help). Checked at most every 10 minutes.
"""

import time

from app.config import get_settings

# Append-only collections that may spread over clusters. Everything else is "live" and stays in cluster 1.
HISTORY = {"audit_log", "quality_reports", "job_events", "sync_runs", "skipped_jobs", "ats_company_checks", "demand_trigger_history", "opportunity_outcomes", "forecasts", "demand_tuning", "jobs_archive",
           "archive_runs", "agent_runs"}
CHECK_EVERY_SECONDS = 600

# Fixed home in the LAST cluster (cluster 2 when it exists): big, read by id only (30 Nov decision).
# job_texts = one compressed description per live job; cleanup deletes it with the job, so it does not grow.
SIDE = {"job_texts", "job_index"}  # job_index: open / closed dates per job, updated in place (app/ingest/job_index.py)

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
    if pct >= s.mongo_switch_pct and active < len(dbs) - 1:
        log(f"[mongo] cluster {active + 1} at {pct:.0f}% (>= {s.mongo_switch_pct:.0f}%): history now goes to cluster {active + 2}")
        active += 1
        dbs[0]["router"].update_one({"_id": "history"}, {"$max": {"active": active}}, upsert=True)
    elif pct >= s.mongo_switch_pct:
        log(f"[mongo] WARNING: last cluster {active + 1} at {pct:.0f}%: add storage or move old history out")
    _cache.update(at=now(), active=active)
    return active


def collection_for_write(collection: str, dbs=None):
    """Where to insert into `collection` now."""
    if dbs is None:
        from app.mongo.client import cluster_dbs
        dbs = cluster_dbs()
    if collection in SIDE:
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
