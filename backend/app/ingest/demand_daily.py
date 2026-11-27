"""
Agent 4 wiring (Kratika): once a day, after Agent 2 + 3 and before the cleanup, record the unique tech openings
(opening ledger + daily snapshots) and score the hiring-velocity triggers.

    from app.ingest.demand_daily import after_fetch
    after_fetch(log)          # called by service.run_sync after auto_intel, before delete_old_jobs

The fetch runs every hour; only the first run of a UTC day does the work (Agent 4's demand_runs table remembers the
day). Low Agent 2 coverage makes Agent 4 skip on its own and try again on the next fetch. Own database session,
never raises, switched off with DEMAND_DAILY_ENABLED=false. Manual: python -m app.demand.cli run
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable


def after_fetch(log: Callable[[str], None] = print, session_factory=None, settings=None) -> dict:
    from app.config import get_settings

    s = settings or get_settings()
    if not getattr(s, "demand_daily_enabled", True):
        return {"skipped": "DEMAND_DAILY_ENABLED=false"}
    if session_factory is None:
        from app.db import SessionLocal as session_factory
    try:
        from sqlalchemy import inspect

        from app.demand.store import DemandRun, run_daily

        with session_factory() as db:
            if not inspect(db.get_bind()).has_table("demand_runs"):
                return {"skipped": "Agent 4 tables missing (migration 0052)"}
            today = datetime.now(timezone.utc).date()
            if db.get(DemandRun, today) is not None:
                return {"skipped": "already done today"}  # quiet: this is most hourly runs
            out = run_daily(db, today=today, log=log)
            log(f"[demand] daily run: {out.get('record', {}).get('openings', 0)} openings, "
                f"{out.get('signals', 0)} signals, {out.get('triggers_new', 0)} new triggers, "
                f"{out.get('prioritized', 0)} prioritized" if not out.get("skipped") else
                f"[demand] daily run skipped: {out.get('record', {}).get('reason')}")
            return out
    except Exception as exc:  # never break the fetch
        log(f"[demand] daily run failed: {type(exc).__name__}: {exc}")
        return {"error": str(exc)}
