"""
Agent 3 step 3.3: store the assessments (MongoDB). Reads jobs + job_intel, writes job_assessments, job_events
(offshore.assessed) and Agent 2's lifecycle (mark_classified). Never changes jobs.

    assess_ids(db, job_ids)                         # for the fetch chain: fetch -> process_ids -> assess_ids
    run(db, limit=1000, refresh=False, dry_run=False, tech_only=False, source=None)
    stats(db)

A job is assessed again only when its inputs change: Agent 2's input hash or rules version, ASSESS_VERSION, or the
business settings (record.assessment_hash). Jobs without job_intel are skipped (Agent 2 runs first).
"""

from __future__ import annotations

import time
from datetime import datetime, timezone

from app.eligibility import record
from app.eligibility.assess import assess
from app.eligibility.settings import DEFAULT, Business

JOB_FIELDS = ("title", "company", "description", "location_raw", "countries_allowed", "country", "workplace_type",
              "job_type", "employment_type", "seniority", "salary_min", "salary_max", "currency", "salary_period",
              "tags", "posted_at")


# The `db` argument is kept so callers do not change; it is not used.

ASSESSMENT_COLUMNS = ("classification", "india_based", "geography_status", "engagement_status", "legal_status",
                      "next_question", "assess_version", "input_hash", "assessed_at", "changed_at")


def _mdb():
    from app.mongo.client import main_db

    return main_db()


def assessment_data(doc: dict | None) -> dict | None:
    """The full assess() result of a stored assessment (packed as data_z; rows copied from Postgres have data)."""
    from app.mongo import codec

    if doc is None:
        return None
    return codec.unpack_json(doc["data_z"]) if doc.get("data_z") is not None else doc.get("data")


def _write_events(db, events: list[dict], log=print) -> int:
    """Insert offshore.assessed events (same idempotency key = no-op). Never undoes the assessments."""
    from app.mongo import radar

    return radar.write_events(events, {}, log=log) if events else 0


def assess_ids(db, job_ids, refresh: bool = False, dry_run: bool = False, business: Business | None = None,
               batch: int = 500, log=print) -> dict:
    """
    Assess these jobs and store the results. Only jobs with job_intel are assessed; unchanged inputs are skipped
    unless refresh. Writes per batch (not in dry_run).
    """
    from pymongo import ReplaceOne

    from app.intel import lifecycle
    from app.mongo import codec, jobsread

    started = time.perf_counter()
    biz = business or DEFAULT
    ids = sorted({int(i) for i in job_ids or [] if i is not None})
    counts = {"seen": len(ids), "new": 0, "updated": 0, "unchanged": 0, "no_intel": 0, "classification_changed": 0,
              "events": 0, "marked_classified": 0, "by_class": {}}
    if not ids:
        counts["seconds"] = 0.0
        return counts
    from app.mongo import assessments

    col = assessments.write_collection()  # the last cluster (3 Dec); older copies in cluster 1 are read too
    for i in range(0, len(ids), batch):
        chunk = ids[i:i + batch]
        intel = jobsread.intel_by_ids(chunk)
        rows = [r for r in jobsread.by_ids(chunk) if r.id in intel]
        counts["no_intel"] += len(chunk) - len(rows)
        existing = assessments.by_ids(chunk)
        from app.eligibility import memory as company_memory

        mem = company_memory.get_many(company_memory.key_of(r.get("company")) for r in rows)
        now = datetime.now(timezone.utc)
        events, assessed, ops = [], [], []
        for row in rows:
            rec = intel[row.id]
            doc = mem.get(company_memory.key_of(row.get("company")) or "")
            m, _ = company_memory.pick(doc, row.id, rec.get("role_family"))  # the most specific valid answer
            h = record.assessment_hash(rec.input_hash, rec.rules_version, biz, company_memory.fingerprint(m))
            old = existing.get(row.id)
            if old is not None and old.get("input_hash") == h and not refresh:
                counts["unchanged"] += 1
                counts["by_class"][old["classification"]] = counts["by_class"].get(old["classification"], 0) + 1
                continue
            result = assess({f: row.get(f) for f in JOB_FIELDS}, intel=rec.data, business=biz, memory=m)
            values = record.row_values(result)
            label = values["classification"]
            counts["by_class"][label] = counts["by_class"].get(label, 0) + 1
            previous = old["classification"] if old is not None else None
            if old is None or previous != label:
                if old is not None:
                    counts["classification_changed"] += 1
                events.append(record.event(row.id, row.source, row.source_job_id, row.company, row.title,
                                           result, previous, h))
            counts["updated" if old is not None else "new"] += 1
            assessed.append(row.id)
            changed_at = now if old is None or previous != label else old.get("changed_at", now)
            ops.append(ReplaceOne({"_id": row.id}, {"_id": row.id, "job_id": row.id, **values, "input_hash": h,
                                                    "data_z": codec.pack_json(result), "assessed_at": now,
                                                    "changed_at": changed_at}, upsert=True))
        if dry_run:
            counts["events"] += len(events)
        else:
            for j in range(0, len(ops), 1000):
                col.bulk_write(ops[j:j + 1000], ordered=False)
            assessments.after_write(assessed)  # one copy per job: the cluster 1 copy goes
            counts["events"] += _write_events(db, events, log=log)
            if assessed:
                counts["marked_classified"] += lifecycle.mark_classified(db, assessed)
        log(f"[offshore] {min(i + batch, len(ids))}/{len(ids)} jobs: {counts['new']} new, {counts['updated']} updated, "
            f"{counts['unchanged']} unchanged" + (" (dry run, nothing written)" if dry_run else ""))
    counts["seconds"] = round(time.perf_counter() - started, 2)
    return counts


def run(db=None, limit: int | None = 1000, refresh: bool = False, dry_run: bool = False, tech_only: bool = False,
        source: str | None = None, log=print) -> dict:
    """Assess the newest jobs that have job_intel (limit=None: all of them)."""
    mdb = _mdb()
    flt = {"is_tech": True} if tech_only else {}
    ids = sorted((d["_id"] for d in mdb["job_intel"].find(flt, {"_id": 1})), reverse=True)
    if source:
        of_source = {d["_id"] for d in mdb["jobs"].find({"source": source}, {"_id": 1})}
        ids = [i for i in ids if i in of_source]
    if limit:
        ids = ids[:limit]
    counts = assess_ids(db, ids, refresh=refresh, dry_run=dry_run, log=log)
    log(f"[offshore] done: {counts}")
    return counts


def stats(db=None) -> dict:
    from app.mongo import assessments

    mdb = _mdb()

    def by(field, tech: bool | None = None):
        match = {}
        if tech is not None:
            match = {"_id": {"$in": [d["_id"] for d in mdb["job_intel"].find({"is_tech": tech}, {"_id": 1})]}}
        rows = assessments.counts(field, match)
        return {str(k): n for k, n in sorted(rows.items(), key=lambda kv: -kv[1])}

    last = assessments.newest({}, {"assessed_at": 1}, "assessed_at", limit=1)
    last_at = last[0].get("assessed_at") if last else None
    return {
        "assessed": assessments.count(),
        "with_job_intel": mdb["job_intel"].count_documents({}),
        "classification": by("classification"),
        "classification_tech_jobs": by("classification", tech=True),
        "india_based": by("india_based"),
        "assess_version": by("assess_version"),
        "last_assessed_at": last_at.isoformat() if last_at else None,
    }
