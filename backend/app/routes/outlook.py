"""
Agent 5 (Demand Forecast) API: read only. v0 = weekly trend per skill area (design doc, 1 Dec).

    GET /v1/outlook/trends?weeks=12     weekly new openings, 4-week average, direction per skill area; week health
    GET /v1/outlook/time-to-fill        days jobs stay open per skill area (job index, last 90 days)
    GET /v1/outlook/forecast            v1: next 4 weeks per skill area, only once it is live (else its state)
    GET /v1/outlook/accuracy            v1: past forecasts vs what happened (admins)
"""

from fastapi import APIRouter, Depends, Query

from app import auth

router = APIRouter(tags=["outlook"])


@router.get("/v1/outlook/trends")
def outlook_trends(weeks: int = Query(default=12, ge=8, le=52)) -> dict:
    from app.forecast import trends

    return trends.trends(weeks=weeks)


@router.get("/v1/outlook/time-to-fill")
def outlook_time_to_fill() -> dict:
    from app.forecast import time_to_fill

    return time_to_fill.time_to_fill()


@router.get("/v1/outlook/forecast")
def outlook_forecast() -> dict:
    from app.forecast import forecast

    return forecast.public(forecast.latest())


@router.get("/v1/outlook/accuracy")
def outlook_accuracy(user=Depends(auth.require_admin)) -> list:
    from app.forecast import forecast

    return forecast.accuracy()
