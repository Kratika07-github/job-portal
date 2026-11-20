"""Jibe (iCIMS) careers sites as a source

Revision ID: 0015_jibe_source
Revises: 0014_eightfold_source
Create Date: 2026-11-19
"""
import sqlalchemy as sa
from alembic import op

revision = "0015_jibe_source"
down_revision = "0014_eightfold_source"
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
        "name": "jibe", "display_name": "Jibe (iCIMS)",
        "base_url": "https://{host}/api/jobs",
        "access_method": "ats_public_api",
    }])


def downgrade() -> None:
    op.execute("DELETE FROM sources WHERE name = 'jibe'")
