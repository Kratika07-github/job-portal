"""Dayforce careers sites as a source

Revision ID: 0023_dayforce_source
Revises: 0022_workable_board_source
Create Date: 2026-11-20
"""
import sqlalchemy as sa
from alembic import op

revision = "0023_dayforce_source"
down_revision = "0022_workable_board_source"
branch_labels = None
depends_on = None


def upgrade() -> None:
    sources = sa.table(
        "sources",
        sa.column("name", sa.String),
        sa.column("display_name", sa.String),
        sa.column("base_url", sa.String),
        sa.column("access_method", sa.String),
    )
    op.bulk_insert(sources, [{
        "name": "dayforce", "display_name": "Dayforce",
        "base_url": "https://jobs.dayforcehcm.com/api/geo/{namespace}/jobposting/search",
        "access_method": "ats_public_api",
    }])


def downgrade() -> None:
    op.execute("DELETE FROM sources WHERE name = 'dayforce'")
