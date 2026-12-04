# Ziventra Job Intelligence (System 1, Phase 1)

Collects jobs from public job APIs and company ATS boards, stores them in MongoDB Atlas (two clusters, see
`backend/app/mongo/`), and shows them in a React dashboard. (Postgres until 30 Nov 2026.)

```
job_portal/
├── backend/                 FastAPI + MongoDB (pymongo)
│   ├── app/
│   │   ├── main.py          API app (CORS, routers, /health)
│   │   ├── config.py        settings from backend/.env
│   │   ├── mongo/           MongoDB: clients, 70% cluster router (rotation), storage guard, ids, indexes, setup
│   │   ├── schemas.py       API response shapes
│   │   ├── routes/          /v1/jobs, /v1/stats, /v1/sources
│   │   └── ingest/          connectors (Jobicy, Himalayas, RemoteOK), sync service, CLI
│   ├── requirements.txt
│   └── .env.example
├── frontend/                React + Vite + TypeScript + Tailwind + TanStack Query
│   ├── src/
│   │   ├── pages/           Dashboard, Jobs, JobDetail, Sources
│   │   ├── components/      Sidebar, FetchButton, UI pieces
│   │   ├── hooks/useSync.ts
│   │   ├── api.ts           API calls + types
│   │   └── lib/format.ts
│   ├── index.html
│   ├── package.json
│   └── vite.config.ts       dev proxy: /v1 -> http://localhost:8000
├── scripts/
│   └── fetch_jobs_csv.py    the Day 1 CSV script (kept for reference)
└── data/raw/                raw API responses (one JSON per source per sync)
```

## Requirements

- Python 3.10+ (you have 3.12)
- Node.js 18+ (`node --version`; install the LTS from nodejs.org if missing)
- MongoDB: two MongoDB Atlas clusters (Free, 512 MB each), or a local `mongod` for development

## 1. Database

Put the connection strings in `backend/.env` (never in chat, code or commits):
`MONGODB_URI_MAIN` (cluster 1: live data) and `MONGODB_URI_OVERFLOW` (cluster 2: job descriptions, Agent 3's
India labels, and history). Collections and indexes are created by `python -m app.mongo.setup`.

### Keeping the database from filling up (3 Dec)

Two Atlas Free clusters hold 512 MB each, and about 25,000 new jobs a day take about 6 KB each (job, intel, label,
description), so what is kept, and for how long, is decided up front:

| Data | Where | Kept |
|---|---|---|
| jobs, job_intel | cluster 1 | `JOBS_KEEP_DAYS` (4 on the server) after posting; full record in the S3 archive first |
| job_texts (descriptions), job_index | last cluster | with the job; job_index 90 days |
| job_assessments (Agent 3 labels) | last cluster (from 3 Dec; older ones read from cluster 1 until moved) | with the job |
| history: job_events, sync_runs, agent_runs, audit_log ... | the active cluster: switches at `MONGO_SWITCH_PCT` (70%) to the cluster with most room, and back again once that one is emptied (rotation) | events `EVENTS_KEEP_DAYS` (2), others their own retention |
| ledger, snapshots, triggers, requirements, users | cluster 1 | small; Agents 4 / 5 read these, not jobs |

**Storage guard** (`backend/app/mongo/guard.py`, after every fetch and every 5 minutes): at 75% cluster 1's old
history (and pre-3-Dec job_assessments) moves out; at 85% admins get a bell; at 90% events are kept 1 day; at 93%
jobs 3 days (S3 archive first); at 97% fetching pauses until every cluster is under 90% (the cleanup goes on, the
site keeps working). Agents Health shows it as "Database space" under Agent 1. `STORAGE_GUARD=false` turns the
steps off (only shown). A save refused because the database is full answers 503 with a plain message instead of a
500 (`backend/app/storage_errors.py`). A collection a move leaves empty in cluster 1 is dropped and indexed again,
empty: MongoDB keeps index space after deletes (3 Dec: cluster 1's job_events held 8 documents and 26 MB of indexes;
dropping it took cluster 1 from 87% to 82%).

```bash
python -m app.mongo.move_history                                      # dry run: history still in cluster 1
python -m app.mongo.move_history --apply
python -m app.mongo.move_history --collection job_assessments         # dry run (the guard also does it by itself)
python -m app.mongo.move_history --collection job_assessments --apply
```

## 2. Backend (terminal 1)

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # then set MONGODB_URI_MAIN / MONGODB_URI_OVERFLOW
python -m app.mongo.setup       # indexes + helper fields (safe to repeat)
python -m app.ingest.cli        # fetch: jobs go into MongoDB
uvicorn app.main:app --reload --port 8000
```

API docs: http://localhost:8000/docs

## 3. Frontend (terminal 2)

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:5173

Design (4 Dec): teal + white ("Copper & Ink" kit, Varsha), components in `frontend/src/components/kit`, layout in
`frontend/src/layout/AppShell.tsx`, icons from `lucide-react` (run `npm install` after pulling). Every new page or
change uses this kit: `Card`, `PageHeader`, `Button`, `Badge`, `StatCard`, the colour tokens in `src/index.css`
(`brand`, `success`, `warning`, `danger`, ...), never hard-coded colours. Admin pages are in the "Activity" menu.

## Daily use

- Start the backend (`source .venv/bin/activate` then `uvicorn ...`) and the frontend (`npm run dev`).
- Click **Fetch latest jobs** on the Dashboard or Sources page, or run `python -m app.ingest.cli`.
  Jobs already in the database are updated, not duplicated.
- After a change to how salaries are read, recompute them from stored raw data (no API calls):
  `python -m app.ingest.backfill` (add `--show-salary-keys` to see which salary fields each source sends).

## Company ATS boards (Greenhouse, Lever, Ashby)

Run inside `backend/` with the venv active.

### 1. Seed lists (main way, thousands of boards)

Put board lists in `data/seeds/` (only these are read):

| File | From | Content |
|---|---|---|
| `greenhouse_companies.json`, `lever_companies.json`, `ashby_companies.json` | github.com/Riley-Dorrington/job-board-aggregator (`data/`) | JSON list of board slugs |
| `datakit_boards.json` | github.com/datakit457/ats-company-slugs (`data/boards.json`) | company, ATS, slug |

```bash
python -m app.ats.import_seeds --dry-run     # how many boards, no requests
python -m app.ats.import_seeds               # check every new board (1 request each, ~6 at a time)
```

Live boards (open jobs > 0) are saved as `verified` and get fetched. Boards with no jobs (`empty`) or
no board (`not_found`) are saved too, switched off, so they are never checked again. Ctrl+C is safe;
the next run continues where it stopped.

### 2. Name check (our own companies)

```bash
python -m app.ats.discover                   # next 100 companies from Himalayas/Jobicy/RemoteOK
```

### 3. Fetch jobs

```bash
python -m app.ingest.cli greenhouse lever ashby                  # settings from backend/.env
python -m app.ingest.cli ashby --max-boards 200                  # only 200 boards this run
python -m app.ingest.cli greenhouse lever ashby --posted-within 7
```

Settings in `backend/.env`:

| Setting | Default | Meaning |
|---|---|---|
| `ATS_POSTED_WITHIN_DAYS` | 2 | Keep only jobs posted in the last N days (every source, job boards too); older open jobs are skipped. `0` keeps every open job (much more data). |
| `ATS_MAX_BOARDS` | 0 | Fetch at most N boards per run (0 = all). Least recently fetched boards go first. |
| `ATS_FETCH_WORKERS` | 6 | Boards fetched at the same time. |
| `RAW_KEEP_DAYS` | 7 | Raw API files older than this are deleted. |
| `JOBS_KEEP_DAYS` | 7 | After every fetch, jobs posted more than N days ago are deleted from the database (`0` = keep all). |

Every board is asked on every run, so a job posted today shows up on the next fetch. The APIs have
no date filter, but Greenhouse, Lever and Ashby return an ETag (a fingerprint of the board): the fetch
sends it back, and a board that has not changed answers `304` with no body, so nothing is downloaded.
Only changed boards are downloaded in full, and every board is downloaded in full at least every
`ATS_ETAG_MAX_AGE_HOURS` (72) anyway. The first fetch after setup downloads everything once to
collect the ETags. Only the kept jobs are stored.
Run the fetch daily so a 2-day window does not miss jobs. Greenhouse dates use `first_published`
(falls back to `updated_at`, which also changes when a job is edited).
A board that returns 404 is switched off automatically.

### Raw files

Raw API responses are saved as `data/raw/<source>/<time>.json.gz` (gzip). For Greenhouse/Lever/Ashby
only the kept jobs are saved. Files older than `RAW_KEEP_DAYS` are deleted, and older plain `.json`
files are compressed, the next time that source is fetched.

## Target companies (Ziventra target lists)

`data/targets/` holds Ziventra's target lists:

| File | Content |
|---|---|
| `us_company_intelligence.json` | 233 companies from *Ziventra_US_Company_Intelligence.xlsx* (end clients, staffing primes, SIs, MSPs) |
| `staffing_vendors_140.json` | 140 US IT staffing vendors, specialists and MSPs with P1/P2/P3 priority |

Companies in both lists are merged (~300 in total). An updated Excel file in the same format can be
dropped in this folder too (`pip install openpyxl` to read `.xlsx`).

```bash
python -m app.targets.match              # load the lists, match each company to an ATS board and its jobs
python -m app.targets.match --discover   # also look for boards of unmatched companies (~1 request per slug)
```

The match runs again after every fetch, so job counts stay current. Match quality:
`confirmed` (Greenhouse board name matches), `likely` (slug equals the website domain or full name),
`possible` (short or generic name: check by hand), `none` (no board on Greenhouse, Lever or Ashby).
Boards found by `--discover` are only fetched when confirmed; run the fetch afterwards.

Results are on the **Targets** page.

## Workday (target companies)

Big enterprises post on Workday (`*.myworkdayjobs.com`). Each careers site is a board with the slug
`tenant|wdN|site`, e.g. `nvidia|wd5|NVIDIAExternalCareerSite`. Only target companies are registered.

```bash
cp /tmp/riley/data/workday_companies.json ../data/seeds/   # list from the Riley-Dorrington repo
python -m app.targets.workday_sites --dry-run   # which targets are on Workday (no requests)
python -m app.targets.workday_sites             # pick each company's main site (1 request per site)
python -m app.ingest.cli workday                # fetch jobs posted in the last ATS_POSTED_WITHIN_DAYS days
```

Postings come newest first, so paging stops after two pages older than the age limit. The fetch is
incremental: jobs already stored get no detail request (they are only marked as still open), and when a
site was fetched in the last 24 hours paging also stops at the jobs already stored. At most
`WORKDAY_MAX_NEW_PER_SITE` (300) new jobs are taken per site and run. Sites that do not list newest
first are detected and read up to 1,200 postings. Sites for students, events, internal
or contractor hiring are skipped. A wrong site can be switched off in `ats_boards` (`enabled=false`).

## SmartRecruiters

Public, documented Posting API (no key). A board is one company ID, e.g. `BoschGroup`.

```bash
python -m app.ats.smartrecruiters_discover --from-jobs       # IDs from smartrecruiters.com links in stored jobs
python -m app.ats.smartrecruiters_discover --targets         # guess IDs for target companies without a board
python -m app.ats.smartrecruiters_discover --add BoschGroup  # add IDs you know
python -m app.ingest.cli smartrecruiters                     # fetch
```

More company IDs come from the Common Crawl URL index (a public web archive; no site is scraped):

```bash
python -m app.ats.commoncrawl_ids smartrecruiters            # last 6 monthly crawls -> data/seeds/cc_smartrecruiters_ids.json
python -m app.ats.smartrecruiters_discover --from-file ../data/seeds/cc_smartrecruiters_ids.json
```

The index server is shared and strictly rate-limited: requests go one at a time with a pause, busy
answers (504/503/429) are retried after a wait, and a crawl that does not answer is skipped and can be
run again later with `--crawl <ID>`.

A guessed ID is verified when the company name SmartRecruiters reports matches the target. The list
carries each job's release date, so old jobs and jobs already stored get no detail request. The list comes newest
first, so paging stops at the first page with nothing recent. `SMARTRECRUITERS_WORKERS` (12) companies
are fetched at the same time.

## Workable

Workable jobs come from Workable's own public job search, `jobs.workable.com/api/v1/jobs`, which lists
the jobs of every Workable company: no company list is needed. 20 jobs per page, newest first;
`day_range` follows `ATS_POSTED_WITHIN_DAYS` (2 -> last 2 days). Paging stops at the first page whose
jobs are all stored already, so a daily run only reads the new pages. `WORKABLE_LOCATIONS`
("United States"; comma-separated, "" = every country) and `WORKABLE_DELAY_SECONDS` (2) between pages.
A 429/403 stops paging and keeps what was read. Targets are matched by company name.
(The per-company widget `apply.workable.com/api/v1/widget/accounts/{slug}` rate-limits quickly and is not used.)

```bash
python -m app.ingest.cli workable
```

## Oracle Recruiting Cloud

Careers sites on Oracle Fusion HCM (JPMorgan Chase, BNY, Honeywell, ...) load their jobs from a public
JSON API; a board is `host|siteNumber`, e.g. `jpmc.fa.oraclecloud.com|CX_1001`. The list is newest
first: paging stops at the first page with jobs older than `ATS_POSTED_WITHIN_DAYS` (compared by day:
the list has no time) or with only stored jobs; only new jobs get a detail request. Boards come from
the careers-page check below; fetched every 2 hours by the scheduler.

```bash
python -m app.targets.ats_detect --from-saved   # register Oracle boards found by an earlier check
python -m app.ingest.cli oracle
```

## Eightfold

Careers sites on Eightfold (Morgan Stanley, Lockheed Martin, Northrop Grumman, UKG, ...) load their jobs
from a public JSON API (`/api/pcsx/search`, 10 per page, newest first; details from
`/api/pcsx/position_details`). A board is `host|domain`, e.g. `morganstanley|morganstanley.com`.
Paging stops at the first job older than `ATS_POSTED_WITHIN_DAYS` or a page of stored jobs; fetched
every 2 hours by the scheduler.

```bash
python -m app.targets.ats_detect --from-saved   # register Eightfold boards found by the careers-page check
python -m app.ingest.cli eightfold
```

## Phenom careers sites

Careers sites built on Phenom (TEKsystems, Aerotek, Actalent, Aston Carter, GE HealthCare, RTX, ...) load jobs
from a public JSON API: POST `https://{host}/widgets` with `ddoKey: refineSearch`, newest first (`postedDate`);
the full description comes from `ddoKey: jobDetail`. A board is the careers host, e.g. `careers.teksystems.com`.
`ats_detect` takes `careers.x.com/us/en` / `jobs.x.com/us/en` links as Phenom candidates and checks them with the
API; when a Phenom site sits in front of Workday/Oracle, the system behind it is used instead.

```bash
python -m app.targets.ats_detect --system phenom --all   # re-check the targets an earlier run put on Phenom
python -m app.ingest.cli phenom
```

## Jibe (iCIMS careers sites)

Many iCIMS customers' iCIMS page forwards to their own careers site built on Jibe (iCIMS's careers-site
product), which loads its jobs from a public JSON API: `https://{host}/api/jobs?page=1&sortBy=posted_date&descending=true`
(10 per page, newest first, descriptions and salary included). A board is the careers host, e.g.
`careers.rivian.com`. `ats_detect` follows the iCIMS page to find it; classic iCIMS pages are not fetchable.

```bash
python -m app.targets.ats_detect --from-saved   # also turns saved iCIMS targets into Jibe boards when possible
python -m app.ingest.cli jibe
```

## Where target companies post their jobs (careers page check)

For targets without a good board, `ats_detect` reads the company's careers pages (career_url from the
target list, the website, /careers, /jobs and careers links on the home page) and looks for links to
job systems. Boards on systems we fetch (Workday, Greenhouse, Lever, Ashby, SmartRecruiters, Recruitee)
are checked and registered as confirmed; the others (Oracle, iCIMS, SuccessFactors, ...) are saved on
the target (`career_ats`, shown on the Targets page) and counted, to pick the next connector.

```bash
python -m app.targets.ats_detect --dry-run      # print what each careers page links to
python -m app.targets.ats_detect                # save it and register the boards we can fetch
```

Pages are read without JavaScript, so careers pages that build their links in the browser show "not found".

Staffing firms are checked differently: their client jobs are on job-search pages (`/jobs`, `/find-a-job`,
`/job-search`, ...), which are read first, and a system seen only on their own staff-hiring page
("corporate/internal careers") is flagged `(staff page)` and not registered. Staffing systems
(Bullhorn with its corp token, JobDiva with its portal code, Ceipal, PCRecruiter, Avionte, JobAdder, ...)
are recognised too.

```bash
python -m app.targets.ats_detect --staffing --all --dry-run
```

Target lists: a target master export (`company`, `domain`, `website`, `careers_page`, `type`, ...) saved in
`data/targets/` with "master" in its name is read first, so its websites win.

## Automatic fetching

While the backend runs, a scheduler fetches every source on its own interval (no button needed):
every hour Workable, We Work Remotely, RemoteOK, Jobicy, Himalayas, Greenhouse, Ashby,
SmartRecruiters, Recruitee; every 2 hours Lever and Workday. Once a minute it fetches whatever is due,
together in one run (one fetch at a time; it waits for the Fetch button). Timing comes from
`sync_runs`, so after a restart or a sleeping Mac the overdue sources run at once. A source whose last
3 runs failed waits twice its interval. The Sources page shows each source's interval and next run.

| Setting | Default | Meaning |
|---|---|---|
| `SCHEDULER_ENABLED` | true | `false` = fetch only with the button or the CLI |
| `SCHEDULE` | see `app/config.py` | `source=hours,...`; sources not listed are only fetched by hand |

```bash
python -m app.scheduler --status      # interval, last and next run per source
python -m app.scheduler --once        # fetch what is due now, then exit
caffeinate -i uvicorn app.main:app    # macOS: keep the Mac awake while the backend runs
```

Run the backend as one process (no `--workers`), or each worker would start its own scheduler.

## Old jobs

After every fetch (button or CLI), jobs posted more than `JOBS_KEEP_DAYS` (7 by default, 4 on the server) days ago
are deleted and the target counts are refreshed (3 days while a cluster is 93%+ full: the storage guard). A job without a posting date counts from the day it was first seen.

```bash
python -m app.ingest.cleanup --dry-run      # count per source, delete nothing
python -m app.ingest.cleanup                # delete now
```

### S3 archive (before the delete)

With `JOBS_ARCHIVE=s3` (default) the old jobs are first uploaded to Amazon S3, one folder per posting day:
`s3://<AWS_S3_BUCKET_NAME>/jobs/2026-11-29/part-<archive time>.jsonl.gz` (one JSON line per job: job, description,
Agent 2 intel, Agent 3 assessment). Only jobs whose file was uploaded (and size-checked) are deleted; on an S3 error
they stay and the next cleanup tries again (shown on the Sources page health). Settings in `backend/.env`:
`AWS_REGION`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_S3_BUCKET_NAME` (never commit them).
`JOBS_ARCHIVE=off` deletes without archiving.

```bash
python -m app.archive.cli check            # bucket write / read test
python -m app.archive.cli run --dry-run    # which days / how many jobs would go now
python -m app.archive.cli status           # last archive runs
python -m app.archive.cli days             # posting-day folders
python -m app.archive.cli show 2026-11-29  # one day: count per source + a few titles
```

## We Work Remotely

Public RSS feed of every job on the board (`weworkremotely.com/remote-jobs.rss`), one request, no key.
WWR asks feed users to link back to WWR, so job and apply links point to the WWR job page. Titles come
as "Company: Job title" and are split; `region` ("USA Only", "Anywhere in the World") is kept in
`countries_allowed`. Only jobs from the last `ATS_POSTED_WITHIN_DAYS` days are stored.

```bash
python -m app.ingest.cli weworkremotely
```

## Recruitee

Every company lists its published jobs, with descriptions, at `{slug}.recruitee.com/api/offers/`
(public, no key, no ETag). Jobs already stored are recognised by ID. Recruitee has no cross-company
search, so companies are found first:

```bash
python -m app.ats.feed_discover recruitee --from-jobs --targets   # slugs from job links + guesses for targets
python -m app.ats.commoncrawl_ids recruitee                       # more slugs: data/seeds/cc_recruitee_ids.json
python -m app.ats.feed_discover recruitee --from-file ../data/seeds/cc_recruitee_ids.json
python -m app.ingest.cli recruitee                                # fetch
```

Target names shorter than 4 letters (GTT, TCS) are never confirmed by name alone, on any ATS.

## One job, many postings: each job shown once (`backend/app/intel/dedup.py`, `store.py`)

The same job is often posted on several sites (the company's own site, a job board, an aggregator). Agent 2 groups
those postings after every fetch (company + cleaned-up title + place, requisition IDs, skills; see the top of
`dedup.py`). Postings of one company written different ways ("Amazon.com" / "Amazon", or names joined on the
Companies page) are compared as one company.

In every group one **main posting** is picked: it has a description, is on the company's own site (not a job board
or an aggregator such as Jobgether), shows pay, has the longest description, is the newest. Every other posting gets
`jobs.dup_of = <main posting id>`. The Jobs page and the dashboard show main postings only (the Jobs page has no
switch for copies; the API still takes `unique=false`); a job card says "+N more postings". Copies are kept in
the database, not deleted: each has its own apply link, and a deleted posting would come back as "new" with the
next fetch. When a main posting is removed, its copies show again until the next grouping picks a new main one.

When a better grouping gives an opening a new `cluster_key`, Agent 4's ledger row follows it (matched on the
postings it shares), so the opening is not counted as new and its first day is kept.

After updating, group everything once (writes `cluster_key` and `dup_of`, a few minutes):

    python -m app.intel.cli dedup

## Agent 3 eligibility memory: what companies told us (`backend/app/eligibility/memory.py`)

On a job page, "What the company told us" records a company's answer about delivery from India. Since 2 Dec each
answer has a **scope** and an **expiry** (plan 3.4: a yes for one project is not a yes for every role):

| Scope | Applies to |
| --- | --- |
| Every job of this company | all its jobs |
| Only <skill area> roles | its jobs in that Agent 2 role family |
| Only this job / a requirement | those jobs (a buyer-confirmed requirement with India delivery "yes" adds this by itself; cancelling or rejecting the requirement removes it) |

A job uses the most specific answer that is still valid. A "yes" is valid 180 days, a "no" 365 days; after that it no
longer changes the label and the job page says "ask the company again". Once a day after a fetch, jobs of companies
whose answer just expired are re-checked, and admins get a bell 14 days before a company-wide or skill-area answer
expires. Answers saved before 2 Dec count as company-wide, from the day they were given.
`POST /v1/jobs/{id}/company-eligibility` takes `scope` = `company` | `skill_area` | `job`.
Tests: `tests/test_eligibility_memory_scopes.py`.

## Agents health (`backend/app/agents_health.py`, admins: sidebar "Agents health")

One page (and `GET /v1/agents/health`, admins only) with the five agents' checks, OK / Warning / Problem each, so an
agent that stops quietly is seen:

| Agent | Checks |
| --- | --- |
| 1 Market Radar | last finished fetch (warning after 3 h, problem after 12 h), scheduler running, source problems, new jobs in 24 h, Database space (% per cluster and what the storage guard is doing: warning at 85%, problem at 93% or while fetching is paused) |
| 2 Job Intelligence | coverage on the current rules (warning under 90%, problem under 70%), rules version, last processed |
| 3 Offshore Feasibility | share of processed jobs with a label (warning under 90%), last assessed, company answers expiring |
| 4 Trigger Detective | last recorded day (warning after 1 day, problem after 3, with the reason: e.g. waiting for Agent 2 coverage), history, signals, open opportunities, SEC EDGAR on / off |
| 5 Demand Forecast | weekly forecast state and age, tuning report, offers pipeline |

After every fetch the admins get a bell (kind `agents`) for an agent at Warning or Problem, once a day per agent and
level. Tests: `tests/test_agents_health.py`.

**Agent Run trace** (`backend/app/agent_runs.py`, 2 Dec): every real run of an agent's step is recorded in
`agent_runs` (history collection, kept 30 days): agent, step, ok / partial / failed, start, seconds, what it did (the
step's counts) and the error. Agent 1: one record per fetch (sources, failed, jobs fetched / new); Agent 2+3: K1;
Agent 3: company answers expiry; Agent 1: company names; Agent 4: daily record, SEC EDGAR, USAspending, tuning; Agent 5:
weekly forecast. Quiet runs (not due today, switched off) are not recorded. Each agent's card shows "Runs (7 days)"
(warning while the newest run of one of its steps failed) and "Recent runs" (fold-out table).

**Source format changes** (`backend/app/ingest/health.py`, 2 Dec): each fetch run saves how many of its jobs had the
main fields (title, company, location, description, link, date posted) and how many could not be read. A source whose
newest run suddenly lacks a field it had in 80%+ of last week's runs (under 30% now), could not read most jobs, or (a job
board) answered 0 jobs while it usually gives 20+, is shown as "format" on the Sources page, under Agent 1 "Source
format changes", and rings its own bell (once a day per source). Tests: `tests/test_agent_runs.py`.

## Audit log (`backend/app/audit.py`, admins: sidebar "Audit log")

Who changed what, and when (plan section 8). Every change is one row in `audit_log` (history collection, append-only):
sign-ups, sign-ins and wrong passwords, password resets, requirements (added, corrected with before / after,
status), opportunity status, sales steps, company answers about India delivery (with the scope), Source Registry
changes, boards added, fetches and reports started by hand, and each automatic fetch round of the scheduler (who =
"System (automatic)", the sources, new jobs and failures). Read-only requests are not logged; passwords and tokens
never are. Writing the log never blocks the change itself. `GET /v1/admin/audit?action=requirement&entity_id=12`
(admins; `action` matches a prefix). Tests: `tests/test_audit.py`.

## Companies: one company under different names (`backend/app/companies/`, admins: sidebar "Companies")

Entity resolution (plan 1.3). Every Agent 4 / sales record (openings, companies, snapshots, signals, opportunities,
requirements, sales steps, eligibility answers) stores the company's **entity key**, so "Wipro Ltd", "WIPRO Limited",
"Wipro Technologies" and (with proof) "Wipro Digital" are one company: one demand count, one R score, one Trigger E.

| Level | When | How |
| --- | --- | --- |
| 1. Always | only the writing differs: Inc / Ltd / Limited / LLP / Pvt / AG / SA / N.A. ..., ".com", "&" or "and", "The", accents (Nestlé = Nestle), J.P. = JP | automatic, no proof needed |
| 2. With proof | the names differ only by trailing words like Digital, Solutions, Services, Consulting, Global AND share the company's own website domain or an ATS board (job boards and shared platforms never count) | automatic, saved with the proof (`auto:domain` / `auto:board`) |
| 3. A person | same name apart from such a word but no proof ("Apex Systems" / "Apex Solutions" are different companies), acronyms (TCS / Tata Consultancy Services), one name starting the other (Accenture / Accenture Federal Services) | suggestion on the Companies page: Same company / Different |

A join moves the history at once (`app/companies/rekey.py`): the same opening under two names becomes one ledger row
with its earliest first-seen day (so it never counts as new again), snapshots are added up, two opportunities of one
company and skill area become one (the one a person moved wins; history, requirements and sales steps follow it), and
both names' eligibility answers are kept. "Different" is remembered and never suggested or joined automatically again;
"Separate" stops a join from now on (records already joined stay joined). "Same company" and "Join" first show
what would move (openings, opportunities, requirements, sales steps, answers of both names; openings posted under
both; opportunities that become one) and join only after "Yes, join them". Every day after a fetch the check runs
(before Agent 4's daily step) and data written under an older key moves too; "Scan now" runs it at once. Joins and
separations are in the audit log. Tests: `tests/test_companies.py`.

## Reports (`backend/app/reports.py`, admins: sidebar "Reports", 4 Dec)

What an admin reads once a day and once a week; "are the agents running" stays on Agents Health and "who to call
today" on the Command Center. Four tabs:

| Tab | What | When |
|---|---|---|
| Daily | live: the last 24 hours vs the same 24 hours a week before (not the day before: weekends would look like a crash) | always; a copy saved 09:00 India time (`REPORTS_DAILY_AT`) |
| Weekly | live: the last 7 days vs the 7 days before | always; a copy saved Friday 18:00 (`REPORTS_WEEKLY_AT`) |
| Quality scorecard | the quality gates below (was its own page) | weekly after a fetch, or "Check now"; shown in plain words (what each check means, the result, what to do) |
| Job Intelligence report | the Agent 2 weekly check in plain words (was "Intel reports"); the developer lists folded at the end | Friday 17:30 (`INTEL_REPORTS_AT`) |

A daily / weekly report has: a few sentences "in short", what needs attention (failing sources, database 85%+),
five numbers with their change, then sections, each with a headline, a short table and "what to do":
1. market demand: unique openings (Agent 4 ledger), skill areas rising / falling (10+ openings a week, 5 a day,
   before a change is called a trend), companies hiring most (new ones marked: no opening in the 60 days before),
   countries, contract vs permanent
2. offshore: Agent 3 labels, what blocks India, the most asked question, companies with the most unclear openings
3. sales: sales steps, new opportunities (top 5 by score); weekly also opportunities stuck 14+ days after
   "contacted" and the reply rate by score band (last 90 days: does the score pick the right companies?)
4. forecast (weekly): Agent 5 and this month's offers vs target
5. data quality (weekly): quality gates, Agent 2 headline, jobs without a description per source, source problems

Live: opening the tab builds the report for the time up to now (openings by when Agent 4 recorded them, opportunities
and sales steps by when they were added), kept 5 minutes; the page asks again every 5 minutes and "Update now"
builds it at once. Read only; a copy (a few KB) is saved in `analysis_reports` (history) at the times above: 30 daily,
12 weekly, shown under "Show". Bell: every weekly copy, a daily one only when something stands out (attention item,
or openings moved 40%+ on 50+). `GET /v1/admin/reports?kind=daily|weekly[&id=][&refresh=true]`,
`POST /v1/admin/reports/run {"kind"}` (save a copy now).

Stop button (next to "Fetch latest jobs", admins): `POST /v1/sources/sync/stop`. The source being fetched finishes
and saves what it read; the others wait for the next fetch (the scheduler keeps them due). `GET /v1/sources` says
`sync_stopping` meanwhile. Logged in the audit log as "Fetch stopped". The old
links `/admin/quality` and `/admin/intel-reports` open the matching tab. Tests: `tests/test_reports.py`.

## Quality gates (`backend/app/quality.py`, admins: Reports, tab "Quality scorecard")

Plan section 10: the thresholds "must be measured, not assumed". Measured every week after a fetch, or with "Measure
now", on the newest 2,000 Agent 2 / Agent 3 records:

| Gate | Target | How |
| --- | --- | --- |
| Structured output validity | >= 99% | Agent 2 facts are {value, source, evidence} with known sources; Agent 3 labels and dimension states are known values |
| Critical facts with traceable evidence | 100% | restrictions, countries, work model, engagement, rate, positions, mandatory skills, and every Restricted / Eligible label carry the line they come from (a value from the job site's own field, e.g. its salary field, is its own evidence) |
| Unauthorized external actions | 0 | the code is scanned for HTTP write methods, email and uploads; allowed: password-reset email, our own S3 archive, and job APIs that search with POST (reads). Anything new fails |
| Source connector recovery | >= 90% | failed fetch runs of the last 14 days with a good run of the same source within 24 h |
| Forecast accuracy | tracked | Agent 5's past forecasts vs what happened |

Duplicate detection (>= 95%), confirmed-offshore precision (>= 98%), restricted recall (>= 95%) and the 500-record
golden dataset need a team-labelled sample: shown as "Needs team labels" until the team decides. Reports are kept in
`quality_reports` (history). `GET /v1/admin/quality`, `POST /v1/admin/quality/run`. Tests: `tests/test_quality.py`.

## API

| Method | Path | Purpose |
|---|---|---|
| GET | /v1/jobs?q=&source=&location=&has_salary=&page=&page_size= | Job list with filters and pagination |
| GET | /v1/jobs/{id} | One job with full description |
| GET | /v1/stats | Dashboard numbers, completeness, top locations and companies |
| GET | /v1/sources | Source registry and sync status |
| GET | /v1/ats/summary | Board counts: live per ATS, open jobs, seed boards checked |
| GET | /v1/ats/boards?status=&provider=&limit= | Boards, most open jobs first (default 100) |
| GET | /v1/targets?q=&company_type=&priority=&match=&hiring= | Target companies with ATS match and job counts |
| GET | /v1/targets/summary | Target counts by type, match quality and hiring |
| POST | /v1/sources/sync | Start fetching all enabled sources in the background |

## Troubleshooting

- **`MONGODB_URI_MAIN is not set`**: add the Atlas connection strings to `backend/.env`.
- **`ServerSelectionTimeoutError`**: Atlas cannot be reached: check the internet connection and that this
  machine's IP is in Atlas → Network Access.
- **New connector**: add its source once with
  `python -m app.mongo.setup --add-source NAME "Display name" BASE_URL` (was an alembic migration).
- **Dashboard says "Could not load data"**: the backend is not running on port 8000.
- **A source shows Failed**: open the Sources page to see the error. HTTP 403/429 repeatedly means
  the API is blocking; add a contact to `USER_AGENT` in `backend/.env`.

## Notes

- No eligibility rules or LLM yet: this phase only collects and shows jobs.
- Keep `job_url` (link to the original posting) when showing jobs: RemoteOK and Himalayas ask for credit / link-back.

## Deploy on a VPS (https://jobportal-mettle.duckdns.org)

Frontend and backend run on one Ubuntu/Debian VPS: nginx serves the built React app and forwards `/v1` and
`/health` to the backend (uvicorn on 127.0.0.1:8000, a systemd service), with HTTPS from Let's Encrypt.
Files are in `deploy/`.

1. Point the DuckDNS domain at the VPS's public IP, and open ports 80 and 443.
2. Clone the repo on the VPS and create `backend/.env` (from `backend/.env.example`) with the production values.
   Same origin as the API, so set:
   ```
   CORS_ORIGINS=https://jobportal-mettle.duckdns.org
   APP_URL=https://jobportal-mettle.duckdns.org
   SESSION_COOKIE_SECURE=true
   SESSION_COOKIE_SAMESITE=lax
   SCHEDULER_ENABLED=true
   ```
3. From the repo folder: `sudo DOMAIN=jobportal-mettle.duckdns.org EMAIL=you@example.com bash deploy/setup_vps.sh`
   Other sites on the VPS are left alone. If port 8000 is taken by another app, add `PORT=8010` (any free port).

Later updates: `bash deploy/update.sh` (git pull, rebuild, restart). Logs: `journalctl -u jobportal-backend -f`.
