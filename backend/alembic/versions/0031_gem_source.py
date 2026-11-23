"""Gem ATS job boards (Gem Job Board API) as a source

Revision ID: 0031_gem_source
Revises: 0030_amazon_source
Create Date: 2026-11-23
"""
import sqlalchemy as sa
from alembic import op

revision = "0031_gem_source"
down_revision = "0030_amazon_source"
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
        {"name": "gem", "display_name": "Gem",
         "base_url": "https://api.gem.com/job_board/v0/{board}/job_posts/",
         "access_method": "ats_public_api"},
    ])


def downgrade() -> None:
    op.execute("DELETE FROM sources WHERE name = 'gem'")
