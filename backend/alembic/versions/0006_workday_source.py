"""Workday as a source (company careers sites on myworkdayjobs.com)

Revision ID: 0006_workday_source
Revises: 0005_target_companies
Create Date: 2026-11-17
"""
import sqlalchemy as sa
from alembic import op

revision = "0006_workday_source"
down_revision = "0005_target_companies"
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
        "name": "workday", "display_name": "Workday",
        "base_url": "https://{tenant}.{wdN}.myworkdayjobs.com/wday/cxs/{tenant}/{site}/jobs",
        "access_method": "ats_public_api",
    }])


def downgrade() -> None:
    op.execute("DELETE FROM sources WHERE name = 'workday'")
