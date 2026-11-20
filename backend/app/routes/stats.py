from fastapi import APIRouter, Depends
from sqlalchemy import and_, case, distinct, func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Job, Source
from app.schemas import Completeness, NameCount, SourceCount, Stats

router = APIRouter(prefix="/v1/stats", tags=["stats"])

# Field name shown in the UI -> model column
COMPLETENESS_FIELDS = {
    "company": Job.company,
    "location": Job.location_raw,
    "countries": Job.countries_allowed,
    "employment": Job.employment_type,
    "salary": Job.salary_min,
    "tags": Job.tags,
    "description": Job.description,
    "apply_url": Job.apply_url,
    "posted": Job.posted_at,
}
TEXT_COLUMNS = {"company", "location", "countries", "employment", "tags", "description", "apply_url"}


def _filled(name: str, col):
    cond = col.is_not(None)
    if name in TEXT_COLUMNS:
        cond = and_(cond, col != "")
    return func.sum(case((cond, 1), else_=0))


@router.get("", response_model=Stats)
def get_stats(db: Session = Depends(get_db)) -> Stats:
    sources = {s.name: s for s in db.scalars(select(Source).order_by(Source.id)).all()}
    display = lambda name: sources[name].display_name if name in sources else name  # noqa: E731

    total = db.scalar(select(func.count()).select_from(Job)) or 0
    unique_companies = db.scalar(select(func.count(distinct(func.lower(Job.company)))).where(Job.company.is_not(None))) or 0

    by_source_rows = db.execute(select(Job.source, func.count()).group_by(Job.source).order_by(func.count().desc())).all()
    by_source = [SourceCount(source=s, display_name=display(s), count=c) for s, c in by_source_rows]

    comp_cols = [_filled(n, c).label(n) for n, c in COMPLETENESS_FIELDS.items()]
    comp_rows = db.execute(select(Job.source, func.count().label("total"), *comp_cols).group_by(Job.source)).all()
    completeness = []
    for row in comp_rows:
        m = row._mapping
        n = m["total"] or 1
        completeness.append(
            Completeness(
                source=m["source"],
                display_name=display(m["source"]),
                total=m["total"],
                fields={f: round(100 * (m[f] or 0) / n) for f in COMPLETENESS_FIELDS},
            )
        )

    dup_key = func.concat(func.lower(func.coalesce(Job.company, "")), "|", func.lower(func.coalesce(Job.title, "")))
    dup_sub = (
        select(dup_key.label("k"))
        .group_by(dup_key)
        .having(func.count(distinct(Job.source)) > 1)
        .subquery()
    )
    cross_dups = db.scalar(select(func.count()).select_from(dup_sub)) or 0

    loc_rows = db.execute(
        select(Job.location_raw, func.count())
        .where(Job.location_raw.is_not(None), Job.location_raw != "")
        .group_by(Job.location_raw)
        .order_by(func.count().desc())
        .limit(10)
    ).all()
    company_rows = db.execute(
        select(Job.company, func.count())
        .where(Job.company.is_not(None), Job.company != "")
        .group_by(Job.company)
        .order_by(func.count().desc())
        .limit(10)
    ).all()

    last_sync = max((s.last_sync_at for s in sources.values() if s.last_sync_at), default=None)

    return Stats(
        total_jobs=total,
        unique_companies=unique_companies,
        active_sources=sum(1 for s in sources.values() if s.enabled),
        cross_source_duplicates=cross_dups,
        last_sync_at=last_sync,
        by_source=by_source,
        completeness=completeness,
        top_locations=[NameCount(name=n, count=c) for n, c in loc_rows],
        top_companies=[NameCount(name=n, count=c) for n, c in company_rows],
    )
