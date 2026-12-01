# Agent 4: Project Trigger Detective (`app/demand/`)

Finds companies whose tech hiring is speeding up and puts them in a ranked investigation queue for sales.
Every trigger is a hypothesis, never a confirmed requirement. Design: "Agent 4 (Project Trigger Detective): v1
design", 27 Nov 2026, with Kratika's decisions of the same day.

v1 uses only data we already have (jobs, Agent 2, Agent 3), rules and MongoDB (Postgres until 30 Nov 2026). No news, LLM, CRM or Temporal yet;
in the score P = 0 and R = 0, and F is provisional until Agent 3's business answers.

## Delivery

| PR | Branch | Contents |
| --- | --- | --- |
| 1 | `varsha/agent4-01-snapshot` | migration 0052 (seven tables), opening ledger, daily snapshots, `record` CLI, tests |
| 2 | `varsha/agent4-02-signals-score` | velocity signals, project-to-skills table, H / F / C score, triggers + lifecycle, `opportunity.prioritized` event |
| 3 | `varsha/agent4-03-api` | `/v1/opportunities`, `/v1/demand/velocity`, `/v1/demand/stats`; Kratika builds the page |
| 4 | `varsha/agent4-04-tuning` | thresholds and weights after about 4 weeks of history |

## PR 1: opening ledger and daily snapshots

Jobs are deleted 4 days after posting, so Agent 4 keeps its own memory:

- `opening_ledger`: one row per unique opening (one Agent 2 `cluster_key`), kept 90 days after it was last seen.
  A repost or the same job on another board is the same row, so it is never counted as new again.
- `demand_companies`: one row per company (`normalize_company()` key), with `history_start` (the first day we fetched
  one of its jobs, never before recording began), `target_id` (target list match) and `is_staffing`.
- `demand_snapshots`: day x company x role family: `new_openings`, `open_openings`, `postings`, the Agent 3 classes of
  the new openings, and that day's Agent 2 `coverage_pct`. Non-zero rows only, kept 400 days.
- `demand_runs`: one row per recorded day (time, coverage, counts).
- `demand_signals`, `demand_triggers`, `demand_trigger_history`: created now, filled from PR 2 on.

`store.record_openings(db)` reads live tech jobs with `job_intel` on the current rules (and `job_assessments`),
upserts the ledger and companies, rebuilds the last 5 days of snapshots and applies retention. It is safe to run
again: the same input gives the same rows. The logic itself is in `ledger.py` (pure, no database).

**It runs once a day**: the hourly fetch calls it, and every later call that day skips (`demand_runs` keeps one
row per recorded day; `--force` records again). **It writes nothing while Agent 2 coverage is under 90%** (`settings.MIN_COVERAGE_PCT`): recording starts only
after K1 and K2 are live, otherwise rising coverage would look like rising demand.

```
python -m app.demand.cli stats           # read only
python -m app.demand.cli record          # save today's openings, rebuild recent snapshots
python -m app.demand.cli record --force  # tests only: record even under 90% coverage
```

Wiring (Kratika, after K1 is live): `record_openings(db)` right before `delete_old_jobs()` in the fetch, in a
try / except so a failure never stops the fetch, and once a day from the scheduler.

Tests: `tests/test_demand.py` (pure logic) and `tests/test_demand_store.py` (SQLite, the real models).

## PR 2: velocity signals, score and triggers

`store.score_day(db, today)` reads the snapshots and the ledger and writes `demand_signals` and `demand_triggers`
(no commit); `store.run_daily(db)` = `record_openings` + `score_day` + commit, the daily job (it still scores when
the hourly fetch already recorded the day; it stops when coverage is too low).

- **Velocity (Trigger C)**: `V = (R/14 + 0.05) / (B/56 + 0.05)`, R = new openings in the last 14 days, B = in the
  56 days before. Fires when R is 3+ and V is 2+, with 28+ days since the company's `history_start`; under 28 days
  only a burst of 5+ fires, marked `low_history` (score: volume only).
  The baseline rate is divided by the days it really covers: days with a `demand_runs` record in the baseline window,
  from the company's `history_start` (at most 56). Fewer than 14 such days (young history, or days the fetch did not
  run, e.g. 28-30 Nov 2026) also count as `low_history`. Stored in the signal / trigger metrics as `baseline_days`.
- **Score** (`score.py`, blueprint weights): `T = 0.30P + 0.25H + 0.20R + 0.15F + 0.10C`, with P = 0 and R = 0 in v1,
  so the maximum is 50. H = 60 x min(1, (V - 1) / 3) + 40 x min(1, R / 20). F (provisional) = average of the recent
  openings' Agent 3 class (Eligible 100, Unconfirmed / Review / not classified 40, Restricted 0). C = average of
  credibility (own ATS or careers site 100, job board 60) and freshness (newest opening: 2 days 100, 7 days 80,
  14 days 60, older 30).
- **Triggers**: one per company x role family. New -> `detected`; score 30+ and not excluded -> `prioritized`
  automatically, with an `opportunity.prioritized` event in `job_events` (`source` = "agent4", one per trigger and
  day). Agent 4 never moves a status a person set. 90%+ of the recent openings Restricted -> `excluded_reason`, kept
  but out of the queue. No signal for 14 days -> `signal_active` = false. Staffing firms -> `demand_kind` =
  `client_demand`; `target_id` comes from `demand_companies`. Every status change writes `demand_trigger_history`.
- **Never a trigger** (`settings.EXCLUDED_COMPANIES`, `EXCLUDED_FAMILIES`): aggregators (Jobgether, CFO Insights,
  HRtechX, ...) and the vague `tech_other` family. They stay in the ledger and snapshots.
- **Low history** (first ~4 weeks): the threshold stays 30; `why` says plainly that it is hiring volume, not
  acceleration.
- **Project-to-skills** (`projects.py`): plausible projects and ontology skills per role family, stored on the trigger
  as `skills` ("may need", never demand).

```
python -m app.demand.cli run               # record + signals + triggers
python -m app.demand.cli run --dry-run     # score the existing snapshots, print the queue, roll back
python -m app.demand.cli queue --limit 20  # read only
```

Tests: `tests/test_demand_score.py` (pure) and the `Triggers` class in `tests/test_demand_store.py` (SQLite).

## PR 3: API (`app/routes/opportunities.py`)

Every route needs sign-in (`main.py`: `app.include_router(opportunities.router, dependencies=signed_in)`). Kratika
builds the page on top of it.

| Method and path | Returns |
| --- | --- |
| `GET /v1/opportunities` | ranked queue; filters `status` (default: open statuses), `role_family`, `company`, `min_score`, `include_excluded`; `page`, `page_size` (at most 100) |
| `GET /v1/opportunities/{id}` | one trigger: score parts, metrics, skills, signals of the last 30 days, status history, company `history_start` |
| `GET /v1/opportunities/{id}/evidence` | the openings of the last 14 days, with job links while the jobs still exist |
| `POST /v1/opportunities/{id}/status` | `{status, note}`: `buyer_qualification`, `nurture`, `rejected` by any signed-in user, `confirmed` by an admin only (403); a step not allowed gives 409; writes `demand_trigger_history` |
| `GET /v1/demand/velocity` | `company_key`, `role_family`, `days` (7 to 180): daily new / open openings, zero days filled |
| `GET /v1/demand/stats` | coverage, ledger, snapshot days, triggers per status, excluded, last signal day |

Allowed steps: detected / corroborated / prioritized -> buyer_qualification or rejected; buyer_qualification ->
confirmed, rejected or nurture; nurture -> buyer_qualification or rejected; confirmed and rejected are final. Every
item carries `score_max_now` = 50 (P and R are 0 in v1) and `signal_kind`: `volume` in the first ~4 weeks (low
history, with `signal_note` for the page), `acceleration` after. Tests: `tests/test_demand_api.py` (route functions, SQLite).

## News trigger, first source: SEC EDGAR 8-K (read-only test, not in the scheduler)

`app/demand/edgar.py` reads the SEC daily form index (`/Archives/edgar/daily-index/...`, allowed by robots.txt; the
`/cgi-bin` feed is disallowed and not used), keeps 8-K / 8-K/A filings of companies Agent 4 tracks (exact
`normalize_company` match) and reads only the SEC header of each match for its items: 1.01 -> `material_agreement`,
2.01 -> `acquisition`, 5.02 -> `leadership_change`. SEC fair access: User-Agent with a name and an email (refuses to run
without one), at most ~8 requests a second, stops on 429. Writes nothing; Mongo is only read for the company list.
Until sir approves news signals it is run by hand only (Kratika, 1 Dec).

    $env:SEC_USER_AGENT="Ziventra Varsha varsha@example.com"
    python -m app.demand.edgar --days 3
    python -m app.demand.edgar --date 2026-11-25 --company "Accenture" --company "Salesforce"   # no database
    python -m app.demand.edgar --days 5 --all-items --json edgar.json

US-listed companies only. Tests: `tests/test_demand_edgar.py` (no network).
