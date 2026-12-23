"""CRM assignment, scoring and web-to-lead (docs/decisions/0039 §2.4, §2.7, §2.8 and 0041 §2, wave W2, task C).

- crm_leads (+): score (0-100, the scoring rules of the company; 0 for the leads that exist).
- crm_settings: one row per company (assignment and scoring rules as JSONB, the web form: public token, team,
  consent texts, rate per hour, when the owner was last told the form refused a lead).
- crm_assign_cursors: the round robin of each team (locked while a lead is assigned).
- crm_web_submissions: what the public form received (idempotency key, hashed address, outcome), for the retries and
  the rate limits; kept 30 days by the service.
Row-level security on the three new tables, the same SQL as enable_rls() of 0050. No permission rows: the routes
use the existing crm.setup / crm.pipeline permissions (their feature is crm.advanced).

Downgrade: the tables (their policies go with them) and the column go.

Revision ID: 0061
Revises: 0060
Create Date: 2026-12-22
"""

import importlib.util
from pathlib import Path

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0061"
down_revision = "0060"
branch_labels = None
depends_on = None

RLS_TABLES = ("crm_settings", "crm_assign_cursors", "crm_web_submissions")


def _enable_rls(table: str) -> None:
    """enable_rls() of migration 0050 (the module name starts with a digit: loaded from its file)."""
    spec = importlib.util.spec_from_file_location("_rls_0050", Path(__file__).with_name("0050_row_level_security.py"))
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.enable_rls(table)


def upgrade():
    op.add_column("crm_leads", sa.Column("score", sa.Integer(), server_default="0", nullable=False))
    op.create_table(
        "crm_settings",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("assignment", JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("scoring", JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("web_enabled", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("web_token", sa.String(80), server_default="", nullable=False),
        sa.Column("web_team", sa.Text(), server_default="", nullable=False),
        sa.Column("web_consent_fr", sa.Text(), server_default="", nullable=False),
        sa.Column("web_consent_en", sa.Text(), server_default="", nullable=False),
        sa.Column("web_rate_per_hour", sa.Integer(), server_default="30", nullable=False),
        sa.Column("web_refused_notified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_by", sa.Text(), server_default="", nullable=False),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("uq_crm_settings_company", "crm_settings", ["company_id"], unique=True)
    op.create_index(
        "uq_crm_settings_web_token",
        "crm_settings",
        ["web_token"],
        unique=True,
        postgresql_where=sa.text("web_token <> ''"),
    )
    op.create_table(
        "crm_assign_cursors",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("team_ci", sa.String(40), nullable=False),
        sa.Column("last_user", sa.Text(), server_default="", nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("uq_crm_assign_cursors_team", "crm_assign_cursors", ["company_id", "team_ci"], unique=True)
    op.create_table(
        "crm_web_submissions",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("idem_key", sa.String(100), nullable=False),
        sa.Column("ip_hash", sa.String(64), server_default="", nullable=False),
        sa.Column("outcome", sa.String(20), nullable=False),
        sa.Column("lead_id", sa.BigInteger(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("outcome IN ('created', 'refused', 'spam')", name="ck_crm_web_submissions_outcome"),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"]),
        sa.ForeignKeyConstraint(["lead_id"], ["crm_leads.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_crm_web_submissions_key",
        "crm_web_submissions",
        ["company_id", "idem_key"],
        unique=True,
        postgresql_where=sa.text("outcome = 'created'"),
    )
    op.create_index("ix_crm_web_submissions_recent", "crm_web_submissions", ["company_id", "created_at"])
    for table in RLS_TABLES:
        _enable_rls(table)


def downgrade():
    op.drop_index("ix_crm_web_submissions_recent", table_name="crm_web_submissions")
    op.drop_index(
        "uq_crm_web_submissions_key", table_name="crm_web_submissions", postgresql_where=sa.text("outcome = 'created'")
    )
    op.drop_table("crm_web_submissions")
    op.drop_index("uq_crm_assign_cursors_team", table_name="crm_assign_cursors")
    op.drop_table("crm_assign_cursors")
    op.drop_index("uq_crm_settings_web_token", table_name="crm_settings", postgresql_where=sa.text("web_token <> ''"))
    op.drop_index("uq_crm_settings_company", table_name="crm_settings")
    op.drop_table("crm_settings")
    op.drop_column("crm_leads", "score")
