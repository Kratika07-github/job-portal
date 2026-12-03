"""
Agent 3 step 3.3, the parts without a database: what decides a re-assessment, the row values, the event.
(store.py does the reading and writing; kept apart so these can be tested anywhere.)
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict

from app.eligibility.assess import ASSESS_VERSION
from app.eligibility.settings import Business

EVENT_TYPE = "offshore.assessed"
PRODUCER = f"offshore_feasibility/{ASSESS_VERSION}"


def settings_fingerprint(biz: Business) -> str:
    """Stable text of the business settings (sets sorted): changing a setting re-assesses every job."""
    d = {k: sorted(v) if isinstance(v, (set, frozenset)) else v for k, v in asdict(biz).items()}
    return json.dumps(d, sort_keys=True, default=list)


def assessment_hash(intel_input_hash: str | None, intel_rules_version: str | None, biz: Business, extra: str = "") -> str:
    """Same hash = same inputs (job text via Agent 2's hash, Agent 2 rules, Agent 3 version, settings, the company's
    answer in the eligibility memory): skip."""
    parts = [intel_input_hash or "", intel_rules_version or "", ASSESS_VERSION, settings_fingerprint(biz)]
    if extra:  # only when there is one, so the hashes of jobs without a company answer do not change
        parts.append(extra)
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()


def row_values(result: dict) -> dict:
    """Columns of job_assessments from one assess() result (the full result goes into data)."""
    dims = result.get("dimensions") or {}
    return {
        "classification": result["classification"],
        "india_based": bool(result.get("india_based")),
        "geography_status": (dims.get("geography") or {}).get("status"),
        "engagement_status": (dims.get("engagement") or {}).get("status"),
        "legal_status": (dims.get("legal") or {}).get("status"),
        "next_question": result.get("next_question"),
        "assess_version": result.get("assess_version") or ASSESS_VERSION,
    }


def event(job_id: int, source: str, source_job_id: str | None, company: str | None, title: str | None,
          result: dict, previous: str | None, h: str) -> dict:
    """offshore.assessed: written only when a job is assessed for the first time or its classification changes.
    Small on purpose (3 Dec, storage): the title, reasons and next question are in job_assessments (and jobs), so the
    event carries only what changed. `title` is kept in the signature for callers."""
    return {
        "event_type": EVENT_TYPE, "source": source or "unknown", "source_job_id": source_job_id, "job_id": job_id,
        "company": company,
        "payload": {"classification": result["classification"], "previous": previous,
                    "india_based": bool(result.get("india_based")), "assess_version": result.get("assess_version")},
        "run_id": None, "idempotency_key": f"{EVENT_TYPE}:{job_id}:{h[:16]}"[:300], "producer_version": PRODUCER,
    }
