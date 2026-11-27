"""Agent 4 (Project Trigger Detective): opening ledger, companies, daily snapshots, runs, signals, triggers (new tables only)

Revision ID: 0052_demand_tables
Revises: 0051_vendor_contacts
Create Date: 2026-11-27
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0052_demand_tables"
down_revision = "0051_vendor_contacts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # one unique opening (Agent 2 cluster_key); kept 90 days after it was last seen (jobs themselves go after 4)
    op.create_table(
        "opening_ledger",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("cluster_key", sa.String(300), nullable=False, unique=True),
        sa.Column("company_key", sa.String(200), nullable=False),
        sa.Column("company", sa.Text, nullable=False),
        sa.Column("role_family", sa.String(40), nullable=False),
        sa.Column("first_seen_on", sa.Date, nullable=False),
        sa.Column("last_seen_on", sa.Date, nullable=False),
        sa.Column("posting_count", sa.Integer, nullable=False, server_default="1"),
        sa.Column("positions_explicit", sa.Integer),
        sa.Column("sources", sa.Text),
        sa.Column("offshore_class", sa.String(20)),
        sa.Column("job_ids", postgresql.JSONB),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_opening_ledger_company_family_first", "opening_ledger",
                    ["company_key", "role_family", "first_seen_on"])
    op.create_index("ix_opening_ledger_last_seen_on", "opening_ledger", ["last_seen_on"])

    # one company: where its history starts and its target list match
    op.create_table(
        "demand_companies",
        sa.Column("company_key", sa.String(200), primary_key=True),
        sa.Column("company", sa.Text, nullable=False),
        sa.Column("history_start", sa.Date, nullable=False),
        sa.Column("target_id", sa.Integer, sa.ForeignKey("target_companies.id", ondelete="SET NULL")),
        sa.Column("company_type", sa.String(50)),
        sa.Column("is_staffing", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_demand_companies_target_id", "demand_companies", ["target_id"])

    # day x company x role family (non-zero rows only, 400 days)
    op.create_table(
        "demand_snapshots",
        sa.Column("day", sa.Date, primary_key=True),
        sa.Column("company_key", sa.String(200), primary_key=True),
        sa.Column("role_family", sa.String(40), primary_key=True),
        sa.Column("new_openings", sa.Integer, nullable=False, server_default="0"),
        sa.Column("open_openings", sa.Integer, nullable=False, server_default="0"),
        sa.Column("postings", sa.Integer, nullable=False, server_default="0"),
        sa.Column("eligible", sa.Integer, nullable=False, server_default="0"),
        sa.Column("unconfirmed", sa.Integer, nullable=False, server_default="0"),
        sa.Column("review", sa.Integer, nullable=False, server_default="0"),
        sa.Column("restricted", sa.Integer, nullable=False, server_default="0"),
        sa.Column("coverage_pct", sa.Float),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_demand_snapshots_company_family_day", "demand_snapshots", ["company_key", "role_family", "day"])

    # one row per recorded day: record_openings runs once a day (the hourly fetch calls it, later calls skip)
    op.create_table(
        "demand_runs",
        sa.Column("day", sa.Date, primary_key=True),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("coverage_pct", sa.Float),
        sa.Column("counts", postgresql.JSONB),
    )

    # one observed fact on one day (v1: hiring velocity; filled from PR 2)
    op.create_table(
        "demand_signals",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("signal_type", sa.String(40), nullable=False),
        sa.Column("company_key", sa.String(200), nullable=False),
        sa.Column("role_family", sa.String(40), nullable=False),
        sa.Column("observed_on", sa.Date, nullable=False),
        sa.Column("metrics", postgresql.JSONB),
        sa.Column("evidence", postgresql.JSONB),
        sa.Column("credibility", sa.Float),
        sa.Column("freshness", sa.Float),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("signal_type", "company_key", "role_family", "observed_on", name="uq_demand_signals_key"),
    )
    op.create_index("ix_demand_signals_company_key", "demand_signals", ["company_key"])
    op.create_index("ix_demand_signals_observed_on", "demand_signals", ["observed_on"])

    # one opportunity hypothesis per company x role family (filled from PR 2; status through the API, PR 3)
    op.create_table(
        "demand_triggers",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("company_key", sa.String(200), nullable=False),
        sa.Column("company", sa.Text, nullable=False),
        sa.Column("role_family", sa.String(40), nullable=False),
        sa.Column("target_id", sa.Integer, sa.ForeignKey("target_companies.id", ondelete="SET NULL")),
        sa.Column("demand_kind", sa.String(20), nullable=False, server_default="own"),
        sa.Column("signal_types", postgresql.JSONB),
        sa.Column("status", sa.String(30), nullable=False, server_default="detected"),
        sa.Column("signal_active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("score", sa.Float, nullable=False, server_default="0"),
        sa.Column("h", sa.Float, nullable=False, server_default="0"),
        sa.Column("f", sa.Float, nullable=False, server_default="0"),
        sa.Column("c", sa.Float, nullable=False, server_default="0"),
        sa.Column("p", sa.Float, nullable=False, server_default="0"),
        sa.Column("r", sa.Float, nullable=False, server_default="0"),
        sa.Column("f_provisional", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("metrics", postgresql.JSONB),
        sa.Column("why", sa.Text),
        sa.Column("next_action", sa.Text),
        sa.Column("skills", postgresql.JSONB),
        sa.Column("excluded_reason", sa.Text),
        sa.Column("version", sa.String(20), nullable=False),
        sa.Column("first_detected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_scored_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status_changed_at", sa.DateTime(timezone=True)),
        sa.Column("status_changed_by", sa.Integer, sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.UniqueConstraint("company_key", "role_family", name="uq_demand_triggers_key"),
    )
    op.create_index("ix_demand_triggers_status", "demand_triggers", ["status"])
    op.create_index("ix_demand_triggers_score", "demand_triggers", ["score"])

    # one status change (audit)
    op.create_table(
        "demand_trigger_history",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("trigger_id", sa.Integer, sa.ForeignKey("demand_triggers.id", ondelete="CASCADE"), nullable=False),
        sa.Column("from_status", sa.String(30)),
        sa.Column("to_status", sa.String(30), nullable=False),
        sa.Column("by_user", sa.Integer, sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("note", sa.Text),
    )
    op.create_index("ix_demand_trigger_history_trigger_id", "demand_trigger_history", ["trigger_id"])


def downgrade() -> None:
    op.drop_table("demand_trigger_history")
    op.drop_table("demand_triggers")
    op.drop_table("demand_signals")
    op.drop_table("demand_runs")
    op.drop_table("demand_snapshots")
    op.drop_table("demand_companies")
    op.drop_table("opening_ledger")
