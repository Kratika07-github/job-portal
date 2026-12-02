"""
Global Demand Command Center API (app/demand/command_center.py; plan section 9). Read only, every signed-in user.

    GET /v1/command-center?days=30&role_family=&country=&source=&offshore=
        funnel (market signals -> unique openings -> offshore fits -> buyer-confirmed), per skill area and country,
        open opportunities, the top 10 of the queue (shaped like /v1/opportunities items), filter values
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
    from app.routes.opportunities import _summary

    out = command_center.overview(days, role_family, country, source, offshore)
    out["queue"] = [_summary(t) for t in out["queue"]]
    return out
