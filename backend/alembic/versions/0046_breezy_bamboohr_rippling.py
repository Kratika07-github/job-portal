"""Breezy HR, BambooHR and Rippling as sources (public career-site feeds)

Revision ID: 0046_breezy_bamboohr_rippling
Revises: 0045_source_registry_fields
Create Date: 2026-11-25
"""
import sqlalchemy as sa
from alembic import op

revision = "0046_breezy_bamboohr_rippling"
down_revision = "0045_source_registry_fields"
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
        {"name": "breezy", "display_name": "Breezy HR", "base_url": "https://{company}.breezy.hr/json",
         "access_method": "public_api"},
        {"name": "bamboohr", "display_name": "BambooHR", "base_url": "https://{company}.bamboohr.com/careers/list",
         "access_method": "public_api"},
        {"name": "rippling", "display_name": "Rippling",
         "base_url": "https://api.rippling.com/platform/api/ats/v1/board/{board}/jobs", "access_method": "public_api"},
    ])


def downgrade() -> None:
    op.execute("DELETE FROM sources WHERE name IN ('breezy', 'bamboohr', 'rippling')")
