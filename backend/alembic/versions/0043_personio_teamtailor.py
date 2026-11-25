"""Personio and Teamtailor as sources (public career-site feeds)

Revision ID: 0043_personio_teamtailor
Revises: 0042_hnhiring_source
Create Date: 2026-11-25
"""
import sqlalchemy as sa
from alembic import op

revision = "0043_personio_teamtailor"
down_revision = "0043_password_resets"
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
        {"name": "personio", "display_name": "Personio", "base_url": "https://{company}.jobs.personio.de/xml",
         "access_method": "public_xml"},
        {"name": "teamtailor", "display_name": "Teamtailor", "base_url": "https://{career site}/jobs.rss",
         "access_method": "public_rss"},
    ])


def downgrade() -> None:
    op.execute("DELETE FROM sources WHERE name IN ('personio', 'teamtailor')")
