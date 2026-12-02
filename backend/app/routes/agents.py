"""
Agents health API (app/agents_health.py; plan section 8: GET /v1/agents/health). Admins only, read only.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app import auth

router = APIRouter(tags=["agents"], dependencies=[Depends(auth.require_admin)])


@router.get("/v1/agents/health")
def agents_health() -> dict:
    from app.agents_health import check

    return check()
