"""Haley Marketing job boards (RSS feeds, e.g. jobs.akraya.com) as a source

Revision ID: 0036_haley_source
Revises: 0035_gdkn_source
Create Date: 2026-11-24
"""
import sqlalchemy as sa
from alembic import op

revision = "0036_haley_source"
down_revision = "0035_gdkn_source"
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
        {"name": "haley", "display_name": "Haley job boards",
         "base_url": "https://jobs.akraya.com/rss/rss.smpl?ff=1&view=1",
         "access_method": "public_rss"},
    ])


def downgrade() -> None:
    op.execute("DELETE FROM sources WHERE name = 'haley'")
