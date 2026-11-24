"""HN "Who is hiring?" threads as a source (HN Search API)

Revision ID: 0042_hnhiring_source
Revises: 0041_workingnomads_source
Create Date: 2026-11-24
"""
import sqlalchemy as sa
from alembic import op

revision = "0042_hnhiring_source"
down_revision = "0041_workingnomads_source"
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
        "name": "hnhiring", "display_name": "HN Who is hiring",
        "base_url": "https://hn.algolia.com/api/v1/search_by_date?tags=story,author_whoishiring",
        "access_method": "public_api",
    }])


def downgrade() -> None:
    op.execute("DELETE FROM sources WHERE name = 'hnhiring'")
