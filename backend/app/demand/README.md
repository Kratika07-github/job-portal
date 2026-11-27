# Agent 4: Project Trigger Detective (`app/demand/`)

Finds companies whose tech hiring is speeding up and puts them in a ranked investigation queue for sales.
Every trigger is a hypothesis, never a confirmed requirement. Design: "Agent 4 (Project Trigger Detective): v1
design", 27 Nov 2026, with Kratika's decisions of the same day.

v1 uses only data we already have (jobs, Agent 2, Agent 3), rules and Postgres. No news, LLM, CRM or Temporal yet;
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
