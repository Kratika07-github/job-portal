"""jobs.apply_emails: e-mails a job post gives for applying (for the Jobs page "Apply by email" filter)

Adds one nullable column and a small partial index; existing rows stay NULL until
`python -m app.ingest.apply_email backfill` (new fetches fill it themselves).

Revision ID: 0050_jobs_apply_emails
Revises: 0049_job_assessments
Create Date: 2026-11-26
"""
import sqlalchemy as sa
from alembic import op

revision = "0050_jobs_apply_emails"
down_revision = "0049_job_assessments"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("jobs", sa.Column("apply_emails", sa.Text(), nullable=True))
    op.create_index("ix_jobs_has_apply_email", "jobs", ["posted_at"],
                    postgresql_where=sa.text("apply_emails IS NOT NULL"))


def downgrade() -> None:
    op.drop_index("ix_jobs_has_apply_email", table_name="jobs")
    op.drop_column("jobs", "apply_emails")
