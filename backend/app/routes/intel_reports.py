"""
Agent 2 weekly reports page (admins only). The reports only read jobs / job_intel (app/intel/weekly.py).

    GET  /v1/intel-reports                      the saved runs, newest first (headline numbers)
    GET  /v1/intel-reports/status               {"running": bool}
    GET  /v1/intel-reports/{id}                 one run: every report's summary + rows
    GET  /v1/intel-reports/{id}/csv/{report}    one report's saved rows as a CSV file
    POST /v1/intel-reports/run                  run now (in the background; 409 while one is running)
"""

from __future__ import annotations

import csv
import io
import threading

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse

from app.auth import require_admin
from app.intel import weekly

router = APIRouter(prefix="/v1/intel-reports", tags=["intel-reports"], dependencies=[Depends(require_admin)])


def _db():
    from app.mongo.client import main_db

    return main_db()


@router.get("")
def list_reports() -> dict:
    rows = _db()["intel_reports"].find({}, {"at": 1, "week": 1, "trigger": 1, "seconds": 1, "rules_version": 1,
                                            "ok": 1, "headline": 1, "errors": 1}).sort("at", -1)
    return {"items": [{"id": r["_id"], **{k: v for k, v in r.items() if k != "_id"}} for r in rows],
            "running": weekly.running(), "labels": weekly.REPORTS}


@router.get("/status")
def status() -> dict:
    return {"running": weekly.running()}


@router.post("/run", status_code=202)
def run_now(user=Depends(require_admin)) -> dict:
    if weekly.running():
        raise HTTPException(status_code=409, detail="The reports are already running")
    from app import audit

    audit.record("reports.started", user, "intel_reports", None, note="Agent 2 weekly reports, by hand")
    threading.Thread(target=weekly.run_weekly, kwargs={"trigger": "button"}, name="intel-reports", daemon=True).start()
    return {"started": True, "message": "Running the six reports (about 5 minutes)."}


def _one(report_id: int) -> dict:
    doc = _db()["intel_reports"].find_one({"_id": report_id})
    if doc is None:
        raise HTTPException(status_code=404, detail="No such report")
    return doc


@router.get("/{report_id}")
def get_report(report_id: int) -> dict:
    doc = _one(report_id)
    return {"id": doc["_id"], **{k: v for k, v in doc.items() if k != "_id"}, "labels": weekly.REPORTS}


@router.get("/{report_id}/csv/{report}")
def report_csv(report_id: int, report: str) -> StreamingResponse:
    if report not in weekly.REPORTS:
        raise HTTPException(status_code=404, detail="No such report")
    rows = ((_one(report_id).get("reports") or {}).get(report) or {}).get("rows") or []
    buf = io.StringIO()
    if rows:
        w = csv.DictWriter(buf, fieldnames=list(rows[0].keys()), extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    name = f"agent2_{report}_{report_id}.csv"
    return StreamingResponse(iter(["﻿" + buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="{name}"'})
