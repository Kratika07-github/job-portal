# Agent 02: Job Intelligence (step 1: rules, no LLM)

Turns every stored job into a structured, evidence-backed Job Intelligence Object in its own table, `job_intel`.
It **reads** `jobs` and **writes only** `job_intel`. Nothing here runs inside the fetch, the scheduler or the API;
it runs only when the commands below are called.

## Files (all new)

| File | What |
|---|---|
| `backend/app/intel/clean.py` | JD cleaning: HTML to text, drops EEO / benefits / privacy boilerplate, finds section headings |
| `backend/app/intel/ontology.py` | Technology ontology v3 (236 skills, 93 certifications, 63 specializations) + skill match levels |
| `backend/app/intel/lifecycle.py` | Lifecycle states, transitions and history; `mark_classified()` for Agent 03 |
| `backend/app/intel/rules.py` | Rule extraction; every value carries `source` (api / rule) and the exact quote |
| `backend/app/intel/dedup.py` | Vacancy clustering: requisition ID -> normalized title -> fuzzy title (stdlib difflib) |
| `backend/app/intel/store.py` | `JobIntel` model (table `job_intel`), the batch run, job.changed events, `recluster()` |
| `backend/app/intel/cli.py` | `python -m app.intel.cli ...` |
| `backend/alembic/versions/0048_job_intel.py` | creates `job_intel` (FK `job_id -> jobs.id ON DELETE CASCADE`) |
| `backend/tests/test_intel.py` | rules / ontology tests (no database) |
| `backend/tests/test_intel_dedup.py` | dedup tests (no database) |
| `backend/app/intel/reports.py` | `gaps`: why fields stay empty (rule miss vs JD silent), on a random sample (read only) |
| `backend/app/intel/golden.py` | Golden dataset: sample CSV for the sales expert + accuracy report (files only) |
| `backend/tests/test_intel_golden.py` | golden export / eval tests (no database) |
| `backend/app/intel/autoeval.py` | `eval-auto`: automatic accuracy check against the sources' own fields (read only) |
| `backend/app/routes/intel.py` | read-only API: `GET /v1/intel/stats`, `GET /v1/intel/jobs/{job_id}` (needs 2 lines in `main.py`, see below) |

No new Python packages (standard library + what is already in requirements.txt).
No existing file changes (except the 2 `main.py` lines for the API, added by the repo owner). Optional, only if you ever use `alembic revision --autogenerate`: add
`from app.intel import store  # noqa: F401` to `backend/alembic/env.py`, otherwise autogenerate would not see
`job_intel` and would propose dropping it. Hand-written migrations (as now) do not need this.

## Commands (inside `backend/`, venv active)

```bash
python -m unittest tests.test_intel tests.test_intel_dedup tests.test_intel_golden -v   # 131 with test_eligibility (update 10), no database
python -m app.intel.cli sample                     # rules on 3 built-in JDs, no database

# after: alembic upgrade head  (creates job_intel)
python -m app.intel.cli run --dry-run --limit 200  # read 200 newest jobs, extract, write nothing, print counts
python -m app.intel.cli run --limit 500            # write job_intel for 500 jobs that have none yet
python -m app.intel.cli run                        # every job without job_intel + jobs with a newer job.changed event
python -m app.intel.cli run --refresh              # also re-run jobs whose text or rules version changed
python -m app.intel.cli run --source greenhouse    # one source only
python -m app.intel.cli show 12345                 # the object for one job, computed now (writes nothing)
python -m app.intel.cli dedup                      # re-group duplicates of every company (a run does only changed companies)
                                                   # process_ids / run load only the affected companies' rows (by raw names)
python -m app.intel.cli stats                      # role families, tech share, engagement, restrictions, duplicates
python -m app.intel.cli eval-auto --sample 3000 --out eval.csv   # automatic accuracy check, read only (see below)
python -m app.intel.cli ontology-export --out ontology_review.csv   # skills + certs per platform for team review (no database)
```

Speed: about 3-25 ms per job on a laptop (skills are pre-filtered by a plain substring check before the regex; dedup
writes changed cluster keys in bulk, 1,000 per statement). A changed `RULES_VERSION` (now `rules-11`) makes `--refresh`
re-run every job.

## Called from the fetch: `process_ids`

```python
from app.intel.store import process_ids
result = process_ids(db, job_ids)   # the ids Agent 1 added or changed in this fetch
```

Builds or updates `job_intel` for exactly these jobs (unchanged text + rules version = skipped, only `processed_at`
is touched), re-groups duplicates for their companies only, and moves classified -> active for these jobs. Commits its
own work; ids that no longer exist are ignored; calling it twice is harmless; returns counts and seconds, and
`{"skipped": ...}` when the job_intel table does not exist. Timing: the rules take about 20 ms per job with an average
2,000-character JD on a laptop (longer JDs up to ~70 ms), so 200 jobs are roughly 4-15 s of extraction plus the
database reads/writes and the dedup of the affected companies. `python -m app.intel.cli process-ids --last 200` runs it
on the newest 200 jobs and prints the real seconds on the server.

## Where empty fields are filled from

| Field | Order (first one that says something wins) |
|---|---|
| work_model | source's workplace_type -> location text ("Remote - US", "Bangalore (Hybrid)") -> tags -> title + JD ("work remotely", "3 days a week in the office"; "hybrid cloud" is not hybrid work) -> remote-only board (remoteok, weworkremotely, jobicy, himalayas, workingnomads) |
| engagement | source's job_type -> employment_type text ("FULL_TIME", "Regular", "Temporary", "Contractor") -> tags -> title + JD -> a stated duration ("Duration: 6 months" = contract) |
| seniority | source's seniority -> title ("Senior", "Engineer 2" = mid, "Analyst 3" = senior) -> tags -> explicit JD phrase ("this is a mid-level position", "new grads", "Position: Junior"; not "senior-level executives"); employment type "Early Career" / "Graduate" = junior; non-English titles (Werkstudent, stagiaire, Praktikum, aprendiz) = intern. Years of experience alone never set it: they go to the separate derived field `seniority_from_years` (<2 junior, <5 mid, else senior) |

`python -m app.intel.cli gaps --sample 2000 --out gaps.csv` shows, per field, how many jobs stay empty and how many of
those still contain a telling word somewhere (a rule may be missing) versus none at all (the JD is silent: unknown is
right), with examples in the CSV and the extraction speed on real JDs. The telling words are strict (since rules-10):
"internal", "international", "regular basis", "lead the team" or "18+ years old" no longer count as a rule miss.

## What a run does

1. Picks jobs with no `job_intel` row, plus jobs with a `job.changed` event in Agent 1's `job_events` table newer
   than our last build (read only; skipped when the table does not exist). `--refresh` also picks every job whose
   text or rules version changed. Batches of 200, one commit per batch.
2. A job whose `input_hash` and rules version are unchanged is skipped even if an event named it; its `processed_at`
   is set to now, so the same event does not pick it again on the next run.
3. Dedup runs only for the companies whose jobs were new or rebuilt in this run (`dedup` command = all companies).
4. Lifecycle refresh: `classified` -> `active` for jobs Agent 1 has seen again since the classification.

## Lifecycle (`job_intel.lifecycle_state`, history in `data["lifecycle"]`, newest last, max 20)

| State | When |
|---|---|
| `normalized` | first build by Agent 2 |
| `updated` | rebuilt because the JD changed (hash or job.changed event) or the rules version changed; a classification no longer holds |
| `classified` | Agent 03 assessed it: `from app.intel.lifecycle import mark_classified; mark_classified(db, job_ids)` |
| `active` | classified, and `jobs.last_seen_at` is newer than the classification (Agent 1 still sees it) |

`expired` / `archived` are not used: the jobs cleanup deletes old jobs and the `job_intel` row goes with them
(ON DELETE CASCADE). They can be added if Agent 1 writes `job.expired` or retention grows.

## What is extracted

Rules never invent a value: what the JD does not say stays `null`. Restrictions are stored only when present, with
the quote; their absence means unknown, never "no restriction". Fixed order: ATS fields (`api`) win, rules fill gaps,
an LLM (later) only fills what is still empty.

- `role_family` and `is_tech`. Tech families: servicenow, salesforce, sap, microsoft_dynamics_power, enterprise_apps
  (Workday, Oracle EBS/Fusion, Guidewire, Pega, mainframe ...), data_engineering, data_science_ai, devops_cloud,
  qa_testing, security, software_engineering, it_support_infra, tech_other (clearly technical title that names no stack,
  e.g. "Technical Lead" with no skills). Not tech: business_analysis, project_delivery, product_design, non_tech,
  other_engineering (mechanical, civil, electrical ... engineers). Order: non-IT titles first (unless a builder word
  such as developer / engineer keeps it technical), then titles that name the area, then the JD's mandatory skills
  (2+ skills, or 1 ServiceNow / Salesforce / SAP / Dynamics skill), then tech_other; otherwise unknown, never a guess.
- `seniority`, `seniority_from_years` (derived, separate), `platforms`, `specializations` (e.g. `servicenow:ITOM`)
- skills `mandatory` / `preferred` / `mentioned` (ontology ids only), certifications with level
- `experience_years` (total) and `skill_experience` (per skill)
- `work_model`, `eligible_countries` (`anywhere`, `india`, `only:US` ...), `engagement`
  (permanent / contract / contract_to_hire / freelance / part_time / internship)
- `restrictions`: us_citizenship, green_card_or_citizen, work_authorization, no_sponsorship, security_clearance,
  w2_only, no_c2c, no_agencies, local_only, onsite_required
- `contracting_open`: c2c_accepted, vendors_welcome, india_mentioned
- `commercial` (rate / salary), `duration`, `start`, `positions_explicit` (+ `positions_hint: multiple`, never a number)
- `requisition_id` (e.g. "Job ID: R-12345"; must contain a digit)
- `cluster_key`: one key per real opening, see Dedup below

Columns on `job_intel` for filters: role_family, is_tech, seniority, work_model, engagement, experience_min/max,
positions_explicit, has_restriction, mandatory_skills (JSONB, GIN index), cluster_key; the full object is in `data`.
`rules_version` + `input_hash` decide what `--refresh` re-runs.

## Dedup (vacancy clustering)

One opening is often posted several times (cities, aggregators, reposts). After every `run` (or with `dedup`),
`cluster_key` is re-assigned for all rows, inside one company only:

1. same requisition ID -> same opening, whatever the title says
2. same normalized title: abbreviations expanded (Sr -> senior, Dev -> developer, 2 -> ii), location and work-mode
   parts dropped ("- Austin, TX", "(Remote)", "[Contract]"), company suffixes dropped (Inc, LLC, Corp ...)
3. fuzzy title: token-sorted similarity >= 0.88 (difflib), only when the seniority words are identical, so
   "Senior Java Developer" and "Java Developer" stay two openings

Skills guard (mandatory skills from job_intel): a generic title that names no stack ("Senior Technical Lead",
"Consultant", "Software Engineer", "Developer L4") joins only postings whose mandatory skills overlap (Jaccard >= 0.5),
and stays its own opening when no skills are known; for any title, postings whose skills point at different platforms
(SAP vs Java) never join. Generic clusters carry their main skills in the key, e.g.
`hcltech|senior technical lead [java,microservices,spring]`, or `#<first job id>` without skills.

Location (approved 25 Nov; plan: company + title + location), after the requisition ID:

| Case | Result |
|---|---|
| same requisition ID | one opening, whatever the locations (key ends in `|multi` when it spans several) |
| same location, or both remote (same country or no country) | one opening (reposts, aggregator copies) |
| different cities | separate openings (14 clinics = 14), unless the JD says "multiple locations" (or the location lists several places) **and** the JD texts are near-identical |
| location unknown on one side, or a country against a city | one opening only when the JD texts are near-identical |

Location comes from `jobs.location_raw`, a location part of the title ("Java Developer - Austin, TX") and `jobs.country`:
`remote:<country|any>`, `<city>|<country or region>`, `country:<country>`, or unknown. Near-identical JD = 64-bit
SimHash of the cleaned JD's 3-word shingles at most 6 bits apart (`data["text_simhash"]`, None for JDs under 200
characters); `data["multi_location"]` holds the "open in several places" evidence. `cluster_key` =
`company|title|location`, never longer than 300 characters (a longer one is cut and ends in `~` + an 8-character hash).
Rows built before rules-8 have no SimHash: run `run --refresh` once so the text check works.

Counts per cluster (`dedup.opening_counts`): `location_count` = distinct locations in the opening; `posting_count` = listings seen; `resource_opening_count` = the headcount
a JD states, **None when no posting states one** (unknown, never assumed to be 1); `planning_estimate` = 1, kept
apart. `stats` prints postings vs unique openings and the most repeated openings. About 2.5 s for 6,000 postings of one company in the worst case (generic titles,
many different skills, locations and JD fingerprints); a process_ids call only does the affected companies. Embeddings (plan step 3) come later.

## Stable keys (Agent 03 reads these; renaming one needs notice first)

`restrictions` (present only when the JD says so; each `{"value": true, "source": "rule", "evidence": "<quote>"}`):

| Key | Meaning |
|---|---|
| `us_citizenship` | US citizens only |
| `green_card_or_citizen` | green card / permanent resident / USC-GC |
| `work_authorization` | must be authorized to work in a named country |
| `no_sponsorship` | no visa sponsorship |
| `security_clearance` | clearance required (secret, TS/SCI, public trust ...) |
| `w2_only` | W2 only |
| `no_c2c` | corp-to-corp not accepted |
| `no_agencies` | no agencies / third parties / recruiters / vendors |
| `local_only` | local candidates only |
| `onsite_required` | on-site required or N days a week in office |

`contracting_open` (same shape):

| Key | Meaning |
|---|---|
| `c2c_accepted` | C2C ok / accepted, W2/C2C, "on C2C" |
| `vendors_welcome` | vendors, partners or agencies welcome, offshore partners, subcontract |
| `india_mentioned` | the word India appears anywhere (not a decision, a pointer for Agent 03) |

`eligible_countries`: list of `{"value", "source", "evidence"}` with value `anywhere`, `india`, `only:<place>`
(e.g. `only:US`), or the source's own `countries_allowed` text (source `api`).

`engagement` values: `permanent`, `contract`, `contract_to_hire`, `freelance`, `part_time`, `internship`, null.
`work_model` values: `remote`, `hybrid`, `onsite`, null.

Skill match levels (`ontology.compare_skills`): `exact`, `equivalent`, `adjacent`, `unverified`, `missing_mandatory`.

## Ontology

`SKILLS` (id, label, platform, synonyms, spec, equivalent, adjacent, needs_context), `CERTIFICATIONS` and
`SPECIALIZATIONS` (`"platform:Spec"` -> core skills, related skills, certifications). Skill ids are stored in job_intel,
so they are never renamed; new skills are added as rows. Ambiguous words only count next to their platform
(`needs_context`: "discovery", "apex", "helm", "hana" ...), "=Word" phrases are case-sensitive ("=React", "=Rust"),
and plain-English uses are rejected ("React to incidents", "at the helm", "tip of the iceberg").
Platforms: servicenow, salesforce, sap, microsoft, workday, oracle, data, software, cloud, qa, ai, security
(workday and oracle map to role family `enterprise_apps` when 2+ of their skills are mandatory).
`ontology-export` writes one row per skill / certification per specialization (core / related / cert) with the JD
phrases, equivalent / adjacent ids and context rules, plus empty `review_status` and `reviewer_notes` columns.
The Workday / Oracle rows (26 Nov) are a first draft and need a domain expert's check.

## Read-only API (`app/routes/intel.py`)

In `app/main.py`: add `intel` to `from app.routes import ...` and
`app.include_router(intel.router, dependencies=signed_in)`.

- `GET /v1/intel/stats`: total jobs, jobs with job_intel, coverage %, rows on the current rules version, restricted
  jobs, postings vs unique openings, last processed time, and counts `by` lifecycle_state / role_family / is_tech /
  seniority / engagement / work_model / rules_version (`[{"value", "count"}]`).
- `GET /v1/intel/jobs/{job_id}`: the job_intel columns, `other_postings_same_opening` and the full object in `data`;
  404 when the job has no job_intel yet. Nothing is written.

## Golden dataset (files only, nothing written to the database)

```bash
python -m app.intel.cli golden-export --out golden.csv          # reads jobs, writes only golden.csv
python -m app.intel.cli golden-export --out golden.csv --tech 100 --other 25 --groups 10 --seed 7
python -m app.intel.cli golden-eval golden_filled.csv --mismatches mismatches.csv
python -m app.intel.cli unknown-titles --out unknown_titles.csv   # top titles with no role_family (read only)
```

The export takes about 150 jobs: 10 duplicate groups of 2-4 postings that the rules see as one opening (every member,
to check the dedup), 100 tech and 25 non-tech / unknown titles (one per company where possible). The same seed gives
the same sample. Predictions are computed with the current rules, not read from job_intel. Excel opens the file directly.

Columns: `job_id, source, company, title, jd_excerpt` (start of the cleaned JD + the lines quoted as restrictions),
`sample_reason`, `pred_role_family, pred_is_tech, pred_engagement, pred_work_model, pred_restrictions, pred_cluster_key`,
then empty columns for the expert: `gold_role_family, gold_is_tech (yes/no), gold_engagement, gold_work_model,
gold_restrictions` (keys joined with `;`, or `none`), `gold_group` (same short label on rows that are the same real
opening; empty = its own opening), `notes`. An empty gold cell skips that row for that field.

The eval prints accuracy per field, precision / recall per restriction key (what Agent 03 relies on) and dedup accuracy
over every pair of rows of the same company, each marked against the 95% target; `--mismatches` writes every
disagreement to a CSV for the rule fixes.

## Automatic accuracy check (`eval-auto`, read only; replaces the hand-labelled golden set)

```bash
python -m app.intel.cli eval-auto --sample 3000 --out eval.csv [--dedup-companies 25 --per-company 400 --seed 7]
```

Nothing is written to the database; the summary is printed and the wrong cases go to `eval.csv`
(columns `check, field, job_id, company, title, truth, predicted, detail`). Target 95% everywhere.

1. **Fields vs the source's own field.** Where the ATS filled the field, the extraction runs again without it (JD text
   and title only) and is compared: `work_model` vs workplace_type (location, tags and source hidden too),
   `engagement` vs job_type / employment_type (tags hidden), `is_tech` vs the department in tags ("Engineering",
   "Data", "IT" = tech; "Sales", "Retail", "Nursing" ... = not tech; "Mechanical Engineering" = not tech; a department
   with both kinds or neither is skipped). Coverage = how often the JD alone gives a value; accuracy = how often that
   value is right. Engagement also shows accuracy with contract / freelance / contract-to-hire counted as one.
2. **Dedup vs requisition ID.** Companies whose sampled jobs carry a requisition ID (from the JD) are loaded whole (the
   newest `--per-company` jobs). The ID is hidden, dedup runs, and pairs are counted: recall = same-ID pairs put in one
   opening, precision = pairs put together that really share the ID. Misses between different cities are counted
   separately: dedup keeps different cities apart on purpose unless the JD says "multiple locations".
3. **Evidence.** Every rule value's quote must be found in the title + cleaned JD, and the sentence that gave it must
   not be privacy / EEO / application text (`rules.BOILERPLATE_SENTENCE`). Engagement already skips such sentences
   (rules-11: "evaluate your application for employment or an independent contractor role, as applicable" is not a
   freelance job); other fields are only counted here, to decide where the same guard is needed.
4. **Title vs skills.** Jobs whose title gives one role family and whose mandatory skills give another
   ("Business Analyst" with Salesforce / Apex / LWC mandatory).

Decided 26 Nov: no LLM and no embeddings in Agent 2 (rules only). An LLM may come later for Agent 03's unclear
cases, embeddings with the matching agent.
