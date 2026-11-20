"""Radancy (TalentBrew) careers sites as a source

Revision ID: 0019_radancy_source
Revises: 0018_job_country
Create Date: 2026-11-19
"""
import sqlalchemy as sa
from alembic import op

revision = "0019_radancy_source"
down_revision = "0018_job_country"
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
        "name": "radancy", "display_name": "Radancy",
        "base_url": "https://{host}/search-jobs/results",
        "access_method": "ats_public_api",
    }])


def downgrade() -> None:
    op.execute("DELETE FROM sources WHERE name = 'radancy'")
