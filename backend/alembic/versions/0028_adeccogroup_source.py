"""Adecco Group brand job search (PDS Tech, ...) as a source

Revision ID: 0028_adeccogroup_source
Revises: 0027_healthcaresupport_source
Create Date: 2026-11-23
"""
import sqlalchemy as sa
from alembic import op

revision = "0028_adeccogroup_source"
down_revision = "0027_healthcaresupport_source"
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
        "name": "adeccogroup", "display_name": "Adecco Group sites",
        "base_url": "https://{host}/api/data/jobs/summarized",
        "access_method": "ats_public_api",
    }])


def downgrade() -> None:
    op.execute("DELETE FROM sources WHERE name = 'adeccogroup'")
