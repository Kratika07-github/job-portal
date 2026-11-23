"""Amazon job search (www.amazon.jobs) as a source

Revision ID: 0030_amazon_source
Revises: 0029_judge_avionte_sources
Create Date: 2026-11-23
"""
import sqlalchemy as sa
from alembic import op

revision = "0030_amazon_source"
down_revision = "0029_judge_avionte_sources"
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
        {"name": "amazon", "display_name": "Amazon",
         "base_url": "https://www.amazon.jobs/en/search.json?sort=recent",
         "access_method": "careers_page"},
    ])


def downgrade() -> None:
    op.execute("DELETE FROM sources WHERE name = 'amazon'")
