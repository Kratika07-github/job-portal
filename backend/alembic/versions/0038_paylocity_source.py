"""Paylocity Recruiting job boards (NNNNrecruiting.paylocity.com) as a source

Revision ID: 0038_paylocity_source
Revises: 0037_apple_source
Create Date: 2026-11-24
"""
import sqlalchemy as sa
from alembic import op

revision = "0038_paylocity_source"
down_revision = "0037_apple_source"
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
        {"name": "paylocity", "display_name": "Paylocity boards",
         "base_url": "https://recruiting.paylocity.com/Recruiting/Jobs/All",
         "access_method": "careers_page"},
    ])


def downgrade() -> None:
    op.execute("DELETE FROM sources WHERE name = 'paylocity'")
