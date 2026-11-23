"""users.is_admin and users.last_seen_at (admin Users page)

Revision ID: 0032_user_admin
Revises: 0031_gem_source
Create Date: 2026-11-23
"""
import sqlalchemy as sa
from alembic import op

revision = "0032_user_admin"
down_revision = "0031_gem_source"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("is_admin", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("users", sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "last_seen_at")
    op.drop_column("users", "is_admin")
