"""
Audit log (System 1 plan, section 8: "each endpoint must enforce ... audit logging"; 2 Dec). Who changed what, when.

    record(action, user=None, entity_type=None, entity_id=None, changes=None, note=None, email=None)
    diff(before, after, fields) -> {field: [before, after]} for the fields that changed
    query(...) -> one page, newest first (admins: GET /v1/admin/audit, page "Audit log")

Collection `audit_log` (history: append-only, may spread over both clusters). Never raises: a problem writing the log
must not undo or block the change itself. Values are cut to VALUE_MAX characters; passwords and tokens are never
passed in. Read-only requests (GET) are not logged.

Actions written (who did it is the signed-in user; for sign-in actions the email typed):
    user.signup  user.login  user.login_failed  user.password_reset
    requirement.created  requirement.edited  requirement.status
    opportunity.status  sales_step.added
    eligibility.answer          (company told us about India delivery: set / removed, with the scope)
    source.updated  source.board_added  fetch.started  reports.started  reports.run
    fetch.auto                  (the scheduler's automatic fetch: one row per round, who = "System (automatic)")
    company.merged  company.separated  company.scan   (app/routes/companies.py)
    quality.run                                       (admins measuring the quality gates by hand)
"""

from __future__ import annotations

from datetime import date, datetime, timezone

COLLECTION = "audit_log"
VALUE_MAX = 300


def _short(v):
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    if isinstance(v, (list, tuple)):
        return [_short(x) for x in list(v)[:30]]
    if isinstance(v, dict):
        return {str(k): _short(x) for k, x in list(v.items())[:30]}
    if isinstance(v, str) and len(v) > VALUE_MAX:
        return v[:VALUE_MAX] + "…"
    return v


def diff(before: dict | None, after: dict | None, fields=None) -> dict:
    before, after = before or {}, after or {}
    keys = fields or sorted(set(before) | set(after))
    return {k: [_short(before.get(k)), _short(after.get(k))] for k in keys if before.get(k) != after.get(k)}


def record(action: str, user=None, entity_type: str | None = None, entity_id=None, changes: dict | None = None,
           note: str | None = None, email: str | None = None, now: datetime | None = None, log=print) -> bool:
    try:
        from app.mongo import ids
        from app.mongo import router as storage
        from app.mongo.client import main_db

        now = now or datetime.now(timezone.utc)
        uid = getattr(user, "id", None) if user is not None else None
        aid = ids.next_id(main_db(), COLLECTION)
        storage.collection_for_write(COLLECTION).insert_one({
            "_id": aid, "id": aid, "at": now, "action": action, "user_id": uid,
            "user_email": (getattr(user, "email", None) if user is not None else None) or email,
            "entity_type": entity_type, "entity_id": str(entity_id) if entity_id is not None else None,
            "changes": _short(changes) if changes else None,
            "note": (note or "")[:VALUE_MAX] or None})
        return True
    except Exception as exc:  # never block the change itself
        log(f"[audit] not written ({action}): {exc.__class__.__name__}: {str(exc)[:160]}")
        return False


def query(action: str | None = None, entity_type: str | None = None, entity_id: str | None = None,
          user_id: int | None = None, page: int = 1, page_size: int = 50) -> dict:
    from app.mongo import router as storage

    flt: dict = {}
    if action:
        flt["action"] = {"$regex": f"^{action.replace('.', '[.]')}"}  # "requirement" matches requirement.*
    if entity_type:
        flt["entity_type"] = entity_type
    if entity_id:
        flt["entity_id"] = str(entity_id)
    if user_id is not None:
        flt["user_id"] = user_id
    cols = storage.collections_for_read(COLLECTION)
    start = (page - 1) * page_size
    total = sum(col.count_documents(flt) for col in cols)
    # newest first across the clusters: each gives at most start + page_size rows, then merge
    rows = [r for col in cols for r in col.find(flt).sort([("at", -1), ("_id", -1)]).limit(start + page_size)]
    rows.sort(key=lambda r: (r["at"], r["_id"]), reverse=True)
    items = [{**{k: v for k, v in r.items() if k != "_id"}, "id": r["_id"], "at": _short(r["at"])}
             for r in rows[start:start + page_size]]
    actions = sorted({a for col in cols for a in col.distinct("action")})
    return {"items": items, "total": total, "page": page, "page_size": page_size,
            "pages": max(1, -(-total // page_size)), "actions": actions}
