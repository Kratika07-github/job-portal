"""initial tables: sources, sync_runs, jobs

Revision ID: 0001_initial
Revises:
Create Date: 2026-11-16
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sources",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(50), nullable=False, unique=True),
        sa.Column("display_name", sa.String(100), nullable=False),
        sa.Column("base_url", sa.String(500), nullable=False),
        sa.Column("access_method", sa.String(50), nullable=False, server_default="public_api"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("status", sa.String(20), nullable=False, server_default="never_run"),
        sa.Column("last_sync_at", sa.DateTime(timezone=True)),
        sa.Column("last_job_count", sa.Integer()),
        sa.Column("last_error", sa.Text()),
        sa.Column("failure_count", sa.Integer(), nullable=False, server_default="0"),
    )

    op.create_table(
        "sync_runs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source", sa.String(50), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("status", sa.String(20), nullable=False, server_default="running"),
        sa.Column("jobs_fetched", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("jobs_new", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("jobs_updated", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("raw_file", sa.String(500)),
        sa.Column("error", sa.Text()),
    )
    op.create_index("ix_sync_runs_source", "sync_runs", ["source"])

    op.create_table(
        "jobs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source", sa.String(50), nullable=False),
        sa.Column("source_job_id", sa.String(300), nullable=False),
        sa.Column("title", sa.Text()),
        sa.Column("company", sa.Text()),
        sa.Column("location_raw", sa.Text()),
        sa.Column("countries_allowed", sa.Text()),
        sa.Column("timezones", sa.Text()),
        sa.Column("employment_type", sa.String(200)),
        sa.Column("seniority", sa.String(200)),
        sa.Column("salary_min", sa.Float()),
        sa.Column("salary_max", sa.Float()),
        sa.Column("currency", sa.String(10)),
        sa.Column("tags", sa.Text()),
        sa.Column("description", sa.Text()),
        sa.Column("job_url", sa.Text()),
        sa.Column("apply_url", sa.Text()),
        sa.Column("posted_at", sa.DateTime(timezone=True)),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("raw", postgresql.JSONB()),
        sa.UniqueConstraint("source", "source_job_id", name="uq_jobs_source_job_id"),
    )
    op.create_index("ix_jobs_source", "jobs", ["source"])
    op.create_index("ix_jobs_posted_at", "jobs", ["posted_at"])
    op.create_index("ix_jobs_company", "jobs", ["company"])

    sources = sa.table(
        "sources",
        sa.column("name", sa.String),
        sa.column("display_name", sa.String),
        sa.column("base_url", sa.String),
        sa.column("access_method", sa.String),
    )
    op.bulk_insert(
        sources,
        [
            {"name": "jobicy", "display_name": "Jobicy", "base_url": "https://jobicy.com/api/v2/remote-jobs", "access_method": "public_api"},
            {"name": "himalayas", "display_name": "Himalayas", "base_url": "https://himalayas.app/jobs/api", "access_method": "public_api"},
            {"name": "remoteok", "display_name": "RemoteOK", "base_url": "https://remoteok.com/api", "access_method": "public_api"},
        ],
    )


def downgrade() -> None:
    op.drop_table("jobs")
    op.drop_index("ix_sync_runs_source", table_name="sync_runs")
    op.drop_table("sync_runs")
    op.drop_table("sources")
