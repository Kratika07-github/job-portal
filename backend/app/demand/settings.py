"""
Agent 4 (Project Trigger Detective) numbers, in one place so they can be tuned without touching the code.
Design: "Agent 4 (Project Trigger Detective): v1 design" (27 Nov 2026), with Kratika's decisions of the same day.
"""

VERSION = "demand-3"  # demand-3 (2 Dec): R (relationship) and Trigger E; demand-2 (1 Dec): F points for Agent 3 3.2 labels  # stored on what Agent 4 writes; change it when the logic changes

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

# ---- PR 2: velocity (Trigger C) and the trigger score ------------------------------------------------------------
RECENT_DAYS = 14  # R = new unique openings in the last 14 days
BASELINE_DAYS = 56  # B = new unique openings in the 56 days before that
SMOOTHING_PER_DAY = 0.05  # k in V = (R/14 + k) / (B/56 + k): about 1 opening in 20 days, so small numbers do not jump
MIN_RECENT = 3  # 1 or 2 openings are noise
ACCELERATION_V = 2.0  # the rate at least doubled
MIN_HISTORY_DAYS = 28  # since the company's history_start; before that B is not real
MIN_BASELINE_DAYS = 14  # recorded days in the baseline window needed to call it acceleration (gaps, young history)
LOW_HISTORY_MIN_RECENT = 5  # under 28 days of history only a burst of 5+ fires, marked low_history
SIGNAL_ACTIVE_DAYS = 14  # a trigger without a signal for this long gets signal_active = false

WEIGHTS = {"p": 0.30, "h": 0.25, "r": 0.20, "f": 0.15, "c": 0.10}  # blueprint: T = 0.30P + 0.25H + 0.20R + 0.15F + 0.10C
# Offshore fit points per Agent 3 label (Kratika, 1 Dec). Unknown is never yes; Location limited is "ask, don't
# reject" (the listing hints at a place, nothing written), so it is low but not 0 and never excludes a company.
F_POINTS = {"Eligible": 100.0, "Likely": 70.0, "Unconfirmed": 40.0, "Review": 40.0, "Location limited": 25.0,
            "Restricted": 0.0}
F_UNASSESSED = 40.0  # an opening Agent 3 has not classified counts like Unconfirmed
CREDIBILITY_OWN = 100.0  # the company's own ATS or careers site
CREDIBILITY_BOARD = 60.0  # a job board or aggregator
BOARD_SOURCES = {"remoteok", "himalayas", "jobicy", "weworkremotely", "workingnomads", "hnhiring", "workable"}
FRESHNESS = ((2, 100.0), (7, 80.0), (14, 60.0))  # newest opening at most N days old -> points; older: 30
FRESHNESS_OLD = 30.0
PRIORITIZED_SCORE = 30.0  # maximum is 70 since demand-3 (P = 0; R from our own records); tuned after the first review
SCORE_MAX_NOW = 70.0  # 100 minus the P weight, while no news source is on (project.news_enabled(): 100 then)
EXCLUDE_RESTRICTED_SHARE = 0.9  # 90%+ of the recent openings Restricted (written restriction only, not Location
# limited) -> excluded (kept, hidden by default)

# ---- R: relationship strength from our own records (relationship.py, 2 Dec) ------------------------------------
R_RECENT_DAYS = 180  # a step / requirement this recent counts in full
R_OLD_DAYS = 365  # up to a year: R_AGED_FACTOR, older: R_OLD_FACTOR
R_AGED_FACTOR = 0.75
R_OLD_FACTOR = 0.5
R_NO_OFFSHORE_CAP = 15.0  # the company said no to offshore (lost: no_offshore, or eligibility memory "no")

# ---- Trigger E: existing partner demand recurrence (relationship.py) --------------------------------------------
RECURRENCE_DAYS = 365  # past demand (confirmed requirement, submitted / interview / placed) this recent counts
RECURRENCE_MIN_RECENT = 1  # new openings in the skill area in the last RECENT_DAYS: one is enough
SIGNAL_TYPES = ("hiring_velocity", "demand_recurrence")

# lifecycle: Agent 4 itself only creates (detected) and prioritizes; every later step is a person's (PR 3 API)
STATUSES = ("detected", "corroborated", "prioritized", "buyer_qualification", "confirmed", "rejected", "nurture")
OPEN_STATUSES = ("detected", "corroborated", "prioritized", "buyer_qualification", "nurture")
EVENT_SOURCE = "agent4"  # job_events.source for opportunity.prioritized (Kratika, 27 Nov)

# Never a trigger (Kratika, 27 Nov); they stay in the ledger and snapshots. Company names are compared with
# normalize_company(), so "Jobgether Inc." matches "Jobgether". Add names here as they show up.
EXCLUDED_COMPANIES = (
    "Jobgether",  # aggregator on its own Lever board: hides the real employer
    "CFO Insights",  # job-board style poster
    "HRtechX",  # job-board style poster
)
EXCLUDED_FAMILIES = ("tech_other",)  # "20 new tech openings" says nothing to sales
