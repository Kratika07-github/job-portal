"""Eightfold careers sites as a source

Revision ID: 0014_eightfold_source
Revises: 0013_oracle_source
Create Date: 2026-11-19
"""
import sqlalchemy as sa
from alembic import op

revision = "0014_eightfold_source"
down_revision = "0013_oracle_source"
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
        "name": "eightfold", "display_name": "Eightfold",
        "base_url": "https://{host}.eightfold.ai/api/pcsx/search",
        "access_method": "ats_public_api",
    }])


def downgrade() -> None:
    op.execute("DELETE FROM sources WHERE name = 'eightfold'")
