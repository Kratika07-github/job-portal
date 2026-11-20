"""SmartRecruiters as a source (public Posting API)

Revision ID: 0008_smartrecruiters_source
Revises: 0007_board_etag
Create Date: 2026-11-18
"""
import sqlalchemy as sa
from alembic import op

revision = "0008_smartrecruiters_source"
down_revision = "0007_board_etag"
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
        "name": "smartrecruiters", "display_name": "SmartRecruiters",
        "base_url": "https://api.smartrecruiters.com/v1/companies/{company}/postings",
        "access_method": "ats_public_api",
    }])


def downgrade() -> None:
    op.execute("DELETE FROM sources WHERE name = 'smartrecruiters'")
