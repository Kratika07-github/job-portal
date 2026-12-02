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


## Offers forecast and pipeline gap (`offers.py`, 2 Dec; plan 5.3, 5.4, 12)

On top of the **Command Center** page: offers this month against the target (`OFFER_TARGET_MONTHLY`, default 50),
what the open buyer-confirmed requirements are expected to give, the gap, how many more confirmed openings that
takes, and what to do now. `GET /v1/forecast/pipeline-gap` (the month) and `GET /v1/forecast/offers` (the pipeline),
every signed-in user, read only.

- **Pipeline** = open buyer-confirmed requirements only (confirmed, sourcing, submitted, on hold): never job
  postings or Agent 4 hypotheses, and one requirement counts once.
- `E[offers] = sum of p x q`. q = positions still open (the buyer's number minus offers already made; no number =
  1, shown as "not given"). p = chance per position by the furthest linked sales step: confirmed (no profiles) 20%,
  submitted 30%, interview 50% to start, then `(offers + 10 x start) / (finished + 10)` over finished requirements
  (an offer was made, or filled / cancelled). Idle 45+ days: half. Range of about 8 in 10: +-1.28 standard deviations.
- **Offers so far** = sales steps "offer" this month, plus "placed" steps with no offer step before them on the same
  requirement (or company). The sales steps got an **Offer** stage (between interview and placed) for this; it also
  counts 95 in R and as past demand for Trigger E.
- **Openings needed** = gap / the chance of a new confirmed opening (plan 12: "50 offers at 30% needs ~167").
- **What to do now** (our records only, never invented demand): past clients hiring again, prioritized opportunities
  nobody contacted, confirmed requirements with no profiles after 7 days (candidate supply), requirements idle 45+
  days (re-qualify), requirements waiting for review, the skill areas with the most offshore fits, and areas with
  30+ openings but under 10% fits.
- The pipeline number has no timing yet (time-to-offer needs finished requirements first).

Tests: `tests/test_forecast_offers.py`.
