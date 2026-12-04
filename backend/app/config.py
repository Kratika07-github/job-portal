from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", env_file_encoding="utf-8", extra="ignore")

    # MongoDB Atlas (Postgres -> Mongo move; app/mongo). Never print these: the password is inside.
    mongodb_uri_main: str = ""  # cluster 1: live data
    mongodb_uri_overflow: str = ""  # cluster 2: history once cluster 1 is MONGO_SWITCH_PCT full (optional)
    mongodb_db: str = "job_portal"
    mongo_cluster_limit_mb: int = 512  # storage per cluster (Atlas Free = 512)
    mongo_switch_pct: float = 70.0  # history moves to the cluster with most room at this % full (3 Dec: 80 -> 70)
    raw_data_dir: str = "../data/raw"
    cors_origins: str = "http://localhost:5173"

    jobicy_count: int = 100
    himalayas_limit: int = 500
    himalayas_delay_seconds: float = 1.0
    ats_delay_seconds: float = 0.3  # pause between Greenhouse/Lever/Ashby requests (per worker)
    ats_fetch_workers: int = 6  # boards fetched at the same time
    ats_posted_within_days: int = 2  # keep only ATS jobs posted in the last N days (0 = keep every open job)
    ats_max_boards: int = 0  # fetch at most N boards per run, least recently fetched first (0 = all)
    raw_keep_days: int = 7  # raw API files older than this are deleted
    store_job_raw: bool = True  # keep each job's original JSON in jobs.raw (false on the server: halves the database)
    scheduler_enabled: bool = True  # fetch automatically while the backend runs (see app/scheduler.py)
    schedule: str = (  # source=hours between fetches; sources not listed are only fetched by hand
        "workable=1,weworkremotely=1,workingnomads=2,hnhiring=4,remoteok=1,jobicy=1,himalayas=1,"
        "greenhouse=1,ashby=1,smartrecruiters=1,recruitee=1,lever=2,workday=2,oracle=2,eightfold=2,jibe=2,phenom=2,successfactors=2,radancy=2,careerpage=1,sitemap=2,workable_board=1,dayforce=2,cybercoders=2,healthcaresupport=24,adeccogroup=2,judge=2,avionte=2,amazon=6,gem=2,kpmg=6,techmahindra=6,gdkn=6,haley=2,apple=2,paylocity=2,atlassian=6,collabera=1,personio=2,teamtailor=2,breezy=2,bamboohr=2,rippling=2"
    )
    auto_intel_enabled: bool = True  # after every fetch run: Agent 2 + Agent 3 on new / changed jobs (app/ingest/auto_intel.py)
    auto_intel_max_jobs: int = 5000  # at most N jobs per fetch run (newest first; the rest go next run)
    auto_intel_refresh_per_run: int = 2000  # also re-process up to N jobs built by older Agent 2 rules (0 = off)
    intel_reports_enabled: bool = True  # Agent 2 weekly reports for the admin "Intel reports" page (app/intel/weekly.py)
    intel_reports_at: str = "fri 17:30"  # India time: weekday + HH:MM (runs only while the scheduler is on); 4 Dec:
    # Friday, just before the weekly report (REPORTS_WEEKLY_AT) that shows its headline (was "sun 23:00")
    reports_enabled: bool = True  # Reports page (app/reports.py): daily and weekly summaries for admins
    reports_daily_at: str = "09:00"  # India time, every day: yesterday vs the same weekday a week before
    reports_weekly_at: str = "fri 18:00"  # India time: the 7 full days before vs the 7 before those
    # Agent 4 news (SEC EDGAR 8-K, app/demand/edgar.py): OFF until sir approves news signals. When on, once a day after
    # Agent 4's daily record the last 3 SEC daily indexes are read and acquisitions / leadership changes / major
    # agreements of tracked companies are saved in demand_signals. SEC asks for a name and an email in the User-Agent.
    edgar_store_enabled: bool = False
    sec_user_agent: str | None = None  # e.g. "Ziventra Varsha name@ziventra.com"
    # Agent 4 news source 2 (app/demand/usaspending.py): new US federal IT contract awards to tracked companies.
    # Public and free, no key. OFF until switched on, like EDGAR.
    usaspending_enabled: bool = False
    demand_daily_enabled: bool = True  # Agent 4 once a day after a fetch: ledger, snapshots, triggers (app/ingest/demand_daily.py)
    jobs_keep_days: int = 7  # after every fetch, jobs posted more than N days ago are deleted (0 = keep all)
    jobs_english_only: bool = True  # jobs written in another language are not stored (app/ingest/language.py) ...
    english_only_sources: str = "personio,teamtailor"  # ... for these sources (comma-separated; "*" = every source)
    # A source that may run long: after N minutes no new board of it is asked this run; the boards left go first in the
    # next run (least recently fetched first), so nothing is lost and the run's cleanup / K1 / Agent 4 are not held up
    fetch_max_minutes: str = "smartrecruiters=20"
    # Safety net: if no fetch run has finished its after-steps (K1, Agent 4 daily, cleanup + S3 archive, ...) for N
    # minutes (a long fetch, a restart), the scheduler runs them on its own. 0 = off
    maintenance_after_minutes: int = 120
    demand_tuning_enabled: bool = True  # Agent 4 PR 4: weekly tuning report (ready after 28 recorded days; never applied by itself)
    forecast_enabled: bool = True  # Agent 5 v1: weekly forecast (Mondays); shown only once it beats the plain guess
    offer_target_monthly: int = 50  # Agent 5 pipeline gap: offers wanted per month (plan section 12, the 50-offer target)
    job_index_enabled: bool = True  # open / closed dates of every job of the full-list sources (app/ingest/job_index.py)
    job_index_keep_days: int = 90  # index rows not listed for N days are deleted
    storage_guard: bool = True  # app/mongo/guard.py: bell 85%, events 1 day 90%, jobs 3 days 93%, fetch paused 97%
    events_keep_days: int = 2  # job_events older than N days are deleted (3 Dec: 14 -> 2; read: 24 h feed, Agent 2's job.changed)
    # S3 archive of old jobs (app/archive): before the cleanup deletes jobs, they are uploaded to
    # s3://AWS_S3_BUCKET_NAME/jobs/<posting day>/. JOBS_ARCHIVE=off deletes without archiving (old behaviour).
    # Never paste the keys in chat or commit them: backend/.env (laptop) or the server's .env only.
    jobs_archive: str = "s3"  # s3 | off
    aws_region: str = ""
    aws_access_key_id: str = ""
    aws_secret_access_key: str = ""
    aws_s3_bucket_name: str = ""
    archive_prefix: str = "jobs"
    ats_etag_max_age_hours: int = 72  # re-download a board in full at least this often, even if unchanged (0 = never skip)
    smartrecruiters_workers: int = 4  # SmartRecruiters companies read at the same time (careers pages: keep it low)
    smartrecruiters_others_hours: int = 12  # non-target SmartRecruiters companies: read every N hours
    feed_others_hours: int = 12  # non-target Personio/Teamtailor/Breezy/BambooHR/Rippling companies: read every N hours
    feed_max_boards: int = 600  # at most N non-target Personio/Teamtailor boards per run (keeps the server light)
    workable_locations: str = "United States"  # jobs.workable.com search, comma-separated ("" = every country)
    workable_delay_seconds: float = 2.0  # pause between Workable search pages
    workday_max_new_per_site: int = 300  # newest N new jobs per Workday site per run (0 = no limit)
    seeds_dir: str = "../data/seeds"  # company lists for: python -m app.ats.import_seeds
    targets_dir: str = "../data/targets"  # Ziventra target lists for: python -m app.targets.match
    user_agent: str = "Ziventra-JobResearch/0.1"
    robots_mode: str = "log"  # fetch runs: log | enforce | off (robots.txt disallowed URLs, see app/ingest/polite.py)
    crawl_delay_max_seconds: float = 10.0  # robots.txt Crawl-delay is kept up to this many seconds (0 = not kept)
    session_days: int = 30  # how long a sign-in lasts
    session_cookie_secure: bool = False  # True when the site runs on https (set it on the server)
    session_cookie_samesite: str = "lax"  # "none" when the frontend and the API are on different sites (+ secure)

    # "Forgot password" emails (app/mailer.py). With no SMTP_HOST the reset link is printed in the backend log instead.
    app_url: str = "http://localhost:5173"  # the frontend address; reset links point here
    smtp_host: str = ""  # e.g. smtp.gmail.com
    smtp_port: int = 587  # 587 = STARTTLS, 465 = SSL
    smtp_user: str = ""
    smtp_password: str = ""  # Gmail: an App Password (Google account -> Security -> App passwords), not the normal one
    smtp_from: str = ""  # sender shown in the email; empty = smtp_user
    reset_link_minutes: int = 30  # how long a reset link works

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def raw_data_path(self) -> Path:
        return _resolve(self.raw_data_dir)

    @property
    def seeds_path(self) -> Path:
        return _resolve(self.seeds_dir)

    @property
    def targets_path(self) -> Path:
        return _resolve(self.targets_dir)


def _resolve(value: str) -> Path:
    path = Path(value)
    return path if path.is_absolute() else (BACKEND_DIR / path).resolve()


@lru_cache
def get_settings() -> Settings:
    return Settings()
