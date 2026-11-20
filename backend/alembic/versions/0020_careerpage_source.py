"""Generic careers pages (jobs in plain HTML) as a source; ats_boards.seen_ids

Revision ID: 0020_careerpage_source
Revises: 0019_radancy_source
Create Date: 2026-11-20
"""
import sqlalchemy as sa
from alembic import op

revision = "0020_careerpage_source"
down_revision = "0019_radancy_source"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("ats_boards", sa.Column("seen_ids", sa.Text(), nullable=True))
    sources = sa.table(
        "sources",
        sa.column("name", sa.String),
        sa.column("display_name", sa.String),
        sa.column("base_url", sa.String),
        sa.column("access_method", sa.String),
    )
    op.bulk_insert(sources, [{
        "name": "careerpage", "display_name": "Careers page",
        "base_url": "https://{careers page}",
        "access_method": "html",
    }])


def downgrade() -> None:
    op.execute("DELETE FROM sources WHERE name = 'careerpage'")
    op.drop_column("ats_boards", "seen_ids")
