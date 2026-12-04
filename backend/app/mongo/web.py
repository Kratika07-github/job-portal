"""
Read side of the website on MongoDB: Jobs page (list, filters, one job), countries / job types / Agent 2 facets,
dashboard stats, the vendor-contact company list. Same answers as the Postgres version (routes/jobs.py,
routes/stats.py on main); the routes turn these dicts into the same API models.

Jobs live in cluster 1 without their description (job_texts, cluster 2); Agent 2's job_intel is in cluster 1
with its big `data` packed (data_z, codec.py). Agent 2 filters work in two steps: job ids from job_intel,
then the jobs query (no joins in MongoDB).
"""

from __future__ import annotations

import re
import time
from datetime import datetime, timedelta, timezone

from app.mongo import codec, router
from app.mongo.docs import Doc

SQUASH = re.compile(r"[\s_/-]+")  # spaces, hyphens, underscores, slashes: "service now" = "ServiceNow"
SORT = [("posted_at", -1), ("_id", -1)]  # newest first; MongoDB puts missing / null dates last when descending


def _main():
    from app.mongo.client import cluster_dbs

    return cluster_dbs()[0]


def squashed(text: str | None) -> str:
    return SQUASH.sub("", (text or "").lower())


def search_key(title: str | None, tags: str | None) -> str:
    """Stored on every job (jobs.search_key) so "service now" finds "ServiceNow" without SQL functions."""
    return squashed(title) + "|" + squashed(tags)


def _contains(text: str) -> dict:
    return {"$regex": re.escape(text), "$options": "i"}


def search_condition(q: str) -> dict:
    """Title, company or skills/tags contain the words, written with or without spaces or hyphens."""
    text = q.strip()
    conds = [{"title": _contains(text)}, {"company": _contains(text)}, {"tags": _contains(text)}]
    sq = squashed(text)
    if sq:
        conds.append({"search_key": {"$regex": re.escape(sq)}})
    return {"$or": conds}


def remote_condition() -> dict:
    """Remote when the source says so, or the location, allowed countries or title says "remote"."""
    rx = _contains("remote")
    return {"$or": [{"workplace_type": "remote"}, {"location_raw": rx}, {"countries_allowed": rx}, {"title": rx}]}


def split(value: str | None) -> list[str]:
    return [v.strip() for v in (value or "").split(",") if v.strip()]


# ---------------------------------------------------------------- Agent 2 filters

def intel_job_ids(tech: bool, role_family, work_model, engagement, seniority) -> list[int] | None:
    """Job ids matching the Agent 2 filters (None when no such filter is on)."""
    cond: dict = {}
    if tech:
        cond["is_tech"] = True
    for field, value in (("role_family", role_family), ("work_model", work_model),
                         ("engagement", engagement), ("seniority", seniority)):
        wanted = split(value)
        if wanted:
            cond[field] = {"$in": wanted}
    if not cond:
        return None
    return [d["_id"] for d in _main()["job_intel"].find(cond, {"_id": 1})]


# ---------------------------------------------------------------- Agent 3 (eligibility)

ELIGIBILITY_LABELS = ("Eligible", "Likely", "Review", "Unconfirmed", "Location limited", "Restricted")
CHECKS = ("geography", "engagement", "legal")


def eligibility_job_ids(eligibility) -> list[int] | None:
    """Job ids with one of these Agent 3 labels (None when the filter is off)."""
    wanted = [w for w in split(eligibility) if w in ELIGIBILITY_LABELS]
    if not wanted:
        return None
    from app.mongo import assessments

    return assessments.ids_where({"classification": {"$in": wanted}})


def page_eligibility(ids: list[int]) -> dict[int, str]:
    """job id -> Agent 3 label for the jobs of one page."""
    if not ids:
        return {}
    from app.mongo import assessments

    return {i: d.get("classification") for i, d in assessments.by_ids(ids, {"classification": 1}).items()}


def copy_ids() -> list[int]:
    """Postings that are a copy of another job (jobs.dup_of set): left out of every count, like the Jobs page."""
    return [d["_id"] for d in _main()["jobs"].find({"dup_of": {"$ne": None}}, {"_id": 1})]


def eligibility_facets(skip: list[int] | None = None) -> list[dict]:
    """Agent 3 labels with counts, in sales order (labels with no job left out). Copies are not counted."""
    from app.mongo import assessments

    skip = copy_ids() if skip is None else skip
    counts = assessments.counts("classification", {"_id": {"$nin": skip}} if skip else None)
    return [{"name": n, "count": counts[n]} for n in ELIGIBILITY_LABELS if counts.get(n)]


def eligibility_detail(job_id: int) -> dict | None:
    """Agent 3's stored result for one job, shaped for the job page (None while the job is not assessed)."""
    from app.mongo import assessments

    doc = assessments.find_one(job_id)
    if doc is None:
        return None
    data = (codec.unpack_json(doc["data_z"]) if doc.get("data_z") is not None else doc.get("data")) or {}
    dims = data.get("dimensions") or {}
    checks = []
    for name in CHECKS:
        d = dims.get(name) or {}
        found = (d.get("no") or []) + (d.get("review") or []) + (d.get("yes") or []) + (d.get("evidence") or [])
        lines = list(dict.fromkeys(str(x) for x in found if x))  # older (3.1) results keep their lines in "evidence"
        checks.append({"name": name, "status": d.get("status"), "lines": lines[:6],
                       "notes": [str(x) for x in (d.get("notes") or []) if x][:6]})
    notes = [str(x) for name in ("delivery", "commercial") for x in ((dims.get(name) or {}).get("notes") or []) if x]
    return {"label": doc.get("classification") or data.get("classification"),
            "india_based": bool(doc.get("india_based", data.get("india_based"))),
            "reasons": [str(x) for x in (data.get("reasons") or [])][:8],
            "question": doc.get("next_question", data.get("next_question")),
            "checks": checks, "notes": notes[:8],
            "version": doc.get("assess_version") or data.get("assess_version"),
            "assessed_at": doc.get("assessed_at")}


UNIQUE = {"dup_of": None}  # main postings only (app/intel/store.py marks the copies); a missing field matches too


def older_postings() -> list[int]:
    """Job ids that are NOT the newest posting of their opening (Agent 2 cluster_key). Old way, kept for scripts:
    "unique" now uses jobs.dup_of."""
    rows = _main()["job_intel"].aggregate([
        {"$match": {"cluster_key": {"$ne": None}}},
        {"$group": {"_id": "$cluster_key", "ids": {"$push": "$_id"}, "n": {"$sum": 1}}},
        {"$match": {"n": {"$gt": 1}}},
    ])
    hidden = []
    for r in rows:
        ids = sorted(r["ids"])
        hidden.extend(ids[:-1])
    return hidden


# ---------------------------------------------------------------- vendor contacts

_VENDOR_CACHE: dict = {"at": 0.0, "keys": set(), "companies": []}
VENDOR_CACHE_SECONDS = 600


def vendor_companies(max_age: float = VENDOR_CACHE_SECONDS) -> tuple[set[str], list[str]]:
    """(normalised vendor names, job company names of vendors with contacts), cached 10 minutes."""
    from app.targets.contacts import companies_matching
    from app.ats.slugs import normalize_name

    now = time.monotonic()
    if _VENDOR_CACHE["at"] and now - _VENDOR_CACHE["at"] < max_age:
        return _VENDOR_CACHE["keys"], _VENDOR_CACHE["companies"]
    db = _main()
    keys = {k for k in db["vendor_contacts"].distinct("vendor_key") if k}
    with_contacts = [t for t in db["vendor_contacts"].distinct("target_id") if t is not None]
    for t in db["target_companies"].find({"id": {"$in": with_contacts}}, {"name_key": 1, "board_company": 1}):
        keys.add(t.get("name_key"))
        if t.get("board_company"):
            keys.add(normalize_name(t["board_company"]))
    keys.discard("")
    keys.discard(None)
    companies = companies_matching(db["jobs"].distinct("company"), keys) if keys else []
    _VENDOR_CACHE.update(at=now, keys=keys, companies=companies)
    return keys, companies


# ---------------------------------------------------------------- Jobs page

def job_filter(*, q=None, source=None, location=None, country=None, has_salary=False, job_type=None,
               posted_within_days=None, remote=False, apply_email=False, vendor_names=None,
               tech=False, role_family=None, work_model=None, engagement=None, seniority=None,
               unique=False, eligibility=None) -> dict:
    """The MongoDB filter for the Jobs page (same meaning as the Postgres conditions)."""
    parts: list[dict] = []
    if q and q.strip():
        parts.append(search_condition(q))
    if source:
        parts.append({"source": source})
    if location:
        rx = _contains(location.strip())
        parts.append({"$or": [{"location_raw": rx}, {"countries_allowed": rx}]})
    if country:
        parts.append({"country": None} if country.strip().lower() == "unknown" else {"country": country.strip()})
    if has_salary:
        parts.append({"$or": [{"salary_min": {"$ne": None}}, {"salary_max": {"$ne": None}}]})
    if job_type:
        wanted = split(job_type)
        kinds = [t for t in wanted if t != "none"]
        conds = ([{"job_type": {"$in": kinds}}] if kinds else []) + ([{"job_type": None}] if "none" in wanted else [])
        if conds:
            parts.append({"$or": conds})
    if remote:
        parts.append(remote_condition())
    if apply_email:
        parts.append({"apply_emails": {"$ne": None}})
    if vendor_names is not None:
        parts.append({"company": {"$in": list(vendor_names)}})
    if posted_within_days:
        parts.append({"posted_at": {"$gte": datetime.now(timezone.utc) - timedelta(days=posted_within_days)}})
    ids = intel_job_ids(tech, role_family, work_model, engagement, seniority)
    if ids is not None:
        parts.append({"_id": {"$in": ids}})
    ids = eligibility_job_ids(eligibility)
    if ids is not None:
        parts.append({"_id": {"$in": ids}})
    if unique:
        parts.append(UNIQUE)
    if not parts:
        return {}
    return parts[0] if len(parts) == 1 else {"$and": parts}


def find_jobs(flt: dict, page: int, page_size: int) -> tuple[int, list[Doc]]:
    jobs = _main()["jobs"]
    total = jobs.count_documents(flt)
    cur = jobs.find(flt).sort(SORT).skip((page - 1) * page_size).limit(page_size)
    return total, [Doc(d) for d in cur]


def intel_doc(d: dict | None) -> Doc | None:
    """A job_intel document with `data` unpacked and job_id set, usable like the old JobIntel row."""
    if d is None:
        return None
    doc = Doc(d)
    doc["data"] = codec.unpack_json(d.get("data_z")) if d.get("data_z") is not None else d.get("data")
    doc["job_id"] = d.get("job_id", d["_id"])
    return doc


def page_intel(ids: list[int]) -> dict[int, tuple[Doc, int]]:
    """job id -> (intel, number of other postings of the same opening) for the jobs of one page."""
    if not ids:
        return {}
    col = _main()["job_intel"]
    recs = [intel_doc(d) for d in col.find({"_id": {"$in": ids}})]
    keys = sorted({r.cluster_key for r in recs if r.cluster_key})
    sizes = {}
    if keys:
        sizes = {r["_id"]: r["n"] for r in col.aggregate([{"$match": {"cluster_key": {"$in": keys}}},
                                                          {"$group": {"_id": "$cluster_key", "n": {"$sum": 1}}}])}
    return {r.job_id: (r, max(0, sizes.get(r.cluster_key, 1) - 1)) for r in recs}


def _counts(col, field: str, match: dict | None = None) -> list[tuple]:
    pipeline = ([{"$match": match}] if match else []) + [
        {"$group": {"_id": f"${field}", "n": {"$sum": 1}}}, {"$sort": {"n": -1, "_id": 1}}]
    return [(r["_id"], r["n"]) for r in col.aggregate(pipeline)]


def intel_facets() -> dict:
    col = _main()["job_intel"]
    skip = copy_ids()  # each job once, like the Jobs page
    base = {"_id": {"$nin": skip}} if skip else {}

    def counts(field, extra=None):
        match = {field: {"$ne": None}} | (extra or {}) | base
        return [{"name": n, "count": c} for n, c in _counts(col, field, match)]

    return {"role_family": counts("role_family", {"is_tech": True}), "work_model": counts("work_model"),
            "engagement": counts("engagement"), "seniority": counts("seniority"),
            "tech": col.count_documents({"is_tech": True} | base), "eligibility": eligibility_facets(skip)}


def countries() -> list[tuple]:
    return _counts(_main()["jobs"], "country")


def job_types() -> tuple[list[tuple], int]:
    jobs = _main()["jobs"]
    return _counts(jobs, "job_type"), jobs.count_documents(remote_condition())


def get_job(job_id: int) -> tuple[Doc | None, Doc | None, list[dict]]:
    """(job with its description, Agent 2 intel, up to 10 other postings of the same opening)."""
    db = _main()
    d = db["jobs"].find_one({"_id": job_id})
    if d is None:
        return None, None, []
    job = Doc(d)
    text = router.collections_for_read("job_texts")[0].find_one({"_id": job_id})
    job["description"] = codec.unpack_text(text.get("z")) if text else None
    rec = intel_doc(db["job_intel"].find_one({"_id": job_id}))
    dups = []
    if rec is not None and rec.cluster_key:
        other_ids = [x["_id"] for x in db["job_intel"].find({"cluster_key": rec.cluster_key, "_id": {"$ne": job_id}},
                                                            {"_id": 1}).limit(10)]
        for o in db["jobs"].find({"_id": {"$in": other_ids}}, {"source": 1, "title": 1, "company": 1,
                                                               "job_url": 1, "apply_url": 1}):
            dups.append({"id": o["_id"], "source": o.get("source"), "title": o.get("title"),
                         "company": o.get("company"), "url": o.get("job_url") or o.get("apply_url")})
    return job, rec, dups


# ---------------------------------------------------------------- dashboard

COMPLETENESS_FIELDS = {"company": "company", "location": "location_raw", "countries": "countries_allowed",
                       "employment": "employment_type", "salary": "salary_min", "tags": "tags",
                       "description": "desc_hash", "apply_url": "apply_url", "posted": "posted_at"}
TEXT_FIELDS = {"company", "location", "countries", "employment", "tags", "apply_url"}  # "" counts as empty


def _filled(name: str, field: str) -> dict:
    cond = {"$ne": [{"$ifNull": [f"${field}", None]}, None]}
    if name in TEXT_FIELDS:
        cond = {"$and": [cond, {"$ne": [f"${field}", ""]}]}
    return {"$sum": {"$cond": [cond, 1, 0]}}


def stats() -> dict:
    """Dashboard numbers on main postings only (one per opening, jobs.dup_of unset); cross_dups = copies hidden."""
    db = _main()
    jobs = db["jobs"]
    sources = list(db["sources"].find().sort("id", 1))
    total = jobs.count_documents(UNIQUE)
    lower_companies = jobs.aggregate([{"$match": {"company": {"$ne": None}, **UNIQUE}},
                                      {"$group": {"_id": {"$toLower": "$company"}}}, {"$count": "n"}])
    unique_companies = next(iter(lower_companies), {}).get("n", 0)
    by_source = _counts(jobs, "source", UNIQUE)
    group = {"_id": "$source", "total": {"$sum": 1}} | {n: _filled(n, f) for n, f in COMPLETENESS_FIELDS.items()}
    completeness = list(jobs.aggregate([{"$match": UNIQUE}, {"$group": group},
                                        {"$sort": {"total": -1, "_id": 1}}]))  # biggest source first
    cross = jobs.count_documents({"dup_of": {"$ne": None}})
    top_locations = _counts(jobs, "location_raw", {"location_raw": {"$nin": [None, ""]}, **UNIQUE})[:10]
    top_companies = _counts(jobs, "company", {"company": {"$nin": [None, ""]}, **UNIQUE})[:10]
    return {"sources": sources, "total": total, "unique_companies": unique_companies, "by_source": by_source,
            "completeness": completeness, "cross_dups": cross, "top_locations": top_locations,
            "top_companies": top_companies}
