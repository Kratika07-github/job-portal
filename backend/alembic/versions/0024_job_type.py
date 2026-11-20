"""jobs.job_type (full_time / contract / contract_to_hire / part_time / internship) for the Jobs page filter

Revision ID: 0024_job_type
Revises: 0023_dayforce_source
Create Date: 2026-11-20

Fill it for stored jobs with: python -m app.ingest.job_types --backfill
"""
import sqlalchemy as sa
from alembic import op

revision = "0024_job_type"
down_revision = "0023_dayforce_source"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("jobs", sa.Column("job_type", sa.String(20), nullable=True))
    op.create_index("ix_jobs_job_type", "jobs", ["job_type"])


def downgrade() -> None:
    op.drop_index("ix_jobs_job_type", table_name="jobs")
    op.drop_column("jobs", "job_type")
