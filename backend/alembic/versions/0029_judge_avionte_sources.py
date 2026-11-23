"""The Judge Group job search and Avionte job boards as sources

Revision ID: 0029_judge_avionte_sources
Revises: 0028_adeccogroup_source
Create Date: 2026-11-23
"""
import sqlalchemy as sa
from alembic import op

revision = "0029_judge_avionte_sources"
down_revision = "0028_adeccogroup_source"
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
    op.bulk_insert(sources, [
        {"name": "judge", "display_name": "Judge Group",
         "base_url": "https://www.judge.com/wp-admin/admin-ajax.php?action=jdg_get_jobs",
         "access_method": "careers_page"},
        {"name": "avionte", "display_name": "Avionte",
         "base_url": "https://hire.myavionte.com/sonar/v2/jobBoard/{build}/{board}",
         "access_method": "ats_public_api"},
    ])


def downgrade() -> None:
    op.execute("DELETE FROM sources WHERE name IN ('judge', 'avionte')")
