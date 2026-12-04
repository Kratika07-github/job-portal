"""
job_intel (Agent 2's own collection, MongoDB) and the run that fills it. Reads jobs, writes only job_intel.

    process(db, limit=..., refresh=False, dry_run=False) -> counts
    recluster(db, companies) -> groups duplicate postings (cluster_key) and marks one main posting per opening:
        jobs.dup_of = the main posting's id on every other posting (unset on the main one). The Jobs page,
        the dashboard and the counts show only main postings; the others stay stored (each has its own apply link,
        and a deleted posting would come back as "new" with the next fetch).
"""

from __future__ import annotations

import hashlib
import time
from datetime import datetime, timezone

from app.intel import dedup, lifecycle
from app.intel.rules import RULES_VERSION, JobInput, extract


# The `db` argument is kept so callers do not change; it is not used. JobIntel above is the old table definition.

INTEL_COLUMNS = ("rules_version", "input_hash", "lifecycle_state", "role_family", "is_tech", "seniority", "work_model",
                 "engagement", "experience_min", "experience_max", "positions_explicit", "has_restriction",
                 "mandatory_skills", "cluster_key", "processed_at")


def _mdb():
    from app.mongo.client import main_db

    return main_db()


def _intel_doc(rec) -> dict:
    """The stored form of one job_intel record: columns + data packed (data_z) + 3 plain fields for dedup."""
    from app.mongo import codec

    doc = {"_id": rec.job_id, "job_id": rec.job_id, **{c: rec.get(c) for c in INTEL_COLUMNS}}
    doc["data_z"] = codec.pack_json(rec.get("data"))
    doc.update(codec.intel_plain_fields(rec.get("data")))
    return doc


def save_intel(recs: list) -> int:
    """Write job_intel records (whole documents, insert or replace)."""
    from pymongo import ReplaceOne

    col = _mdb()["job_intel"]
    ops = [ReplaceOne({"_id": r.job_id}, _intel_doc(r), upsert=True) for r in recs]
    for i in range(0, len(ops), 1000):
        col.bulk_write(ops[i:i + 1000], ordered=False)
    return len(ops)


def input_hash(row) -> str:
    parts = [row.title, row.company, row.description, row.location_raw, row.countries_allowed, row.workplace_type,
             row.job_type, row.employment_type, row.seniority, row.salary_min, row.salary_max,
             getattr(row, "country", None)]  # rules-21: a bare "$" takes the country's dollar
    return hashlib.sha256("\x1f".join("" if p is None else str(p) for p in parts).encode()).hexdigest()


def cluster_key(row) -> str | None:
    """First key for a new row (company + normalized title); recluster() then merges by requisition ID and fuzzy title."""
    c, t = dedup.normalize_company(row.company), dedup.normalize_title(row.title)
    return f"{c}|{t}"[:300] if c and t else None


def to_input(row) -> JobInput:
    return JobInput(title=row.title, company=row.company, description=row.description, location_raw=row.location_raw,
                    countries_allowed=row.countries_allowed, workplace_type=row.workplace_type, job_type=row.job_type,
                    employment_type=row.employment_type, seniority=row.seniority, salary_min=row.salary_min,
                    salary_max=row.salary_max, currency=row.currency, salary_period=row.salary_period, tags=row.tags,
                    posted_at=row.posted_at, source=row.source, country=getattr(row, "country", None))


def build_row(row, obj: dict, existing, now: datetime, reason: str = ""):
    """Fill a job_intel record from the object; a rebuilt record keeps its lifecycle history and moves to "updated"."""
    from app.mongo.docs import Doc

    rec = existing if existing is not None else Doc({"_id": row.id, "job_id": row.id, "cluster_key": None})
    rec.rules_version = obj["rules_version"]
    rec.input_hash = input_hash(row)
    if existing is None:
        state, why = lifecycle.next_state(None, "extracted"), reason or "first extraction"
        obj = lifecycle.record(obj, state, why, now)
    else:
        state = lifecycle.next_state(existing.lifecycle_state, "rebuilt")
        obj = lifecycle.record({**obj, "lifecycle": (existing.data or {}).get("lifecycle", [])}, state, reason or "rebuilt", now)
    rec.lifecycle_state = state
    rec.role_family = obj["role_family"]["value"]
    rec.is_tech = obj["is_tech"]
    rec.seniority = obj["seniority"]["value"]
    rec.work_model = obj["work_model"]["value"]
    rec.engagement = obj["engagement"]["value"]
    exp = obj["experience_years"]["value"] or {}
    rec.experience_min, rec.experience_max = exp.get("min"), exp.get("max")
    rec.positions_explicit = obj["positions_explicit"]["value"]
    rec.has_restriction = bool(obj["restrictions"])
    rec.mandatory_skills = [s["id"] for s in obj["skills"]["mandatory"]]
    if existing is None or rec.cluster_key is None:
        rec.cluster_key = cluster_key(row)  # recluster() then sets the final key
    rec.data = obj
    rec.processed_at = now
    return rec


def changed_by_events(db=None) -> set[int]:
    """Job ids with a job.changed event (Agent 1's job_events, read only) newer than our last build of that job."""
    from app.mongo import router

    latest: dict[int, datetime] = {}
    for col in router.collections_for_read("job_events"):
        for r in col.aggregate([{"$match": {"event_type": "job.changed", "job_id": {"$ne": None}}},
                                {"$group": {"_id": "$job_id", "at": {"$max": "$created_at"}}}]):
            if r["_id"] not in latest or r["at"] > latest[r["_id"]]:
                latest[r["_id"]] = r["at"]
    if not latest:
        return set()
    out = set()
    ids = list(latest)
    for i in range(0, len(ids), 1000):
        for d in _mdb()["job_intel"].find({"_id": {"$in": ids[i:i + 1000]}}, {"processed_at": 1}):
            if d.get("processed_at") is not None and _aware(latest[d["_id"]]) > _aware(d["processed_at"]):
                out.add(d["_id"])
    return out


def _aware(dt):
    return dt.replace(tzinfo=timezone.utc) if dt is not None and dt.tzinfo is None else dt


def _build(db, ids: list[int], event_ids: set[int], dry_run: bool, batch: int, log) -> tuple[dict, set[str]]:
    """Build / rebuild job_intel for these job ids, one write per batch. Returns (counts, affected normalized companies)."""
    from app.mongo import jobsread

    counts = {"seen": 0, "new": 0, "updated": 0, "unchanged": 0}
    affected: set[str] = set()
    now = datetime.now(timezone.utc)
    col = _mdb()["job_intel"]
    for i in range(0, len(ids), batch):
        chunk = ids[i:i + batch]
        rows = jobsread.by_ids(chunk)
        existing = jobsread.intel_by_ids(chunk)
        to_save, handled = [], []
        for row in rows:
            counts["seen"] += 1
            old = existing.get(row.id)
            if old is not None and old.input_hash == input_hash(row) and old.rules_version == RULES_VERSION:
                counts["unchanged"] += 1
                if row.id in event_ids:
                    handled.append(row.id)  # the job.changed event is handled: not picked again on the next run
                continue
            obj = extract(to_input(row))
            counts["updated" if old is not None else "new"] += 1
            if old is None:
                reason = "first extraction"
            elif old.rules_version != RULES_VERSION:
                reason = f"rules {old.rules_version} -> {RULES_VERSION}"
            else:
                reason = "job.changed event" if row.id in event_ids else "JD text changed"
            affected.add(dedup.normalize_company(row.company))
            to_save.append(build_row(row, obj, old, now, reason))
        if not dry_run:
            save_intel(to_save)
            if handled:
                col.update_many({"_id": {"$in": handled}}, {"$set": {"processed_at": now}})
        if len(ids) > batch:
            log(f"[intel] {min(i + batch, len(ids))}/{len(ids)} jobs checked: {counts['new']} new, {counts['updated']} updated"
                + (" (dry run, nothing written)" if dry_run else ""))
    affected.discard("")
    return counts, affected


def process(db=None, limit: int = 0, refresh: bool = False, dry_run: bool = False, source: str | None = None,
            batch: int = 200, log=print) -> dict:
    """
    Build the Job Intelligence Object for:
      - jobs that have none yet,
      - jobs with a job.changed event since our last build (rebuilt only if their text really changed),
      - refresh=True: every job whose text or rules version changed.
    dry_run: extract and count, write nothing. Afterwards: dedup for the affected companies, then lifecycle refresh.
    """
    started = time.perf_counter()
    mdb = _mdb()
    flt = {"source": source} if source else {}
    all_ids = sorted((d["_id"] for d in mdb["jobs"].find(flt, {"_id": 1})), reverse=True)  # newest first
    if refresh:
        ids = all_ids
    else:
        have = {d["_id"] for d in mdb["job_intel"].find({}, {"_id": 1})}
        ids = [i for i in all_ids if i not in have]
    if limit:
        ids = ids[:limit]
    event_ids = set() if refresh else changed_by_events()
    if source and event_ids:
        event_ids &= set(all_ids)
    seen_ids = set(ids)
    ids += sorted(event_ids - seen_ids)
    counts, affected = _build(db, ids, event_ids, dry_run, batch, log)
    counts["from_events"] = len(event_ids - seen_ids)
    if not dry_run:
        if affected:
            recluster(db, companies=affected, log=log)
        lifecycle.refresh_active(db, log=log)
    counts["seconds"] = round(time.perf_counter() - started, 1)
    return counts


def process_ids(db, job_ids, log=print, batch: int = 200) -> dict:
    """
    For the fetch / scheduler (Agent 1 calls this after a fetch with the job ids it added or changed):
    build or update job_intel for exactly these jobs, re-group duplicates of their companies only, and move
    classified -> active for these jobs. Jobs whose text and rules version are unchanged are skipped (cheap).
    Ids that no longer exist are ignored. Safe to call twice with the same ids. Returns counts and seconds.
    """
    started = time.perf_counter()
    ids = sorted({int(i) for i in job_ids or [] if i is not None})
    if not ids:
        return {"seen": 0, "new": 0, "updated": 0, "unchanged": 0, "seconds": 0.0}
    event_ids = set(ids)  # a caller passes changed jobs: an unchanged one still gets processed_at = now
    counts, affected = _build(db, ids, event_ids, dry_run=False, batch=batch, log=log)
    t_build = time.perf_counter() - started
    if affected:
        recluster(db, companies=affected, log=log)
    lifecycle.refresh_active(db, job_ids=ids, log=log)
    counts["companies_reclustered"] = len(affected)
    counts["seconds_extract_write"] = round(t_build, 2)
    counts["seconds"] = round(time.perf_counter() - started, 2)
    log(f"[intel] process_ids: {counts}")
    return counts


def load_items(db=None, companies: set[str] | None = None) -> list[dedup.Item]:
    """
    Dedup input. companies (normalized names): only those companies' jobs; None = every job with job_intel.
    The distinct raw company names are read once and the ones that normalize to the wanted companies are kept.
    """
    mdb = _mdb()
    from app.companies.entities import company_key

    flt: dict = {}
    if companies is not None:
        # every name of the wanted companies' entities ("Amazon.com" comes along with "Amazon")
        all_names = [c for c in mdb["jobs"].distinct("company") if c]
        wanted = {company_key(c) for c in all_names if dedup.normalize_company(c) in companies}
        names = [c for c in all_names if company_key(c) in wanted]
        if not names:
            return []
        flt = {"company": {"$in": names}}
    jobs = {d["_id"]: d for d in mdb["jobs"].find(flt, {"company": 1, "title": 1, "location_raw": 1, "country": 1,
                                                         "source": 1})}
    groups = {c: company_key(c) for c in {j.get("company") for j in jobs.values()} if c}
    out: list[dedup.Item] = []
    ids = list(jobs)
    proj = {"positions_explicit": 1, "req_id": 1, "mandatory_skills": 1, "text_simhash": 1, "multi_location": 1}
    for i in range(0, len(ids), 1000):
        for r in mdb["job_intel"].find({"_id": {"$in": ids[i:i + 1000]}}, proj):
            j = jobs[r["_id"]]
            req = r.get("req_id")
            out.append(dedup.Item(job_id=r["_id"], company=j.get("company"), title=j.get("title"),
                                  positions=r.get("positions_explicit"), requisition_id=None if req is None else str(req),
                                  skills=tuple(r.get("mandatory_skills") or ()), location_raw=j.get("location_raw"),
                                  country=j.get("country"), text_simhash=r.get("text_simhash"),
                                  multi_location=bool(r.get("multi_location")), source=j.get("source"),
                                  group=groups.get(j.get("company"))))
    return out


def recluster(db=None, companies: set[str] | None = None, log=print) -> dict:
    """
    Re-assign cluster_key (requisition ID -> title -> fuzzy title). companies = normalized company names whose
    jobs were new or changed in this run (only they can change); None = every company. Writes only changed keys.
    """
    from pymongo import UpdateOne

    items = load_items(db, companies)
    keys = dedup.cluster(items)
    ids = [it.job_id for it in items]
    col = _mdb()["job_intel"]
    current: dict[int, str | None] = {}
    for i in range(0, len(ids), 1000):
        current.update({d["_id"]: d.get("cluster_key") for d in col.find({"_id": {"$in": ids[i:i + 1000]}}, {"cluster_key": 1})})
    changed = [(jid, key) for jid, key in keys.items() if current.get(jid) != key]
    for i in range(0, len(changed), 1000):
        col.bulk_write([UpdateOne({"_id": jid}, {"$set": {"cluster_key": key}}) for jid, key in changed[i:i + 1000]],
                       ordered=False)
    marked = mark_main_postings(keys)
    counts = dedup.opening_counts(items, keys)
    summary = {
        "companies": "all" if companies is None else len(companies),
        "postings": sum(c["posting_count"] for c in counts.values()),
        "unique_openings": len(counts),
        "clusters_with_duplicates": sum(1 for c in counts.values() if c["posting_count"] > 1),
        "openings_with_stated_headcount": sum(1 for c in counts.values() if c["resource_opening_count"]),
        "keys_changed": len(changed),
        "main_posting_changes": marked,
    }
    log(f"[intel] dedup: {summary}")
    return summary


# ---------------------------------------------------------------- the main posting of each opening

MIN_TEXT_BYTES = 150  # a compressed description smaller than this is a stub, not a description


def _text_sizes(ids: list[int]) -> dict[int, int]:
    """Size of the stored (compressed) description per job: a fair measure of how much it says."""
    from app.mongo import router

    out: dict[int, int] = {}
    for col in router.collections_for_read("job_texts"):
        for i in range(0, len(ids), 1000):
            chunk = ids[i:i + 1000]
            try:
                rows = col.aggregate([{"$match": {"_id": {"$in": chunk}}},
                                      {"$project": {"n": {"$binarySize": "$z"}}}])
                out.update({r["_id"]: r.get("n") or 0 for r in rows})
            except Exception:  # a server (or test double) without $binarySize: read them
                out.update({d["_id"]: len(d.get("z") or b"") for d in col.find({"_id": {"$in": chunk}}, {"z": 1})})
    return out


def best_posting(postings: list[dict], sizes: dict[int, int]) -> int:
    """The posting to show for one opening: it has a description, is on the company's own site (not a job board or
    an aggregator such as Jobgether), shows pay, has the longest description, is the newest; then the lowest id."""
    from app.demand.settings import BOARD_SOURCES, EXCLUDED_COMPANIES

    boards = {b.lower() for b in BOARD_SOURCES}
    aggregators = {dedup.normalize_company(c) for c in EXCLUDED_COMPANIES}

    def rank(p: dict):
        size = sizes.get(p["_id"], 0)
        own = (p.get("source") or "").lower() not in boards and dedup.normalize_company(p.get("company")) not in aggregators
        pay = p.get("salary_min") is not None or p.get("salary_max") is not None
        posted = p.get("posted_at")
        ts = posted.timestamp() if isinstance(posted, datetime) else 0.0
        return (size >= MIN_TEXT_BYTES, own, pay, size, ts, -p["_id"])

    return max(postings, key=rank)["_id"]


def mark_main_postings(keys: dict[int, str | None]) -> int:
    """jobs.dup_of for the postings in `keys`: the main posting's id on the others, unset on the main one and on
    postings without a duplicate. Writes only what changes; returns how many postings changed."""
    from collections import defaultdict

    from pymongo import UpdateOne

    jobs = _mdb()["jobs"]
    groups: dict[str, list[int]] = defaultdict(list)
    for jid, key in keys.items():
        if key is not None:
            groups[key].append(jid)
    ids = list(keys)
    docs: dict[int, dict] = {}
    fields = {"dup_of": 1, "source": 1, "company": 1, "salary_min": 1, "salary_max": 1, "posted_at": 1}
    for i in range(0, len(ids), 1000):
        docs.update({d["_id"]: d for d in jobs.find({"_id": {"$in": ids[i:i + 1000]}}, fields)})
    multi = [g for g in groups.values() if len([j for j in g if j in docs]) > 1]
    sizes = _text_sizes([j for g in multi for j in g])
    want: dict[int, int | None] = {jid: None for jid in docs}
    for g in multi:
        present = [docs[j] for j in g if j in docs]
        main = best_posting(present, sizes)
        for p in present:
            if p["_id"] != main:
                want[p["_id"]] = main
    by_target: dict[int | None, list[int]] = defaultdict(list)
    for jid, target in want.items():
        if docs[jid].get("dup_of") != target:
            by_target[target].append(jid)
    unset = by_target.pop(None, [])
    for k in range(0, len(unset), 1000):
        jobs.update_many({"_id": {"$in": unset[k:k + 1000]}}, {"$unset": {"dup_of": ""}})
    ops = [UpdateOne({"_id": jid}, {"$set": {"dup_of": target}}) for target, js in by_target.items() for jid in js]
    for k in range(0, len(ops), 1000):
        jobs.bulk_write(ops[k:k + 1000], ordered=False)
    return len(unset) + len(ops)
