"""Apple job search pages (jobs.apple.com) as a source

Revision ID: 0037_apple_source
Revises: 0036_haley_source
Create Date: 2026-11-24
"""
import sqlalchemy as sa
from alembic import op

revision = "0037_apple_source"
down_revision = "0036_haley_source"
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
        {"name": "apple", "display_name": "Apple",
         "base_url": "https://jobs.apple.com/en-us/search",
         "access_method": "careers_page"},
    ])


def downgrade() -> None:
    op.execute("DELETE FROM sources WHERE name = 'apple'")
