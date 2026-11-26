"""vendor_contacts: people at vendor / target companies (Ziventra's contact sheet) for "Contact vendor"

New table only. Filled from the laptop with `python -m app.targets.contacts import <file.xlsx>`; the sheet itself is
never committed.

Revision ID: 0051_vendor_contacts
Revises: 0050_jobs_apply_emails
Create Date: 2026-11-26
"""
import sqlalchemy as sa
from alembic import op

revision = "0051_vendor_contacts"
down_revision = "0050_jobs_apply_emails"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "vendor_contacts",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("contact_key", sa.String(300), nullable=False, unique=True),
        sa.Column("vendor", sa.Text, nullable=False),
        sa.Column("vendor_key", sa.String(200), nullable=False),
        sa.Column("target_id", sa.Integer, sa.ForeignKey("target_companies.id", ondelete="SET NULL")),
        sa.Column("name", sa.Text),
        sa.Column("title", sa.Text),
        sa.Column("role", sa.String(60)),
        sa.Column("tech", sa.String(100)),
        sa.Column("location", sa.Text),
        sa.Column("priority", sa.String(5)),
        sa.Column("work_email", sa.String(254)),
        sa.Column("personal_email", sa.String(254)),
        sa.Column("phone", sa.String(60)),
        sa.Column("company_phone", sa.String(60)),
        sa.Column("linkedin_url", sa.Text),
        sa.Column("source_file", sa.Text),
        sa.Column("imported_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_vendor_contacts_vendor_key", "vendor_contacts", ["vendor_key"])
    op.create_index("ix_vendor_contacts_target_id", "vendor_contacts", ["target_id"])


def downgrade() -> None:
    op.drop_table("vendor_contacts")
