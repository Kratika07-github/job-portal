"""Collabera job list (www.collabera.com/job-search) as a source

Revision ID: 0040_collabera_source
Revises: 0039_atlassian_source
Create Date: 2026-11-24
"""
import sqlalchemy as sa
from alembic import op

revision = "0040_collabera_source"
down_revision = "0039_atlassian_source"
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
    op.bulk_insert(sources, [
        {"name": "collabera", "display_name": "Collabera",
         "base_url": "https://www.collabera.com/job-search/",
         "access_method": "careers_page"},
    ])


def downgrade() -> None:
    op.execute("DELETE FROM sources WHERE name = 'collabera'")
