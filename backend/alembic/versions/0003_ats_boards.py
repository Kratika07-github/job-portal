"""ATS board registry: ats_boards, ats_company_checks, jobs.workplace_type, 3 new sources

Revision ID: 0003_ats_boards
Revises: 0002_salary_period
Create Date: 2026-11-16
"""
import sqlalchemy as sa
from alembic import op

revision = "0003_ats_boards"
down_revision = "0002_salary_period"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("jobs", sa.Column("workplace_type", sa.String(20)))

    op.create_table(
        "ats_boards",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("provider", sa.String(20), nullable=False),
        sa.Column("slug", sa.String(200), nullable=False),
        sa.Column("company_name", sa.Text(), nullable=False),
        sa.Column("board_name", sa.Text()),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("verify_reason", sa.Text()),
        sa.Column("discovered_via", sa.String(50), nullable=False, server_default="our_jobs"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("open_jobs", sa.Integer()),
        sa.Column("discovered_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("last_synced_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("provider", "slug", name="uq_ats_boards_provider_slug"),
    )
    op.create_index("ix_ats_boards_provider", "ats_boards", ["provider"])

    op.create_table(
        "ats_company_checks",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("company_name", sa.Text(), nullable=False, unique=True),
        sa.Column("result", sa.String(20), nullable=False),
        sa.Column("slugs_tried", sa.Text()),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    sources = sa.table(
        "sources",
        sa.column("name", sa.String),
        sa.column("display_name", sa.String),
        sa.column("base_url", sa.String),
        sa.column("access_method", sa.String),
    )
    op.bulk_insert(
        sources,
        [
            {"name": "greenhouse", "display_name": "Greenhouse", "base_url": "https://boards-api.greenhouse.io/v1/boards/{slug}/jobs", "access_method": "ats_public_api"},
            {"name": "lever", "display_name": "Lever", "base_url": "https://api.lever.co/v0/postings/{slug}", "access_method": "ats_public_api"},
            {"name": "ashby", "display_name": "Ashby", "base_url": "https://api.ashbyhq.com/posting-api/job-board/{slug}", "access_method": "ats_public_api"},
        ],
    )


def downgrade() -> None:
    op.execute("DELETE FROM sources WHERE name IN ('greenhouse', 'lever', 'ashby')")
    op.drop_table("ats_company_checks")
    op.drop_index("ix_ats_boards_provider", table_name="ats_boards")
    op.drop_table("ats_boards")
    op.drop_column("jobs", "workplace_type")
