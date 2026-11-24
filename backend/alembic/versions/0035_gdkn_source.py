"""GDKN careers page (www.gdkn.com/Career) as a source

Revision ID: 0035_gdkn_source
Revises: 0034_techmahindra_source
Create Date: 2026-11-24
"""
import sqlalchemy as sa
from alembic import op

revision = "0035_gdkn_source"
down_revision = "0034_techmahindra_source"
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
        {"name": "gdkn", "display_name": "GDKN",
         "base_url": "https://www.gdkn.com/Career",
         "access_method": "careers_page"},
    ])


def downgrade() -> None:
    op.execute("DELETE FROM sources WHERE name = 'gdkn'")
