"""
Admin pages (admins only: users.is_admin; others get 403).

  GET /v1/admin/users  -> every user: name, email, admin or not, joined, last sign-in, last active.
                          Never a password or its hash.
  GET /v1/admin/quality, POST /v1/admin/quality/run -> quality gates (plan section 10, app/quality.py)
  GET /v1/admin/reports?kind=daily|weekly[&id=][&refresh=true], POST /v1/admin/reports/run -> the Reports page (app/reports.py)
  GET /v1/admin/audit  -> the audit log (app/audit.py): who changed what, when; filters action, entity, user
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from app.auth import require_admin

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
def list_users() -> list[AdminUserOut]:
    from app.mongo.client import main_db

    users = main_db()["users"].find().sort("created_at", -1)
    return [
        AdminUserOut(id=u.get("id", u["_id"]), email=u["email"], name=u.get("name"), is_admin=bool(u.get("is_admin")),
                     created_at=u["created_at"], last_login_at=u.get("last_login_at"), last_seen_at=u.get("last_seen_at"))
        for u in users
    ]


@router.get("/audit")
def audit_log(action: str | None = Query(default=None, max_length=60, pattern=r"^[a-z_.]+$"),
              entity_type: str | None = Query(default=None, max_length=40),
              entity_id: str | None = Query(default=None, max_length=200),
              user_id: int | None = None,
              page: int = Query(default=1, ge=1), page_size: int = Query(default=50, ge=1, le=200)) -> dict:
    """Admins: the audit log (app/audit.py), newest first. action "requirement" matches every requirement.* action."""
    from app import audit
    from app.mongo.client import main_db

    out = audit.query(action, entity_type, entity_id, user_id, page, page_size)
    users = {u["_id"]: u for u in main_db()["users"].find({"_id": {"$in": list({i["user_id"] for i in out["items"]
                                                                              if i.get("user_id") is not None})}},
                                                      {"name": 1, "email": 1})}
    for i in out["items"]:
        u = users.get(i.get("user_id"))
        i["user_name"] = (u.get("name") or u.get("email")) if u else None
    return out


@router.get("/quality")
def quality_report() -> dict:
    """Admins: the latest quality-gates report (app/quality.py; plan section 10), or {"report": None}."""
    from app import quality

    doc = quality.latest()
    if doc is None:
        return {"report": None}
    return {"report": {**{k: v for k, v in doc.items() if k != "_id"}, "id": doc["_id"], "at": doc["at"].isoformat()}}


@router.post("/quality/run")
def quality_run(user=Depends(require_admin)) -> dict:
    """Admins: measure the automatic gates now (about a few seconds) and save the report."""
    from app import audit, quality

    rep = quality.run(log=lambda *_: None)
    audit.record("quality.run", user, "quality_report", rep.get("id"),
                 note=f"{rep['passed']} pass, {rep['failed']} fail, {rep['needs_labels']} need labels")
    return {"report": {**rep, "at": rep["at"].isoformat()}}


@router.get("/reports")
def reports_get(kind: str = Query("weekly", pattern="^(daily|weekly)$"), id: str | None = None,
                refresh: bool = False) -> dict:
    """Admins: the live report (built now, kept 5 minutes; refresh=true builds it again), or a saved one (`id`), and
    the list of saved ones."""
    from fastapi import HTTPException

    from app import reports

    if id:
        doc = reports.get(id)
        if doc is None:
            raise HTTPException(404, "report not found")
    else:
        doc = reports.live(kind, refresh=refresh)
    return {"kind": kind, "report": reports.public(doc), "history": reports.history(kind)}


class ReportRun(BaseModel):
    kind: str = "weekly"


@router.post("/reports/run")
def reports_run(body: ReportRun, user=Depends(require_admin)) -> dict:
    """Admins: build the report now (a few seconds) and save a copy in the history (it replaces today's copy)."""
    from fastapi import HTTPException

    from app import audit, reports

    if body.kind not in reports.KINDS:
        raise HTTPException(422, "kind must be daily or weekly")
    rep = reports.run(body.kind, log=lambda *_: None, bell=False)
    audit.record("reports.run", user, "analysis_report", rep["_id"], note=body.kind)
    return {"kind": body.kind, "report": reports.public(rep), "history": reports.history(body.kind)}
