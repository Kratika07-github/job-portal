"""job_events: outbox of job.discovered / job.changed / source.sync.completed

Revision ID: 0044_job_events
Revises: 0043_personio_teamtailor
Create Date: 2026-11-25
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0044_job_events"
down_revision = "0043_personio_teamtailor"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "job_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("event_type", sa.String(40), nullable=False),
        sa.Column("source", sa.String(50), nullable=False),
        sa.Column("source_job_id", sa.String(300), nullable=True),
        sa.Column("job_id", sa.Integer(), nullable=True),
        sa.Column("company", sa.Text(), nullable=True),
        sa.Column("payload", sa.JSON().with_variant(postgresql.JSONB(), "postgresql"), nullable=True),
        sa.Column("run_id", sa.Integer(), nullable=True),
        sa.Column("idempotency_key", sa.String(300), nullable=False),
        sa.Column("producer_version", sa.String(40), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("idempotency_key", name="uq_job_events_idempotency_key"),
    )
    op.create_index("ix_job_events_type_created", "job_events", ["event_type", "created_at"])
    op.create_index("ix_job_events_source_job", "job_events", ["source", "source_job_id"])
    op.create_index("ix_job_events_run_id", "job_events", ["run_id"])
    op.create_index("ix_job_events_created_at", "job_events", ["created_at"])


def downgrade() -> None:
    op.drop_table("job_events")
