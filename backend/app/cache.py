"""
A small in-process cache for heavy read-only pages (3 Dec): Command Center, segments, pipeline gap. Their numbers
come from data that changes about once an hour (a fetch), and every signed-in user sees the same answer, so the
answer is kept TTL_SECONDS (5 minutes) instead of being computed again for every visit.

Never stale after a change: any successful POST / PUT / PATCH / DELETE (a requirement, a sales step, a status, a
company merge ...) clears it (app/main.py middleware), and so does the end of every fetch's after-steps. The backend
is one process (deploy/jobportal-backend.service), so one in-memory cache serves everybody.

    get_or_set(key, compute, ttl=TTL_SECONDS)     clear()
"""

from __future__ import annotations

import threading
import time

TTL_SECONDS = 300
MAX_KEYS = 200  # filter combinations; the oldest go first

_store: dict = {}
_lock = threading.Lock()
_generation = {"n": 0}


def get_or_set(key, compute, ttl: float = TTL_SECONDS, now=time.monotonic):
    with _lock:
        hit = _store.get(key)
        gen = _generation["n"]
        if hit is not None and hit[0] > now():
            return hit[1]
    value = compute()
    with _lock:
        if gen == _generation["n"]:  # nothing was saved while computing: the answer is current
            if len(_store) >= MAX_KEYS:
                _store.pop(min(_store, key=lambda k: _store[k][0]))
            _store[key] = (now() + ttl, value)
    return value


def clear() -> None:
    with _lock:
        _store.clear()
        _generation["n"] += 1
