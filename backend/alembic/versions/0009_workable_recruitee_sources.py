"""Workable and Recruitee as sources (public job lists, one request per company)

Revision ID: 0009_workable_recruitee
Revises: 0008_smartrecruiters_source
Create Date: 2026-11-18
"""
import sqlalchemy as sa
from alembic import op

revision = "0009_workable_recruitee"
down_revision = "0008_smartrecruiters_source"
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
        {"name": "workable", "display_name": "Workable",
         "base_url": "https://apply.workable.com/api/v1/widget/accounts/{company}",
         "access_method": "ats_public_api"},
        {"name": "recruitee", "display_name": "Recruitee",
         "base_url": "https://{company}.recruitee.com/api/offers/",
         "access_method": "ats_public_api"},
    ])


def downgrade() -> None:
    op.execute("DELETE FROM sources WHERE name IN ('workable', 'recruitee')")
