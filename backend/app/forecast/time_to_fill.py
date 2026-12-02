"""
Agent 5 v1 part: time-to-fill per skill area (design doc, "Methods": plain statistics, no model).

Reads the job index (app/ingest/job_index.py), writes nothing. A closed index row = a job that left its board while
the board answered fine; open_days = closed_at - (posted_at or first seen). Only the full-list sources are indexed
(Greenhouse, Lever, Ashby, Personio, Teamtailor, Breezy ...), so these numbers describe about a third of all jobs.

Per skill area (tech jobs, Agent 2's role family), closings of the last WINDOW_DAYS:
    median_days, p75_days     half / three quarters of the jobs were gone by then
    reach_out_days            p25: reach out within this many days to catch 3 of 4 openings
Fewer than MIN_SAMPLE closings: the numbers are left out and the row says how many there are. Every row also says
how many companies its closings come from (Varsha, 1 Dec: a few big Greenhouse / Lever boards can dominate a skill
area; the index has no Workday enterprises).

    summarize(rows, min_sample) -> dict       pure: tests and the API share it
    time_to_fill(now=None) -> dict            reads the job index, then summarize
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

from app.demand import projects
from app.intel.dedup import normalize_company
from app.demand import settings as demand_settings

WINDOW_DAYS = 90  # the job index keeps rows 90 days after their last listing
MIN_SAMPLE = 30  # Varsha, 1 Dec: under ~30 closed jobs a median is mostly a few companies' habits
SOURCES_NOTE = ("From companies on Greenhouse, Lever, Ashby, Personio, Teamtailor, Breezy and similar boards "
                "(mostly product companies), not the big enterprises on Workday")


def percentile(values: list[float], q: float) -> float | None:
    """Nearest-rank percentile (q in 0..100) of a non-empty list; None when empty."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(q / 100 * len(ordered)))
    return ordered[rank - 1]


def _stats(days: list[float], min_sample: int, companies: set | None = None) -> dict:
    n = len(days)
    nc = len(companies or ())
    if n < min_sample:
        return {"closed": n, "companies": nc, "enough": False, "median_days": None, "p75_days": None,
                "reach_out_days": None, "note": f"Not enough closings yet ({n} of {min_sample})"}
    return {"closed": n, "companies": nc, "enough": True, "median_days": round(percentile(days, 50), 1),
            "p75_days": round(percentile(days, 75), 1), "reach_out_days": math.floor(percentile(days, 25)),
            "note": None}


def summarize(rows, min_sample: int = MIN_SAMPLE) -> dict:
    """rows: closed index rows with role_family, is_tech, open_days (+ company, board). Tech only; families sorted by
    most closings."""
    by_family: dict[str, list[float]] = {}
    comps: dict[str, set] = {}
    all_days: list[float] = []
    for r in rows:
        if not r.get("is_tech") or r.get("open_days") is None:
            continue
        fam = r.get("role_family")
        if not fam or fam in demand_settings.EXCLUDED_FAMILIES:
            continue
        d = float(r["open_days"])
        by_family.setdefault(fam, []).append(d)
        all_days.append(d)
        key = normalize_company(r.get("company")) or r.get("board")
        if key:
            comps.setdefault(fam, set()).add(key)
    families = [{"role_family": fam, "label": projects.label(fam), **_stats(days, min_sample, comps.get(fam))}
                for fam, days in by_family.items()]
    families.sort(key=lambda f: (-f["closed"], f["role_family"]))
    overall = _stats(all_days, min_sample, set().union(*comps.values()) if comps else set())
    return {"window_days": WINDOW_DAYS, "min_sample": min_sample, "all_tech": overall, "families": families,
            "note": overall["note"], "sources_note": SOURCES_NOTE}


def time_to_fill(now: datetime | None = None, min_sample: int = MIN_SAMPLE) -> dict:
    from app.mongo import router

    now = now or datetime.now(timezone.utc)
    col = router.collection_for_write("job_index")  # its fixed home (the last cluster)
    rows = col.find({"status": "closed", "closed_at": {"$gte": now - timedelta(days=WINDOW_DAYS)}, "is_tech": True},
                    {"role_family": 1, "is_tech": 1, "open_days": 1, "company": 1, "board": 1})
    return summarize(list(rows), min_sample)
