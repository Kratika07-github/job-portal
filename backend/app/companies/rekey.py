"""
Move stored data to the entity key (app/companies/entities.py) after a merge, or for data written before 2 Dec.
Nothing is lost and an opening is never counted as new again:

    opening_ledger         company_key and the company part of cluster_key; two rows of one opening (the same job under
                           two names) become one: earliest first_seen_on, latest last_seen_on, sources and job ids joined
    demand_companies       one row: earliest history_start, a target match kept
    demand_snapshots       one row per day x company x skill area: the counts are added
    demand_signals         company_key; a duplicate of the same signal on the same day is dropped
    demand_triggers        one opportunity per company x skill area: the one a person moved (else the higher score)
                           is kept; the other's history, requirements and sales steps point to it, then it goes
    requirements, opportunity_outcomes   company_key (and trigger ids of a merged opportunity)
    company_eligibility    the answers of both names, in one document

    plan(keys) -> {old: new} for the keys whose entity differs        rekey(dry_run=False, only=None, log) -> counts

Safe to run again (a second run finds nothing to move). Run every day after a fetch (before Agent 4's daily step)
and at once after an admin merge.
"""

from __future__ import annotations

from datetime import datetime, timezone

from app.companies import entities

STATUS_RANK = {"confirmed": 6, "buyer_qualification": 5, "nurture": 4, "rejected": 3, "prioritized": 2,
               "corroborated": 1, "detected": 0}
COUNTERS = ("new_openings", "open_openings", "postings", "eligible", "likely", "unconfirmed", "review",
            "location_limited", "restricted")


def _mdb():
    from app.mongo.client import main_db

    return main_db()


def _keys() -> set[str]:
    from app.mongo import router as storage

    mdb = _mdb()
    keys = set(mdb["demand_companies"].distinct("_id"))
    for col in ("opening_ledger", "demand_triggers", "demand_signals", "requirements"):
        keys |= set(mdb[col].distinct("company_key"))
    for col in storage.collections_for_read("opportunity_outcomes"):
        keys |= set(col.distinct("company_key"))
    keys |= set(mdb["company_eligibility"].distinct("_id"))
    return {k for k in keys if isinstance(k, str) and k}


def plan(keys=None) -> dict[str, str]:
    table = entities.aliases(refresh=True)
    out = {}
    for k in (keys if keys is not None else _keys()):
        new = entities.resolve(entities.base_key(k), table)
        if new and new != k:
            out[k] = new
    return out


def _merge_ledger(mdb, old: str, new: str, counts: dict) -> None:
    col = mdb["opening_ledger"]
    for row in list(col.find({"company_key": old})):
        rest = row["cluster_key"].split("|", 1)[1] if "|" in row["cluster_key"] else row["cluster_key"]
        key = f"{new}|{rest}"[:300]
        other = col.find_one({"cluster_key": key})
        if other is None:
            col.update_one({"_id": row["_id"]}, {"$set": {"cluster_key": key, "company_key": new}})
            counts["ledger_moved"] += 1
            continue
        sources = sorted(set(filter(None, (other.get("sources") or "").split(",")))
                         | set(filter(None, (row.get("sources") or "").split(","))))
        job_ids = list(dict.fromkeys((other.get("job_ids") or []) + (row.get("job_ids") or [])))[-20:]
        firsts = [d for d in (other.get("first_seen_on"), row.get("first_seen_on")) if d]
        lasts = [d for d in (other.get("last_seen_on"), row.get("last_seen_on")) if d]
        change = {"first_seen_on": min(firsts) if firsts else None, "last_seen_on": max(lasts) if lasts else None,
                  "posting_count": max(other.get("posting_count") or 1, row.get("posting_count") or 1),
                  "sources": ",".join(sources) or None, "job_ids": job_ids}
        for f in ("offshore_class", "url", "title", "country", "engagement", "positions_explicit"):
            if other.get(f) is None and row.get(f) is not None:
                change[f] = row[f]
        col.update_one({"_id": other["_id"]}, {"$set": change})
        col.delete_one({"_id": row["_id"]})
        counts["ledger_joined"] += 1


def _merge_company(mdb, old: str, new: str, counts: dict) -> None:
    col = mdb["demand_companies"]
    row = col.find_one({"_id": old})
    if row is None:
        return
    other = col.find_one({"_id": new})
    if other is None:
        col.insert_one({**row, "_id": new, "company_key": new})
    else:
        change = {"history_start": min(d for d in (other.get("history_start"), row.get("history_start")) if d)
                  if (other.get("history_start") or row.get("history_start")) else None}
        for f in ("target_id", "company_type"):
            if other.get(f) is None and row.get(f) is not None:
                change[f] = row[f]
        change["is_staffing"] = bool(other.get("is_staffing") or row.get("is_staffing"))
        col.update_one({"_id": new}, {"$set": change})
    col.delete_one({"_id": old})
    counts["companies"] += 1


def _merge_snapshots(mdb, old: str, new: str, counts: dict) -> None:
    col = mdb["demand_snapshots"]
    for row in list(col.find({"company_key": old})):
        nid = {"day": row["day"], "company_key": new, "role_family": row["role_family"]}
        other = col.find_one({"_id": nid})
        if other is None:
            col.insert_one({**{k: v for k, v in row.items() if k != "_id"}, "_id": nid, "company_key": new})
        else:
            col.update_one({"_id": nid}, {"$inc": {c: row.get(c) or 0 for c in COUNTERS if row.get(c)}})
        col.delete_one({"_id": row["_id"]})
        counts["snapshots"] += 1


def _merge_signals(mdb, old: str, new: str, counts: dict) -> None:
    col = mdb["demand_signals"]
    for row in list(col.find({"company_key": old})):
        dup = col.find_one({"signal_type": row["signal_type"], "company_key": new, "role_family": row.get("role_family"),
                            "observed_on": row.get("observed_on")})
        if dup is None:
            col.update_one({"_id": row["_id"]}, {"$set": {"company_key": new}})
        else:
            col.delete_one({"_id": row["_id"]})
        counts["signals"] += 1


def _merge_triggers(mdb, old: str, new: str, counts: dict, now: datetime) -> None:
    from app.demand import store
    from app.mongo import router as storage

    col = mdb["demand_triggers"]
    for row in list(col.find({"company_key": old})):
        other = col.find_one({"company_key": new, "role_family": row["role_family"]})
        if other is None:
            col.update_one({"_id": row["_id"]}, {"$set": {"company_key": new}})
            counts["triggers_moved"] += 1
            continue

        def rank(t):  # a person's step first, then the furthest status, then the score
            return (t.get("status_changed_by") is not None, STATUS_RANK.get(t.get("status"), 0), t.get("score") or 0)

        keep, drop = (other, row) if rank(other) >= rank(row) else (row, other)
        for name in ("demand_trigger_history", "opportunity_outcomes"):
            for c in storage.collections_for_read(name):
                c.update_many({"trigger_id": drop["_id"]}, {"$set": {"trigger_id": keep["_id"]}})
        mdb["requirements"].update_many({"trigger_id": drop["_id"]}, {"$set": {"trigger_id": keep["_id"]}})
        firsts = [t.get("first_detected_at") for t in (keep, drop) if t.get("first_detected_at")]
        col.delete_one({"_id": drop["_id"]})
        col.update_one({"_id": keep["_id"]}, {"$set": {
            "company_key": new,
            "signal_types": sorted(set(keep.get("signal_types") or []) | set(drop.get("signal_types") or [])),
            "first_detected_at": min(firsts) if firsts else keep.get("first_detected_at")}})
        store._history(keep["_id"], keep.get("status"), keep.get("status"), None, now,
                       f"company names joined: '{old}' is the same company as '{new}' (opportunity {drop['_id']} merged)")
        counts["triggers_joined"] += 1


def _merge_memory(mdb, old: str, new: str, counts: dict, now: datetime) -> None:
    from app.eligibility import memory

    col = mdb[memory.COLLECTION]
    row = col.find_one({"_id": old})
    if row is None:
        return
    other = col.find_one({"_id": new})
    answers = memory.answers_of(other) + memory.answers_of(row)
    history = ((other or {}).get("history") or []) + (row.get("history") or [])
    col.update_one({"_id": new}, {"$set": {"company": (other or row).get("company"), "answers": answers,
                                           "history": sorted(history, key=lambda h: str(h.get("at")))[-memory.HISTORY_MAX:],
                                           "updated_at": now},
                                  "$unset": {"answer": "", "note": "", "by_user": "", "at": ""}}, upsert=True)
    col.delete_one({"_id": old})
    counts["memory"] += 1


def preview(from_key: str, to_key: str) -> dict:
    """What a merge of from_key into to_key would move, without changing anything (the admin's confirm step)."""
    from app.eligibility import memory
    from app.mongo import router as storage

    mdb = _mdb()
    old, new = entities.base_key(from_key), entities.resolve(entities.base_key(to_key))

    def side(key: str) -> dict:
        comp = mdb["demand_companies"].find_one({"_id": key}, {"company": 1}) or {}
        return {"key": key, "name": comp.get("company") or key,
                "openings": mdb["opening_ledger"].count_documents({"company_key": key}),
                "opportunities": mdb["demand_triggers"].count_documents({"company_key": key}),
                "requirements": mdb["requirements"].count_documents({"company_key": key}),
                "sales_steps": sum(c.count_documents({"company_key": key})
                                   for c in storage.collections_for_read("opportunity_outcomes")),
                "answers": len(memory.answers_of(mdb[memory.COLLECTION].find_one({"_id": key})))}

    rests = {r["cluster_key"].split("|", 1)[-1] for r in mdb["opening_ledger"].find({"company_key": new}, {"cluster_key": 1})}
    same_openings = sum(1 for r in mdb["opening_ledger"].find({"company_key": old}, {"cluster_key": 1})
                        if r["cluster_key"].split("|", 1)[-1] in rests)
    fams = set(mdb["demand_triggers"].distinct("role_family", {"company_key": new}))
    joined_opps = [{"role_family": t["role_family"], "status": t.get("status")}
                   for t in mdb["demand_triggers"].find({"company_key": old}, {"role_family": 1, "status": 1})
                   if t["role_family"] in fams]
    return {"from": side(old), "to": side(new), "same_openings": same_openings, "joined_opportunities": joined_opps,
            "already_same": entities.resolve(old) == new}


def rekey(dry_run: bool = False, only: set[str] | None = None, log=print) -> dict:
    from app.mongo import router as storage

    mapping = plan(only)
    counts = {"keys": len(mapping), "ledger_moved": 0, "ledger_joined": 0, "companies": 0, "snapshots": 0,
              "signals": 0, "triggers_moved": 0, "triggers_joined": 0, "requirements": 0, "outcomes": 0, "memory": 0}
    if dry_run or not mapping:
        counts["mapping"] = dict(list(mapping.items())[:50])
        return counts
    mdb, now = _mdb(), datetime.now(timezone.utc)
    for old, new in mapping.items():
        _merge_ledger(mdb, old, new, counts)
        _merge_company(mdb, old, new, counts)
        _merge_snapshots(mdb, old, new, counts)
        _merge_signals(mdb, old, new, counts)
        _merge_triggers(mdb, old, new, counts, now)
        counts["requirements"] += mdb["requirements"].update_many({"company_key": old},
                                                                  {"$set": {"company_key": new}}).modified_count
        for col in storage.collections_for_read("opportunity_outcomes"):
            counts["outcomes"] += col.update_many({"company_key": old}, {"$set": {"company_key": new}}).modified_count
        _merge_memory(mdb, old, new, counts, now)
    log(f"[companies] moved to entity keys: {counts}")
    return counts


_daily = {"day": None}


def daily(log=print) -> dict | None:
    """Once a UTC day after a fetch (before Agent 4's daily step): find merges with evidence, then move the data."""
    today = datetime.now(timezone.utc).date()
    if _daily["day"] == today:
        return None
    _daily["day"] = today
    scan = entities.scan(log=log)
    return {"scan": scan, "rekey": rekey(log=log)}
