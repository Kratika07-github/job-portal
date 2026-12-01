# Agent 5: Demand Forecast

Design: "Agent 5: Demand Forecast, design" (Claude Docs, 1 Dec). Read only on Agent 4's collections.

## v0: weekly trend per skill area (`trends.py`, built 1 Dec; page later)

- Weeks are Monday to Sunday (UTC). The running week is left out.
- Weekly new openings per skill area come from `demand_snapshots.new_openings`. `tech_other` is left out, like in
  Agent 4's triggers.
- **Week health.** A week counts only with 6+ recorded days in `demand_runs`, each at 90%+ Agent 2 coverage, and no
  Agent 2 rules change inside it. Agent 4 stores `rules_version` on each `demand_runs` row from 1 Dec. Other weeks
  are shown with a note (`raw_new_openings`), but never used in an average or a direction.
- **4-week average:** only when the last 4 weeks are all healthy.
- **Direction:** the last 4 healthy weeks vs the 4 before. Within ±10% it is flat. It needs 8 healthy weeks in a
  row; before that the answer is "Not enough history yet (N of 56 days)".
- Skill areas are sorted by change, biggest growth first.

`GET /v1/outlook/trends?weeks=12` (8 to 52 weeks, every signed-in user). Router: `app/routes/outlook.py`,
registered in `app/main.py`.

Tests: `tests/test_forecast_trends.py` (pure; the API on mongomock checks that nothing is written).

## Time-to-fill (`time_to_fill.py`, Kratika, 1 Dec)

`GET /v1/outlook/time-to-fill`: how many days tech jobs stay open per skill area, from the job index
(`app/ingest/job_index.py`; closed rows of the last 90 days). Median, p75 and "reach out within" (p25: catch 3 in 4
openings). Under 20 closings a skill area shows "Not enough closings yet (N of 20)". Only the full-list sources are
indexed (Greenhouse, Lever, Ashby, Personio, Teamtailor, Breezy ...), about a third of all jobs. The job index stores
the skill area (role_family) from Agent 2 after K1, next to is_tech.

Page: "Demand outlook" (`frontend/src/pages/Outlook.tsx`, sidebar under Opportunities): one small line per skill area
(weekly count, 4-week average, incomplete weeks as hollow dots, direction badge) and the time-to-fill table.

## v1 forecast (`forecast.py`, Kratika, 1 Dec): built now, switches itself on

Every Monday the scheduler's maintenance thread saves one `forecasts` document (history collection) with the next
4 weeks of new openings per skill area: last 4 weeks x a damped, capped trend (vs the 4 before), with a range of
about 8 in 10 (1.28 x 2 x the spread of the last 8 weekly counts). Only complete weeks (see week health) are used.

| State | When | Page |
| --- | --- | --- |
| collecting | fewer than 12 complete weeks in a row | "Forecast: collecting data (N of 12 complete weeks)" |
| held_back | 12+ weeks, but on past data (backtest, 10+ points) not better than "next 4 weeks = last 4 weeks" | the reason |
| live | 12+ weeks and it beats the plain guess | "Next 4 weeks: ~N (low-high)" on each skill area |

The admins get a bell when it turns live, and a warning if it falls back. `GET /v1/outlook/forecast` (numbers only
while live), `GET /v1/outlook/accuracy` (admins: past forecasts vs what happened). FORECAST_ENABLED=false stops it.
Tests: `tests/test_forecast_v1.py`.

