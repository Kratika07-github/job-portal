"""HealthCare Support job list as a source

Revision ID: 0027_healthcaresupport_source
Revises: 0026_cybercoders_source
Create Date: 2026-11-23
"""
import sqlalchemy as sa
from alembic import op

revision = "0027_healthcaresupport_source"
down_revision = "0026_cybercoders_source"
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
        "name": "healthcaresupport", "display_name": "HealthCare Support",
        "base_url": "https://www.healthcaresupport.com/jobs",
        "access_method": "careers_page",
    }])


def downgrade() -> None:
    op.execute("DELETE FROM sources WHERE name = 'healthcaresupport'")
