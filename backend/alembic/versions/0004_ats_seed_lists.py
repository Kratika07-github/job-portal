"""Seed-list import: ats_boards.last_checked_at and an index on ats_boards.status

Revision ID: 0004_ats_seed_lists
Revises: 0003_ats_boards
Create Date: 2026-11-17
"""
import sqlalchemy as sa
from alembic import op

revision = "0004_ats_seed_lists"
down_revision = "0003_ats_boards"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("ats_boards", sa.Column("last_checked_at", sa.DateTime(timezone=True)))
    op.create_index("ix_ats_boards_status", "ats_boards", ["status"])


def downgrade() -> None:
    op.drop_index("ix_ats_boards_status", table_name="ats_boards")
    op.drop_column("ats_boards", "last_checked_at")
