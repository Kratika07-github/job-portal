"""Target companies (Ziventra target lists) and their matched ATS / job counts

Revision ID: 0005_target_companies
Revises: 0004_ats_seed_lists
Create Date: 2026-11-17
"""
import sqlalchemy as sa
from alembic import op

revision = "0005_target_companies"
down_revision = "0004_ats_seed_lists"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "target_companies",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name_key", sa.String(200), nullable=False, unique=True),
        sa.Column("ext_id", sa.String(50)),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("company_type", sa.String(50)),
        sa.Column("industry", sa.String(100)),
        sa.Column("priority", sa.String(5)),
        sa.Column("website", sa.Text()),
        sa.Column("career_url", sa.Text()),
        sa.Column("tech_domains", sa.Text()),
        sa.Column("groups", sa.Text()),
        sa.Column("expertise", sa.Text()),
        sa.Column("lists", sa.Text()),
        sa.Column("ats_provider", sa.String(20)),
        sa.Column("ats_slug", sa.String(200)),
        sa.Column("board_company", sa.Text()),
        sa.Column("ats_match", sa.String(20), nullable=False, server_default="none"),
        sa.Column("ats_note", sa.Text()),
        sa.Column("jobs_total", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("jobs_7d", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("jobs_2d", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_posted_at", sa.DateTime(timezone=True)),
        sa.Column("top_titles", sa.Text()),
        sa.Column("job_sources", sa.Text()),
        sa.Column("matched_at", sa.DateTime(timezone=True)),
        sa.Column("discover_checked_at", sa.DateTime(timezone=True)),
    )


def downgrade() -> None:
    op.drop_table("target_companies")
