"""Dashboard numbers on MongoDB (aggregations in app/mongo/web.py). Same answer as before."""

from fastapi import APIRouter

from app.mongo import web
from app.schemas import Completeness, NameCount, SourceCount, Stats

router = APIRouter(prefix="/v1/stats", tags=["stats"])


@router.get("", response_model=Stats)
def get_stats() -> Stats:
    s = web.stats()
    sources = {src["name"]: src for src in s["sources"]}
    display = lambda name: (sources.get(name) or {}).get("display_name") or name  # noqa: E731
    completeness = []
    for row in s["completeness"]:
        n = row["total"] or 1
        completeness.append(Completeness(source=row["_id"], display_name=display(row["_id"]), total=row["total"],
                                         fields={f: round(100 * (row.get(f) or 0) / n) for f in web.COMPLETENESS_FIELDS}))
    last_sync = max((src["last_sync_at"] for src in s["sources"] if src.get("last_sync_at")), default=None)
    return Stats(
        total_jobs=s["total"],
        unique_companies=s["unique_companies"],
        active_sources=sum(1 for src in s["sources"] if src.get("enabled")),
        cross_source_duplicates=s["cross_dups"],
        last_sync_at=last_sync,
        by_source=[SourceCount(source=name, display_name=display(name), count=c) for name, c in s["by_source"]],
        completeness=completeness,
        top_locations=[NameCount(name=n, count=c) for n, c in s["top_locations"]],
        top_companies=[NameCount(name=n, count=c) for n, c in s["top_companies"]],
    )
