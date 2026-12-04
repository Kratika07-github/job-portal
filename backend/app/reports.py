"""
Reports page (4 Dec): what an admin reads once a day and once a week, in plain words. Read only: it reads what the
agents already recorded and saves a small summary (a few KB) so the next report can compare with it.

    daily   the last 24 hours, compared with the same 24 hours a week before (not with the day before: weekends
            would look like a crash)
    weekly  the last 7 days, compared with the 7 days before those

Live: the page asks for live(kind) and gets the report built now (kept LIVE_SECONDS, so opening the page again is
fast); it moves on by itself as the agents record new openings, opportunities and steps. On top of that a copy is
saved every day at REPORTS_DAILY_AT (09:00 India time) and every REPORTS_WEEKLY_AT (Friday 18:00) for the
history ("Earlier") and the bell.

Sections (each one: a headline, the change, a short table, sometimes "what to do"):

    market       unique openings (Agent 4 ledger: one per real opening, not per posting), skill areas rising and
                 falling, companies hiring (new ones marked), countries, contract vs permanent
    offshore     Agent 3 labels of those openings, what blocks India, companies worth asking (most "unclear" openings)
    sales        sales steps in the period, new opportunities (top by score), weekly: opportunities stuck after
                 "contacted", reply rate by score band (does the score pick the right companies?)
    forecast     weekly: Agent 5 state and this month's offers vs target
    quality      weekly: quality gates, Agent 2 report headline, jobs without a description per source, sources
                 with problems; daily: only what needs attention today

    build(kind, now) -> report dict            compute (no write)
    live(kind, refresh) -> report dict         build, kept LIVE_SECONDS (no write)
    run(kind, now, log) -> report dict         build + save + bell (weekly always, daily only when something stands out)
    run_if_due(log)                            the scheduler, every few minutes
    latest(kind) / get(report_id) / history(kind)

Stored in `analysis_reports` (history collection: may be in any cluster): the last KEEP["daily"] daily and
KEEP["weekly"] weekly reports. A section that fails is saved as {"error": ...}; the others are still built.
"""

from __future__ import annotations

import threading
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone

COLLECTION = "analysis_reports"
KINDS = ("daily", "weekly")
KEEP = {"daily": 30, "weekly": 12}
IST = timezone(timedelta(hours=5, minutes=30))
DAYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}
FITS = ("Eligible", "Likely")
UNCLEAR = ("Unconfirmed", "Review")
CLASS_ORDER = ("Eligible", "Likely", "Unconfirmed", "Review", "Location limited", "Restricted", "unassessed")
REPLIED = ("reply", "meeting", "submitted", "interview", "offer", "placed")
STAGES = ("contacted", "reply", "meeting", "submitted", "interview", "offer", "placed", "lost")
MIN_BASE = {"daily": 5, "weekly": 10}  # a change on fewer openings than this is noise: not called rising / falling
MIN_N = 5  # a rate on fewer than this many is shown as counts only
STUCK_DAYS = 14
ATTRIBUTION_DAYS = 90
TOP = 8
BIG_CHANGE_PCT = 40.0  # daily bell: openings moved this much against the same 24 hours last week ...
BIG_CHANGE_BASE = 50  # ... on at least this many openings
LIVE_SECONDS = 300  # a live report is built again after this long (or on Refresh)
SPAN = {"daily": timedelta(days=1), "weekly": timedelta(days=7)}

_lock = threading.Lock()


# ---------------------------------------------------------------- periods

def period(kind: str, now: datetime) -> dict:
    """The time a report covers (start inclusive, end = now, exclusive) and the time it compares with: the same span
    a week earlier."""
    span = SPAN[kind]
    prev_end = now - timedelta(days=7)
    return {"start": now - span, "end": now, "prev_start": prev_end - span, "prev_end": prev_end}


def _D(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=timezone.utc)


def _rng(start: datetime, end: datetime) -> dict:
    return {"$gte": start, "$lt": end}


def _aware(dt):
    return dt.replace(tzinfo=timezone.utc) if isinstance(dt, datetime) and dt.tzinfo is None else dt


def change_pct(now: float | int | None, before: float | int | None) -> float | None:
    if not before or now is None:
        return None
    return round(100.0 * (now - before) / before, 1)


def _rate(a: int, b: int) -> float | None:
    return round(100.0 * a / b, 1) if b >= MIN_N else None


# ---------------------------------------------------------------- sections (pure: tests feed them lists)

def market(rows: list[dict], prev: list[dict], known_before: set[str], kind: str) -> dict:
    """Ledger rows of the period and of the period compared with. known_before: company keys with openings in the 60
    days before the period (a company not in it is new)."""
    fam, fam_prev, fam_fits = Counter(), Counter(), Counter()
    comp, comp_fits, names = Counter(), Counter(), {}
    countries, engagement = Counter(), Counter()
    postings = fits = 0
    for r in rows:
        f = r.get("role_family") or "unknown"
        fit = r.get("offshore_class") in FITS
        fam[f] += 1
        fam_fits[f] += fit
        fits += fit
        key = r.get("company_key") or r.get("company") or "unknown"
        comp[key] += 1
        comp_fits[key] += fit
        names.setdefault(key, r.get("company") or key)
        countries[r.get("country") or "unknown"] += 1
        engagement[r.get("engagement") or "unknown"] += 1
        postings += r.get("posting_count") or 1
    for r in prev:
        fam_prev[r.get("role_family") or "unknown"] += 1
    prev_fits = sum(1 for r in prev if r.get("offshore_class") in FITS)
    base = MIN_BASE[kind]
    compared = bool(prev)  # nothing recorded in the time before (records start later): no trends, no "new"
    families = [{"role_family": f, "openings": n, "before": fam_prev.get(f, 0), "fits": fam_fits[f],
                 "change_pct": change_pct(n, fam_prev.get(f, 0))} for f, n in fam.most_common()]
    moving = [x for x in families if max(x["openings"], x["before"]) >= base and x["role_family"] != "unknown"]
    moving += [{"role_family": f, "openings": 0, "before": n, "fits": 0, "change_pct": -100.0}
               for f, n in fam_prev.items() if f not in fam and n >= base and f != "unknown"]
    moving = moving if compared else []
    rising = sorted((x for x in moving if (x["change_pct"] or 0) > 0 or (x["before"] == 0 and x["openings"])),
                    key=lambda x: (-(x["openings"] - x["before"]), x["role_family"]))[:5]
    falling = sorted((x for x in moving if (x["change_pct"] or 0) < 0),
                     key=lambda x: (x["openings"] - x["before"], x["role_family"]))[:5]
    new_keys = [k for k in comp if k not in known_before and k != "unknown"]
    companies = [{"company": names[k], "openings": n, "fits": comp_fits[k], "new": k in set(new_keys)}
                 for k, n in comp.most_common(TOP)]
    known_eng = {k: v for k, v in engagement.items() if k != "unknown"}
    n = len(rows)
    return {
        "openings": n, "openings_before": len(prev), "change_pct": change_pct(n, len(prev)), "compared": compared,
        "postings": postings, "fits": fits, "fits_before": prev_fits, "fits_change_pct": change_pct(fits, prev_fits),
        "fit_rate_pct": round(100.0 * fits / n, 1) if n else None,
        "families": families[:TOP], "rising": rising, "falling": falling,
        "companies": companies, "companies_hiring": len(comp),
        "new_companies": len(new_keys),
        "new_company_names": [names[k] for k, _ in sorted(((k, comp[k]) for k in new_keys), key=lambda x: -x[1])][:5],
        "countries": [{"country": c, "openings": v} for c, v in countries.most_common(6)],
        "engagement": {k: v for k, v in sorted(known_eng.items(), key=lambda x: -x[1])},
        "engagement_known_pct": round(100.0 * sum(known_eng.values()) / n, 1) if n else None,
    }


def _blocker(a: dict) -> str | None:
    if a.get("geography_status") == "confirmed_no":
        return "Only some countries allowed (not India)"
    if a.get("legal_status") == "confirmed_no":
        return "Citizenship / clearance / legal rule"
    if a.get("engagement_status") == "confirmed_no":
        return "Not open to vendors (no C2C / contract)"
    if a.get("legal_status") == "review":
        return "Legal point to check (export, data)"
    return None


def offshore(rows: list[dict], prev: list[dict], assessed: list[dict]) -> dict:
    """Agent 3 labels of the period's openings (ledger), why India is blocked and what to ask (job_assessments of the
    period), and the companies with the most unclear openings."""
    classes = Counter(r.get("offshore_class") or "unassessed" for r in rows)
    before = Counter(r.get("offshore_class") or "unassessed" for r in prev)
    blockers, questions = Counter(), Counter()
    for a in assessed:
        cls = a.get("classification")
        if cls in ("Restricted", "Location limited"):
            b = _blocker(a)
            if b:
                blockers[b] += 1
        elif cls in UNCLEAR and a.get("next_question"):
            questions[str(a["next_question"]).strip()[:160]] += 1
    unclear, names = Counter(), {}
    for r in rows:
        if r.get("offshore_class") in UNCLEAR:
            key = r.get("company_key") or r.get("company") or "unknown"
            unclear[key] += 1
            names.setdefault(key, r.get("company") or key)
    n = len(rows)
    fits = classes["Eligible"] + classes["Likely"]
    return {
        "classes": [{"label": c, "openings": classes.get(c, 0), "before": before.get(c, 0),
                     "change_pct": change_pct(classes.get(c, 0), before.get(c, 0))}
                    for c in CLASS_ORDER if classes.get(c) or before.get(c)],
        "fits": fits, "fit_rate_pct": round(100.0 * fits / n, 1) if n else None,
        "unclear": classes["Unconfirmed"] + classes["Review"],
        "blockers": [{"reason": k, "jobs": v} for k, v in blockers.most_common(5)],
        "questions": [{"question": k, "jobs": v} for k, v in questions.most_common(5)],
        "ask_companies": [{"company": names[k], "unclear_openings": v} for k, v in unclear.most_common(5)],
    }


def score_band(score) -> str:
    from app.demand import settings

    s = float(score or 0)
    if s >= settings.PRIORITIZED_SCORE:
        return f"{settings.PRIORITIZED_SCORE:.0f}+ (prioritized)"
    if s >= settings.PRIORITIZED_SCORE - 10:
        return f"{settings.PRIORITIZED_SCORE - 10:.0f}-{settings.PRIORITIZED_SCORE - 1:.0f}"
    return f"under {settings.PRIORITIZED_SCORE - 10:.0f}"


def attribution(steps: list[dict]) -> list[dict]:
    """Reply rate by the score the opportunity had when it was first contacted (steps of the last ATTRIBUTION_DAYS,
    with their signal copy). One track = company + opportunity."""
    from app.demand import settings

    first: dict[tuple, dict] = {}
    replied: set[tuple] = set()
    for s in sorted(steps, key=lambda x: (_aware(x.get("happened_on")) or datetime.min.replace(tzinfo=timezone.utc),
                                          x.get("_id") or 0)):
        if s.get("trigger_id") is None:
            continue
        track = (s.get("company_key"), s.get("trigger_id"))
        if s.get("stage") == "contacted" and track not in first:
            first[track] = s
        if s.get("stage") in REPLIED and track in first:
            replied.add(track)
    bands: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for track, s in first.items():
        band = score_band((s.get("signal") or {}).get("score"))
        bands[band][0] += 1
        bands[band][1] += track in replied
    order = [score_band(99), score_band(settings.PRIORITIZED_SCORE - 1), score_band(0)]  # highest first
    return [{"band": b, "contacted": c, "replied": r, "reply_rate_pct": _rate(r, c)}
            for b, (c, r) in sorted(bands.items(), key=lambda x: order.index(x[0]) if x[0] in order else 9)]


def sales(steps: list[dict], prev_steps: list[dict], new_triggers: list[dict], prev_new: int,
          stuck: list[dict] | None = None, recent_steps: list[dict] | None = None) -> dict:
    now_c = Counter(s.get("stage") for s in steps)
    before_c = Counter(s.get("stage") for s in prev_steps)
    open_new = [t for t in new_triggers if not t.get("excluded_reason")]
    top = sorted(open_new, key=lambda t: (-(t.get("score") or 0), t.get("_id") or 0))[:5]
    out = {
        "steps": [{"stage": st, "count": now_c.get(st, 0), "before": before_c.get(st, 0)}
                  for st in STAGES if now_c.get(st) or before_c.get(st)],
        "steps_total": len(steps), "steps_total_before": len(prev_steps),
        "new_opportunities": len(open_new), "new_opportunities_before": prev_new,
        "new_prioritized": sum(1 for t in open_new if t.get("status") == "prioritized"),
        "top_new": [{"id": t.get("_id"), "company": t.get("company") or t.get("company_key"),
                     "role_family": t.get("role_family"), "score": round(float(t.get("score") or 0), 1),
                     "why": (t.get("why") or "")[:200] if isinstance(t.get("why"), str) else None} for t in top],
    }
    if stuck is not None:
        out["stuck"] = len(stuck)
        out["stuck_top"] = stuck[:5]
    if recent_steps is not None:
        out["reply_by_score"] = attribution(recent_steps)
    return out


def highlights(rep: dict) -> list[str]:
    """Up to four plain sentences for the top of the page and the bell."""
    out: list[str] = []
    m, o, s = rep.get("market") or {}, rep.get("offshore") or {}, rep.get("sales") or {}
    vs = "the same 24 hours last week" if rep["kind"] == "daily" else "the week before"
    if "openings" in m:
        ch = m.get("change_pct")
        if ch is not None:
            out.append(f"{m['openings']:,} new openings, {abs(ch):.0f}% {'more' if ch >= 0 else 'fewer'} than {vs}.")
        elif m.get("compared") is False and m["openings"]:
            out.append(f"{m['openings']:,} new openings. No openings were recorded in the {'day' if rep['kind'] == 'daily' else 'week'}"
                       " before (the records start later), so there is no comparison yet.")
        else:
            out.append(f"{m['openings']:,} new openings.")
    if m.get("rising"):
        r = m["rising"][0]
        out.append(f"Growing fastest: {r['role_family'].replace('_', ' ')} jobs, {r['before']:,} -> {r['openings']:,} openings.")
    if o.get("fit_rate_pct") is not None:
        out.append(f"{o['fits']:,} of them ({o['fit_rate_pct']:.0f}%) can likely be done from India.")
    if s.get("new_opportunities"):
        out.append(f"{s['new_opportunities']:,} new sales opportunities, {s.get('new_prioritized', 0):,} of them worth "
                   "contacting first (prioritized).")
    return out[:4]  # attention items are shown on their own (and added to the bell)


def stands_out(rep: dict) -> bool:
    """Daily bell only when something needs a look: an attention item, or openings moved a lot."""
    m = rep.get("market") or {}
    big = (m.get("change_pct") is not None and abs(m["change_pct"]) >= BIG_CHANGE_PCT
           and max(m.get("openings", 0), m.get("openings_before", 0)) >= BIG_CHANGE_BASE)
    return bool(rep.get("attention")) or big


# ---------------------------------------------------------------- reading the database

def _mdb():
    from app.mongo.client import main_db

    return main_db()


LEDGER_FIELDS = {"company": 1, "company_key": 1, "role_family": 1, "country": 1, "engagement": 1, "offshore_class": 1,
                 "posting_count": 1}


def _ledger(start: datetime, end: datetime) -> list[dict]:
    """Openings Agent 4 found in the time (created_at). A row the ledger rebuilt for an old posting is not new: the
    posting day must be at most 2 days before. Rows without created_at count by their posting day."""
    flt = {"$or": [{"created_at": _rng(start, end), "first_seen_on": {"$gte": _D(start.date() - timedelta(days=2))}},
                   {"created_at": {"$exists": False}, "first_seen_on": _rng(_D(start.date()), end)}]}
    return list(_mdb()["opening_ledger"].find(flt, LEDGER_FIELDS))


def _known_before(start: datetime) -> set[str]:
    day = start.date()
    rows = _mdb()["opening_ledger"].find({"first_seen_on": _rng(_D(day - timedelta(days=60)), _D(day))},
                                         {"company_key": 1})
    return {r.get("company_key") for r in rows if r.get("company_key")}


def _assessed(start: datetime, end: datetime) -> list[dict]:
    from app.mongo import router as storage

    fields = {"classification": 1, "geography_status": 1, "engagement_status": 1, "legal_status": 1, "next_question": 1}
    return [a for col in storage.collections_for_read("job_assessments")
            for a in col.find({"assessed_at": _rng(start, end)}, fields)]


def _step_time(start: datetime, end: datetime) -> dict:
    """Sales steps recorded in the time (at); old rows without `at` by their day."""
    return {"$or": [{"at": _rng(start, end)}, {"at": {"$exists": False}, "happened_on": _rng(start, end)}]}


def _steps(flt: dict, fields: dict | None = None) -> list[dict]:
    from app.demand import outcomes
    from app.mongo import router as storage

    fields = fields or {"stage": 1, "happened_on": 1, "at": 1, "company_key": 1, "trigger_id": 1, "signal.score": 1}
    return [s for col in storage.collections_for_read(outcomes.COLLECTION) for s in col.find(flt, fields)]


def _stuck(today: date) -> list[dict]:
    from app.demand import settings

    flt = {"status": {"$in": list(settings.OPEN_STATUSES)}, "outcome_stage": "contacted",
           "outcome_at": {"$lt": _D(today - timedelta(days=STUCK_DAYS))}}
    out = []
    for t in _mdb()["demand_triggers"].find(flt, {"company": 1, "company_key": 1, "role_family": 1, "outcome_at": 1})\
            .sort("outcome_at", 1).limit(200):
        at = _aware(t.get("outcome_at"))
        out.append({"id": t["_id"], "company": t.get("company") or t.get("company_key"), "role_family": t.get("role_family"),
                    "days": (today - at.date()).days if at else None})
    return out


def _sales(kind: str, p: dict, today: date) -> dict:
    col = _mdb()["demand_triggers"]
    fields = {"company": 1, "company_key": 1, "role_family": 1, "score": 1, "status": 1, "why": 1, "excluded_reason": 1}
    new = list(col.find({"first_detected_at": _rng(p["start"], p["end"])}, fields))
    prev_new = col.count_documents({"first_detected_at": _rng(p["prev_start"], p["prev_end"]), "excluded_reason": None})
    steps = _steps(_step_time(p["start"], p["end"]))
    prev = _steps(_step_time(p["prev_start"], p["prev_end"]))
    if kind == "daily":
        return sales(steps, prev, new, prev_new)
    recent = _steps({"happened_on": {"$gte": _D(today - timedelta(days=ATTRIBUTION_DAYS))}})
    return sales(steps, prev, new, prev_new, stuck=_stuck(today), recent_steps=recent)


def _forecast(today: date) -> dict:
    from app.forecast import forecast, offers

    f = forecast.public(forecast.latest())
    out = {"status": f.get("status"), "note": f.get("note"), "week": f.get("week"),
           "families": (f.get("families") or [])[:5]}
    try:
        m = offers.month_view(today)
        out["offers"] = {k: m.get(k) for k in ("month", "target", "achieved", "forecast", "gap", "openings_needed",
                                               "days_left")}
        out["offers"]["note"] = (m.get("calibration") or {}).get("note")
        out["offers"]["recommendations"] = [r.get("text") or r.get("title") or str(r)
                                            for r in (m.get("recommendations") or [])[:3]]
    except Exception as exc:
        out["offers"] = {"error": str(exc)[:200]}
    return out


def descriptions_missing() -> dict:
    """Live jobs without a description, per source (only sources where it is 50+ jobs)."""
    from app.mongo import router as storage

    have = set()
    for col in storage.collections_for_read("job_texts"):
        have.update(d["_id"] for d in col.find({}, {"_id": 1}))
    total, missing = Counter(), Counter()
    for d in _mdb()["jobs"].find({}, {"_id": 1, "source": 1}):
        total[d.get("source")] += 1
        if d["_id"] not in have:
            missing[d.get("source")] += 1
    n, m = sum(total.values()), sum(missing.values())
    return {"jobs": n, "missing": m, "missing_pct": round(100.0 * m / n, 1) if n else None,
            "sources": [{"source": s, "missing": v, "of": total[s], "pct": round(100.0 * v / total[s], 1)}
                        for s, v in missing.most_common(6) if v >= 50]}


def _source_problems(now: datetime) -> list[dict]:
    from app.ingest import health
    from app.scheduler import get_schedule

    return [{"source": p.get("display_name") or p.get("source"), "level": p.get("level"), "kind": p.get("kind"),
             "message": (p.get("message") or "")[:200]}
            for p in health.check(None, get_schedule(), now) if p.get("level") in ("critical", "warning")][:8]


def _quality() -> dict:
    from app import quality
    from app.intel import weekly

    out: dict = {}
    q = quality.latest()
    if q:
        out["gates"] = [{"title": g.get("title"), "value": g.get("value"), "target": g.get("target"),
                         "unit": g.get("unit"), "status": g.get("status")} for g in q.get("gates", [])]
        out["passed"], out["failed"] = q.get("passed"), q.get("failed")
        out["needs_labels"] = q.get("needs_labels")
        out["measured_at"] = _aware(q.get("at")).isoformat() if q.get("at") else None
    doc = next(iter(weekly._db()["intel_reports"].find().sort("at", -1).limit(1)), None)
    if doc:
        out["agent2"] = weekly.headline(doc)
        out["agent2_at"] = _aware(doc.get("at")).isoformat() if doc.get("at") else None
    return out


def _attention(rep: dict, problems: list[dict]) -> list[str]:
    out = [f"{p['source']}: {p['message'] or p['level']}" for p in problems if p["level"] == "critical"][:3]
    try:
        from app.mongo import guard

        st = guard.status()
        if st["top"] >= guard.BELL_PCT:
            out.append(f"Database {st['top']:.0f}% full (see Agents Health).")
    except Exception:
        pass
    return out


def _safe(fn, *args):
    try:
        return fn(*args)
    except Exception as exc:  # one section failing never stops the report
        return {"error": f"{exc.__class__.__name__}: {str(exc)[:200]}"}


def build(kind: str, now: datetime | None = None) -> dict:
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {KINDS}")
    now = now or datetime.now(timezone.utc)
    today = now.astimezone(IST).date()
    p = period(kind, now)
    rep: dict = {"_id": f"{kind}:{today.isoformat()}", "kind": kind, "at": now,
                 "period": {k: v.isoformat() for k, v in p.items()}}

    def _market_and_offshore():
        rows, prev = _ledger(p["start"], p["end"]), _ledger(p["prev_start"], p["prev_end"])
        return (market(rows, prev, _known_before(p["start"]), kind),
                offshore(rows, prev, _assessed(p["start"], p["end"])))

    both = _safe(_market_and_offshore)
    rep["market"], rep["offshore"] = both if isinstance(both, tuple) else (both, both)
    rep["sales"] = _safe(_sales, kind, p, today)
    problems = _safe(_source_problems, now)
    problems = problems if isinstance(problems, list) else []
    if kind == "weekly":
        rep["forecast"] = _safe(_forecast, today)
        rep["quality"] = _safe(_quality)
        if isinstance(rep["quality"], dict) and "error" not in rep["quality"]:
            rep["quality"]["descriptions"] = _safe(descriptions_missing)
            rep["quality"]["source_problems"] = problems
    rep["attention"] = _attention(rep, problems)
    rep["highlights"] = highlights(rep)
    return rep


# ---------------------------------------------------------------- saving, reading

def _cols():
    from app.mongo import router as storage

    return storage.collections_for_read(COLLECTION)


def save(rep: dict) -> None:
    from app.mongo import router as storage

    for col in _cols():  # a report run again replaces the one for the same period, wherever it is
        col.delete_one({"_id": rep["_id"]})
    storage.collection_for_write(COLLECTION).insert_one(rep)
    ids = sorted((d["_id"] for col in _cols() for d in col.find({"kind": rep["kind"]}, {"_id": 1})), reverse=True)
    old = ids[KEEP[rep["kind"]]:]
    if old:
        for col in _cols():
            col.delete_many({"_id": {"$in": old}})


def public(doc: dict | None) -> dict | None:
    if doc is None:
        return None
    out = {k: v for k, v in doc.items() if k != "_id"}
    out["id"] = doc["_id"]
    out["at"] = _aware(doc["at"]).isoformat() if isinstance(doc.get("at"), datetime) else doc.get("at")
    return out


def get(report_id: str) -> dict | None:
    for col in _cols():
        d = col.find_one({"_id": report_id})
        if d:
            return d
    return None


def latest(kind: str) -> dict | None:
    docs = [d for col in _cols() for d in col.find({"kind": kind}).sort("_id", -1).limit(1)]
    return max(docs, key=lambda d: d["_id"]) if docs else None


def history(kind: str) -> list[dict]:
    rows = [d for col in _cols() for d in col.find({"kind": kind}, {"_id": 1, "period": 1, "at": 1})]
    return [{"id": d["_id"], "start": d["period"]["start"], "end": d["period"]["end"],
             "at": _aware(d["at"]).isoformat() if isinstance(d.get("at"), datetime) else d.get("at")}
            for d in sorted(rows, key=lambda d: d["_id"], reverse=True)]


def _bell(rep: dict, log) -> None:
    try:
        from app import notify

        title = "Daily report ready" if rep["kind"] == "daily" else "Weekly report ready"
        text = " ".join([*(rep.get("highlights") or []), *(f"Attention: {a}" for a in rep.get("attention") or [])])
        notify.notify("reports", title, text[:500], level="warning" if rep.get("attention") else "info",
                      link=f"/admin/reports?tab={rep['kind']}", key=f"reports:{rep['_id']}", dedupe_hours=24, log=log)
    except Exception as exc:
        log(f"[reports] bell not sent: {exc}")


_live: dict = {}


def live(kind: str, refresh: bool = False, now: datetime | None = None) -> dict:
    """The report built now, for the page. Kept LIVE_SECONDS so every page open does not read the database again."""
    now = now or datetime.now(timezone.utc)
    hit = _live.get(kind)
    if refresh or hit is None or (now - hit["at"]).total_seconds() >= LIVE_SECONDS:
        hit = {**build(kind, now), "live": True}
        _live[kind] = hit
    return hit


def run(kind: str, now: datetime | None = None, log=print, bell: bool = True) -> dict:
    with _lock:
        rep = build(kind, now)
        save(rep)
    log(f"[reports] {kind} report {rep['_id']} saved")
    if bell and (kind == "weekly" or stands_out(rep)):
        _bell(rep, log)
    return rep


# ---------------------------------------------------------------- when (scheduler)

def last_slot(now: datetime, at: str) -> datetime:
    """The most recent scheduled time at or before now (India time), in UTC. at: "09:00" (every day) or "fri 18:00"."""
    parts = at.strip().lower().split()
    hour, minute = (int(x) for x in parts[-1].split(":"))
    local = now.astimezone(IST)
    slot = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if len(parts) == 2:
        slot -= timedelta(days=(local.weekday() - DAYS[parts[0][:3]]) % 7)
        if slot > local:
            slot -= timedelta(days=7)
    elif slot > local:
        slot -= timedelta(days=1)
    return slot.astimezone(timezone.utc)


def due(kind: str, now: datetime | None = None, at: str | None = None) -> bool:
    from app.config import get_settings

    now = now or datetime.now(timezone.utc)
    s = get_settings()
    at = at or (s.reports_daily_at if kind == "daily" else s.reports_weekly_at)
    last = latest(kind)
    return last is None or _aware(last["at"]) < last_slot(now, at)


def run_if_due(log=print) -> list[str]:
    """Called by the scheduler's maintenance thread: the reports that are due, each once."""
    from app.config import get_settings

    if not get_settings().reports_enabled or _lock.locked():
        return []
    done = []
    for kind in KINDS:
        try:
            if due(kind):
                run(kind, log=log)
                done.append(kind)
        except Exception as exc:
            log(f"[reports] {kind} report failed: {exc.__class__.__name__}: {exc}")
    return done
