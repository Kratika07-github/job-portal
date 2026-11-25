"""skipped_jobs: jobs left out by the English-only filter (so their pages are not opened again)

Revision ID: 0047_skipped_jobs
Revises: 0046_breezy_bamboohr_rippling
Create Date: 2026-11-25
"""
import sqlalchemy as sa
from alembic import op

revision = "0047_skipped_jobs"
down_revision = "0046_breezy_bamboohr_rippling"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "skipped_jobs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source", sa.String(50), nullable=False),
        sa.Column("source_job_id", sa.String(300), nullable=False),
        sa.Column("reason", sa.String(40), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("source", "source_job_id", name="uq_skipped_jobs_source_job"),
    )
    op.create_index("ix_skipped_jobs_created_at", "skipped_jobs", ["created_at"])


def downgrade() -> None:
    op.drop_table("skipped_jobs")
