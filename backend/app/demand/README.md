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
  Since 1 Dec it also keeps the original posting's `url` and `title` (first ones seen), so the Opportunities page can
  link to the posting after the 4-day cleanup has removed the job here.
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
  openings' Agent 3 label (demand-2, 1 Dec: Eligible 100, Likely 70, Unconfirmed / Review / not classified 40,
  Location limited 25, Restricted 0; snapshots have a column per label). C = average of
  credibility (own ATS or careers site 100, job board 60) and freshness (newest opening: 2 days 100, 7 days 80,
  14 days 60, older 30).
- **Triggers**: one per company x role family. New -> `detected`; score 30+ and not excluded -> `prioritized`
  automatically, with an `opportunity.prioritized` event in `job_events` (`source` = "agent4", one per trigger and
  day). Agent 4 never moves a status a person set. 90%+ of the recent openings Restricted (a written restriction;
  Location limited never counts) -> `excluded_reason`, kept but out of the queue. No signal for 14 days -> `signal_active` = false. Staffing firms -> `demand_kind` =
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
A 5xx from SEC or a network error is retried once after 5 s; if it fails again only that day (or that filing) is
skipped and the run goes on: the next run reads it again (1 Dec: SEC answered 503 for one index). 429 still stops.

Saving (built 1 Dec, OFF until sir approves news signals; Kratika): `--store` with `EDGAR_STORE_ENABLED=true` writes
filings with a signal type to `demand_signals`: one row per company x signal type x filing day, `role_family` None
(company-wide), `source` "sec_edgar", accession numbers and filing links in `evidence` (`$addToSet`: the same filing
again changes nothing). The opportunity detail API and page show them as "Company news" on every trigger of that
company. They do not change the score (P stays 0) and are not in the scheduler. Tests on mongomock (`Store` class).

## Sales outcomes (backend, 1 Dec; page later)

`app/demand/outcomes.py` + routes in `app/routes/opportunities.py`, from the design doc "Sales outcomes on
opportunities" and Kratika's notes. Every sales step is one record in `opportunity_outcomes` (append-only, in the
router's HISTORY list; indexes in `app/mongo/indexes.py`): stage (contacted, reply, meeting, submitted, interview,
placed, lost), happened_on (never in the future), channel, contact_id (a `vendor_contacts` id, never the person's
details), job_ids, candidates (a count, never names), rate (placed), lost_reason (required for lost; incl.
`no_candidate`), note (2,000 characters), the trigger's signal as it was (score, H / F / C, velocity, status), by_user,
at, external_id (for a CRM later). company_key is required; trigger_id is optional (steps from the Jobs page's contact
buttons may have no trigger) and the company can also come from job_ids. On a trigger it keeps `outcome_stage` /
`outcome_at` (the furthest step of the current track; placed / lost close it, a new contacted reopens it). Agent 4's
status is never changed: a first contacted on a detected / prioritized trigger returns `suggest_status` for the page
to offer. No edit or delete routes: a correction is a new step with a note.

| Method and path | Returns |
| --- | --- |
| `GET /v1/opportunities/{id}/outcomes` | the steps of one opportunity, oldest first, and its `outcome_stage` |
| `POST /v1/opportunities/{id}/outcomes` | adds a step (any signed-in user); 422 with the rule it breaks |
| `POST /v1/outcomes` | a step for a company without a trigger (`company_key` or `job_ids`) |
| `GET /v1/outcomes?company_key=` | the steps of one company |
| `GET /v1/outcomes/summary` | counts per stage, per stage x skill area, per stage x month; lost reasons |
| `GET /v1/outcomes/export.csv` | every step as CSV, admin only |

The queue (`GET /v1/opportunities`) items carry `outcome_stage` / `outcome_at`; filter `sales_stage` = none,
in_progress, placed, lost. Who may enter steps, margin and the CRM are open (sir); for now any signed-in user, no
margin. Tests: `tests/test_demand_outcomes.py` (validation pure; store + API on mongomock).

`outcome_at` is the date of the step that set `outcome_stage` (the furthest step of the current track), not of the
step entered last. The CSV export puts a `'` before any text cell starting with `=`, `+`, `-`, `@`, tab or CR, so
Excel never runs it as a formula. `GET /v1/opportunities/{id}/contacts` lists the company's people from
`vendor_contacts` (same matching and order as a job's "Contact vendor" button) for the page's contact picker.

Page (`frontend/src/components/SalesSteps.tsx` in the Opportunities row detail): the steps as a timeline and a form
(step, date, channel, contact, openings, profiles sent as a number, agreed rate, lost reason, note with "No personal
data about candidates"). After a first contact on a detected / prioritized opportunity it offers "Move to
Qualifying"; only the person's click changes the status. The table has a "Sales" column and a "Sales stage" filter.

## Tuning report (PR 4 foundation, `tuning.py`)

Built on 1 Dec before there is data; it switches itself on. The scheduler's maintenance thread saves one
`demand_tuning` document per week (Monday on). Under 28 recorded days (`demand_runs`) it only says "collecting".
After that it replays the last 28 days with `score.py` and shows: signals and would-be prioritized per week, score / F
spread, and "what if" for ACCELERATION_V (1.5-3), MIN_RECENT (3-5) and PRIORITIZED_SCORE (25-40), one at a time.
With 20+ judged opportunities (good = buyer_qualification / confirmed or a reply in the sales steps; bad = rejected
or lost for no_offshore / not_a_fit) it suggests thresholds. Nothing is applied by itself: a person changes
`settings.py`. Bell (`agent4.tuning`) when it is first ready and when a suggestion appears.
`GET /v1/demand/tuning` (admins), `python -m app.demand.cli tuning [--save]`, `DEMAND_TUNING_ENABLED=false` turns it off.

## Confirmed Requirements (`app/demand/requirements.py`, 2 Dec)

The plan's third object (after Hiring Signal and Opportunity Hypothesis): what an **authorized buyer told us** they
need and accepted. Only a person enters one; no agent ever makes one.

| Who | Can |
| --- | --- |
| any signed-in user (sales) | add a requirement (status `pending_review`), correct it while pending, move a confirmed one to sourcing / submitted / on hold / filled |
| admin | confirm, reject (with a reason), cancel (with a reason), correct a confirmed one |

- Facts: role title, skill area, must-have / nice-to-have skills (ontology ids; others in `other_skills`), positions
  (`null` = the buyer gave no number, never counted as 1), engagement model, rate, start date, duration, delivery
  conditions, who confirmed it (contact from the contact sheet or a name), how and when, linked jobs, note.
- India delivery and vendor acceptance are two separate answers (yes / no / unknown). **Confirm needs both "yes"**;
  a "no" is a rejection.
- Confirming writes one `requirement.confirmed` event to `job_events` (idempotency key per requirement,
  `schema_version` 1.0, producer `requirements/1.0`). Adding one rings the admins' bell (kind `requirement`).
- Agent 4's trigger status is never changed: after a confirm the page offers "Confirm opportunity too?".
- Sales steps (`opportunity_outcomes`) take an optional `requirement_id`, so submissions, interviews and placements
  are counted per requirement.
- Collection `requirements` (live, cluster 1); each document keeps its own `history`. No delete.

| Method and path | Returns |
| --- | --- |
| `POST /v1/requirements` | new requirement (company from `trigger_id`, else `company`, else `job_ids`) |
| `GET /v1/requirements` | list; `status` = one status, `open`, `active` or empty (all); `role_family`, `company`, `trigger_id`, paged |
| `GET /v1/requirements/summary` | buyer-confirmed requirements and positions (known / not given), pending, filled, per skill area, per month |
| `GET /v1/requirements/skill-options` | ontology skills for the form |
| `GET /v1/requirements/{id}` | facts, buyer contact, history, its sales steps, `allowed_steps` for this user |
| `PATCH /v1/requirements/{id}` | correct facts (422 rule, 403 not admin after confirm, 409 final) |
| `POST /v1/requirements/{id}/status` | `{status, note}` (403 admin-only step, 409 not allowed now, 422 reason missing) |

Page: **Requirements** (sidebar, `frontend/src/pages/Requirements.tsx`), plus "Buyer requirements" on each opportunity
and "Buyer-confirmed openings" on the admin dashboard. Tests: `tests/test_requirements.py`.

## R (relationship) and Trigger E: past client hiring again (`relationship.py`, 2 Dec, `demand-3`)

R in the score now counts, from **our own records only**; the score's maximum is 70 (P is still 0).

| What we have with the company | R |
| --- | --- |
| a contact in the contact sheet (`vendor_contacts`) | 15 |
| sales step contacted / reply / meeting | 20 / 40 / 55 |
| sales step submitted / interview / placed | 70 / 85 / 100 |
| a buyer-confirmed requirement (not once cancelled) | 75 |

The strongest item counts: in full for 180 days, x0.75 up to a year, x0.5 after (a contact does not age). If the
company said no to offshore (latest closed sales step lost for `no_offshore`, or a valid company-wide "no" in the Agent 3 eligibility memory),
R is at most 15; contacting them again or a placement after that lifts it.

**Trigger E** (plan 4.1, "existing partner demand recurrence"): a company with past demand in the last 365 days (a
confirmed requirement, or a submitted / interview / placed step) in a skill area (an item without one counts for every
area) gets a trigger for that area as soon as it has **one** new opening in 14 days; no acceleration needed. It is
prioritized whatever its score, the admins get a bell (kind `opportunity.recurrence`, once per 14 days per trigger),
`why` starts with "Past client: ...", and the next step is "Account owner: ask your contact at ... for current ...
requirements". `demand_signals` rows: `signal_type` = `demand_recurrence`; the trigger's `signal_types` lists both
kinds when velocity fired too. `metrics.relationship`, `metrics.account_owner` (who logged the newest step or
requirement) and `metrics.recurrence` are stored on the trigger.

`GET /v1/opportunities?relationship=any` (R > 0) or `=past_client` (Trigger E); every item carries `r`,
`relationship`, `past_client`, `recurrence`. R is recomputed by the daily scoring, so a new sales step or requirement
shows in the score the next day. Settings: `R_*`, `RECURRENCE_*`, `SCORE_MAX_NOW` in `settings.py`.
Tests: `tests/test_demand_relationship.py`.

## Command Center (`command_center.py`, plan section 9, 2 Dec)

Page **Command Center** (top of the sidebar, every signed-in user) and `GET /v1/command-center?days=30` (1-90; filters
`role_family`, `country` ("unknown" = not known), `source`, `offshore` = fits | an Agent 3 label | unassessed). Read
only. For unique tech openings first seen in the period:

| Number | From |
| --- | --- |
| Market signals | postings behind the openings (`posting_count`: every board and repost) |
| Unique openings | `opening_ledger` rows |
| Potential offshore fits | of those, Agent 3 Eligible or Likely |
| Buyer-confirmed openings | open requirements (confirmed, sourcing, submitted, on hold) and their positions |

Also unique openings and fits per skill area (with confirmed positions) and per country, open / prioritized / past-client
opportunities and the top 10 of the queue. Country, source and eligibility narrow the ledger numbers; buyer-confirmed
and the queue follow the skill area only. **Country is stored on the ledger since 2 Dec** (`jobs.country`, the most
common one of an opening's postings; a row from before gets one when its opening is seen again), so older openings
show as "Not known" (`country_known_pct`).

`GET /v1/opportunities` filters added for the page: `client_type` (own | client_demand), `trigger` (hiring_velocity |
demand_recurrence), `source`, `fresh_days` (newest opening), `offshore` (fits | eligible), `min_openings` (in 14
days), `owner` (account owner), `country` (the company has an opening there in the ledger); `GET
/v1/opportunities/owners` lists the owners. On the Opportunities page they are under "More filters".
Tests: `tests/test_command_center.py`.

## Segments: the Demand Opportunity Matrix (`segments.py`, plan 5.1 / 5.2, 2 Dec)

On the **Command Center** page ("Segments: where demand and offers come from") and `GET
/v1/command-center/segments?days=90&by=role_family,client_type` (`days` 7-90, `by` = 1 to 3 of `role_family`,
`country`, `client_type`, `engagement`).

| Dimension | From |
| --- | --- |
| Skill area | Agent 2 role family |
| Country | ledger `country` (from 2 Dec) |
| Client type | target lists' company type: End client / product, Staffing firm (Staffing Prime, Specialist Recruiting), Systems integrator, MSP / VMS; "Not on a target list" for the rest |
| Engagement | ledger `engagement` (Agent 2: permanent, contract, contract to hire, ...; from 2 Dec) |

Per segment: unique openings, offshore fits and fit rate, accounts (companies) and accounts with a fit; with skill
area / client type only also our sales results in the period: companies contacted and replied (response rate),
buyer-confirmed requirements, offers. Rates under 5 cases are shown as "—". Rows are sorted by offers, then
requirements, then offshore fits (plan 5.2: not by posting volume). Sales records have no country or engagement, so
those groupings leave the sales columns out rather than guess. Tests: `tests/test_segments.py`.

## P (project evidence) and corroboration (`project.py`, 2 Dec)

P in the score now counts from news signals in `demand_signals` (SEC EDGAR 8-K today; contract awards and press
releases next). Strength per kind: contract award 90, major agreement 80, migration 80, expansion / acquisition 60,
product launch / funding 50, leadership change 40; by age full for 30 days, x0.75 to 60, x0.5 to 90, then not counted;
company-wide news (no skill area) x0.75. Several pieces combine as independent evidence (100 x (1 - product of
(1 - s/100))), at most 2 of one kind. The score's maximum is 100 while a news source is on (EDGAR_STORE_ENABLED),
else 70.

Corroboration (plan 4.2): a trigger with a hiring signal (velocity or a past client hiring again) AND P > 0 is
`corroborated`: a "detected" trigger moves to "corroborated" (history says which news), `signal.correlated` is
written once, and it can still be prioritized as before. News alone makes no trigger (no skill area to put it on).
`why` adds "news: major agreement signed (SEC 8-K, date)"; the Opportunities page shows a "Hiring + news" chip.
Tests: `tests/test_demand_project.py`.

## News source 2: US federal contract awards, USAspending.gov (`usaspending.py`, 2 Dec)

Plan Tier 2 "public contract awards". Public and free, no key. Once a day after a fetch (only while
`USASPENDING_ENABLED=true`, off by default): new IT services contracts (NAICS 541511/541512/541513/541519/518210)
of $1M+ that START in the last 30 days (agencies report late; a re-run saves nothing twice), sorted newest first (the API's time filter also returns modifications of old
contracts, so older start dates are dropped and paging stops there; at most 20 pages, one a second, stops on 429).
Kept only when the recipient's entity key is a company Agent 4 tracks. The description names the skill area when it
is clear (ServiceNow, Salesforce, SAP, cloud, data...), else company-wide. Saved in `demand_signals` as
`contract_award` (strength 90), one row per company x skill area x start day, award ids added once (a re-run changes
nothing). The score's maximum is 100 while EDGAR or USAspending is on.

```
python -m app.demand.usaspending --days 30            # read only: what would be saved
python -m app.demand.usaspending --days 30 --store    # save (USASPENDING_ENABLED=true)
```

Tests: `tests/test_usaspending.py` (the response shape seen on 2 Dec; no network).

## News from press releases in SEC 8-K filings (`release.py` + `edgar.py`, 2 Dec)

PR Newswire's terms allow its material only "for your personal, noncommercial use" (Business Wire's could not be
read), so press-release wires are not used without written permission. Instead, EDGAR reads the press release that
companies attach to their 8-K (the EX-99 exhibit): for items 1.01, 2.01, 7.01 and 8.01 (never with 2.02 earnings),
the same request goes on past the SEC header to the first EX-99 (at most 1.5 MB, then stops; no extra request).

`release.classify(text)` takes the headline (skipping exhibit labels, logos, contacts) and decides from it, else from
the first sentence: contract award, acquisition, migration, expansion, funding, partnership (major agreement), product
launch, leadership change, or nothing. Earnings, dividends, buybacks, offerings, calls, meetings and guidance are
never news for sales. One named skill area (SAP, Salesforce, ServiceNow, cloud, data, AI...) puts the signal on that
area, else company-wide. The release's kind replaces the vaguer 1.01 / 2.01 kind (5.02 stays). The headline is saved
(`metrics.headlines`) and shown in `why` and on the opportunity ('news: contract award: "..." (SEC 8-K, date)'). A
filing saved before 2 Dec under its item only gets the headline added, never a second row.

Not news (checked on real filings, 2 Dec): a 1.01 agreement filed with 2.03 is a loan or credit facility, and a 1.01
whose release is about nothing for sales (buyback, credit facility, refinancing) gives no signal. A filing saved
earlier under another reading is taken out of that row on the next run (a row left with no filing goes).

Same flag as EDGAR (EDGAR_STORE_ENABLED). Read-only check: `python -m app.demand.edgar --days 5` prints each
filing's kinds and `release: <headline>`. Tests: `tests/test_edgar_release.py`.

6-K (2 Dec): foreign companies (Wipro, Infosys, WNS...) file 6-K, not 8-K. EDGAR reads their 6-Ks too: no items,
so only the press release (EX-99, else the 6-K document itself, its cover page skipped) decides, through the same
`release.classify`. Results, shareholding and stock-exchange notices give nothing.
