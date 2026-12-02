"""
Company entity resolution API (app/companies/entities.py, rekey.py). Admins only.

    GET  /v1/admin/companies/suggestions     pairs that may be one company (same core name, acronym, one name starts
                                             the other), most jobs first: a person decides
    GET  /v1/admin/companies/aliases         names merged into another, how (auto:domain / auto:board / admin), evidence
    GET  /v1/admin/companies/search?q=       companies by name (for a manual merge)
    GET  /v1/admin/companies/preview         what a merge would move (openings, opportunities, requirements, ...)
    POST /v1/admin/companies/merge           {from_key, to_key}: same company; the stored data moves at once
    POST /v1/admin/companies/separate        {key, other}: different companies; never merged again automatically
    POST /v1/admin/companies/scan            find merges with evidence and rebuild the suggestions now
Every merge / separate is in the audit log.
"""

from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.auth import require_admin

router = APIRouter(prefix="/v1/admin/companies", tags=["companies"], dependencies=[Depends(require_admin)])


def _mdb():
    from app.mongo.client import main_db

    return main_db()


def _name(key: str) -> str:
    row = _mdb()["demand_companies"].find_one({"_id": key}, {"company": 1})
    return (row or {}).get("company") or key


@router.get("/suggestions")
def suggestions(limit: int = Query(default=100, ge=1, le=500)) -> list[dict]:
    from app.companies import entities

    rows = list(_mdb()[entities.SUGGESTIONS].find())
    rows.sort(key=lambda r: -((r.get("a_jobs") or 0) + (r.get("b_jobs") or 0)))
    return [{**{k: v for k, v in r.items() if k not in ("_id", "at")}, "id": r["_id"]} for r in rows[:limit]]


@router.get("/aliases")
def aliases() -> list[dict]:
    from app.companies import entities

    out = []
    for r in _mdb()[entities.ALIASES].find().sort("at", -1):
        out.append({"key": r["_id"], "to": r["to"], "to_name": _name(r["to"]), "how": r.get("how"),
                    "evidence": r.get("evidence") or {}, "by_user": r.get("by_user"),
                    "at": r["at"].isoformat() if r.get("at") else None})
    return out


@router.get("/search")
def search(q: str = Query(min_length=2, max_length=80)) -> list[dict]:
    rows = _mdb()["demand_companies"].find({"company": {"$regex": re.escape(q.strip()), "$options": "i"}},
                                            {"company": 1}).limit(20)
    return [{"key": r["_id"], "name": r.get("company") or r["_id"]} for r in rows]


class MergeIn(BaseModel):
    from_key: str = Field(min_length=1, max_length=200)
    to_key: str = Field(min_length=1, max_length=200)


class SeparateIn(BaseModel):
    key: str = Field(min_length=1, max_length=200)
    other: str | None = Field(default=None, max_length=200)


@router.get("/preview")
def preview(from_key: str = Query(min_length=1, max_length=200), to_key: str = Query(min_length=1, max_length=200)) -> dict:
    """What "Same company" would move, before anything changes (the page asks to confirm with these numbers)."""
    from app.companies import rekey

    return rekey.preview(from_key, to_key)


@router.post("/merge")
def merge(body: MergeIn, user=Depends(require_admin)) -> dict:
    from app import audit
    from app.companies import entities, rekey

    out = entities.merge(body.from_key, body.to_key, "admin", getattr(user, "id", None))
    if not out.get("merged"):
        raise HTTPException(status_code=409, detail=out.get("reason") or "not merged")
    moved = rekey.rekey(only={out["from"]}, log=lambda *_: None)
    audit.record("company.merged", user, "company", out["to"], changes={"same_as": [None, out["from"]]},
                 note=f"{_name(out['to'])}: data moved ({moved['ledger_moved'] + moved['ledger_joined']} openings, "
                      f"{moved['triggers_moved'] + moved['triggers_joined']} opportunities)")
    return {**out, "moved": moved}


@router.post("/separate")
def separate(body: SeparateIn, user=Depends(require_admin)) -> dict:
    from app import audit
    from app.companies import entities

    out = entities.separate(body.key, body.other, getattr(user, "id", None))
    audit.record("company.separated", user, "company", out["key"], changes={"different_from": [None, out["other"]]})
    return out


@router.post("/scan")
def scan(user=Depends(require_admin)) -> dict:
    from app import audit
    from app.companies import entities, rekey

    found = entities.scan(log=lambda *_: None)
    moved = rekey.rekey(log=lambda *_: None)
    audit.record("company.scan", user, "companies", None, note=f"{found['auto_merged']} merged with evidence, "
                                                               f"{found['suggestions']} suggestions")
    return {"scan": found, "rekey": moved}
