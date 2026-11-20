from fastapi import APIRouter, Depends, Query
from sqlalchemy import distinct, func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import AtsBoard, AtsCompanyCheck, Job
from app.schemas import AtsBoardOut, AtsSummary

router = APIRouter(prefix="/v1/ats", tags=["ats"])

REMOTE_BOARD_SOURCES = ("himalayas", "jobicy", "remoteok")


@router.get("/summary", response_model=AtsSummary)
def ats_summary(db: Session = Depends(get_db)) -> AtsSummary:
    checked = db.scalar(select(func.count()).select_from(AtsCompanyCheck)) or 0
    found = db.scalar(select(func.count()).select_from(AtsCompanyCheck).where(AtsCompanyCheck.result == "found")) or 0
    all_companies = db.scalar(
        select(func.count(distinct(Job.company))).where(
            Job.company.is_not(None), Job.company != "", Job.source.in_(REMOTE_BOARD_SOURCES)
        )
    ) or 0
    by_provider = dict(db.execute(select(AtsBoard.provider, func.count()).group_by(AtsBoard.provider)).all())
    by_status = dict(db.execute(select(AtsBoard.status, func.count()).group_by(AtsBoard.status)).all())
    live = (AtsBoard.status == "verified", AtsBoard.enabled.is_(True))
    live_by_provider = dict(
        db.execute(select(AtsBoard.provider, func.count()).where(*live).group_by(AtsBoard.provider)).all()
    )
    live_open_jobs = db.scalar(select(func.coalesce(func.sum(AtsBoard.open_jobs), 0)).where(*live)) or 0
    seed_checked = db.scalar(
        select(func.count()).select_from(AtsBoard).where(AtsBoard.discovered_via.like("seed:%"))
    ) or 0
    return AtsSummary(
        companies_checked=checked,
        companies_found=found,
        hit_rate=round(100 * found / checked, 1) if checked else 0.0,
        companies_left=max(0, all_companies - checked),
        boards_by_provider=by_provider,
        boards_by_status=by_status,
        live_by_provider=live_by_provider,
        live_open_jobs=int(live_open_jobs),
        seed_boards_checked=seed_checked,
    )


@router.get("/boards", response_model=list[AtsBoardOut])
def list_boards(
    provider: str | None = Query(None),
    status: str | None = Query(None, description="verified | unverified | empty | not_found"),
    limit: int = Query(100, ge=1, le=1000),
    db: Session = Depends(get_db),
) -> list[AtsBoardOut]:
    q = select(AtsBoard)
    if provider:
        q = q.where(AtsBoard.provider == provider)
    if status:
        q = q.where(AtsBoard.status == status)
    rows = db.scalars(q.order_by(AtsBoard.open_jobs.desc().nulls_last(), AtsBoard.company_name).limit(limit)).all()
    return [AtsBoardOut.model_validate(r) for r in rows]
