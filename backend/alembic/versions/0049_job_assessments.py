"""job_assessments: Agent 3 Offshore Feasibility result per job (new table only; jobs is not changed)

Revision ID: 0049_job_assessments
Revises: 0048_job_intel
Create Date: 2026-11-26
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0049_job_assessments"
down_revision = "0048_job_intel"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "job_assessments",
        # one row per job; removed automatically when the job is deleted (JOBS_KEEP_DAYS cleanup)
        sa.Column("job_id", sa.Integer, sa.ForeignKey("jobs.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("classification", sa.String(20), nullable=False),
        sa.Column("india_based", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("geography_status", sa.String(30)),
        sa.Column("engagement_status", sa.String(30)),
        sa.Column("legal_status", sa.String(30)),
        sa.Column("next_question", sa.Text),
        sa.Column("assess_version", sa.String(20), nullable=False),
        sa.Column("input_hash", sa.String(64), nullable=False),
        sa.Column("data", postgresql.JSONB, nullable=False),
        sa.Column("assessed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_job_assessments_classification", "job_assessments", ["classification"])


def downgrade() -> None:
    op.drop_table("job_assessments")
