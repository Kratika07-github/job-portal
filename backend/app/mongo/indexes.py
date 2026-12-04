"""
The same indexes / unique rules as the Postgres tables (models.py, intel/eligibility/demand store.py).
ensure_indexes() is safe to run on every start: Mongo skips indexes that already exist.
History collections get their indexes on every cluster.
"""

from app.mongo import router

# collection -> list of (keys, unique). keys = list of field names (ascending) or (field, -1) for descending.
INDEXES: dict[str, list[tuple[list, bool]]] = {
    "sources": [(["name"], True), (["id"], False)],
    "sync_runs": [(["source", ("started_at", -1)], False), (["status"], False), ([("started_at", -1)], False)],
    "jobs": [(["source", "source_job_id"], True), (["posted_at"], False), (["company"], False), (["source"], False),
             (["country"], False), (["job_type"], False), ([("first_seen_at", -1)], False), (["last_seen_at"], False),
             (["source", "board_slug"], False), (["source", "last_seen_at"], False),
             ([("posted_at", -1), ("_id", -1)], False), (["apply_emails"], False),
             (["dup_of"], False)],
    "ats_boards": [(["provider", "slug"], True), (["provider", "status", "enabled", "last_synced_at"], False)],
    "ats_company_checks": [(["company_name"], True)],
    "target_companies": [(["name_key"], True)],
    "vendor_contacts": [(["contact_key"], True), (["vendor_key"], False), (["target_id"], False)],
    "users": [(["email"], True)],
    "user_sessions": [(["token_hash"], True), (["user_id"], False)],
    "password_resets": [(["token_hash"], True)],
    "job_events": [(["idempotency_key"], True), (["event_type", "created_at"], False),
                   (["source", "source_job_id"], False), (["run_id"], False), (["created_at"], False)],
    "skipped_jobs": [(["source", "source_job_id"], True), (["created_at"], False)],
    "job_intel": [(["cluster_key"], False), (["is_tech"], False), (["role_family"], False), (["req_id"], False),
                  (["work_model"], False), (["engagement"], False), (["seniority"], False),
                  (["rules_version"], False)],
    "job_assessments": [(["classification"], False)],
    "opening_ledger": [(["cluster_key"], True), (["first_seen_on"], False)],
    "demand_signals": [(["signal_type", "company_key", "role_family", "observed_on"], True)],
    "demand_triggers": [(["company_key", "role_family"], True)],
    "demand_trigger_history": [(["trigger_id"], False)],
    "opportunity_outcomes": [(["trigger_id", "happened_on"], False), (["company_key", "happened_on"], False),
                             (["stage", "happened_on"], False),
                             (["requirement_id", "happened_on"], False)],
    "requirements": [(["status", "created_at"], False), (["company_key"], False), (["trigger_id"], False),
                     (["role_family", "status"], False)],
    "agent_runs": [(["agent", ("started_at", -1)], False), ([("started_at", -1)], False)],
    "audit_log": [([("at", -1)], False), (["entity_type", "entity_id", "at"], False), (["user_id", "at"], False),
                  (["action", "at"], False)],
    "company_aliases": [(["to"], False)],
    "notifications": [([("at", -1)], False), (["key", "at"], False)],
    "intel_reports": [([("at", -1)], False)],
    "forecasts": [([("week", -1)], False)],
    "demand_tuning": [([("week", -1)], False)],
    "job_index": [(["source", "board", "status"], False), (["status", "closed_at"], False), (["last_listed_at"], False),
                  (["is_tech", "first_seen_at"], False)],
}


def _spec(keys):
    return [(k, 1) if isinstance(k, str) else k for k in keys]


def ensure_indexes(dbs, log=print) -> int:
    """Create missing indexes on every cluster that holds the collection. Returns how many specs were applied."""
    n = 0
    for name, specs in INDEXES.items():
        targets = (dbs if router.is_history(name) or name in router.MOVING else dbs[-1:] if name in router.SIDE
                   else dbs[:1])
        for db in targets:
            for keys, unique in specs:
                db[name].create_index(_spec(keys), unique=unique)
                n += 1
    log(f"[mongo] indexes checked: {n}")
    return n
