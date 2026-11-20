"""One company's Workable careers page as a source (workable_board)

Revision ID: 0022_workable_board_source
Revises: 0021_sitemap_source
Create Date: 2026-11-20
"""
import sqlalchemy as sa
from alembic import op

revision = "0022_workable_board_source"
down_revision = "0021_sitemap_source"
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
        "name": "workable_board", "display_name": "Workable (company page)",
        "base_url": "https://apply.workable.com/api/v1/widget/accounts/{company}",
        "access_method": "ats_public_api",
    }])


def downgrade() -> None:
    op.execute("DELETE FROM sources WHERE name = 'workable_board'")
