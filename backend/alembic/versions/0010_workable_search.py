"""Workable from the jobs.workable.com search instead of company by company

Revision ID: 0010_workable_search
Revises: 0009_workable_recruitee
Create Date: 2026-11-18
"""
from alembic import op

revision = "0010_workable_search"
down_revision = "0009_workable_recruitee"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "UPDATE sources SET base_url = 'https://jobs.workable.com/api/v1/jobs', access_method = 'public_search_api' "
        "WHERE name = 'workable'"
    )
    # company-by-company Workable boards are no longer used (their jobs come from the search)
    op.execute("DELETE FROM ats_boards WHERE provider = 'workable'")
    op.execute("DELETE FROM jobs WHERE source = 'workable' AND source_job_id LIKE '%:%'")


def downgrade() -> None:
    op.execute(
        "UPDATE sources SET base_url = 'https://apply.workable.com/api/v1/widget/accounts/{company}', "
        "access_method = 'ats_public_api' WHERE name = 'workable'"
    )
