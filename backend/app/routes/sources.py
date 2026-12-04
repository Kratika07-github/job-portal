from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field
from app.auth import require_admin
from app.ingest.service import is_sync_running, run_sync
from app.mongo.docs import to_model
from app.schemas import SourceOut, SourcesResponse, SyncStarted

router = APIRouter(prefix="/v1/sources", tags=["sources"])


def _db():
    from app.mongo.client import main_db

    return main_db()


def _last_new_jobs() -> dict[str, int]:
    """Source -> jobs_new of its latest successful run (both clusters)."""
    from app.mongo import router as storage

    latest: dict[str, tuple] = {}
    for col in storage.collections_for_read("sync_runs"):
        for r in col.aggregate([{"$match": {"status": "ok"}}, {"$sort": {"started_at": -1}},
                                {"$group": {"_id": "$source", "at": {"$first": "$started_at"}, "new": {"$first": "$jobs_new"}}}]):
            if r["_id"] not in latest or r["at"] > latest[r["_id"]][0]:
                latest[r["_id"]] = (r["at"], r["new"])
    return {k: v[1] for k, v in latest.items()}


@router.get("", response_model=SourcesResponse)
def list_sources() -> SourcesResponse:
    from app.scheduler import _anchors, get_schedule, plan, scheduler_running

    rows = list(_db()["sources"].find().sort("id", 1))
    last_new = _last_new_jobs()
    on = scheduler_running()
    timing = {p["source"]: p for p in plan(None, get_schedule(), anchors=_anchors)} if on else {}
    out = []
    for r in rows:
        item = to_model(SourceOut, r)
        item.last_new_jobs = last_new.get(r["name"])
        if r["name"] in timing:
            item.schedule_hours = timing[r["name"]]["every_hours"]
            item.next_run_at = timing[r["name"]]["next_run_at"]
        out.append(item)
    from app.ingest.service import is_stopping

    return SourcesResponse(sync_running=is_sync_running(), sync_stopping=is_stopping(), scheduler_on=on, sources=out)


def _background_sync() -> None:
    try:
        run_sync()
    except RuntimeError as exc:  # e.g. another sync started at the same moment
        print(f"sync not started: {exc}")


@router.post("/sync", response_model=SyncStarted, status_code=202)
def start_sync(background: BackgroundTasks, user=Depends(require_admin)) -> SyncStarted:
    """Start fetching all enabled sources in the background. Poll GET /v1/sources for progress."""
    if is_sync_running():
        raise HTTPException(status_code=409, detail="A sync is already running")
    from app.mongo import guard

    if guard.fetch_paused():
        raise HTTPException(status_code=503, detail="Fetching is paused: the database is nearly full. It starts again "
                                                    "by itself once there is room (see Agents Health).")
    background.add_task(_background_sync)
    from app import audit

    audit.record("fetch.started", user, "sources", "all", note="Fetch latest jobs button")
    return SyncStarted(started=True, message="Sync started. Poll GET /v1/sources for status.")


@router.post("/sync/stop", response_model=SyncStarted)
def stop_sync(user=Depends(require_admin)) -> SyncStarted:
    """Stop the running fetch: the source being fetched finishes and saves what it read; the others wait for the
    next fetch (by hand or the scheduler)."""
    from app import audit
    from app.ingest.service import request_stop

    if not request_stop():
        raise HTTPException(status_code=409, detail="No fetch is running")
    audit.record("fetch.stopped", user, "sources", "all", note="Stop button")
    return SyncStarted(started=False, message="Stopping: the source being fetched finishes first.")


@router.get("/health")
def source_health() -> dict:
    """Problems per source (failing, stale, quiet, paused), worst first. Shown on the Sources page."""
    from app.ingest.health import check
    from app.scheduler import get_schedule

    problems = check(None, get_schedule())
    return {
        "ok": not any(p["level"] in ("critical", "warning") for p in problems),
        "counts": {lvl: sum(p["level"] == lvl for p in problems) for lvl in ("critical", "warning", "info")},
        "problems": problems,
    }


class SourceUpdate(BaseModel):
    priority: Literal["high", "normal", "low"] | None = None
    access_status: Literal["approved", "paused", "blocked"] | None = None


@router.patch("/{name}", response_model=SourceOut, dependencies=[Depends(require_admin)])
def update_source(name: str, body: SourceUpdate, user=Depends(require_admin)) -> SourceOut:
    """Admins: set a source's priority or access status (paused / blocked sources are not fetched)."""
    from pymongo import ReturnDocument

    change = {k: v for k, v in (("priority", body.priority), ("access_status", body.access_status)) if v is not None}
    col = _db()["sources"]
    before = col.find_one({"name": name}) or {}
    src = (col.find_one_and_update({"name": name}, {"$set": change}, return_document=ReturnDocument.AFTER)
           if change else col.find_one({"name": name}))
    if src is None:
        raise HTTPException(status_code=404, detail="No such source")
    if change:
        from app import audit

        audit.record("source.updated", user, "source", name, changes=audit.diff(before, src, list(change)))
    return to_model(SourceOut, src)


class BoardIn(BaseModel):
    provider: str = Field(min_length=2, max_length=20)
    slug: str = Field(min_length=1, max_length=200)
    company_name: str | None = Field(default=None, max_length=200)


@router.post("", status_code=201, dependencies=[Depends(require_admin)])
def add_board(body: BoardIn, user=Depends(require_admin)) -> dict:
    """
    Admins: add one company board to a source that has boards (Greenhouse, Lever, Ashby, Workday, Personio,
    Teamtailor, ...), e.g. {"provider": "greenhouse", "slug": "stripe"}. The board is checked first (one request,
    robots.txt respected by the connector): it is switched on only when it lists open jobs.
    """
    from datetime import datetime, timezone

    from app.config import get_settings
    from app.ingest.connectors import make_session
    from pymongo.errors import DuplicateKeyError

    from app.ingest.service import ALL_ATS
    from app.mongo import ids
    from app.targets.known_systems import total

    provider = body.provider.strip().lower()
    slug = body.slug.strip()
    if provider not in ALL_ATS:
        raise HTTPException(status_code=400, detail=f"'{provider}' has no boards. One of: {', '.join(sorted(ALL_ATS))}")
    if provider not in ("smartrecruiters", "workday", "oracle", "eightfold", "sitemap"):
        slug = slug.lower()
    if provider in ("personio", "teamtailor"):
        from app.ats import personio, teamtailor

        slug = (personio if provider == "personio" else teamtailor).board_slug(slug)
    boards = _db()["ats_boards"]
    if boards.find_one({"provider": provider, "slug": slug}, {"_id": 1}):
        raise HTTPException(status_code=409, detail=f"{provider}/{slug} is already in the registry")
    try:
        open_jobs = total(make_session(get_settings().user_agent), provider, slug)
    except KeyError:
        raise HTTPException(status_code=400, detail=f"Boards for '{provider}' are added with the CLI tools") from None
    if open_jobs is None:
        raise HTTPException(status_code=502, detail=f"{provider}/{slug} did not answer: try again later")
    found = open_jobs > 0
    now = datetime.now(timezone.utc)
    new_id = ids.next_id(_db(), "ats_boards")
    board = {"_id": new_id, "id": new_id, "provider": provider, "slug": slug,
             "company_name": (body.company_name or slug).strip(), "board_name": None,
             "status": "verified" if found else "empty", "verify_reason": "added by an admin (POST /v1/sources)",
             "discovered_via": "manual:api", "enabled": found, "open_jobs": open_jobs, "discovered_at": now,
             "last_checked_at": now, "last_synced_at": None, "etag": None, "etag_at": None, "seen_ids": None,
             "url_pattern": None}
    try:
        boards.insert_one(board)
    except DuplicateKeyError:  # added a moment ago by someone else
        raise HTTPException(status_code=409, detail=f"{provider}/{slug} is already in the registry") from None
    from app import audit

    audit.record("source.board_added", user, "board", f"{provider}:{slug}",
                 changes={"status": [None, board["status"]], "enabled": [None, found]}, note=body.company_name)
    return {"provider": provider, "slug": slug, "open_jobs": open_jobs, "status": board["status"], "enabled": found}
