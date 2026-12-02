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
| `backend/app/intel/store.py` | `job_intel` collection (MongoDB; `data` packed as `data_z`), the batch run, job.changed events, `recluster()` |
| `backend/app/intel/cli.py` | `python -m app.intel.cli ...` |
| `backend/tests/test_intel.py` | rules / ontology tests (no database) |
| `backend/tests/test_intel_dedup.py` | dedup tests (no database) |
| `backend/app/intel/reports.py` | `gaps`: why fields stay empty (rule miss vs JD silent), on a random sample (read only) |
| `backend/app/intel/golden.py` | Golden dataset: sample CSV for the sales expert + accuracy report (files only) |
| `backend/tests/test_intel_golden.py` | golden export / eval tests (no database) |
| `backend/app/intel/autoeval.py` | `eval-auto`: automatic accuracy check against the sources' own fields (read only) |
| `backend/app/routes/intel.py` | read-only API: `GET /v1/intel/stats`, `GET /v1/intel/jobs/{job_id}` (needs 2 lines in `main.py`, see below) |

No new Python packages (standard library + what is already in requirements.txt).
No existing file changes (except the 2 `main.py` lines for the API, added by the repo owner). Since 30 Nov 2026 the data
is in MongoDB (no migrations): `job_intel` is created on first write, its indexes by `python -m app.mongo.setup`.

## Commands (inside `backend/`, venv active)

```bash
python -m unittest tests.test_intel tests.test_intel_dedup tests.test_intel_golden -v   # 143 with test_eligibility (update 16), no database
python -m app.intel.cli sample                     # rules on 3 built-in JDs, no database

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
writes changed cluster keys in bulk, 1,000 per statement). A changed `RULES_VERSION` (now `rules-24`) makes `--refresh`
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
| `active` | classified (or expired), and `jobs.last_seen_at` is newer than that (Agent 1 still sees it) |
| `expired` | (2 Dec) the board no longer lists it: the job index closed it and wrote `job.expired`. Not "filled": it may be filled, paused, removed or moved (plan 2.4) |
| archived | (2 Dec) the cleanup removed the job (after the S3 archive when on); the `job_intel` row goes with it, so the job index row keeps `archived_at` |

Only the full-list sources (Greenhouse, Lever, Ashby, Personio, ...) are in the job index, so only their jobs can
become `expired`; jobs of the other sources go from active straight to the cleanup.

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

## Monthly update (1 Dec, rules-24)

From Kratika's list after rules-23:
- Work model: "Onsite in Austin, TX", "On-site at our Dallas office", "on-site at the main hospital" = onsite (a
  capitalised place or an office word after in / at; `ONSITE_PLACE`, checked last). Not in a sentence about visits,
  interviews, training, travel or "occasionally" (`ONSITE_VISIT`), and hybrid still wins ("Hybrid - 3 days onsite in
  Austin").
- Engagement: German requirement sentences are experience, not this job ("Erfahrungen durch Praktika",
  "Werkstudententätigkeit absolviert", "idealerweise", "wünschenswert", "Studium"): in `ENGAGEMENT_POLICY`. In the
  JD only "Praktikum" / "Praktikant(in)" mean an internship ("Praktika" alone no longer does); the title rule is
  unchanged ("Praktikum Consulting (m/w/d)").
- Checked on Kratika's examples: job 351802 (EY Consultant, "Praktika für Consultants") is no longer an internship.
  Job 353095 (Hospital Manager) stays onsite, and that is right: it comes from "this is not a remote position" in the
  same line (`ONSITE_STRONG`), not from "on the floor" (which gives nothing on its own). No rule change for it.
- From the `unknown-skills` report on live data (1 Dec): ontology v5. New skills: `vmware`, `security_frameworks` (NIST /
  ISO 27001 / SOC 2 / FedRAMP / CMMC), `ai_agents` (multi-agent, agentic), `ms_defender`, `encryption` (incl. PKI,
  key management, secrets management). New words on existing skills: embeddings / vector search / semantic search
  (`rag`), containerized (`docker`), Linux kernel (`linux`), alerting (`observability`). Generic words from the same
  report (architectures, patterns, reusable, rollback, on-premises, authentication ...) are left out on purpose.
- From the `unparsed-money` report (1 Dec):
  - a unit glued to the next word when HTML lost a line break is still a unit ("$30.00 per hourWeekly Bonus",
    "$1,200 – $1,500 per weekPay Structure"; `_UNIT_END`);
  - a labelled amount with no unit between 7 and 300 is hourly ("Pay Rate: $16.50", "Compensation: $35 - $50", "Pay
    Range: $42.5", "Estimated Min Rate: $50.00"; `PAY_LABEL`, `HOURLY_GUESS`). This is a reading, not a stated unit,
    so the full perk list is checked, and trucking / piece pay is never hourly ("cpm", "per mile", "per load";
    `NOT_HOURLY_AFTER`). VEG's "Pay Range: $18.50-$44" is now $18.50-44 per hour (its other posts say /hr);
  - "û" and "Ç" in the report were the Windows console printing "–" and "€": the job text itself is fine;
  - Italian yearly gross (Kratika, 1 Dec): on a line with RAL / "annua lorda" / "lordi annui", euro amounts with the
    dot thousands or a k are a yearly EUR salary, first and second amount a range ("Retribuzione annua lorda (RAL): da
    € 31.270 a € 40.150", "RAL: 30.000-35.000 €", "tra 28.000 e 32.000 euro lordi annui", "RAL 30-35k"; `IT_MARKER`,
    `IT_AMOUNT`, `_italian_from_text`). 10,000-300,000 only; "RAL 9010" (a paint colour) never matches. Still left:
    "€ 1000,00 - € 1200,00" with no marker (monthly or not is unclear);
  - no hourly guess after "Salary:" (Kratika, 1 Dec): "Salary: $120" is mostly a lost "k" or a month, so it stays
    empty; "Pay / Rate / Wage / Compensation:" keep the guess.
- From `eval-auto` on live data (1 Dec; part-time was the biggest engagement error): part-time next to a contract
  word in the same sentence is a contract with few hours ("part-time contractor", "Type: Contract / Part-time",
  "Part-time, project-based expert evaluation work"; `PART_TIME_CONTRACT`); part-time named only as an option is no
  value ("open to conversations about part-time hours", "Part-time shifts available", "seeking part-time, flexible,
  or supplemental work"; `PART_TIME_OPTION`). "Part-Time Team Members" (Subway, cashiers) stays part-time: there the
  source's "full time" looks wrong.
- eval-auto on live data with rules-24 (3,000 jobs, 1 Dec, before the part-time fix): work_model 89.3%, engagement
  83.7% (contract types merged 86.3%), is_tech 87.4%, evidence from boilerplate 0.1% or less.
- Tests: `RulesUpdate1Dec`, `Rules24Money`, `Rules24PartTime`, `Rules24SalaryLabelAndItalian`.

## Monthly update (30 Nov, rules-23)

From the first `unknown-skills` and `unparsed-money` reports:
- Ontology v4: `git` (Git / GitHub / GitLab / Bitbucket / version control), `nosql`, `powershell`, `iac` (Infrastructure
  as Code, also "infrastructure-as-code" and Pulumi), `rbac`, `sre` (SRE / SLOs / SLIs / error budgets),
  `cloud_native`. "IaC" was a Terraform synonym; it is its own skill now (adjacent to Terraform, CloudFormation,
  Ansible), so a JD that says only "IaC" no longer gets Terraform.
- Rates: "hourly / daily / weekly / monthly / yearly" are units ("$45 USD hourly", "45 USD hourly", "$8,000 monthly");
  "gross", "pre-tax" or "before tax" may stand between the amount and the unit ("$4,500 gross per month",
  "$25 - $30 gross per hour"). Perks with the new words stay perks ("$50 monthly stipend", "$100 daily per diem").
- New `RULES_VERSION`: K1 picks up new / changed jobs; `python -m app.intel.cli run --refresh` rebuilds the rest.

## Bug fixes (27 Nov, rules-22, update 19)

The 2 cases left from rules-21: (1) an amount with only a code after it and a unit ("Salary:2,000,000 - 2,500,000
INR/year (DOE)", "150 USD per hour"); without a unit it is not read ("800 INR crore revenue"). (2) A perk word up to 2
words before the amount ("bonus opportunities of up to $12,000 annually", "bonus potential up to $15,000 per year"),
never across a pay word ("Bonus eligible, Salary: $120,000 per year" stays the salary). Tests: `BugFixes27Nov`.

## Currency (27 Nov, rules-21, asked by Kratika; update 18)

Built from a read-only survey of production JDs (75,939 jobs, 27 Nov). `commercial` from the JD now:
- **Rupees**: "₹" and INR before or after the amount ("₹450,000 – ₹1,250,000 / year", "₹1,875,000 – ₹2,625,000 INR
  Annually", "₹1500000-2600000 INR/annually"); numbers may have no commas or Indian grouping ("₹12,50,000").
- **LPA** = lakh per annum: "₹25–28 LPA", "7.80 LPA to 9 LPA", "Upto 6-7.8 LPA", "INR 4.2–5.4 LPA", "$40-56 LPA" -> INR a year
  (x 100,000). **lakh / lac / crore** only with a year word ("per annum", "annually", "p.a.") and a pay word (salary, CTC,
  compensation, pay, package, remuneration) on the same line: in JDs they were insurance ("up to 7 lacs"), sales quotas
  ("₹50 lakh"), revenue ("INR 800 Cr") and funding ("INR 20–25 crore"). "Rs" is not read: in JDs it was RS232 / RS422
  and "#LI-RS1".
- **Dollar prefixes**: "CAD $", "NZD $", "C$", "CA$", "A$", "AU$", "S$", "NZ$", "HK$", "US$", "R$" (BRL) give that currency;
  a code after the amount wins.
- **Bare "$"** takes the job's country (`jobs.country`, now in `JobInput.country` and in `input_hash`): Canada CAD,
  Australia AUD, New Zealand NZD, Singapore SGD, Hong Kong HKD; every other country (US, India, Mexico, Multiple,
  unknown) stays USD. Mexico is left USD on purpose: its "$" lines were US-company figures or USD contract pay.
- No unit and 1,000,000 or more (not INR) is not a salary ("We raised $1500000", "$1,000,000 revenue").
- A yearly amount up to 60 characters after insurance / coverage / quota / revenue / funding / ARR in the same sentence
  is not the salary
  ("Health Insurance ... up to $30,000 per year"); "k" after a number of 1,000 or more is a JD typo ("$180,000k" =
  180,000); a code glued to the number counts ("CAD22/hour"); a yearly "34.000" is 34,000 ("EUR 34.000 per year").
- An amount with only a code after it ("2,000,000 - 2,500,000 INR/year") is read since rules-22.
Tests: `CurrencyRules21` in tests/test_intel.py (real production lines). Agent 3's TO_USD has no NZD / SGD / HKD / BRL:
those jobs get no "~$/h" note (notes only, no effect on the decision).

## Rate bug fix (26 Nov, rules-20, approved by Kratika during the freeze)

commercial rate from the JD: the second amount may skip the currency sign ("$60-70/hr", "USD 60-70 per hour" -> 60-70
per hour, were empty), the first amount may carry its own unit ("$60/hr - $70/hr" -> 60-70, the max was lost), and
"$60-80k" / "$100k - 120k annually" are 60,000-80,000 / 100,000-120,000 a year. A single rate ("$60/hr") and every
earlier range format are unchanged; a lower second number is not a range ("$120,000 - 2026 budget"). Tests:
`RateRules20` in tests/test_intel.py. New test files: tests/test_intel_contract.py (output contract, robustness,
speed, lifecycle, dedup keys) and tests/test_intel_store.py (SQLite store, process / process_ids, events, dedup,
lifecycle, read API; skipped without SQLAlchemy / FastAPI).

27 Nov (Kratika's review, still rules-20 because it had not been run yet): a second number is not the top of a range
when (1) the first amount has its own unit and the second no currency ("$25/hr - 40 hours per week",
"$25 per hour - 40 hrs/week" -> 25 per hour, no max), or (2) it is followed by hours / hrs / days / weeks / months /
years ("$25 - 40 hours per week" -> no rate). "$30 - 35 an hour" and "$18.50 - 44 per hour" stay ranges.
Perks are not the rate (update 17c, approved by Kratika): an amount right next to stipend / bonus / allowance /
reimbursement / per diem / relocation / sign-on / referral / tuition is skipped ("$2,500/year travel stipend" was the
rate of job 312247). "$60/hr plus annual bonus" and "$120,000 - $150,000 per year + bonus" are still rates.
Same line only ("- Bonus eligible" under a salary line does not remove it).
Kratika's review of 17c (update 17d, still rules-20): (1) "$25/hr-44/hr", "$18.50/hr - 44/hr" are ranges again: the
"first unit, second no currency" rule applies only when the second number has no unit or a different one ("$25/hr -
40/week"); (2) hourly / daily amounts are a perk only next to stipend / allowance / per diem / reimbursement / tuition
("$45/hr relocation assistance available", "$70/hr DOE referral bonus program" stay rates); weekly / monthly / yearly
amounts use the full list ("$5,000/year sign-on bonus" is not a rate). Currency work (Rs / INR / LPA / lakh / crore,
bare $ by job country) is a separate update (rules-21).

## Bug fixes after Agent 2 was declared complete (26 Nov, update 16, rules-18)

Kratika, 26 Nov: Agent 2 rules are complete; from now on only bug fixes, no big changes.
- Negation: "Not open to C2C or 1099" gives no engagement; "Hybrid work arrangements are not available" gives no work
  model; "A remote working environment is not an option" = onsite.
- **hybrid is now a yes-list** (Kratika's suggestion): only next to a work word (hybrid work / working / role / position
  / schedule / arrangement / environment / setting / model / days ...), "role / position / job is hybrid", "a hybrid of
  remote and office", N days a week in the office, in-office days, or as a label ("(Hybrid)", "London - Hybrid",
  "Workplace: Hybrid", ", hybrid." at a sentence end, a line starting with "Hybrid"). "hybrid monolith / transformation /
  Kanban / on-prem, hybrid, and public cloud / hybrid and cloud deployments" no longer count.
- "regardless of whether the role is designated as on-site, hybrid or remote" skipped; "long-term contract value" is not
  a contract.
- Role family: Information System(s) Security Officer / ISSO = security; security guards / officers / oversight,
  healthcare support, UGC / content strategists, demand generation / growth managers = non_tech; "IT Systems Support" =
  it_support_infra; DevOps / SRE titles = devops_cloud even with "Data Platforms"; Java / Angular / .NET / React ...
  leads and architects = software_engineering even with a cloud name in the title.

## Kratika's review of update 14 (26 Nov, update 15, rules-17) — Agent 2 complete

Decision: Sales / Solutions / Field Application / Customer Success Engineers stay tech (unchanged).
- Engagement: "Independent contractors worldwide welcome" = freelance (up to two words before "welcome");
  "a background as a freelancer" is experience; "apprenticeship or equivalent training", "developing apprenticeship
  opportunities", "available for this temporary role may include the following", French "contrat permanent" (benefits)
  give nothing; the title decides first: Internship / Co-op / Werkstudent / Apprentice = internship, "PT ..." / "(PT)" =
  part-time (not physical therapists).
- Work model: hybrid not for vehicles, renewable energy / power / battery, components, "hybrid IC/management role",
  workforce models; German "kein Hybrid" is a negation; "100 % Remote" with a space; "remote" as a topic ("advise on
  employment matters such as remote work", "familiarity with remote and hybrid workforce models") is skipped.
- Role family: UI / UX / product / visual / mobile UI designers = product_design; SDE / SWE = software; tax titles
  (administrator, accountant ...) = non_tech; "administrator" keeps a title technical only as system / network /
  database / Salesforce / ServiceNow / ... administrator; generic engineer titles in a manufacturing / mechanical /
  electrical department (tags) = other_engineering (Actalent), software / embedded / firmware titles stay software.
- Skills: "SAP" alone next to DOT / CDL / substance-abuse / drug-and-alcohol words (trucking) is not the software
  (same guard as defense Special Access Program).
- eligible_countries: anywhere / India-APAC words in law / privacy / compliance sentences do not count ("privacy laws
  in APAC region"); "anywhere where we have a presence" is still passed on (Agent 3 adds its own note).

## Kratika's decisions and review of update 12 (26 Nov, update 14, rules-16)

Decisions: "seasonal" gives no engagement from the JD; "Remote or Hybrid" (also "Remote/Hybrid", "hybrid or remote") =
remote, the quote keeps both words; apprenticeship = internship; dedup without a shared requisition ID: postings on the
same source are separate openings, copies on different sources with the same company + title + place are one opening
(`Item.source`, loaded from jobs.source).
- Regression fixed: "Day shift, on-site." = onsite again (not after "occasionally / sometimes").
- Engagement: freelance only where it names this job ("freelance position", "as a freelancer", "1099 contractor
  role", "independent contractor role / opportunity", "Independent Contractor | Part-Time", "contractors welcome"), not
  "feedback to freelancers", "recommend independent contractors", "1099 preparation"; "1099 contractors and
  Corp-to-Corp arrangements will not be considered" is W2-only, not a contract type; "whether you need a part-time
  position" skipped.
- Role family: a software title keeps software unless the mandatory skills name a business platform (AWS / Docker /
  Kubernetes no longer make "Senior Software Engineer" devops); .NET / C# / Blazor are software, Azure services cloud,
  SSIS / Fabric data (not Dynamics); "AI" as a domain word is not an AI job ("Lead Data Engineer ... AI", "Mobile
  Engineer - AI Finance Agent"), "AI Engineer", "Machine Learning Engineer" still are; defense "SAP" (Special Access
  Program with clearance / TS/SCI / polygraph words, no other SAP skill) is not the software.

## Changes from the third eval-auto run (26 Nov, update 13, rules-15)

- Engagement: "as an ... Contract Specialist", "contract resource", "non-contract roles" are not contract. Part-time,
  internship and "temporary role" are skipped in benefit / policy / requirement sentences ("Part-time employee coverage",
  "doesn't apply to part-time roles", "Benefits available for this temporary role", "internship or project experience").
- Work model: "100% / fully remote", "remote-first", "expected to be remote" win over a hybrid option for some candidates;
  hybrid not for delivery / financing / connectivity / self-service / "hybrid software ... role" / "hybrid and
  multi-cloud"; generic sentences skipped ("Flexible Work Arrangements", "for hybrid roles", "if this role is hybrid",
  outsourced / onshore / offshore delivery).
- Role family: "_" in titles read as spaces ("SAP_BTP_RAP_ABAP_..."); Salesforce / MuleSoft / Marketing Cloud keep a
  business word technical ("Salesforce Marketing Cloud Consultant"); a recruiter title with SDE / software / engineer is
  not a recruiter ("Software Dev Engineer I, Amazon University Talent Acquisition"); payroll, accountant, accounts
  payable, P2P, supervisor titles are business-facing.

## Changes from the second eval-auto run (26 Nov, update 12, rules-14)

- Dedup: the "IDs visible" group that still mixed IDs (Ericsson "Intern-Software Developer", 2 IDs) was a naming bug:
  two different groups got the same cluster_key because the top-3 skills were picked with two different tie-breaks.
  One tie-break now, plus a guard that gives a repeated key a "#first job id" suffix.
- Engagement: EEO "selection for training, including apprenticeship" / "rates of pay" sentences are boilerplate.
- Work model: hybrid not for "Hybrid, Electric and Road bikes", "hybrid retrieval / growth engine", "cloud and hybrid";
  "remote (e.g. telephone)" is not remote; company-wide sentences skipped ("many positions offer remote or hybrid ...
  subject to change", "for onsite and hybrid roles ...", "office space ... for in-person working", "get together
  quarterly").
- Role family: SDE / SWE / software keep a business word technical ("Senior SDE, Amazon Tax"); "HCM / ERP / SCM cloud",
  "Fusion", "functional consultant" = enterprise_apps (not devops); "infrastructure" keeps a title technical only as
  infrastructure engineer / specialist / ...; business developer = non_tech; customer solutions / success / support
  associates = non_tech; supplier / manufacturing quality, design assurance, machine design engineers =
  other_engineering. Everyday analyst tools (SQL, Tableau, Power BI, SharePoint, M365, Python, Excel) no longer make
  a skills family on their own; sourcing, travel & expense, clerk, technician, intern titles count as business-facing.

## Changes from Kratika's eval-auto run (26 Nov, update 11, rules-13)

- **Engagement, contract**: "contract" now counts only where it names the job type: "contract role / position /
  basis", "on a (6-month) contract", "6 month contract", "Contract: 12 months", "Employment type: Contract", "W2
  contract", C2C, "contract with possible extension", the word alone as a label ("Contract."), or the title
  ("Inspector - Contract", "(Contract)"). Business text no longer counts ("contract records / execution / analysis /
  discussions", "scope of the contract", "government and contractor engineers"). "Seasonal" only for the job itself
  ("Seasonal Driver Helper"), not "seasonal ads / merchandise". "Intern" not in German "uns intern und", not
  "non-internship"; "aprendiz" not "aprendizagem". "Full-time and part-time are available" = permanent, not part-time.
  DURATION skips "6 months of project experience".
- **Boilerplate on restrictions**: restrictions / openness skip EEO, E-Verify / Form I-9, privacy, "as applicable",
  arrest-and-conviction-record sentences (`RESTRICTION_KEEP` keeps a sentence that still states a real requirement:
  "does not sponsor", "must be a U.S. person", ITAR / export control, "must be/have"). Sentence ends ignore "U.S.".
  experience_years ignores "at least 18 years old", "every two years thereafter", "background check".
  commercial is not filtered: pay-transparency ranges next to "as applicable" are real pay.
- **Role family**: "Project Engineer", "Engineering Technician", procurement / hardware / signal-integrity engineers,
  "Mechanical Project Engineer", architectural / project / landscape architects -> other_engineering; recruiters ->
  non_tech; "IT Operations", "End User Compute", "Production Support", SQL Server, infrastructure, ERP keep a business
  word technical. A business title with 2+ mandatory skills of one platform family (SAP, Salesforce, ServiceNow,
  Dynamics, enterprise apps, data, security) takes that family ("Operations Specialist" + SAP MM + SAP EWM = sap),
  except business-facing titles that only use the tool (sales, account, customer success, marketing, HR, inventory,
  finance, procurement ...).
- **Work model**: strong on-site words first ("100% onsite", "no remote work", "cannot accommodate telecommute");
  "hybrid" not as an adjective (program executions, multi-cloud, hybrid-cloud, project management, go-to-market, design);
  "in-office days", "in office two days a week", "Remote-Tage" = hybrid; plain "on-site" only when it describes the role
  (not "occasionally on-site", "interviews in person", "on-site presence may change"); perk sentences ("we offer",
  "PTO", "benefits") are skipped. Still a choice: "Remote or Hybrid" = hybrid (stricter for Agent 03).
- **eval-auto**: department truth uses only the first department segment (Actalent adds skill lists; keyword tags like
  "SQL-Server-Engineer" are skipped); engagement prints the words behind the wrong answers; boilerplate check works like
  production; title-vs-skills split into "worth a look" vs "title wins (expected)"; dedup also by groups, plus the share
  of different-ID postings with near-identical JD text, plus any group that still mixes IDs with IDs visible.

## Changes from the first eval-auto run (26 Nov, rules-12)

- Engagement: "contract" is no longer the job type in "Contract type: Permanent", "Type of contract: Full-time",
  "permanent / indefinite / employment contract", "government / federal / defense contractor", "contract officer /
  vehicle / award". "Seasonal" and "temporary role" are checked after part-time ("Seasonal associate, part-time" =
  part_time). First run: engagement accuracy 55% with permanent -> contract 180 and part_time -> contract 175.
- Dedup: two postings with different requisition IDs never join (first run: with IDs hidden, 1,154 of 1,168 pairs put
  together carried different IDs: same title + same place is usually extra headcount, not a repost).
- Tests: every test is inside a `unittest.TestCase` (5 module-level tests from updates 9-10 were not run by unittest).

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
   separately: dedup keeps different cities apart on purpose unless the JD says "multiple locations". The same is also
   checked with the IDs visible, but only as a bug check: production uses the same IDs, so 100% there is expected and
   is not an accuracy. The real accuracy is the "ID hidden" part (about 70% of jobs have no ID). With IDs hidden, low precision means: in these companies the
   same title in the same place is usually a separate requisition, so for jobs with no ID the openings may be undercounted.
3. **Evidence.** Every rule value's quote must be found in the title + cleaned JD, and the sentence that gave it must
   not be privacy / EEO / application text (`rules.BOILERPLATE_SENTENCE`). Engagement already skips such sentences
   (rules-11: "evaluate your application for employment or an independent contractor role, as applicable" is not a
   freelance job); other fields are only counted here, to decide where the same guard is needed.
4. **Title vs skills.** Jobs whose title gives one role family and whose mandatory skills give another
   ("Business Analyst" with Salesforce / Apex / LWC mandatory).

Decided 26 Nov: no LLM and no embeddings in Agent 2 (rules only). An LLM may come later for Agent 03's unclear
cases, embeddings with the matching agent.
