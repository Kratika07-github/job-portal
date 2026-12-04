"""
Agent 4 collections (MongoDB; were the 0052 Postgres tables) and the run that records openings. Reads jobs,
job_intel (Agent 2), job_assessments (Agent 3) and target_companies; writes only the demand collections
(+ opportunity.prioritized events).

    record_openings(db, today=None, force=False) -> counts     PR 1: ledger + daily snapshots
    score_day(db, today) -> counts                             PR 2: velocity signals + triggers (no commit)
    run_daily(db, today=None, force=False, dry_run=False)      record + score, the daily job

Kratika calls it right before delete_old_jobs() in the fetch and once a day, after K1 / K2 are live
(design doc, Decisions). It writes nothing while Agent 2 coverage is under settings.MIN_COVERAGE_PCT.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from app.demand import ledger, project, projects, relationship, score, settings
from app.intel.rules import RULES_VERSION

CHUNK = 1000


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------- MongoDB storage (since the Postgres -> MongoDB move)
# The functions below read and write the Agent 4 collections in MongoDB (cluster 1; demand_trigger_history is
# history and may spread to cluster 2). Day fields are stored as datetimes at 00:00 UTC (BSON has no date type) and read back as dates. `db` arguments are kept so callers
# do not change; they are not used.

DAY_FIELDS = {"opening_ledger": ("first_seen_on", "last_seen_on"), "demand_companies": ("history_start",),
              "demand_snapshots": ("day",), "demand_runs": ("day",), "demand_signals": ("observed_on",)}


def _mdb():
    from app.mongo.client import main_db

    return main_db()


def D(day: date) -> datetime:
    """A day as stored in MongoDB: 00:00 UTC."""
    return datetime(day.year, day.month, day.day, tzinfo=timezone.utc)


def day_of(value) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    return value


def _doc(d: dict | None, collection: str, col=None):
    """A stored document as a Doc with its day fields as dates."""
    from app.mongo.docs import Doc

    if d is None:
        return None
    out = Doc(d, col)
    for f in DAY_FIELDS.get(collection, ()):
        if f in out:
            out[f] = day_of(out[f])
    out._dirty.clear()
    return out


def _today() -> date:
    return datetime.now(timezone.utc).date()


def _chunks(items: list, size: int = CHUNK):
    for i in range(0, len(items), size):
        yield items[i:i + size]


def _next_ids(collection: str, n: int) -> int:
    from app.mongo import ids

    return ids.next_id(_mdb(), collection, n)


def coverage(db=None) -> tuple[int, int, float]:
    """(live jobs, jobs with job_intel on the current rules, percent)."""
    mdb = _mdb()
    live = mdb["jobs"].count_documents({})
    done = mdb["job_intel"].count_documents({"rules_version": RULES_VERSION})
    return live, done, ledger.coverage_pct(live, done)


def read_postings(db=None) -> list[ledger.Posting]:
    """Live tech jobs with job_intel on the current rules (Agent 3 class when it has run)."""
    mdb = _mdb()
    intel = {d["_id"]: d for d in mdb["job_intel"].find(
        {"rules_version": RULES_VERSION, "is_tech": True, "cluster_key": {"$ne": None}},
        {"cluster_key": 1, "role_family": 1, "positions_explicit": 1, "engagement": 1})}
    ids = list(intel)
    jobs, assessed = {}, {}
    for chunk in _chunks(ids):
        jobs.update({d["_id"]: d for d in mdb["jobs"].find({"_id": {"$in": chunk}},
                                                            {"company": 1, "source": 1, "posted_at": 1, "first_seen_at": 1,
                                                             "title": 1, "job_url": 1, "apply_url": 1, "country": 1})})
        from app.mongo import assessments

        assessed.update(assessments.by_ids(chunk, {"classification": 1, "assessed_at": 1}))
    out = []
    for jid, i in intel.items():
        j = jobs.get(jid)
        if j is None:  # intel of a job deleted a moment ago
            continue
        a = assessed.get(jid) or {}
        out.append(ledger.Posting(job_id=jid, company=j.get("company"), source=j.get("source"), posted_at=j.get("posted_at"),
                                  first_seen_at=j.get("first_seen_at"), cluster_key=i["cluster_key"],
                                  role_family=i.get("role_family"), positions_explicit=i.get("positions_explicit"),
                                  offshore_class=a.get("classification"), assessed_at=a.get("assessed_at"),
                                  url=j.get("job_url") or j.get("apply_url"), title=j.get("title"),
                                  country=j.get("country"), engagement=i.get("engagement")))
    return out


def _stored(values: dict) -> dict:
    return {k: (D(v) if isinstance(v, date) and not isinstance(v, datetime) else v) for k, v in values.items()}


def _follow_new_keys(col, openings: dict, existing: dict) -> dict[str, dict]:
    """Agent 2 can give an opening a new cluster_key (better grouping, a company name joined). Without this the
    ledger would see a "new" opening and let the old row end. A row whose postings now carry a key that is not in the
    ledger takes that key (most shared postings first; one row per key). Returns {new key: the renamed row}."""
    from collections import Counter

    missing = [k for k in openings if k not in existing]
    want = {jid: k for k in missing for jid in (openings[k].job_ids or [])}
    if not want:
        return {}
    rows: dict = {}
    for chunk in _chunks(list(want)):
        for row in col.find({"job_ids": {"$in": chunk}}):
            if row["cluster_key"] not in openings:  # a key nobody uses any more
                rows[row["_id"]] = row
    pairs = []
    for row in rows.values():
        shared = Counter(want[j] for j in row.get("job_ids") or [] if j in want)
        for key, n in shared.items():
            first = row.get("first_seen_on")
            pairs.append((-n, first.timestamp() if isinstance(first, datetime) else 0.0, row["_id"], key))
    out, used = {}, set()
    for _n, _first, rid, key in sorted(pairs):
        if key in out or rid in used:
            continue
        col.update_one({"_id": rid}, {"$set": {"cluster_key": key}})
        out[key] = {**rows[rid], "cluster_key": key}
        used.add(rid)
    return out


def _upsert_ledger(db, openings: dict, today: date, now: datetime) -> tuple[int, int]:
    from pymongo import UpdateOne

    col = _mdb()["opening_ledger"]
    existing: dict[str, dict] = {}
    for chunk in _chunks(list(openings)):
        for row in col.find({"cluster_key": {"$in": chunk}}):
            existing[row["cluster_key"]] = _doc(row, "opening_ledger")
    for key, row in _follow_new_keys(col, openings, existing).items():
        existing[key] = _doc(row, "opening_ledger")
    new_rows, ops = [], []
    for cluster_key, opening in openings.items():
        row = existing.get(cluster_key)
        if row is None:
            new_rows.append({"cluster_key": cluster_key, "created_at": now, "updated_at": now,
                             **_stored(ledger.merge(None, opening, today))})
            continue
        known = {k: row.get(k) for k in ("first_seen_on", "last_seen_on", "posting_count", "positions_explicit",
                                         "sources", "offshore_class", "url", "title", "country", "engagement")}
        ops.append(UpdateOne({"_id": row["_id"]}, {"$set": {**_stored(ledger.merge(known, opening, today)),
                                                            "updated_at": now}}))
    if new_rows:
        first = _next_ids("opening_ledger", len(new_rows))
        col.insert_many([{"_id": first + i, "id": first + i, **r} for i, r in enumerate(new_rows)])
    for chunk in _chunks(ops):
        col.bulk_write(chunk, ordered=False)
    return len(new_rows), len(ops)


def _first_record_day(db, today: date) -> date:
    """The day recording began: every company of the first run starts on it (snapshot days can be older: posting days)."""
    first = list(_mdb()["demand_companies"].find({}, {"history_start": 1}).sort("history_start", 1).limit(1))
    return min(day_of(first[0]["history_start"]), today) if first else today


def _upsert_companies(db, openings: dict, today: date, now: datetime) -> int:
    """New companies get history_start = their first fetch day, never before recording began (design, Decisions)."""
    fetched: dict[str, tuple[str, date]] = {}
    for o in openings.values():
        name, day = fetched.get(o.company_key, (o.company, o.fetched_on))
        fetched[o.company_key] = (name, min(day, o.fetched_on))
    if not fetched:
        return 0
    mdb = _mdb()
    targets = [(t.get("id", t["_id"]), t.get("name"), t.get("board_company"), t.get("company_type"))
               for t in mdb["target_companies"].find({}, {"id": 1, "name": 1, "board_company": 1, "company_type": 1})]
    index = ledger.target_index(targets)
    start = _first_record_day(db, today)
    col = mdb["demand_companies"]
    existing: dict[str, dict] = {}
    for chunk in _chunks(list(fetched)):
        existing.update({r["_id"]: r for r in col.find({"_id": {"$in": chunk}})})
    new = 0
    for key, (name, day) in fetched.items():
        target_id, company_type = ledger.match_target(name, index)
        row = existing.get(key)
        if row is None:
            col.insert_one({"_id": key, "company_key": key, "company": name, "history_start": D(max(day, start)),
                            "target_id": target_id, "company_type": company_type,
                            "is_staffing": ledger.is_staffing(company_type), "updated_at": now})
            new += 1
        elif target_id is not None and row.get("target_id") != target_id:  # the target list changed: follow it
            col.update_one({"_id": key}, {"$set": {"target_id": target_id, "company_type": company_type,
                                                   "is_staffing": ledger.is_staffing(company_type), "updated_at": now}})
    return new


def _snapshot_id(day: date, company_key: str, role_family: str) -> dict:
    return {"day": D(day), "company_key": company_key, "role_family": role_family}  # same key order as the copy


def _rebuild_snapshots(db, today: date, coverage_today: float, now: datetime) -> int:
    mdb = _mdb()
    lo = ledger.window_start(today)
    days = [lo + timedelta(days=i) for i in range((today - lo).days + 1)]
    snaps = mdb["demand_snapshots"]
    kept: dict[date, float] = {}
    for r in snaps.find({"day": {"$gte": D(lo), "$lte": D(today)}}, {"day": 1, "coverage_pct": 1}):
        d, pct = day_of(r["day"]), r.get("coverage_pct")
        if pct is not None and (kept.get(d) is None or pct > kept[d]):
            kept[d] = pct
    kept[today] = coverage_today  # a past day keeps the coverage of the run made on that day
    items = [_doc(r, "opening_ledger") for r in mdb["opening_ledger"].find(
        {"$or": [{"first_seen_on": {"$gte": D(lo)}}, {"last_seen_on": {"$gte": D(lo)}}]},
        {"company_key": 1, "role_family": 1, "first_seen_on": 1, "last_seen_on": 1, "posting_count": 1,
         "offshore_class": 1})]
    rows = ledger.snapshot_rows([dict(i) for i in items], days, kept)
    snaps.delete_many({"day": {"$gte": D(lo), "$lte": D(today)}})
    if rows:
        snaps.insert_many([{"_id": _snapshot_id(r["day"], r["company_key"], r["role_family"]), **_stored(r),
                            "computed_at": now} for r in rows])
    return len(rows)


def _retention(db, today: date) -> dict[str, int]:
    from app.mongo import router as storage

    mdb = _mdb()
    out = {}
    for name, collection, field, days in (("ledger", "opening_ledger", "last_seen_on", settings.LEDGER_KEEP_DAYS),
                                          ("snapshots", "demand_snapshots", "day", settings.SNAPSHOT_KEEP_DAYS),
                                          ("signals", "demand_signals", "observed_on", settings.SIGNAL_KEEP_DAYS),
                                          ("runs", "demand_runs", "day", settings.SNAPSHOT_KEEP_DAYS)):
        cols = storage.collections_for_read(collection) if collection == "demand_signals" else [mdb[collection]]
        out[name] = sum(c.delete_many({field: {"$lt": D(today - timedelta(days=days))}}).deleted_count for c in cols)
    return out


def recorded_on(day: date) -> dict | None:
    return _mdb()["demand_runs"].find_one({"_id": D(day)})


def record_openings(db=None, today: date | None = None, force: bool = False, log=print) -> dict:
    """
    Save today's unique tech openings into opening_ledger, rebuild the last SNAPSHOT_REBUILD_DAYS of
    demand_snapshots and apply retention. Runs once a day: the hourly fetch calls it, and every later call that day
    skips (Kratika, 27 Nov). Writes nothing while Agent 2 coverage is under MIN_COVERAGE_PCT. force=True records
    anyway (tests, or a manual re-run); the same input gives the same rows.
    """
    today = today or _today()
    now = utcnow()
    done_today = recorded_on(today)
    if done_today is not None and not force:
        log(f"[demand] {today} already recorded at {done_today['recorded_at']:%H:%M} UTC; skipped")
        return {"day": today.isoformat(), "skipped": True, "reason": "already_recorded"}
    live, done, pct = coverage(db)
    counts = {"day": today.isoformat(), "live_jobs": live, "with_intel": done, "coverage_pct": pct}
    if pct < settings.MIN_COVERAGE_PCT and not force:
        log(f"[demand] skipped: Agent 2 coverage {pct}% is under {settings.MIN_COVERAGE_PCT}% "
            f"(start after K1 / K2); nothing written")
        return {**counts, "skipped": True, "reason": "low_coverage"}
    from app.companies.entities import company_key as entity_key

    openings = ledger.group_openings(read_postings(db), today, key_of=entity_key)
    new, updated = _upsert_ledger(db, openings, today, now)
    companies_new = _upsert_companies(db, openings, today, now)
    snapshot_rows = _rebuild_snapshots(db, today, pct, now)
    deleted = _retention(db, today)
    counts.update({"skipped": False, "openings": len(openings), "openings_new": new, "openings_seen_again": updated,
                   "companies_new": companies_new, "snapshot_rows": snapshot_rows,
                   "deleted": deleted})
    _mdb()["demand_runs"].replace_one({"_id": D(today)}, {"_id": D(today), "day": D(today), "recorded_at": now,
                                                          "coverage_pct": pct, "counts": counts,
                                                          # Agent 5 marks a week with a rules change (1 Dec)
                                                          "rules_version": RULES_VERSION}, upsert=True)
    log(f"[demand] {today}: {len(openings)} unique tech openings ({new} new, {updated} seen again), "
        f"{companies_new} new companies, {snapshot_rows} snapshot rows, coverage {pct}%")
    return counts


def stats(db=None) -> dict:
    mdb = _mdb()
    live, done, pct = coverage(db)
    days = sorted({day_of(d) for d in mdb["demand_snapshots"].distinct("day")})
    last_run = list(mdb["demand_runs"].find({}, {"_id": 1}).sort("_id", -1).limit(1))
    return {
        "version": settings.VERSION,
        "live_jobs": live, "with_intel": done, "coverage_pct": pct, "min_coverage_pct": settings.MIN_COVERAGE_PCT,
        "ledger_openings": mdb["opening_ledger"].count_documents({}),
        "companies": mdb["demand_companies"].count_documents({}),
        "companies_on_target_list": mdb["demand_companies"].count_documents({"target_id": {"$ne": None}}),
        "snapshot_first_day": days[0].isoformat() if days else None,
        "snapshot_last_day": days[-1].isoformat() if days else None,
        "snapshot_days": len(days),
        "last_recorded_day": day_of(last_run[0]["_id"]).isoformat() if last_run else None,
    }


def _iso_or_none(value) -> str | None:
    return value.isoformat() if value is not None else None


# ---- PR 2: velocity signals, triggers, opportunity.prioritized -------------------------------------------------


def _windows(today: date) -> tuple[date, date]:
    recent_lo = today - timedelta(days=settings.RECENT_DAYS - 1)
    return recent_lo, recent_lo - timedelta(days=settings.BASELINE_DAYS)


def compute_signals(db, today: date, write: bool = True) -> list[dict]:
    """Trigger C for every company x role family with MIN_RECENT+ new openings in the last 14 days, and Trigger E
    (relationship.py) for companies with past demand and a new opening; writes the fired ones to demand_signals (one
    row per type, key and day, replaced on a re-run). write=False: compute only (dry run)."""
    mdb = _mdb()
    recent_lo, base_lo = _windows(today)
    sums: dict[tuple, list[int]] = {}
    for r in mdb["demand_snapshots"].find({"day": {"$gte": D(base_lo), "$lte": D(today)}}):
        key = (r["company_key"], r["role_family"])
        acc = sums.setdefault(key, [0, 0] + [0] * len(ledger.CLASS_COLUMNS))
        if day_of(r["day"]) >= recent_lo:
            acc[0] += r.get("new_openings") or 0
            for i, f in enumerate(ledger.CLASS_COLUMNS, start=2):
                acc[i] += r.get(f) or 0
        else:
            acc[1] += r.get("new_openings") or 0
    # Trigger C: MIN_RECENT+ new openings; Trigger E: any new opening of a company with past demand (relationship.py)
    past = relationship.past_demand_companies(today)
    recur_keys = {k for k, v in sums.items() if v[0] >= settings.RECURRENCE_MIN_RECENT and k[0] in past}
    candidates = sorted((k, v) for k, v in sums.items() if v[0] >= settings.MIN_RECENT or k in recur_keys)
    starts = {c["_id"]: day_of(c["history_start"]) for c in mdb["demand_companies"].find(
        {"_id": {"$in": sorted({k[0] for k, _ in candidates})}}, {"history_start": 1})}
    rels = relationship.load({k[0] for k, _ in candidates}, today)
    news = project.load({k[0] for k, _ in candidates}, today)  # P: project evidence (project.py)
    # days that were really recorded in the baseline window (the fetch can stop for days, e.g. 28-30 Nov 2026)
    run_days = sorted(day_of(r["day"]) for r in mdb["demand_runs"].find(
        {"day": {"$gte": D(base_lo), "$lt": D(recent_lo)}}, {"day": 1}))
    signals = mdb["demand_signals"]
    if write:
        signals.delete_many({"signal_type": {"$in": list(settings.SIGNAL_TYPES)}, "observed_on": D(today)})
    out, new_docs = [], []
    for (key, family), (r, b, *by_column) in candidates:
        if score.excluded_from_triggers(key, family):  # aggregators, tech_other: kept in the ledger, no trigger
            continue
        start = starts.get(key)
        history = (today - start).days + 1 if start else 0
        baseline_days = sum(1 for d in run_days if start is None or d >= start)
        ev = score.evaluate(r, b, history, baseline_days)
        rel_rec = rels.get(key) or {"items": [], "said_no_on": None, "owner": None}
        recur = relationship.recurrence(rel_rec["items"], family, today) if (key, family) in recur_keys else []
        types = [t for t, fired in (("hiring_velocity", ev["fires"]), ("demand_recurrence", bool(recur))) if fired]
        if not types:
            continue
        rel = relationship.score(rel_rec["items"], today, rel_rec["said_no_on"])
        proj = project.p_score(news.get(key, []), family, today)
        ledger_rows = [_doc(x, "opening_ledger") for x in mdb["opening_ledger"].find(
            {"company_key": key, "role_family": family, "first_seen_on": {"$gte": D(recent_lo)}},
            {"cluster_key": 1, "first_seen_on": 1, "sources": 1, "job_ids": 1}).sort("first_seen_on", -1)]
        sources = {s for row in ledger_rows for s in (row.get("sources") or "").split(",") if s}
        newest = max((row["first_seen_on"] for row in ledger_rows), default=recent_lo)
        cred, fresh = score.credibility(sources), score.freshness((today - newest).days)
        classes = dict(zip(ledger.CLASSES, by_column))  # {"Eligible": n, "Likely": n, ...}
        metrics = {"recent": r, "baseline": b, "velocity": ev["velocity"], "low_history": ev["low_history"],
                   "history_days": history, "baseline_days": baseline_days, "classes": classes, "newest_on": newest.isoformat(),
                   "sources": sorted(sources), "relationship": rel, "account_owner": rel_rec["owner"], "project": proj,
                   "recurrence": [{"kind": it["kind"], "on": it["on"].isoformat(), "role_family": it.get("role_family")}
                                  for it in recur[:5]]}
        evidence = {"cluster_keys": [row["cluster_key"] for row in ledger_rows][:50],
                    "job_ids": sorted({j for row in ledger_rows for j in (row.get("job_ids") or [])})[:50]}
        for t in types:
            new_docs.append({"signal_type": t, "company_key": key, "role_family": family,
                             "observed_on": D(today), "metrics": metrics, "evidence": evidence, "credibility": cred,
                             "freshness": fresh, "created_at": utcnow()})
        out.append({"company_key": key, "role_family": family, "metrics": metrics, "credibility": cred,
                    "freshness": fresh, "signal_types": types})
    if write and new_docs:
        first = _next_ids("demand_signals", len(new_docs))
        signals.insert_many([{"_id": first + i, "id": first + i, **d} for i, d in enumerate(new_docs)])
    return out


def _history(trigger_id: int, from_status, to_status: str, by_user, at: datetime, note: str | None) -> None:
    from app.mongo import router as storage

    hid = _next_ids("demand_trigger_history", 1)
    storage.collection_for_write("demand_trigger_history").insert_one(
        {"_id": hid, "id": hid, "trigger_id": trigger_id, "from_status": from_status, "to_status": to_status,
         "by_user": by_user, "at": at, "note": note})


def trigger_history(trigger_id: int) -> list[dict]:
    from app.mongo import router as storage

    rows = [h for col in storage.collections_for_read("demand_trigger_history") for h in col.find({"trigger_id": trigger_id})]
    return sorted(rows, key=lambda h: h["_id"])


def _scored(s: dict, comp) -> dict:
    """The trigger values for one signal (no writes): used by update_triggers and the dry run."""
    key, family, m = s["company_key"], s["role_family"], s["metrics"]
    kind = "client_demand" if comp is not None and comp.get("is_staffing") else "own"
    name = comp.get("company") if comp is not None else key
    h = score.h_score(m["velocity"], m["recent"], m["low_history"])
    f = score.f_score(m["recent"], m["classes"])
    c = score.c_score(s["credibility"], s["freshness"])
    rel = m.get("relationship") or {}
    r = float(rel.get("r") or 0.0)
    proj = m.get("project") or {}
    p = float(proj.get("p") or 0.0)
    types = s.get("signal_types") or ["hiring_velocity"]
    recurring = "demand_recurrence" in types
    return {"company": name, "target_id": comp.get("target_id") if comp is not None else None, "demand_kind": kind,
            "signal_types": types, "signal_active": True, "h": h, "f": f, "c": c, "p": p, "r": r,
            "score": score.total(h, f, c, p=p, r=r), "f_provisional": True, "metrics": m,
            "corroborated": project.corroborated(types, p),
            "why": score.why(family, m["recent"], m["baseline"], m, m["classes"], kind,
                             recurrence=m.get("recurrence") if recurring else None, relationship=rel, project=proj),
            "next_action": score.next_action(name, family, kind, recurring=recurring),
            "skills": projects.for_family(family),
            "excluded_reason": score.excluded_reason(m["recent"], m["classes"].get("Restricted", 0)),
            "version": settings.VERSION}


def update_triggers(db, today: date, signals: list[dict], now: datetime) -> dict:
    """One trigger per company x role family. Agent 4 creates (detected) and prioritizes; it never moves a status a
    person set. Writes opportunity.prioritized to job_events when a trigger is prioritized."""
    mdb = _mdb()
    col = mdb["demand_triggers"]
    keys = sorted({s["company_key"] for s in signals})
    companies = {c["_id"]: c for c in mdb["demand_companies"].find({"_id": {"$in": keys}})}
    existing = {(t["company_key"], t["role_family"]): t for t in col.find({"company_key": {"$in": keys}})}
    counts = {"triggers_new": 0, "triggers_updated": 0, "prioritized": 0, "excluded": 0}
    events: list[dict] = []  # opportunity.hypothesized / signal.detected (plan 7), written once at the end
    for s in signals:
        key, family = s["company_key"], s["role_family"]
        values = _scored(s, companies.get(key))
        trig = existing.get((key, family))
        if trig is None:
            tid = _next_ids("demand_triggers", 1)
            trig = {"_id": tid, "id": tid, "company_key": key, "role_family": family, "status": "detected",
                    "first_detected_at": now, "status_changed_at": None, "status_changed_by": None}
            col.insert_one({**trig, **values, "last_scored_at": now})
            _history(tid, None, "detected", None, now,
                     "auto: hiring velocity signal" if "hiring_velocity" in values["signal_types"]
                     else "auto: past client hiring again (Trigger E)")
            counts["triggers_new"] += 1
            events.append(_trigger_event("opportunity.hypothesized", trig, values, today))
        else:
            counts["triggers_updated"] += 1
        change = {**values, "last_scored_at": now}
        if values["excluded_reason"]:
            counts["excluded"] += 1
        for t in values["signal_types"]:  # a signal kind this trigger did not have yet
            if t not in (trig.get("signal_types") or []):
                events.append(_trigger_event("signal.detected", trig, values, today, signal_type=t))
        recurring = "demand_recurrence" in values["signal_types"]
        if recurring and "demand_recurrence" not in (trig.get("signal_types") or []):
            _recurrence_bell(trig, values)  # new for this trigger: past client hiring again
            counts["recurrence"] = counts.get("recurrence", 0) + 1
        due = values["score"] >= settings.PRIORITIZED_SCORE or recurring  # Trigger E: tell the owner early
        if values["corroborated"] and not trig.get("corroborated"):  # plan 4.2: hiring + project evidence
            events.append(_trigger_event("signal.correlated", trig, values, today))
            if trig["status"] == "detected" and not (due and not values["excluded_reason"]):
                res = col.update_one({"_id": trig["_id"], "status": "detected"},
                                     {"$set": {**change, "status": "corroborated", "status_changed_at": now}})
                if res.modified_count == 1:
                    _history(trig["_id"], "detected", "corroborated", None, now,
                             "auto: hiring and project evidence (" + (project.describe(values["metrics"].get("project"))
                                                                     or "news") + ")")
                    counts["corroborated"] = counts.get("corroborated", 0) + 1
                    continue
        if trig["status"] in ("detected", "corroborated") and not values["excluded_reason"] and due:
            # only while still "detected": a person may have moved it since it was read above
            res = col.update_one({"_id": trig["_id"], "status": trig["status"]},
                                 {"$set": {**change, "status": "prioritized", "status_changed_at": now}})
            if res.modified_count == 1:
                _history(trig["_id"], trig["status"], "prioritized", None, now,
                         "auto: past client hiring again (Trigger E)" if recurring and values["score"] < settings.PRIORITIZED_SCORE
                         else f"auto: score {values['score']}")
                _prioritized_event(db, {**trig, **values}, today)
                counts["prioritized"] += 1
                continue
        col.update_one({"_id": trig["_id"]}, {"$set": change})
    # triggers with no signal for SIGNAL_ACTIVE_DAYS: the hiring burst is over (the trigger and its history stay)
    quiet_since = today - timedelta(days=settings.SIGNAL_ACTIVE_DAYS)
    recent_keys = {(r["company_key"], r["role_family"]) for r in mdb["demand_signals"].find(
        {"observed_on": {"$gt": D(quiet_since)}}, {"company_key": 1, "role_family": 1})}
    stale = [t["_id"] for t in col.find({"signal_active": True}, {"company_key": 1, "role_family": 1})
             if (t["company_key"], t["role_family"]) not in recent_keys]
    if stale:
        col.update_many({"_id": {"$in": stale}}, {"$set": {"signal_active": False}})
    counts["signal_inactive"] = len(stale)
    if events:
        from app.mongo import radar

        counts["events"] = radar.write_events(events)
    return counts


def _trigger_event(kind: str, trig: dict, values: dict, today: date, signal_type: str | None = None) -> dict:
    """opportunity.hypothesized (a new trigger) / signal.detected (a signal kind new on a trigger): plan section 7."""
    m = values["metrics"]
    key = f"agent4:{kind}:{trig['_id']}" + (f":{signal_type}" if signal_type else "")
    return {"event_type": kind, "source": settings.EVENT_SOURCE, "source_job_id": None, "job_id": None,
            "company": values["company"],
            "payload": {"trigger_id": trig["_id"], "company_key": trig["company_key"], "role_family": trig["role_family"],
                        "signal_type": signal_type, "signal_types": values["signal_types"], "score": values["score"],
                        "h": values["h"], "f": values["f"], "c": values["c"], "r": values["r"],
                        "recent_openings": m.get("recent"), "velocity": m.get("velocity"), "observed_on": today.isoformat(),
                        "project": (m.get("project") or {}).get("signals") if kind == "signal.correlated" else None,
                        "next_workflow": "offshore_eligibility" if kind == "signal.detected" else "buyer_qualification"},
            "run_id": None, "correlation_id": f"trigger:{trig['_id']}", "idempotency_key": key,
            "producer_version": settings.VERSION}


def _recurrence_bell(trig: dict, values: dict) -> None:
    from app import notify

    name = projects.label(trig["role_family"])
    past = (values["metrics"].get("recurrence") or [{}])[0]
    had = f"{relationship.LABELS.get(past['kind'], past['kind'])} on {past['on']}" if past.get("kind") else "past demand"
    notify.notify("opportunity.recurrence", f"Past client hiring again: {values['company']}",
                  f"New {name} openings. Earlier with us: {had}. Ask the account owner to request current requirements.",
                  link=f"/opportunities?company={values['company']}", key=f"recurrence:{trig['_id']}",
                  dedupe_hours=settings.RECENT_DAYS * 24)


def _prioritized_event(db, trig: dict, today: date) -> None:
    from app.mongo import radar

    radar.write_events([{
        "event_type": "opportunity.prioritized", "source": settings.EVENT_SOURCE, "source_job_id": None, "job_id": None,
        "company": trig["company"],
        "payload": {"trigger_id": trig["_id"], "company_key": trig["company_key"], "role_family": trig["role_family"],
                    "score": trig["score"], "h": trig["h"], "f": trig["f"], "c": trig["c"],
                    "demand_kind": trig["demand_kind"], "target_id": trig["target_id"], "why": trig["why"],
                    "r": trig.get("r"), "signal_types": trig.get("signal_types"), "f_provisional": True},
        "run_id": None, "correlation_id": f"trigger:{trig['_id']}",
        "idempotency_key": f"agent4:opportunity.prioritized:{trig['_id']}:{today.isoformat()}",
        "producer_version": settings.VERSION}])


def score_day(db=None, today: date | None = None, log=print) -> dict:
    """Signals + triggers for one day from the snapshots."""
    today = today or _today()
    signals = compute_signals(db, today)
    counts = {"signals": len(signals), **update_triggers(db, today, signals, utcnow())}
    log(f"[demand] {today}: {counts['signals']} signals (velocity / past client), {counts['triggers_new']} new triggers, "
        f"{counts['prioritized']} prioritized, {counts['excluded']} excluded")
    return counts


def run_daily(db=None, today: date | None = None, force: bool = False, dry_run: bool = False, log=print) -> dict:
    """The daily job: record openings, then signals and triggers. dry_run scores the existing snapshots in memory
    and writes nothing (the queue it returns is what the triggers would be)."""
    today = today or _today()
    if dry_run:
        signals = compute_signals(db, today, write=False)
        comps = {c["_id"]: c for c in _mdb()["demand_companies"].find({"_id": {"$in": sorted({s["company_key"] for s in signals})}})}
        preview = []
        for s in signals:
            v = _scored(s, comps.get(s["company_key"]))
            if not v["excluded_reason"]:
                preview.append({"company": v["company"], "role_family": s["role_family"], "score": v["score"], "h": v["h"],
                                "f": v["f"], "c": v["c"], "demand_kind": v["demand_kind"], "why": v["why"]})
        preview.sort(key=lambda r: -r["score"])
        log(f"[demand] dry run {today}: {len(signals)} velocity signals (nothing written)")
        return {"dry_run": True, "signals": len(signals), "queue": preview[:20]}
    rec = record_openings(db, today=today, force=force, log=log)
    if rec.get("skipped") and rec.get("reason") != "already_recorded":  # low coverage: no scoring on partial data
        return {"record": rec, "skipped": True}
    counts = score_day(db, today, log=log)
    return {"record": rec, **counts}


def _trigger_row(t: dict) -> dict:
    return {"id": t["_id"], "company": t.get("company"), "role_family": t.get("role_family"), "score": t.get("score"),
            "h": t.get("h"), "f": t.get("f"), "c": t.get("c"), "status": t.get("status"),
            "demand_kind": t.get("demand_kind"), "target_id": t.get("target_id"),
            "low_history": bool((t.get("metrics") or {}).get("low_history")), "signal_active": t.get("signal_active"),
            "why": t.get("why"), "next_action": t.get("next_action")}


def queue(db=None, limit: int = 50, include_excluded: bool = False) -> list[dict]:
    """Open triggers, highest score first (read only)."""
    flt: dict = {"status": {"$in": list(settings.OPEN_STATUSES)}}
    if not include_excluded:
        flt["excluded_reason"] = None
    rows = _mdb()["demand_triggers"].find(flt).sort([("score", -1), ("_id", 1)]).limit(limit)
    return [_trigger_row(t) for t in rows]
