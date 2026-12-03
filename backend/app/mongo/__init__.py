"""
MongoDB Atlas storage (Postgres -> Mongo move, step 1: foundation only; nothing uses it yet).

Two clusters: MONGODB_URI_MAIN (cluster 1) and MONGODB_URI_OVERFLOW (cluster 2, optional).
- Live data (what the website shows: jobs, intel, users, ...) always lives in cluster 1. Cleanup keeps it about
  the same size, and splitting it would break search, counts, paging and dedup.
- History data (job_events, sync_runs, ...) is append-only: it is written to the active cluster. When the active
  cluster reaches MONGO_SWITCH_PCT (70%) of MONGO_CLUSTER_LIMIT_MB, the cluster with most room becomes active, which
  may be an earlier one again (3 Dec: rotation). Reads of history look in every cluster.
- job_assessments moves to the last cluster (3 Dec, router.MOVING; read both through assessments.py).
- guard.py keeps every cluster under its quota (bell, shorter keep days, fetch pause); storage_errors.py turns a
  refused write into a 503.
- Job descriptions (compressed, collection job_texts) live in cluster 2 from the start (codec.py): Atlas Free
  counts uncompressed size, and this keeps cluster 1 near 45% so a fetch never fills it.
See client.py (connections), router.py (70% rule), ids.py (numeric ids), indexes.py (indexes like Postgres),
codec.py (lossless zlib for descriptions and job_intel.data).
"""
