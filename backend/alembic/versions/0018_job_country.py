"""Jobs: one country read from the location (for the country filter)

Revision ID: 0018_job_country
Revises: 0017_successfactors_source
Create Date: 2026-11-19

After upgrading, fill it for stored jobs: python -m app.ingest.countries --backfill
"""
import sqlalchemy as sa
from alembic import op

revision = "0018_job_country"
down_revision = "0017_successfactors_source"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("jobs", sa.Column("country", sa.String(60), nullable=True))
    op.create_index("ix_jobs_country", "jobs", ["country"])


def downgrade() -> None:
    op.drop_index("ix_jobs_country", table_name="jobs")
    op.drop_column("jobs", "country")
