"""job_intel: Agent 2 Job Intelligence Object per job (new table only; jobs is not changed)

Revision ID: 0048_job_intel
Revises: 0047_skipped_jobs
Create Date: 2026-11-25
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0048_job_intel"
down_revision = "0047_skipped_jobs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "job_intel",
        # one row per job; removed automatically when the job is deleted (JOBS_KEEP_DAYS cleanup)
        sa.Column("job_id", sa.Integer, sa.ForeignKey("jobs.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("rules_version", sa.String(20), nullable=False),
        sa.Column("input_hash", sa.String(64), nullable=False),
        sa.Column("lifecycle_state", sa.String(20), nullable=False),
        sa.Column("role_family", sa.String(40)),
        sa.Column("is_tech", sa.Boolean),
        sa.Column("seniority", sa.String(30)),
        sa.Column("work_model", sa.String(20)),
        sa.Column("engagement", sa.String(30)),
        sa.Column("experience_min", sa.Integer),
        sa.Column("experience_max", sa.Integer),
        sa.Column("positions_explicit", sa.Integer),
        sa.Column("has_restriction", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("mandatory_skills", postgresql.JSONB),
        sa.Column("cluster_key", sa.String(300)),
        sa.Column("data", postgresql.JSONB, nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_job_intel_role_family", "job_intel", ["role_family"])
    op.create_index("ix_job_intel_is_tech", "job_intel", ["is_tech"])
    op.create_index("ix_job_intel_cluster_key", "job_intel", ["cluster_key"])
    op.create_index("ix_job_intel_mandatory_skills", "job_intel", ["mandatory_skills"], postgresql_using="gin")


def downgrade() -> None:
    op.drop_table("job_intel")
