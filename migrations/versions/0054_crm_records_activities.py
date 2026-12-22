"""CRM skeleton and generic records (docs/decisions/0039 §2, §2.1, §2.2 and 0041 §2, wave V2).

- CRM masters (TableSpec: code unique per company on code_ci): crm_teams (+ crm_teams_members), crm_stages,
  crm_tags, crm_lost_reasons, utm_sources, utm_mediums, utm_campaigns.
- crm_leads (lead and opportunity in one table, branch_id nullable with the composite FK to branches, iNo unique per
  company, iWonOrder: won once) and crm_leads_tags.
- Generic records: activity_types (TableSpec), record_messages and record_message_changes (the chatter, tracking),
  activities (due date, remind_at / reminded_at, done / cancelled history; branch_id nullable, composite FK).
- Row-level security on every new table with a company_id, the same SQL as enable_rls() of 0050 (the child tables
  crm_teams_members, crm_leads_tags and record_message_changes go through their parent, as 0038 §2 says).

- The USER role of each account gets the new permissions (crm.*): it holds everything a plain user may do (as 0042
  did for its screen); the administrators need no rows.

The downgrade drops the tables (their policies go with them) and those permissions.

Revision ID: 0054
Revises: 0053
Create Date: 2026-12-22
"""

import importlib.util
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision = "0054"
down_revision = "0053"
branch_labels = None
depends_on = None

RLS_TABLES = (
    "activity_types",
    "crm_teams",
    "crm_stages",
    "crm_tags",
    "crm_lost_reasons",
    "utm_sources",
    "utm_mediums",
    "utm_campaigns",
    "crm_leads",
    "record_messages",
    "activities",
)


# the permissions of the CRM screens at this revision (powererp/core/permissions.py: crm.pipeline, crm.activities,
# crm.teams, crm.setup), written out: a migration does not follow the code
CRM_PERMISSIONS = (
    *(f"crm.pipeline:{a}" for a in ("view", "create", "edit", "delete", "convert", "close")),
    *(f"crm.{s}:{a}" for s in ("activities", "teams", "setup") for a in ("view", "create", "edit", "delete")),
)


def _enable_rls(table: str) -> None:
    """enable_rls() of migration 0050 (the module name starts with a digit: loaded from its file)."""
    spec = importlib.util.spec_from_file_location("_rls_0050", Path(__file__).with_name("0050_row_level_security.py"))
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.enable_rls(table)


def upgrade():
    op.create_table(
        "activity_types",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("code", sa.Text(), server_default="", nullable=False),
        sa.Column("desc_fr", sa.Text(), server_default="", nullable=False),
        sa.Column("desc_en", sa.Text(), server_default="", nullable=False),
        sa.Column("category", sa.String(length=30), server_default="todo", nullable=False),
        sa.Column("delay_days", sa.Integer(), server_default="0", nullable=False),
        sa.Column("delay_from", sa.String(length=30), server_default="today", nullable=False),
        sa.Column("next_type", sa.Text(), server_default="", nullable=False),
        sa.Column("default_user", sa.Text(), server_default="", nullable=False),
        sa.Column("icon", sa.Text(), server_default="", nullable=False),
        sa.Column("active", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("code_ci", sa.Text(), sa.Computed("lower(code)", persisted=True), nullable=True),
        sa.CheckConstraint(
            "category IN ('todo', 'call', 'meeting', 'email', 'deadline', 'upload')", name="ck_activity_types_category"
        ),
        sa.CheckConstraint("delay_from IN ('today', 'previous_deadline')", name="ck_activity_types_delay_from"),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        comment="business key: lower(code)",
    )
    op.create_index(op.f("ix_activity_types_company_id"), "activity_types", ["company_id"], unique=False)
    op.create_index("uq_activity_types_key", "activity_types", ["company_id", "code_ci"], unique=True)
    op.create_table(
        "crm_lost_reasons",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("code", sa.Text(), server_default="", nullable=False),
        sa.Column("desc_fr", sa.Text(), server_default="", nullable=False),
        sa.Column("desc_en", sa.Text(), server_default="", nullable=False),
        sa.Column("active", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("code_ci", sa.Text(), sa.Computed("lower(code)", persisted=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        comment="business key: lower(code)",
    )
    op.create_index(op.f("ix_crm_lost_reasons_company_id"), "crm_lost_reasons", ["company_id"], unique=False)
    op.create_index("uq_crm_lost_reasons_key", "crm_lost_reasons", ["company_id", "code_ci"], unique=True)
    op.create_table(
        "crm_stages",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("code", sa.Text(), server_default="", nullable=False),
        sa.Column("desc_fr", sa.Text(), server_default="", nullable=False),
        sa.Column("desc_en", sa.Text(), server_default="", nullable=False),
        sa.Column("team", sa.Text(), server_default="", nullable=False),
        sa.Column("seq", sa.Integer(), server_default="0", nullable=False),
        sa.Column("won", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("fold", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("requirements", sa.Text(), server_default="", nullable=False),
        sa.Column("default_probability", sa.Numeric(), nullable=True),
        sa.Column("active", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("code_ci", sa.Text(), sa.Computed("lower(code)", persisted=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        comment="business key: lower(code)",
    )
    op.create_index(op.f("ix_crm_stages_company_id"), "crm_stages", ["company_id"], unique=False)
    op.create_index("uq_crm_stages_key", "crm_stages", ["company_id", "code_ci"], unique=True)
    op.create_table(
        "crm_tags",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("code", sa.Text(), server_default="", nullable=False),
        sa.Column("desc_fr", sa.Text(), server_default="", nullable=False),
        sa.Column("desc_en", sa.Text(), server_default="", nullable=False),
        sa.Column("color", sa.Integer(), server_default="0", nullable=False),
        sa.Column("active", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("code_ci", sa.Text(), sa.Computed("lower(code)", persisted=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        comment="business key: lower(code)",
    )
    op.create_index(op.f("ix_crm_tags_company_id"), "crm_tags", ["company_id"], unique=False)
    op.create_index("uq_crm_tags_key", "crm_tags", ["company_id", "code_ci"], unique=True)
    op.create_table(
        "crm_teams",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("code", sa.Text(), server_default="", nullable=False),
        sa.Column("desc_fr", sa.Text(), server_default="", nullable=False),
        sa.Column("desc_en", sa.Text(), server_default="", nullable=False),
        sa.Column("leader", sa.Text(), server_default="", nullable=False),
        sa.Column("seq", sa.Integer(), server_default="0", nullable=False),
        sa.Column("use_leads", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("alias", sa.Text(), server_default="", nullable=False),
        sa.Column("assign_enabled", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("monthly_target", sa.Numeric(), nullable=True),
        sa.Column("active", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("code_ci", sa.Text(), sa.Computed("lower(code)", persisted=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        comment="business key: lower(code)",
    )
    op.create_index(op.f("ix_crm_teams_company_id"), "crm_teams", ["company_id"], unique=False)
    op.create_index("uq_crm_teams_key", "crm_teams", ["company_id", "code_ci"], unique=True)
    op.create_table(
        "record_messages",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("res_model", sa.String(length=40), nullable=False),
        sa.Column("res_id", sa.BigInteger(), nullable=False),
        sa.Column("kind", sa.String(length=20), server_default="note", nullable=False),
        sa.Column("subject", sa.Text(), server_default="", nullable=False),
        sa.Column("body_html", sa.Text(), server_default="", nullable=False),
        sa.Column("author_user", sa.Text(), server_default="", nullable=False),
        sa.Column("author_email", sa.Text(), server_default="", nullable=False),
        sa.Column("author_name", sa.Text(), server_default="", nullable=False),
        sa.Column("message_id", sa.String(length=250), server_default="", nullable=False),
        sa.Column("in_reply_to", sa.String(length=250), server_default="", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "kind IN ('note', 'comment', 'email_out', 'email_in', 'tracking', 'activity_done', 'system')",
            name="ck_record_messages_kind",
        ),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_record_messages_record",
        "record_messages",
        ["company_id", "res_model", "res_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "uq_record_messages_message_id",
        "record_messages",
        ["company_id", "message_id"],
        unique=True,
        postgresql_where=sa.text("message_id <> ''"),
    )
    op.create_table(
        "utm_campaigns",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("code", sa.Text(), server_default="", nullable=False),
        sa.Column("desc_fr", sa.Text(), server_default="", nullable=False),
        sa.Column("desc_en", sa.Text(), server_default="", nullable=False),
        sa.Column("active", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("code_ci", sa.Text(), sa.Computed("lower(code)", persisted=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        comment="business key: lower(code)",
    )
    op.create_index(op.f("ix_utm_campaigns_company_id"), "utm_campaigns", ["company_id"], unique=False)
    op.create_index("uq_utm_campaigns_key", "utm_campaigns", ["company_id", "code_ci"], unique=True)
    op.create_table(
        "utm_mediums",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("code", sa.Text(), server_default="", nullable=False),
        sa.Column("desc_fr", sa.Text(), server_default="", nullable=False),
        sa.Column("desc_en", sa.Text(), server_default="", nullable=False),
        sa.Column("active", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("code_ci", sa.Text(), sa.Computed("lower(code)", persisted=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        comment="business key: lower(code)",
    )
    op.create_index(op.f("ix_utm_mediums_company_id"), "utm_mediums", ["company_id"], unique=False)
    op.create_index("uq_utm_mediums_key", "utm_mediums", ["company_id", "code_ci"], unique=True)
    op.create_table(
        "utm_sources",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("code", sa.Text(), server_default="", nullable=False),
        sa.Column("desc_fr", sa.Text(), server_default="", nullable=False),
        sa.Column("desc_en", sa.Text(), server_default="", nullable=False),
        sa.Column("active", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("code_ci", sa.Text(), sa.Computed("lower(code)", persisted=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        comment="business key: lower(code)",
    )
    op.create_index(op.f("ix_utm_sources_company_id"), "utm_sources", ["company_id"], unique=False)
    op.create_index("uq_utm_sources_key", "utm_sources", ["company_id", "code_ci"], unique=True)
    op.create_table(
        "activities",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("branch_id", sa.BigInteger(), nullable=True),
        sa.Column("res_model", sa.String(length=40), nullable=False),
        sa.Column("res_id", sa.BigInteger(), nullable=False),
        sa.Column("type_code", sa.Text(), server_default="", nullable=False),
        sa.Column("summary", sa.Text(), server_default="", nullable=False),
        sa.Column("note_html", sa.Text(), server_default="", nullable=False),
        sa.Column("assigned_user", sa.Text(), server_default="", nullable=False),
        sa.Column("deadline", sa.Date(), nullable=False),
        sa.Column("remind_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reminded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("all_day", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("location", sa.Text(), server_default="", nullable=False),
        sa.Column("status", sa.String(length=12), server_default="open", nullable=False),
        sa.Column("done_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("done_by", sa.Text(), server_default="", nullable=False),
        sa.Column("feedback", sa.Text(), server_default="", nullable=False),
        sa.Column("created_by", sa.Text(), server_default="", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("status IN ('open', 'done', 'cancelled')", name="ck_activities_status"),
        sa.ForeignKeyConstraint(
            ["company_id", "branch_id"], ["branches.company_id", "branches.id"], name="fk_activities_branch"
        ),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_activities_assigned",
        "activities",
        ["company_id", "assigned_user", "deadline"],
        unique=False,
        postgresql_where=sa.text("status = 'open'"),
    )
    op.create_index(
        "ix_activities_calendar",
        "activities",
        ["company_id", "starts_at"],
        unique=False,
        postgresql_where=sa.text("starts_at IS NOT NULL"),
    )
    op.create_index(
        "ix_activities_done",
        "activities",
        ["company_id", "done_at"],
        unique=False,
        postgresql_where=sa.text("status = 'done'"),
    )
    op.create_index("ix_activities_record", "activities", ["company_id", "res_model", "res_id"], unique=False)
    op.create_index(
        "ix_activities_remind",
        "activities",
        ["company_id", "remind_at"],
        unique=False,
        postgresql_where=sa.text("status = 'open' AND remind_at IS NOT NULL AND reminded_at IS NULL"),
    )
    op.create_table(
        "crm_leads",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("branch_id", sa.BigInteger(), nullable=True),
        sa.Column("no", sa.Integer(), nullable=False),
        sa.Column("type", sa.String(length=20), server_default="lead", nullable=False),
        sa.Column("name", sa.Text(), server_default="", nullable=False),
        sa.Column("status", sa.String(length=20), server_default="open", nullable=False),
        sa.Column("active", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("team", sa.Text(), server_default="", nullable=False),
        sa.Column("stage", sa.Text(), server_default="", nullable=False),
        sa.Column("salesperson", sa.Text(), server_default="", nullable=False),
        sa.Column("priority", sa.String(length=20), server_default="0", nullable=False),
        sa.Column("color", sa.Integer(), server_default="0", nullable=False),
        sa.Column("customer", sa.Text(), server_default="", nullable=False),
        sa.Column("contact_uid", sa.Text(), server_default="", nullable=False),
        sa.Column("partner_name", sa.Text(), server_default="", nullable=False),
        sa.Column("contact_name", sa.Text(), server_default="", nullable=False),
        sa.Column("title", sa.Text(), server_default="", nullable=False),
        sa.Column("email", sa.Text(), server_default="", nullable=False),
        sa.Column("phone", sa.Text(), server_default="", nullable=False),
        sa.Column("mobile", sa.Text(), server_default="", nullable=False),
        sa.Column("website", sa.Text(), server_default="", nullable=False),
        sa.Column("address1", sa.Text(), server_default="", nullable=False),
        sa.Column("address2", sa.Text(), server_default="", nullable=False),
        sa.Column("city", sa.Text(), server_default="", nullable=False),
        sa.Column("province", sa.Text(), server_default="", nullable=False),
        sa.Column("zip_code", sa.Text(), server_default="", nullable=False),
        sa.Column("country", sa.Text(), server_default="", nullable=False),
        sa.Column("lang", sa.Text(), server_default="", nullable=False),
        sa.Column("function", sa.Text(), server_default="", nullable=False),
        sa.Column("consent", sa.String(length=20), server_default="none", nullable=False),
        sa.Column("consent_date", sa.Date(), nullable=True),
        sa.Column("opt_out", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("expected_revenue", sa.Numeric(), nullable=True),
        sa.Column("currency", sa.Text(), server_default="", nullable=False),
        sa.Column("recurring_revenue", sa.Numeric(), nullable=True),
        sa.Column("recurring_plan", sa.String(length=20), server_default="", nullable=False),
        sa.Column("probability", sa.Numeric(), nullable=True),
        sa.Column("auto_probability", sa.Numeric(), nullable=True),
        sa.Column("probability_manual", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("source", sa.Text(), server_default="", nullable=False),
        sa.Column("medium", sa.Text(), server_default="", nullable=False),
        sa.Column("campaign", sa.Text(), server_default="", nullable=False),
        sa.Column("referrer", sa.Text(), server_default="", nullable=False),
        sa.Column("expected_close", sa.Date(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("created_by", sa.Text(), server_default="", nullable=False),
        sa.Column("converted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("assigned_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("stage_changed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_activity_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_by", sa.Text(), server_default="", nullable=False),
        sa.Column("lost_reason", sa.Text(), server_default="", nullable=False),
        sa.Column("close_note", sa.Text(), server_default="", nullable=False),
        sa.Column("email_norm", sa.Text(), server_default="", nullable=False),
        sa.Column("phone_norm", sa.Text(), server_default="", nullable=False),
        sa.Column("merged_into", sa.Integer(), server_default="0", nullable=False),
        sa.Column("won_order", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("notes", sa.Text(), server_default="", nullable=False),
        sa.CheckConstraint("consent IN ('none', 'implied', 'express')", name="ck_crm_leads_consent"),
        sa.CheckConstraint("priority IN ('0', '1', '2', '3')", name="ck_crm_leads_priority"),
        sa.CheckConstraint("recurring_plan IN ('', 'monthly', 'yearly')", name="ck_crm_leads_recurring_plan"),
        sa.CheckConstraint("status IN ('open', 'won', 'lost')", name="ck_crm_leads_status"),
        sa.CheckConstraint("type IN ('lead', 'opportunity')", name="ck_crm_leads_type"),
        sa.ForeignKeyConstraint(
            ["company_id", "branch_id"], ["branches.company_id", "branches.id"], name="fk_crm_leads_branch"
        ),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_crm_leads_board",
        "crm_leads",
        ["company_id", "team", "stage"],
        unique=False,
        postgresql_where=sa.text("status = 'open' AND active"),
    )
    op.create_index("ix_crm_leads_branch", "crm_leads", ["company_id", "branch_id"], unique=False)
    op.create_index(
        "ix_crm_leads_close",
        "crm_leads",
        ["company_id", "expected_close"],
        unique=False,
        postgresql_where=sa.text("status = 'open' AND active"),
    )
    op.create_index(
        "ix_crm_leads_closed",
        "crm_leads",
        ["company_id", "closed_at"],
        unique=False,
        postgresql_where=sa.text("status <> 'open'"),
    )
    op.create_index(
        "ix_crm_leads_customer",
        "crm_leads",
        ["company_id", "customer"],
        unique=False,
        postgresql_where=sa.text("customer <> ''"),
    )
    op.create_index(
        "ix_crm_leads_email",
        "crm_leads",
        ["company_id", "email_norm"],
        unique=False,
        postgresql_where=sa.text("email_norm <> ''"),
    )
    op.create_index(
        "ix_crm_leads_phone",
        "crm_leads",
        ["company_id", "phone_norm"],
        unique=False,
        postgresql_where=sa.text("phone_norm <> ''"),
    )
    op.create_index("ix_crm_leads_salesperson", "crm_leads", ["company_id", "salesperson", "status"], unique=False)
    op.create_index("uq_crm_leads_no", "crm_leads", ["company_id", "no"], unique=True)
    op.create_table(
        "crm_teams_members",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("parent_id", sa.BigInteger(), nullable=False),
        sa.Column("line_no", sa.Integer(), nullable=False),
        sa.Column("user", sa.Text(), server_default="", nullable=False),
        sa.Column("capacity", sa.Integer(), server_default="0", nullable=False),
        sa.Column("paused", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("active", sa.Boolean(), server_default="false", nullable=False),
        sa.ForeignKeyConstraint(["parent_id"], ["crm_teams.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_crm_teams_members_parent_id"), "crm_teams_members", ["parent_id"], unique=False)
    op.create_table(
        "record_message_changes",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("message_id", sa.BigInteger(), nullable=False),
        sa.Column("field", sa.String(length=60), nullable=False),
        sa.Column("label_key", sa.Text(), server_default="", nullable=False),
        sa.Column("old_value", sa.Text(), server_default="", nullable=False),
        sa.Column("new_value", sa.Text(), server_default="", nullable=False),
        sa.ForeignKeyConstraint(["message_id"], ["record_messages.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_record_message_changes_message_id"), "record_message_changes", ["message_id"], unique=False
    )
    op.create_table(
        "crm_leads_tags",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("parent_id", sa.BigInteger(), nullable=False),
        sa.Column("line_no", sa.Integer(), nullable=False),
        sa.Column("tag", sa.Text(), server_default="", nullable=False),
        sa.ForeignKeyConstraint(["parent_id"], ["crm_leads.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_crm_leads_tags_parent_id"), "crm_leads_tags", ["parent_id"], unique=False)

    for table in RLS_TABLES:
        _enable_rls(table)
    for permission in CRM_PERMISSIONS:
        op.execute(
            sa.text(
                "INSERT INTO role_permissions (role_id, permission) SELECT id, :p FROM roles WHERE code = 'USER' "
                "ON CONFLICT DO NOTHING"
            ).bindparams(p=permission)
        )


def downgrade():
    op.execute(sa.text("DELETE FROM role_permissions WHERE permission LIKE 'crm.%'"))
    op.drop_index(op.f("ix_crm_leads_tags_parent_id"), table_name="crm_leads_tags")
    op.drop_table("crm_leads_tags")
    op.drop_index(op.f("ix_record_message_changes_message_id"), table_name="record_message_changes")
    op.drop_table("record_message_changes")
    op.drop_index(op.f("ix_crm_teams_members_parent_id"), table_name="crm_teams_members")
    op.drop_table("crm_teams_members")
    op.drop_index("uq_crm_leads_no", table_name="crm_leads")
    op.drop_index("ix_crm_leads_salesperson", table_name="crm_leads")
    op.drop_index("ix_crm_leads_phone", table_name="crm_leads", postgresql_where=sa.text("phone_norm <> ''"))
    op.drop_index("ix_crm_leads_email", table_name="crm_leads", postgresql_where=sa.text("email_norm <> ''"))
    op.drop_index("ix_crm_leads_customer", table_name="crm_leads", postgresql_where=sa.text("customer <> ''"))
    op.drop_index("ix_crm_leads_closed", table_name="crm_leads", postgresql_where=sa.text("status <> 'open'"))
    op.drop_index("ix_crm_leads_close", table_name="crm_leads", postgresql_where=sa.text("status = 'open' AND active"))
    op.drop_index("ix_crm_leads_branch", table_name="crm_leads")
    op.drop_index("ix_crm_leads_board", table_name="crm_leads", postgresql_where=sa.text("status = 'open' AND active"))
    op.drop_table("crm_leads")
    op.drop_index(
        "ix_activities_remind",
        table_name="activities",
        postgresql_where=sa.text("status = 'open' AND remind_at IS NOT NULL AND reminded_at IS NULL"),
    )
    op.drop_index("ix_activities_record", table_name="activities")
    op.drop_index("ix_activities_done", table_name="activities", postgresql_where=sa.text("status = 'done'"))
    op.drop_index("ix_activities_calendar", table_name="activities", postgresql_where=sa.text("starts_at IS NOT NULL"))
    op.drop_index("ix_activities_assigned", table_name="activities", postgresql_where=sa.text("status = 'open'"))
    op.drop_table("activities")
    op.drop_index("uq_utm_sources_key", table_name="utm_sources")
    op.drop_index(op.f("ix_utm_sources_company_id"), table_name="utm_sources")
    op.drop_table("utm_sources")
    op.drop_index("uq_utm_mediums_key", table_name="utm_mediums")
    op.drop_index(op.f("ix_utm_mediums_company_id"), table_name="utm_mediums")
    op.drop_table("utm_mediums")
    op.drop_index("uq_utm_campaigns_key", table_name="utm_campaigns")
    op.drop_index(op.f("ix_utm_campaigns_company_id"), table_name="utm_campaigns")
    op.drop_table("utm_campaigns")
    op.drop_index(
        "uq_record_messages_message_id", table_name="record_messages", postgresql_where=sa.text("message_id <> ''")
    )
    op.drop_index("ix_record_messages_record", table_name="record_messages")
    op.drop_table("record_messages")
    op.drop_index("uq_crm_teams_key", table_name="crm_teams")
    op.drop_index(op.f("ix_crm_teams_company_id"), table_name="crm_teams")
    op.drop_table("crm_teams")
    op.drop_index("uq_crm_tags_key", table_name="crm_tags")
    op.drop_index(op.f("ix_crm_tags_company_id"), table_name="crm_tags")
    op.drop_table("crm_tags")
    op.drop_index("uq_crm_stages_key", table_name="crm_stages")
    op.drop_index(op.f("ix_crm_stages_company_id"), table_name="crm_stages")
    op.drop_table("crm_stages")
    op.drop_index("uq_crm_lost_reasons_key", table_name="crm_lost_reasons")
    op.drop_index(op.f("ix_crm_lost_reasons_company_id"), table_name="crm_lost_reasons")
    op.drop_table("crm_lost_reasons")
    op.drop_index("uq_activity_types_key", table_name="activity_types")
    op.drop_index(op.f("ix_activity_types_company_id"), table_name="activity_types")
    op.drop_table("activity_types")
