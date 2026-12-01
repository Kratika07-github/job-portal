"""
Helpers for the hand-run tools that grow the board registry and the target data (ats/discover, import_seeds,
feed_discover, smartrecruiters_discover, careerpage / sitemap add, targets/* probes) on MongoDB.
"""

from __future__ import annotations

from datetime import datetime, timezone

from app.mongo.docs import Doc

BOARD_DEFAULTS = {"board_name": None, "status": "unverified", "verify_reason": None, "discovered_via": "our_jobs",
                  "enabled": True, "open_jobs": None, "last_synced_at": None, "last_checked_at": None, "etag": None,
                  "etag_at": None, "seen_ids": None, "url_pattern": None}
BATCH = 1000


def mdb():
    from app.mongo.client import main_db

    return main_db()


def add_board(**fields) -> dict | None:
    """Insert one ats_boards document (numeric id, defaults like the old table). None when provider + slug exist."""
    from pymongo.errors import DuplicateKeyError

    from app.mongo import ids

    col = mdb()["ats_boards"]
    if col.find_one({"provider": fields["provider"], "slug": fields["slug"]}, {"_id": 1}):
        return None
    new_id = ids.next_id(mdb(), "ats_boards")
    doc = {"_id": new_id, "id": new_id, **BOARD_DEFAULTS, "discovered_at": datetime.now(timezone.utc), **fields}
    try:
        col.insert_one(doc)
    except DuplicateKeyError:  # added a moment ago by another tool
        return None
    return doc


def board_keys() -> list[tuple[str, str]]:
    return [(b["provider"], b["slug"]) for b in mdb()["ats_boards"].find({}, {"provider": 1, "slug": 1})]


def boards(flt: dict | None = None, fields: tuple | None = None) -> list[Doc]:
    col = mdb()["ats_boards"]
    proj = {f: 1 for f in fields} if fields else None
    return [Doc(b, col) for b in col.find(flt or {}, proj)]


def targets(flt: dict | None = None) -> list[Doc]:
    col = mdb()["target_companies"]
    return [Doc(t, col) for t in col.find(flt or {})]


def job_texts(flt: dict | None = None, fields: tuple = ("apply_url", "job_url")):
    """Yield (job document, description) for jobs matching flt, the description unpacked from job_texts."""
    from app.mongo import jobsread

    cur = mdb()["jobs"].find(flt or {}, {f: 1 for f in fields})
    batch = []
    for d in cur:
        batch.append(d)
        if len(batch) >= BATCH:
            texts = jobsread.descriptions([b["_id"] for b in batch])
            yield from ((b, texts.get(b["_id"])) for b in batch)
            batch = []
    if batch:
        texts = jobsread.descriptions([b["_id"] for b in batch])
        yield from ((b, texts.get(b["_id"])) for b in batch)


def find_targets(*, not_matched: bool = False, match_in: tuple | None = None, match: str | None = None,
                 name: str | None = None, career_ats: str | None = None, staffing: bool = False,
                 order: tuple = ("priority", "name")) -> list[Doc]:
    """Target companies with the filters the target tools use, sorted like Postgres (missing values last)."""
    import re

    flt: dict = {}
    if not_matched:
        flt["ats_match"] = {"$nin": ["confirmed", "likely"]}
    if match_in:
        flt["ats_match"] = {"$in": list(match_in)}
    if match:
        flt["ats_match"] = match
    if name:
        flt["name"] = {"$regex": re.escape(name), "$options": "i"}
    if career_ats:
        flt["career_ats"] = career_ats
    if staffing:
        flt["company_type"] = {"$regex": "staff|recruit", "$options": "i"}
    rows = targets(flt)
    rows.sort(key=lambda t: tuple((t.get(f) is None, str(t.get(f) or "").casefold(), str(t.get(f) or "")) for f in order))
    return rows
