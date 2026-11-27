"""
Agent 4 (Project Trigger Detective) numbers, in one place so they can be tuned without touching the code.
Design: "Agent 4 (Project Trigger Detective): v1 design" (27 Nov 2026), with Kratika's decisions of the same day.
"""

VERSION = "demand-1"  # stored on what Agent 4 writes; change it when the logic changes

# Retention (Kratika, 27 Nov): velocity needs 70 days (14 recent + 56 baseline), so the ledger keeps 90.
LEDGER_KEEP_DAYS = 90  # an opening not seen for this long is deleted from opening_ledger
SNAPSHOT_KEEP_DAYS = 400  # demand_snapshots rows (only non-zero rows are written)
SIGNAL_KEEP_DAYS = 90  # demand_signals rows

# Jobs live 4 days (JOBS_KEEP_DAYS on production), so every run rebuilds the last 5 days of snapshots.
SNAPSHOT_REBUILD_DAYS = 5

# Recording starts only after K1 (Agent 2 after every fetch) and K2 (full run) are live: with part of the jobs
# processed, counts would rise as coverage rises and look like acceleration. Below this share of live jobs with a
# job_intel row on the current rules, record_openings writes nothing (unless forced).
MIN_COVERAGE_PCT = 90.0

# target_companies.company_type containing one of these = a staffing firm: its demand is its clients' (client_demand)
STAFFING_WORDS = ("staff", "recruit")

JOB_IDS_KEPT = 20  # live job ids kept per opening, for evidence links
