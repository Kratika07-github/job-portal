"""
Admin notifications (the bell). Admins only; each admin has their own read / mute state.

    GET  /v1/notifications                 latest 30 (+ unread count, kinds, muted kinds)
    GET  /v1/notifications/unread-count    for the badge (polled every minute)
    POST /v1/notifications/{id}/read
    POST /v1/notifications/read-all
    PUT  /v1/notifications/muted           {"kinds": [...]}
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from app import notify
from app.auth import require_admin
from app.mongo.docs import Doc

router = APIRouter(prefix="/v1/notifications", tags=["notifications"], dependencies=[Depends(require_admin)])


@router.get("")
def list_notifications(limit: int = Query(30, ge=1, le=100), user: Doc = Depends(require_admin)) -> dict:
    return {"items": notify.latest(user, limit), "unread": notify.unread_count(user), "kinds": notify.KINDS,
            "muted": list(user.get("notify_muted") or [])}


@router.get("/unread-count")
def unread(user: Doc = Depends(require_admin)) -> dict:
    return {"unread": notify.unread_count(user)}


@router.post("/read-all")
def read_all(user: Doc = Depends(require_admin)) -> dict:
    return {"ok": True, "changed": notify.mark_read(user)}


@router.post("/{notification_id}/read")
def read_one(notification_id: int, user: Doc = Depends(require_admin)) -> dict:
    return {"ok": True, "changed": notify.mark_read(user, notification_id)}


class MutedIn(BaseModel):
    kinds: list[str]


@router.put("/muted")
def muted(body: MutedIn, user: Doc = Depends(require_admin)) -> dict:
    return {"muted": notify.set_muted(user, body.kinds)}
