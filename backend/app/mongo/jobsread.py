"""
Reading jobs for the agents (Agent 2 / 3 / reports) from MongoDB: the job fields plus the description
(job_texts, cluster 2, unpacked), as Doc rows usable like the old SQL rows (row.title, row.description, row.id).
"""

from __future__ import annotations

from app.mongo import codec, router
from app.mongo.docs import Doc

FIELDS = ("id", "source", "source_job_id", "title", "company", "location_raw", "countries_allowed", "country",
          "workplace_type", "job_type", "employment_type", "seniority", "salary_min", "salary_max", "currency",
          "salary_period", "tags", "posted_at", "last_seen_at")
BATCH = 1000


def _main():
    from app.mongo.client import cluster_dbs

    return cluster_dbs()[0]


def descriptions(ids: list[int]) -> dict[int, str | None]:
    out: dict[int, str | None] = {}
    for col in router.collections_for_read("job_texts"):
        for i in range(0, len(ids), BATCH):
            for t in col.find({"_id": {"$in": ids[i:i + BATCH]}}):
                out[t["_id"]] = codec.unpack_text(t.get("z"))
    return out


def _rows(docs: list[dict], with_text: bool) -> list[Doc]:
    rows = []
    for d in docs:
        row = Doc(d)
        row["id"] = d.get("id", d["_id"])
        rows.append(row)
    if with_text and rows:
        texts = descriptions([r["id"] for r in rows])
        for r in rows:
            r["description"] = texts.get(r["id"])
    return rows


def find(flt: dict | None = None, sort=None, limit: int = 0, with_text: bool = True) -> list[Doc]:
    cur = _main()["jobs"].find(flt or {}, {f: 1 for f in FIELDS})
    if sort:
        cur = cur.sort(sort)
    if limit:
        cur = cur.limit(limit)
    return _rows(list(cur), with_text)


def by_ids(ids, with_text: bool = True) -> list[Doc]:
    ids = list(ids)
    out: list[Doc] = []
    for i in range(0, len(ids), BATCH):
        out += find({"_id": {"$in": ids[i:i + BATCH]}}, with_text=with_text)
    return out


def sample(n: int, flt: dict | None = None, with_text: bool = True) -> list[Doc]:
    """n random jobs (MongoDB $sample), read only."""
    docs = list(_main()["jobs"].aggregate([{"$match": flt or {}}, {"$sample": {"size": n}},
                                           {"$project": {f: 1 for f in FIELDS}}]))
    return _rows(docs, with_text)


def intel_by_ids(ids) -> dict[int, Doc]:
    """job id -> job_intel with `data` unpacked (web.intel_doc)."""
    from app.mongo.web import intel_doc

    ids = list(ids)
    col = _main()["job_intel"]
    out: dict[int, Doc] = {}
    for i in range(0, len(ids), BATCH):
        for d in col.find({"_id": {"$in": ids[i:i + BATCH]}}):
            rec = intel_doc(d)
            out[rec.job_id] = rec
    return out
