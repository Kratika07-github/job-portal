"""
Global Demand Command Center API (app/demand/command_center.py; plan section 9). Read only, every signed-in user.

    GET /v1/command-center?days=30&role_family=&country=&source=&offshore=
        funnel (market signals -> unique openings -> offshore fits -> buyer-confirmed), per skill area and country,
        open opportunities, the top 10 of the queue (shaped like /v1/opportunities items), filter values
    GET /v1/command-center/segments?days=90&by=role_family,client_type
        the Demand Opportunity Matrix (app/demand/segments.py): openings, fits and sales results per segment
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Query

from app.demand import command_center

router = APIRouter(tags=["command-center"])


@router.get("/v1/command-center")
def overview(
    days: int = Query(default=30, ge=1, le=90, description="openings first seen in the last N days (ledger keeps 90)"),
    role_family: str | None = Query(default=None, max_length=40),
    country: str | None = Query(default=None, max_length=80, description='a country, or "unknown"'),
    source: str | None = Query(default=None, max_length=40, pattern=r"^[a-z0-9_]+$"),
    offshore: Literal["fits", "Eligible", "Likely", "Unconfirmed", "Review", "Location limited", "Restricted",
                      "unassessed"] | None = None,
) -> dict:
    from app import cache
    from app.routes.opportunities import _summary

    def compute() -> dict:
        out = command_center.overview(days, role_family, country, source, offshore)
        out["queue"] = [_summary(t) for t in out["queue"]]
        return out

    return cache.get_or_set(("command-center", days, role_family, country, source, offshore), compute)


@router.get("/v1/command-center/segments")
def segments(
    days: int = Query(default=90, ge=7, le=90),
    by: str = Query(default="role_family,client_type", max_length=80,
                    description="1-3 of role_family, country, client_type, engagement (comma-separated)"),
) -> dict:
    """Demand Opportunity Matrix (plan 5.1): openings, offshore fits and sales results per segment."""
    from fastapi import HTTPException

    from app.demand import segments as seg

    dims = tuple(d.strip() for d in by.split(",") if d.strip())
    bad = [d for d in dims if d not in seg.DIMENSIONS]
    if bad or not dims or len(dims) > 3:
        raise HTTPException(status_code=422, detail=f"by: 1-3 of {', '.join(seg.DIMENSIONS)}")
    from app import cache

    return cache.get_or_set(("segments", days, dims), lambda: seg.matrix(days, dims))
