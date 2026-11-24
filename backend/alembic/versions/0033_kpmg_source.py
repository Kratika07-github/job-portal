"""KPMG US careers site (kpmguscareers.com) as a source

Revision ID: 0033_kpmg_source
Revises: 0032_user_admin
Create Date: 2026-11-24
"""
import sqlalchemy as sa
from alembic import op

revision = "0033_kpmg_source"
down_revision = "0032_user_admin"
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
        {"name": "kpmg", "display_name": "KPMG US",
         "base_url": "https://www.kpmguscareers.com/job-search/",
         "access_method": "careers_page"},
    ])


def downgrade() -> None:
    op.execute("DELETE FROM sources WHERE name = 'kpmg'")
