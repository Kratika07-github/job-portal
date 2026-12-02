"""
Confirmed Requirements API (app/demand/requirements.py). Every route needs sign-in (router dependency in main.py).

    POST /v1/requirements                    add one (any signed-in user): status pending_review, admins get a bell
    GET  /v1/requirements                    list (filters: status | "open" | "active", role_family, company,
                                             trigger_id; paged, at most 100 a page); pending first, then newest
    GET  /v1/requirements/skill-options      the ontology skills (id, label, platform) for the form's skill picker
    GET  /v1/requirements/summary            buyer-confirmed requirements and positions, per status / skill area / month
    GET  /v1/requirements/{id}               one requirement: facts, buyer contact, history, its sales steps
    PATCH /v1/requirements/{id}              correct facts: anyone while pending_review, admins after; never when final
    POST /v1/requirements/{id}/status        {status, note}: confirmed / rejected / cancelled admins only (403),
                                             a step not allowed now 409, a missing reason 422

There is no DELETE: a wrong entry is rejected or cancelled with a note (kept for the record).
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app import auth
from app.demand import requirements as req

router = APIRouter(prefix="/v1/requirements", tags=["requirements"])

Answer = Literal["yes", "no", "unknown"]
Engagement = Literal["offshore_subcontract", "staff_augmentation", "contract", "contract_to_hire",
                     "fixed_scope_project", "permanent_placement", "other"]
Channel = Literal["email", "linkedin", "phone", "vendor_portal", "meeting", "referral", "other"]
Status = Literal["pending_review", "confirmed", "sourcing", "submitted", "on_hold", "filled", "cancelled", "rejected"]


class Rate(BaseModel):
    amount: float
    currency: str = Field(min_length=3, max_length=3)
    unit: Literal["hour", "day", "week", "month", "year"]


class RequirementFacts(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    role_family: str | None = Field(default=None, max_length=60)
    skills_mandatory: list[str] | None = Field(default=None, max_length=30)
    skills_preferred: list[str] | None = Field(default=None, max_length=30)
    other_skills: list[str] | None = Field(default=None, max_length=20)
    positions: int | None = Field(default=None, ge=1, le=500, description="as the buyer said it; empty = not given")
    engagement_model: Engagement | None = None
    india_delivery: Answer | None = None
    vendor_accepted: Answer | None = None
    rate: Rate | None = None
    start_date: str | None = Field(default=None, description="YYYY-MM-DD")
    duration_months: int | None = Field(default=None, ge=1, le=60)
    delivery_note: str | None = Field(default=None, max_length=500)
    buyer_contact_id: int | None = None
    buyer_name: str | None = Field(default=None, max_length=200)
    buyer_role: str | None = Field(default=None, max_length=200)
    confirmed_via: Channel | None = None
    buyer_said_on: str | None = Field(default=None, description="YYYY-MM-DD, default today, never in the future")
    job_ids: list[int] | None = Field(default=None, max_length=50)
    note: str | None = Field(default=None, max_length=2000)


class RequirementIn(RequirementFacts):
    title: str = Field(min_length=2, max_length=200)
    trigger_id: int | None = None
    company: str | None = Field(default=None, max_length=200)
    company_key: str | None = Field(default=None, max_length=200)


class StatusIn(BaseModel):
    status: Status
    note: str | None = Field(default=None, max_length=2000)


def _values(body: BaseModel, exclude_unset: bool) -> dict:
    values = body.model_dump(exclude_unset=exclude_unset)
    if values.get("rate") is not None:
        values["rate"] = dict(values["rate"])
    return values


def _call(fn, *args):
    try:
        return fn(*args)
    except req.RequirementError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except req.StatusError as exc:
        raise HTTPException(status_code=403 if exc.admin_only else 409, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Requirement not found") from exc


@router.post("", status_code=201)
def add_requirement(body: RequirementIn, user=Depends(auth.require_user)) -> dict:
    return _call(req.create, _values(body, exclude_unset=False), user)


@router.get("")
def list_requirements(
    status: Literal["open", "active", "pending_review", "confirmed", "sourcing", "submitted", "on_hold", "filled",
                    "cancelled", "rejected"] | None = None,
    role_family: str | None = Query(default=None, max_length=60),
    company: str | None = Query(default=None, max_length=200),
    trigger_id: int | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
) -> dict:
    return req.list_requirements(status, role_family, company, trigger_id, page, page_size)


@router.get("/skill-options")
def skill_options() -> list[dict]:
    """The ontology skills for the form's skill picker (id, label, platform, specialization, synonyms as in JDs)."""
    from app.intel.ontology import SKILLS

    return [{"id": k.id, "label": k.label, "platform": k.platform, "spec": k.spec, "synonyms": list(k.synonyms)}
            for k in SKILLS]


@router.get("/summary")
def requirements_summary() -> dict:
    return req.summary()


@router.get("/{requirement_id}")
def get_requirement(requirement_id: int, user=Depends(auth.require_user)) -> dict:
    out = _call(req.get, requirement_id)
    return {**out, "allowed_steps": req.allowed_steps(out["status"], bool(user.is_admin))}


@router.patch("/{requirement_id}")
def edit_requirement(requirement_id: int, body: RequirementFacts, user=Depends(auth.require_user)) -> dict:
    return _call(req.update, requirement_id, _values(body, exclude_unset=True), user)


@router.post("/{requirement_id}/status")
def change_requirement_status(requirement_id: int, body: StatusIn, user=Depends(auth.require_user)) -> dict:
    return _call(req.change_status, requirement_id, body.status, body.note, user)
