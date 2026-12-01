"""ATS board registry pages (admin): summary numbers and the board list. Stored in MongoDB."""

from fastapi import APIRouter, Query

from app.mongo.docs import to_model
from app.schemas import AtsBoardOut, AtsSummary

router = APIRouter(prefix="/v1/ats", tags=["ats"])

REMOTE_BOARD_SOURCES = ("himalayas", "jobicy", "remoteok")


def _db():
    from app.mongo.client import main_db

    return main_db()


def _counts(col, field: str, match: dict | None = None) -> dict:
    pipeline = ([{"$match": match}] if match else []) + [{"$group": {"_id": f"${field}", "n": {"$sum": 1}}}]
    return {r["_id"]: r["n"] for r in col.aggregate(pipeline)}


@router.get("/summary", response_model=AtsSummary)
def ats_summary() -> AtsSummary:
    from app.mongo import router as storage

    db = _db()
    checks = storage.collections_for_read("ats_company_checks")
    checked = sum(c.count_documents({}) for c in checks)
    found = sum(c.count_documents({"result": "found"}) for c in checks)
    companies = db["jobs"].distinct("company", {"source": {"$in": list(REMOTE_BOARD_SOURCES)}})
    all_companies = len([c for c in companies if c])
    boards = db["ats_boards"]
    live = {"status": "verified", "enabled": True}
    open_jobs = list(boards.aggregate([{"$match": live}, {"$group": {"_id": None, "n": {"$sum": {"$ifNull": ["$open_jobs", 0]}}}}]))
    return AtsSummary(
        companies_checked=checked,
        companies_found=found,
        hit_rate=round(100 * found / checked, 1) if checked else 0.0,
        companies_left=max(0, all_companies - checked),
        boards_by_provider=_counts(boards, "provider"),
        boards_by_status=_counts(boards, "status"),
        live_by_provider=_counts(boards, "provider", live),
        live_open_jobs=int(open_jobs[0]["n"]) if open_jobs else 0,
        seed_boards_checked=boards.count_documents({"discovered_via": {"$regex": "^seed:"}}),
    )


@router.get("/boards", response_model=list[AtsBoardOut])
def list_boards(
    provider: str | None = Query(None),
    status: str | None = Query(None, description="verified | unverified | empty | not_found"),
    limit: int = Query(100, ge=1, le=1000),
) -> list[AtsBoardOut]:
    match: dict = {}
    if provider:
        match["provider"] = provider
    if status:
        match["status"] = status
    # most open jobs first (boards never counted last), then by company name
    rows = _db()["ats_boards"].aggregate([
        {"$match": match},
        {"$addFields": {"_has": {"$cond": [{"$eq": [{"$ifNull": ["$open_jobs", None]}, None]}, 0, 1]},
                        "_name": {"$toLower": {"$ifNull": ["$company_name", ""]}}}},  # case does not decide first, like Postgres
        {"$sort": {"_has": -1, "open_jobs": -1, "_name": 1, "company_name": 1, "_id": 1}},
        {"$limit": limit},
    ])
    return [to_model(AtsBoardOut, r) for r in rows]
