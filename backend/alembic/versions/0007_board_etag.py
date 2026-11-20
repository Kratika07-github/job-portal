"""ETag per ATS board: unchanged boards are not downloaded again

Revision ID: 0007_board_etag
Revises: 0006_workday_source
Create Date: 2026-11-18
"""
import sqlalchemy as sa
from alembic import op

revision = "0007_board_etag"
down_revision = "0006_workday_source"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("ats_boards", sa.Column("etag", sa.Text()))
    op.add_column("ats_boards", sa.Column("etag_at", sa.DateTime(timezone=True)))


def downgrade() -> None:
    op.drop_column("ats_boards", "etag_at")
    op.drop_column("ats_boards", "etag")
