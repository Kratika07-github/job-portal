"""sources.priority and sources.access_status (Source Registry)

Revision ID: 0045_source_registry_fields
Revises: 0044_job_events
Create Date: 2026-11-25
"""
import sqlalchemy as sa
from alembic import op

revision = "0045_source_registry_fields"
down_revision = "0044_job_events"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("sources", sa.Column("priority", sa.String(10), nullable=False, server_default="normal"))
    op.add_column("sources", sa.Column("access_status", sa.String(20), nullable=False, server_default="approved"))


def downgrade() -> None:
    op.drop_column("sources", "access_status")
    op.drop_column("sources", "priority")
