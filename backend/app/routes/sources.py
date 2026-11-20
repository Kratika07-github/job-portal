from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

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
