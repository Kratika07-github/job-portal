"""
Site safety when the database refuses writes (3 Dec: cluster 1 over its Atlas Free quota turned every request into a
500 and nobody could even sign in). An "over your space quota" error becomes a 503 with a plain message; only the
request that tried to write fails, every page that reads keeps working. Any other database error is a 500 as before.
The storage guard (app/mongo/guard.py) frees room by itself; this is the net under it.
"""

from __future__ import annotations

import logging

from fastapi import Request
from fastapi.responses import JSONResponse

MESSAGE = ("The database is full right now, so this change was not saved. Pages still work; room is freed by "
           "itself within a few hours (admins: see Agents Health, Database space).")
_log = logging.getLogger("app.storage")


def is_quota_error(exc: BaseException) -> bool:
    """Atlas: 'you are over your space quota, using 512 MB of 512 MB' (code 8000, AtlasError)."""
    text = str(exc).lower()
    details = getattr(exc, "details", None) or {}
    if isinstance(details, dict):
        text += " " + str(details.get("errmsg") or "").lower()
        for e in details.get("writeErrors") or []:
            text += " " + str(e.get("errmsg") or "").lower()
    return "space quota" in text or "over your quota" in text


async def handle(request: Request, exc: Exception):
    if is_quota_error(exc):
        _log.warning("database over quota: %s %s refused (%s)", request.method, request.url.path, exc)
        return JSONResponse(status_code=503, content={"detail": MESSAGE, "reason": "storage_full"})
    _log.exception("database error on %s %s", request.method, request.url.path, exc_info=exc)
    return JSONResponse(status_code=500, content={"detail": "Internal Server Error"})
