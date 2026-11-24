"""Tech Mahindra careers site (careers.techmahindra.com) as a source

Revision ID: 0034_techmahindra_source
Revises: 0033_kpmg_source
Create Date: 2026-11-24
"""
import sqlalchemy as sa
from alembic import op

revision = "0034_techmahindra_source"
down_revision = "0033_kpmg_source"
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
        {"name": "techmahindra", "display_name": "Tech Mahindra",
         "base_url": "https://careers.techmahindra.com/CurrentOpportunity.aspx",
         "access_method": "careers_page"},
    ])


def downgrade() -> None:
    op.execute("DELETE FROM sources WHERE name = 'techmahindra'")
