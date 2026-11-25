from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import require_admin
from app.db import get_db
from app.ingest.service import is_sync_running, run_sync
from app.models import Source, SyncRun
from app.schemas import SourceOut, SourcesResponse, SyncStarted

router = APIRouter(prefix="/v1/sources", tags=["sources"])


@router.get("", response_model=SourcesResponse)
def list_sources(db: Session = Depends(get_db)) -> SourcesResponse:
    from app.scheduler import _anchors, get_schedule, plan, scheduler_running

    rows = db.scalars(select(Source).order_by(Source.id)).all()
    last_new = {
        src: new for src, new in db.execute(
            select(SyncRun.source, SyncRun.jobs_new)
            .where(SyncRun.status == "ok")
            .order_by(SyncRun.source, SyncRun.started_at.desc())
            .distinct(SyncRun.source)
        ).all()
    }
    on = scheduler_running()
    timing = {p["source"]: p for p in plan(db, get_schedule(), anchors=_anchors)} if on else {}
    out = []
    for r in rows:
        item = SourceOut.model_validate(r)
        item.last_new_jobs = last_new.get(r.name)
        if r.name in timing:
            item.schedule_hours = timing[r.name]["every_hours"]
            item.next_run_at = timing[r.name]["next_run_at"]
        out.append(item)
    return SourcesResponse(sync_running=is_sync_running(), scheduler_on=on, sources=out)


def _background_sync() -> None:
    try:
        run_sync()
    except RuntimeError as exc:  # e.g. another sync started at the same moment
        print(f"sync not started: {exc}")


@router.post("/sync", response_model=SyncStarted, status_code=202)
def start_sync(background: BackgroundTasks) -> SyncStarted:
    """Start fetching all enabled sources in the background. Poll GET /v1/sources for progress."""
    if is_sync_running():
        raise HTTPException(status_code=409, detail="A sync is already running")
    background.add_task(_background_sync)
    return SyncStarted(started=True, message="Sync started. Poll GET /v1/sources for status.")


@router.get("/health")
def source_health(db: Session = Depends(get_db)) -> dict:
    """Problems per source (failing, stale, quiet, paused), worst first. Shown on the Sources page."""
    from app.ingest.health import check
    from app.scheduler import get_schedule

    problems = check(db, get_schedule())
    return {
        "ok": not any(p["level"] in ("critical", "warning") for p in problems),
        "counts": {lvl: sum(p["level"] == lvl for p in problems) for lvl in ("critical", "warning", "info")},
        "problems": problems,
    }


class SourceUpdate(BaseModel):
    priority: Literal["high", "normal", "low"] | None = None
    access_status: Literal["approved", "paused", "blocked"] | None = None


@router.patch("/{name}", response_model=SourceOut, dependencies=[Depends(require_admin)])
def update_source(name: str, body: SourceUpdate, db: Session = Depends(get_db)) -> SourceOut:
    """Admins: set a source's priority or access status (paused / blocked sources are not fetched)."""
    src = db.scalar(select(Source).where(Source.name == name))
    if src is None:
        raise HTTPException(status_code=404, detail="No such source")
    if body.priority is not None:
        src.priority = body.priority
    if body.access_status is not None:
        src.access_status = body.access_status
    db.commit()
    return SourceOut.model_validate(src)


class BoardIn(BaseModel):
    provider: str = Field(min_length=2, max_length=20)
    slug: str = Field(min_length=1, max_length=200)
    company_name: str | None = Field(default=None, max_length=200)


@router.post("", status_code=201, dependencies=[Depends(require_admin)])
def add_board(body: BoardIn, db: Session = Depends(get_db)) -> dict:
    """
    Admins: add one company board to a source that has boards (Greenhouse, Lever, Ashby, Workday, Personio,
    Teamtailor, ...), e.g. {"provider": "greenhouse", "slug": "stripe"}. The board is checked first (one request,
    robots.txt respected by the connector): it is switched on only when it lists open jobs.
    """
    from datetime import datetime, timezone

    from app.config import get_settings
    from app.ingest.connectors import make_session
    from app.ingest.service import ALL_ATS
    from app.models import AtsBoard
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
    if db.scalar(select(AtsBoard).where(AtsBoard.provider == provider, AtsBoard.slug == slug)):
        raise HTTPException(status_code=409, detail=f"{provider}/{slug} is already in the registry")
    try:
        open_jobs = total(make_session(get_settings().user_agent), provider, slug)
    except KeyError:
        raise HTTPException(status_code=400, detail=f"Boards for '{provider}' are added with the CLI tools") from None
    if open_jobs is None:
        raise HTTPException(status_code=502, detail=f"{provider}/{slug} did not answer: try again later")
    found = open_jobs > 0
    board = AtsBoard(
        provider=provider, slug=slug, company_name=(body.company_name or slug).strip(), board_name=None,
        status="verified" if found else "empty", verify_reason="added by an admin (POST /v1/sources)",
        discovered_via="manual:api", enabled=found, open_jobs=open_jobs,
        last_checked_at=datetime.now(timezone.utc),
    )
    db.add(board)
    db.commit()
    return {"provider": provider, "slug": slug, "open_jobs": open_jobs, "status": board.status, "enabled": found}
