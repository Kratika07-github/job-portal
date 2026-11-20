"""We Work Remotely as a source (public RSS feed)

Revision ID: 0011_weworkremotely
Revises: 0010_workable_search
Create Date: 2026-11-18
"""
import sqlalchemy as sa
from alembic import op

revision = "0011_weworkremotely"
down_revision = "0010_workable_search"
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
        "name": "weworkremotely", "display_name": "We Work Remotely",
        "base_url": "https://weworkremotely.com/remote-jobs.rss",
        "access_method": "public_rss",
    }])


def downgrade() -> None:
    op.execute("DELETE FROM sources WHERE name = 'weworkremotely'")
