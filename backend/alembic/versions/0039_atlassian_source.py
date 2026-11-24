"""Atlassian job list (www.atlassian.com/company/careers/all-jobs) as a source

Revision ID: 0039_atlassian_source
Revises: 0038_paylocity_source
Create Date: 2026-11-24
"""
import sqlalchemy as sa
from alembic import op

revision = "0039_atlassian_source"
down_revision = "0038_paylocity_source"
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
        {"name": "atlassian", "display_name": "Atlassian",
         "base_url": "https://www.atlassian.com/company/careers/all-jobs",
         "access_method": "careers_page"},
    ])


def downgrade() -> None:
    op.execute("DELETE FROM sources WHERE name = 'atlassian'")
