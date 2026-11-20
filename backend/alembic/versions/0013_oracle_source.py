"""Oracle Recruiting Cloud careers sites as a source

Revision ID: 0013_oracle_source
Revises: 0012_target_career_ats
Create Date: 2026-11-19
"""
import sqlalchemy as sa
from alembic import op

revision = "0013_oracle_source"
down_revision = "0012_target_career_ats"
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
        "name": "oracle", "display_name": "Oracle Recruiting Cloud",
        "base_url": "https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitions",
        "access_method": "ats_public_api",
    }])


def downgrade() -> None:
    op.execute("DELETE FROM sources WHERE name = 'oracle'")
