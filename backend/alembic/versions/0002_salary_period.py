"""add jobs.salary_period

Revision ID: 0002_salary_period
Revises: 0001_initial
Create Date: 2026-11-16
"""
import sqlalchemy as sa
from alembic import op

revision = "0002_salary_period"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("jobs", sa.Column("salary_period", sa.String(10)))


def downgrade() -> None:
    op.drop_column("jobs", "salary_period")
