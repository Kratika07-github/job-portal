"""Working Nomads as a source (public JSON API)

Revision ID: 0041_workingnomads_source
Revises: 0040_collabera_source
Create Date: 2026-11-24
"""
import sqlalchemy as sa
from alembic import op

revision = "0041_workingnomads_source"
down_revision = "0040_collabera_source"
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
        "name": "workingnomads", "display_name": "Working Nomads",
        "base_url": "https://www.workingnomads.com/api/exposed_jobs/",
        "access_method": "public_api",
    }])


def downgrade() -> None:
    op.execute("DELETE FROM sources WHERE name = 'workingnomads'")
