"""SAP SuccessFactors careers sites as a source

Revision ID: 0017_successfactors_source
Revises: 0016_phenom_source
Create Date: 2026-11-19
"""
import sqlalchemy as sa
from alembic import op

revision = "0017_successfactors_source"
down_revision = "0016_phenom_source"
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
        "name": "successfactors", "display_name": "SuccessFactors",
        "base_url": "https://{host}/search/",
        "access_method": "ats_public_api",
    }])


def downgrade() -> None:
    op.execute("DELETE FROM sources WHERE name = 'successfactors'")
