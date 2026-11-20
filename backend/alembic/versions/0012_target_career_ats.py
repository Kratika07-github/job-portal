"""Job system detected on each target company's careers pages

Revision ID: 0012_target_career_ats
Revises: 0011_weworkremotely
Create Date: 2026-11-19
"""
import sqlalchemy as sa
from alembic import op

revision = "0012_target_career_ats"
down_revision = "0011_weworkremotely"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("target_companies", sa.Column("career_ats", sa.String(30)))
    op.add_column("target_companies", sa.Column("career_ats_ref", sa.Text()))
    op.add_column("target_companies", sa.Column("career_page", sa.Text()))
    op.add_column("target_companies", sa.Column("career_checked_at", sa.DateTime(timezone=True)))


def downgrade() -> None:
    for col in ("career_checked_at", "career_page", "career_ats_ref", "career_ats"):
        op.drop_column("target_companies", col)
