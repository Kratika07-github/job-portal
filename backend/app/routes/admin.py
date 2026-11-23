"""
Admin pages (admins only: users.is_admin; others get 403).

  GET /v1/admin/users  -> every user: name, email, admin or not, joined, last sign-in, last active.
                          Never a password or its hash.
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import require_admin
from app.db import get_db
from app.models import User

router = APIRouter(prefix="/v1/admin", tags=["admin"], dependencies=[Depends(require_admin)])


class AdminUserOut(BaseModel):
    id: int
    email: str
    name: str | None
    is_admin: bool
    created_at: datetime
    last_login_at: datetime | None
    last_seen_at: datetime | None


@router.get("/users", response_model=list[AdminUserOut])
def list_users(db: Session = Depends(get_db)) -> list[AdminUserOut]:
    users = db.scalars(select(User).order_by(User.created_at.desc())).all()
    return [
        AdminUserOut(id=u.id, email=u.email, name=u.name, is_admin=bool(u.is_admin), created_at=u.created_at,
                     last_login_at=u.last_login_at, last_seen_at=u.last_seen_at)
        for u in users
    ]
