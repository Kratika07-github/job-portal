"""
Agent 5 offers forecast and pipeline gap API (app/forecast/offers.py; plan 8: /v1/forecast/*). Read only, every
signed-in user.

    GET /v1/forecast/pipeline-gap     this month: target, offers so far, expected from the pipeline, gap, openings
                                      needed, recommendations
    GET /v1/forecast/offers           the open pipeline: each requirement with its chance (p) and open positions (q)
"""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(tags=["forecast"])


@router.get("/v1/forecast/pipeline-gap")
def pipeline_gap() -> dict:
    from app import cache
    from app.forecast import offers

    return cache.get_or_set(("pipeline-gap",), offers.month_view)


@router.get("/v1/forecast/offers")
def forecast_offers() -> dict:
    from datetime import datetime, timezone

    from app.forecast import offers

    today = datetime.now(timezone.utc).date()
    items, probs = offers.pipeline(today)
    exp, low, high = offers.expected(items)
    return {"expected": exp, "range": [low, high], "probabilities": probs, "items": items}
