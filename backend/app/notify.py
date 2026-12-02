"""
Admin notifications (the bell in the admin sidebar). Stored in MongoDB `notifications` (cluster 1), kept 30 days.

    notify(kind, title, message, level="info", link=None, key=None, dedupe_hours=None)

- Never raises: a notification problem must not break a sign-in or a fetch.
- key + dedupe_hours: the same thing is not repeated (e.g. "cluster 1 is 80% full" once a week).
- Read state per admin (read_by: [user ids]); an admin can mute kinds (users.notify_muted).
- after_fetch(...) runs at the end of every fetch: new Eligible jobs, new prioritized opportunities, targets hiring
  again, source / archive problems (from the Sources health check), database storage, and removes old notifications.

Only admins see notifications (routes/notifications.py).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

KEEP_DAYS = 30
LEVELS = ("info", "warning", "critical")

# kind -> label (shown in the bell's "mute" list)
KINDS = {
    "user.login": "Sign-ins",
    "user.created": "New accounts",
    "user.blocked": "Blocked sign-ins (wrong passwords)",
    "user.password_reset": "Password changes",
    "offshore.eligible": "New Eligible jobs (Agent 3)",
    "opportunity": "New prioritized opportunities (Agent 4)",
    "opportunity.recurrence": "Past clients hiring again (Agent 4, Trigger E)",
    "target.hiring": "Target companies hiring again",
    "source": "Source problems",
    "archive": "S3 archive",
    "storage": "Database storage",
    "agent2.rules": "Agent 2 rules update finished",
    "agent2.report": "Weekly Agent 2 reports",
    "agent5.forecast": "Agent 5 demand forecast (live / held back)",
    "agent4.tuning": "Agent 4 tuning report (ready / suggested thresholds)",
    "requirement": "New buyer requirements to review",
    "agents": "Agents health: an agent is behind or stopped",
    "eligibility.expiring": "Company answers about India delivery expiring (ask again)",
}


def _db():
    from app.mongo.client import main_db

    return main_db()


def _aware(dt):
    return dt.replace(tzinfo=timezone.utc) if isinstance(dt, datetime) and dt.tzinfo is None else dt


def notify(kind: str, title: str, message: str = "", level: str = "info", link: str | None = None,
           key: str | None = None, dedupe_hours: float | None = None, now: datetime | None = None, log=print) -> bool:
    """Add one notification for the admins. False when skipped (same key recently) or on an error."""
    try:
        from app.mongo import ids

        now = now or datetime.now(timezone.utc)
        col = _db()["notifications"]
        if key and dedupe_hours:
            if col.find_one({"key": key, "at": {"$gte": now - timedelta(hours=dedupe_hours)}}, {"_id": 1}):
                return False
        nid = ids.next_id(_db(), "notifications")
        col.insert_one({"_id": nid, "id": nid, "at": now, "kind": kind, "level": level if level in LEVELS else "info",
                        "title": title[:200], "message": (message or "")[:1000], "link": link, "key": key,
                        "read_by": []})
        return True
    except Exception as exc:  # never break the caller
        log(f"[notify] not saved: {exc}")
        return False


# ---------------------------------------------------------------- reading (routes)

def _muted(user) -> list[str]:
    return list(user.get("notify_muted") or [])


def unread_count(user) -> int:
    return _db()["notifications"].count_documents({"read_by": {"$ne": user.id}, "kind": {"$nin": _muted(user)}})


def latest(user, limit: int = 30) -> list[dict]:
    rows = _db()["notifications"].find({"kind": {"$nin": _muted(user)}}).sort([("at", -1), ("_id", -1)]).limit(limit)
    return [{"id": r["_id"], "at": _aware(r["at"]), "kind": r["kind"], "level": r.get("level", "info"),
             "title": r.get("title", ""), "message": r.get("message", ""), "link": r.get("link"),
             "read": user.id in (r.get("read_by") or [])} for r in rows]


def mark_read(user, notification_id: int | None = None) -> int:
    """One notification (id) or all (None) read for this admin; returns how many changed."""
    flt = {"read_by": {"$ne": user.id}}
    if notification_id is not None:
        flt["_id"] = notification_id
    return _db()["notifications"].update_many(flt, {"$addToSet": {"read_by": user.id}}).modified_count


def set_muted(user, kinds: list[str]) -> list[str]:
    muted = sorted({k for k in kinds if k in KINDS})
    _db()["users"].update_one({"_id": user.get("_id", user.id)}, {"$set": {"notify_muted": muted}})
    return muted


def prune(now: datetime | None = None, keep_days: int = KEEP_DAYS) -> int:
    now = now or datetime.now(timezone.utc)
    return _db()["notifications"].delete_many({"at": {"$lt": now - timedelta(days=keep_days)}}).deleted_count


# ---------------------------------------------------------------- after every fetch

def targets_snapshot() -> dict:
    """jobs_7d per target before the fetch (to see who starts hiring again)."""
    return {t["_id"]: t.get("jobs_7d") or 0 for t in _db()["target_companies"].find({}, {"jobs_7d": 1})}


def _names(items: list[str], n: int = 3) -> str:
    shown = ", ".join(items[:n])
    return shown + (f" and {len(items) - n} more" if len(items) > n else "")


def _eligible(started: datetime, now: datetime, log) -> None:
    db = _db()
    rows = list(db["job_assessments"].find({"classification": "Eligible", "changed_at": {"$gte": started}}, {"_id": 1}))
    if not rows:
        return
    ids = [r["_id"] for r in rows]
    jobs = {j["_id"]: j for j in db["jobs"].find({"_id": {"$in": ids[:50]}}, {"title": 1, "company": 1})}
    names = [f"{(jobs[i].get('title') or 'Job')[:60]} ({jobs[i].get('company') or '?'})" for i in ids if i in jobs]
    link = f"/jobs/{ids[0]}" if len(ids) == 1 else "/jobs"
    notify("offshore.eligible", f"{len(ids)} new Eligible job{'s' if len(ids) != 1 else ''} (offshore)",
           _names(names), link=link, now=now, log=log)


def _opportunities(started: datetime, now: datetime, log) -> None:
    rows = list(_db()["demand_triggers"].find({"status": "prioritized", "status_changed_at": {"$gte": started}},
                                              {"company": 1, "role_family": 1, "score": 1}).sort("score", -1))
    if not rows:
        return
    names = [f"{r.get('company')} · {r.get('role_family')} (score {round(r.get('score') or 0)})" for r in rows]
    notify("opportunity", f"{len(rows)} new prioritized opportunit{'ies' if len(rows) != 1 else 'y'}",
           _names(names), now=now, log=log)


def _targets(before: dict, now: datetime, log) -> None:
    if not before:
        return
    hiring = [t for t in _db()["target_companies"].find({"jobs_7d": {"$gt": 0}}, {"name": 1, "jobs_7d": 1})
              if before.get(t["_id"], 0) == 0 and t["_id"] in before]
    if not hiring:
        return
    hiring.sort(key=lambda t: -(t.get("jobs_7d") or 0))
    names = [f"{t.get('name')} ({t.get('jobs_7d')} jobs)" for t in hiring]
    notify("target.hiring", f"{len(hiring)} target compan{'ies' if len(hiring) != 1 else 'y'} hiring again",
           _names(names, 5), link="/targets", now=now, log=log)


def _health(now: datetime, log) -> None:
    """Source failing / stale and S3 archive problems (same check as the Sources page), once a day each."""
    from app.ingest.health import check
    from app.scheduler import get_schedule

    for p in check(None, get_schedule(), now=now):
        if p["kind"] == "archive":
            kind = "archive"
        elif p["level"] == "critical" or p["kind"] == "stale":
            kind = "source"
        else:
            continue  # quiet / paused / one failed run: only on the Sources page
        notify(kind, f"{p['display_name']}: {p['kind']}", p["message"], level=p["level"], link="/sources",
               key=f"health:{p['source']}:{p['kind']}", dedupe_hours=24, now=now, log=log)


def _storage(now: datetime, log) -> None:
    from app.config import get_settings
    from app.mongo import client, router

    dbs = client.cluster_dbs()
    switch = get_settings().mongo_switch_pct
    for i, db in enumerate(dbs):
        pct = router.usage_pct(db)
        last = i == len(dbs) - 1
        if not last and pct >= switch:
            level, step, text = "warning", int(switch), f"history now goes to cluster {i + 2}"
        elif last and len(dbs) > 1 and pct >= 90:
            level, step, text = "critical", 90, "no cluster after this one: delete old history or add a cluster"
        elif pct >= 70:
            level, step, text = "warning", 70, "keep an eye on it"
        else:
            continue
        notify("storage", f"MongoDB cluster {i + 1} is {pct:.0f}% full", text, level=level,
               key=f"storage:{i + 1}:{step}", dedupe_hours=24 * 7, now=now, log=log)


def _agents(now: datetime, log) -> None:
    from app.agents_health import notify_problems

    notify_problems(now, log)


def after_fetch(started: datetime, targets_before: dict | None = None, log=print) -> None:
    """Notifications for what changed in this fetch; each check on its own (one failing does not stop the rest)."""
    now = datetime.now(timezone.utc)
    for name, step in (("eligible", lambda: _eligible(started, now, log)),
                       ("opportunities", lambda: _opportunities(started, now, log)),
                       ("targets", lambda: _targets(targets_before or {}, now, log)),
                       ("health", lambda: _health(now, log)),
                       ("agents", lambda: _agents(now, log)),
                       ("storage", lambda: _storage(now, log)),
                       ("prune", lambda: prune(now))):
        try:
            step()
        except Exception as exc:
            log(f"[notify] {name} check failed: {exc}")
