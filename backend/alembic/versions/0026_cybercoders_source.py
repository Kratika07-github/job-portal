"""CyberCoders job search as a source

Revision ID: 0026_cybercoders_source
Revises: 0025_users
Create Date: 2026-11-23
"""
import sqlalchemy as sa
from alembic import op

revision = "0026_cybercoders_source"
down_revision = "0025_users"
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
        "name": "cybercoders", "display_name": "CyberCoders",
        "base_url": "https://www.cybercoders.com/ccv5-jobs/search",
        "access_method": "ats_public_api",
    }])


def downgrade() -> None:
    op.execute("DELETE FROM sources WHERE name = 'cybercoders'")
