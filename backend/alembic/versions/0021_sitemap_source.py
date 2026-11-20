"""Careers sites read from their sitemap as a source; ats_boards.url_pattern

Revision ID: 0021_sitemap_source
Revises: 0020_careerpage_source
Create Date: 2026-11-20
"""
import sqlalchemy as sa
from alembic import op

revision = "0021_sitemap_source"
down_revision = "0020_careerpage_source"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("ats_boards", sa.Column("url_pattern", sa.Text(), nullable=True))
    sources = sa.table(
        "sources",
        sa.column("name", sa.String),
        sa.column("display_name", sa.String),
        sa.column("base_url", sa.String),
        sa.column("access_method", sa.String),
    )
    op.bulk_insert(sources, [{
        "name": "sitemap", "display_name": "Careers sitemap",
        "base_url": "https://{careers site}/sitemap.xml",
        "access_method": "html",
    }])


def downgrade() -> None:
    op.execute("DELETE FROM sources WHERE name = 'sitemap'")
    op.drop_column("ats_boards", "url_pattern")
