"""Quotes 09A (docs/decisions/0041 §4, wave W3 task A): quotes with revisions, lines, line taxes, events and links,
the sales settings (discount approval, validity), and the generic record attachments (0039 §2.1: the stored PDF of a
sent revision and the evidence of a manual acceptance).

- sales_settings: one row per company (discount approval on / off and threshold, default 15 %; validity in days).
- record_attachments: a file of any record (res_model, res_id): name, type, size, sha-256, bytes.
- sales_quotes (branch_id NOT NULL), sales_quote_revisions (one accepted per quote), sales_quote_lines,
  sales_quote_line_taxes, sales_quote_events (evidence: the application role may insert and delete them with their
  quote, never update them), sales_quote_links (sha-256 of the token only).
Row-level security on every new table (enable_rls() of migration 0050). No permission rows: the roles get the
sales.quotes actions from the roles screen or the presets (administrators have them all).

Downgrade: the tables go (their policies with them).

Revision ID: 0065
Revises: 0064
Create Date: 2026-12-23
"""

import importlib.util
from pathlib import Path

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text
from sqlalchemy.dialects import postgresql

revision = "0065"
down_revision = "0064"
branch_labels = None
depends_on = None

# the actions of the screen sales.quotes (powererp/core/permissions.py)
QUOTE_PERMISSIONS = tuple(
    f"sales.quotes:{a}" for a in ("view", "create", "edit", "delete", "send", "accept", "approve", "reprice", "print")
)
RLS_TABLES = (
    "sales_settings",
    "record_attachments",
    "sales_quotes",
    "sales_quote_revisions",
    "sales_quote_lines",
    "sales_quote_line_taxes",
    "sales_quote_events",
    "sales_quote_links",
)
APP_ROLE = "powererp_app"


def _enable_rls(table: str) -> None:
    """enable_rls() of migration 0050 (the module name starts with a digit: loaded from its file)."""
    spec = importlib.util.spec_from_file_location("_rls_0050", Path(__file__).with_name("0050_row_level_security.py"))
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.enable_rls(table)


def _role_exists() -> bool:
    return bool(op.get_bind().execute(text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": APP_ROLE}).first())


def upgrade():
    op.create_table(
        "sales_settings",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("discount_approval", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("discount_approval_pct", sa.Numeric(precision=7, scale=4), server_default="15", nullable=False),
        sa.Column("quote_validity_days", sa.Integer(), server_default="30", nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_by", sa.Text(), server_default="", nullable=False),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("uq_sales_settings_company", "sales_settings", ["company_id"], unique=True)
    op.create_table(
        "record_attachments",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("res_model", sa.String(length=40), nullable=False),
        sa.Column("res_id", sa.BigInteger(), nullable=False),
        sa.Column("message_id", sa.BigInteger(), nullable=True),
        sa.Column("filename", sa.Text(), server_default="", nullable=False),
        sa.Column("mime", sa.String(length=100), server_default="application/octet-stream", nullable=False),
        sa.Column("size_bytes", sa.Integer(), server_default="0", nullable=False),
        sa.Column("sha256", sa.String(length=64), server_default="", nullable=False),
        sa.Column("content", sa.LargeBinary(), nullable=False),
        sa.Column("portal_visible", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("created_by", sa.Text(), server_default="", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
        ),
        sa.ForeignKeyConstraint(["message_id"], ["record_messages.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_record_attachments_record", "record_attachments", ["company_id", "res_model", "res_id"], unique=False
    )
    op.create_table(
        "sales_quotes",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("branch_id", sa.BigInteger(), nullable=False),
        sa.Column("quote_no", sa.String(length=40), server_default="", nullable=False),
        sa.Column("customer", sa.Text(), server_default="", nullable=False),
        sa.Column("customer_name", sa.Text(), server_default="", nullable=False),
        sa.Column("contact_uid", sa.Text(), server_default="", nullable=False),
        sa.Column("opportunity", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("salesperson", sa.Text(), server_default="", nullable=False),
        sa.Column("team", sa.Text(), server_default="", nullable=False),
        sa.Column("currency", sa.String(length=3), server_default="", nullable=False),
        sa.Column("lang", sa.String(length=2), server_default="fr", nullable=False),
        sa.Column("current_revision", sa.Integer(), server_default="1", nullable=False),
        sa.Column("status", sa.String(length=20), server_default="draft", nullable=False),
        sa.Column("utm_campaign", sa.Text(), server_default="", nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("created_by", sa.Text(), server_default="", nullable=False),
        sa.CheckConstraint(
            "status IN ('draft', 'pending', 'approved', 'sent', 'accepted', 'declined', 'expired', 'superseded')",
            name="ck_sales_quotes_status",
        ),
        sa.ForeignKeyConstraint(
            ["company_id", "branch_id"], ["branches.company_id", "branches.id"], name="fk_sales_quotes_branch"
        ),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_sales_quotes_branch", "sales_quotes", ["company_id", "branch_id", "status"], unique=False)
    op.create_index("ix_sales_quotes_customer", "sales_quotes", ["company_id", "customer"], unique=False)
    op.create_index(
        "ix_sales_quotes_opportunity",
        "sales_quotes",
        ["company_id", "opportunity"],
        unique=False,
        postgresql_where=sa.text("opportunity <> 0"),
    )
    op.create_index(
        "ix_sales_quotes_salesperson", "sales_quotes", ["company_id", "salesperson", "status"], unique=False
    )
    op.create_index("ix_sales_quotes_status", "sales_quotes", ["company_id", "status", "created_at"], unique=False)
    op.create_index(
        "uq_sales_quotes_number",
        "sales_quotes",
        ["company_id", "quote_no"],
        unique=True,
        postgresql_where=sa.text("quote_no <> ''"),
    )
    op.create_table(
        "sales_quote_revisions",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("quote_id", sa.BigInteger(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=20), server_default="draft", nullable=False),
        sa.Column("reference", sa.Text(), server_default="", nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("valid_until", sa.Date(), nullable=False),
        sa.Column("bill_to", sa.Text(), server_default="", nullable=False),
        sa.Column("ship_to", sa.Text(), server_default="", nullable=False),
        sa.Column(
            "bill_to_address",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "ship_to_address",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("delivery_terms", sa.Text(), server_default="", nullable=False),
        sa.Column("term_code", sa.Text(), server_default="", nullable=False),
        sa.Column("term_desc", sa.Text(), server_default="", nullable=False),
        sa.Column("price_list", sa.Text(), server_default="", nullable=False),
        sa.Column("tax_group", sa.Text(), server_default="", nullable=False),
        sa.Column("notes", sa.Text(), server_default="", nullable=False),
        sa.Column("customer_notes", sa.Text(), server_default="", nullable=False),
        sa.Column("terms_text", sa.Text(), server_default="", nullable=False),
        sa.Column("sub_total", sa.Numeric(precision=18, scale=4), server_default="0", nullable=False),
        sa.Column("discount_total", sa.Numeric(precision=18, scale=4), server_default="0", nullable=False),
        sa.Column("tax_total", sa.Numeric(precision=18, scale=4), server_default="0", nullable=False),
        sa.Column("total", sa.Numeric(precision=18, scale=4), server_default="0", nullable=False),
        sa.Column(
            "taxes", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False
        ),
        sa.Column("max_discount_pct", sa.Numeric(precision=9, scale=4), server_default="0", nullable=False),
        sa.Column("approval_status", sa.String(length=20), server_default="not_required", nullable=False),
        sa.Column("approved_by", sa.Text(), server_default="", nullable=False),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approval_hash", sa.Text(), server_default="", nullable=False),
        sa.Column("reject_reason", sa.Text(), server_default="", nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sent_by", sa.Text(), server_default="", nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("accepted_name", sa.Text(), server_default="", nullable=False),
        sa.Column("accept_method", sa.String(length=10), server_default="", nullable=False),
        sa.Column("decline_reason", sa.Text(), server_default="", nullable=False),
        sa.Column("declined_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expired_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("superseded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("pdf_attachment_id", sa.BigInteger(), nullable=True),
        sa.Column("pdf_sha256", sa.String(length=64), server_default="", nullable=False),
        sa.Column("snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("created_by", sa.Text(), server_default="", nullable=False),
        sa.CheckConstraint(
            "accept_method IN ('', 'portal', 'link', 'manual')", name="ck_sales_quote_revisions_accept_method"
        ),
        sa.CheckConstraint(
            "approval_status IN ('not_required', 'pending', 'approved', 'rejected')",
            name="ck_sales_quote_revisions_approval_status",
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'pending', 'approved', 'sent', 'accepted', 'declined', 'expired', 'superseded')",
            name="ck_sales_quote_revisions_status",
        ),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
        ),
        sa.ForeignKeyConstraint(
            ["pdf_attachment_id"],
            ["record_attachments.id"],
        ),
        sa.ForeignKeyConstraint(["quote_id"], ["sales_quotes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_sales_quote_revisions_expiry",
        "sales_quote_revisions",
        ["company_id", "valid_until"],
        unique=False,
        postgresql_where=sa.text("status = 'sent'"),
    )
    op.create_index(
        "uq_sales_quote_revisions_accepted",
        "sales_quote_revisions",
        ["company_id", "quote_id"],
        unique=True,
        postgresql_where=sa.text("status = 'accepted'"),
    )
    op.create_index(
        "uq_sales_quote_revisions_revision",
        "sales_quote_revisions",
        ["company_id", "quote_id", "revision"],
        unique=True,
    )
    op.create_table(
        "sales_quote_events",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("quote_id", sa.BigInteger(), nullable=False),
        sa.Column("revision_id", sa.BigInteger(), nullable=True),
        sa.Column("kind", sa.String(length=30), nullable=False),
        sa.Column("actor_kind", sa.String(length=10), server_default="user", nullable=False),
        sa.Column("actor", sa.Text(), server_default="", nullable=False),
        sa.Column(
            "recipients", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False
        ),
        sa.Column(
            "detail", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False
        ),
        sa.Column("terms_hash", sa.String(length=64), server_default="", nullable=False),
        sa.Column("attachment_id", sa.BigInteger(), nullable=True),
        sa.Column("ip_hash", sa.String(length=64), server_default="", nullable=False),
        sa.Column("user_agent", sa.Text(), server_default="", nullable=False),
        sa.Column("correlation_id", sa.String(length=80), server_default="", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "actor_kind IN ('user', 'buyer', 'link', 'system')", name="ck_sales_quote_events_actor_kind"
        ),
        sa.CheckConstraint(
            "kind IN ('sent', 'viewed', 'accepted', 'declined', 'approval_requested', 'approved', 'rejected', 'expired', 'superseded', 'link_revoked')",
            name="ck_sales_quote_events_kind",
        ),
        sa.ForeignKeyConstraint(
            ["attachment_id"],
            ["record_attachments.id"],
        ),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
        ),
        sa.ForeignKeyConstraint(["quote_id"], ["sales_quotes.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["revision_id"], ["sales_quote_revisions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_sales_quote_events_quote", "sales_quote_events", ["company_id", "quote_id", "created_at"], unique=False
    )
    op.create_table(
        "sales_quote_lines",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("revision_id", sa.BigInteger(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("line_type", sa.String(length=10), server_default="product", nullable=False),
        sa.Column("product", sa.Text(), server_default="", nullable=False),
        sa.Column("description", sa.Text(), server_default="", nullable=False),
        sa.Column("qty", sa.Numeric(precision=18, scale=6), server_default="0", nullable=False),
        sa.Column("uom", sa.Text(), server_default="", nullable=False),
        sa.Column("price", sa.Numeric(precision=18, scale=6), server_default="0", nullable=False),
        sa.Column("discount_pct", sa.Numeric(precision=9, scale=4), server_default="0", nullable=False),
        sa.Column("net_price", sa.Numeric(precision=18, scale=6), server_default="0", nullable=False),
        sa.Column("amount", sa.Numeric(precision=18, scale=4), server_default="0", nullable=False),
        sa.Column("tax_group", sa.Text(), server_default="", nullable=False),
        sa.Column("price_source", sa.Text(), server_default="", nullable=False),
        sa.Column("price_rule", sa.Text(), server_default="", nullable=False),
        sa.Column("cost_snapshot", sa.Numeric(precision=18, scale=6), nullable=True),
        sa.Column("gl", sa.Text(), server_default="", nullable=False),
        sa.Column("cc1", sa.Text(), server_default="", nullable=False),
        sa.Column("cc2", sa.Text(), server_default="", nullable=False),
        sa.Column("project", sa.Text(), server_default="", nullable=False),
        sa.CheckConstraint("line_type IN ('product', 'service', 'section', 'note')", name="ck_sales_quote_lines_type"),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
        ),
        sa.ForeignKeyConstraint(["revision_id"], ["sales_quote_revisions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_sales_quote_lines_product",
        "sales_quote_lines",
        ["company_id", "product"],
        unique=False,
        postgresql_where=sa.text("product <> ''"),
    )
    op.create_index(
        "ix_sales_quote_lines_revision", "sales_quote_lines", ["company_id", "revision_id", "seq"], unique=False
    )
    op.create_table(
        "sales_quote_links",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("revision_id", sa.BigInteger(), nullable=False),
        sa.Column("recipient_email", sa.Text(), server_default="", nullable=False),
        sa.Column("contact_uid", sa.Text(), server_default="", nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("viewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
        ),
        sa.ForeignKeyConstraint(["revision_id"], ["sales_quote_revisions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_sales_quote_links_revision", "sales_quote_links", ["company_id", "revision_id"], unique=False)
    op.create_index("uq_sales_quote_links_token", "sales_quote_links", ["token_hash"], unique=True)
    op.create_table(
        "sales_quote_line_taxes",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("line_id", sa.BigInteger(), nullable=False),
        sa.Column("tax_code", sa.String(length=20), nullable=False),
        sa.Column("rate", sa.Numeric(precision=9, scale=4), server_default="0", nullable=False),
        sa.Column("base", sa.Numeric(precision=18, scale=4), server_default="0", nullable=False),
        sa.Column("tax", sa.Numeric(precision=18, scale=4), server_default="0", nullable=False),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
        ),
        sa.ForeignKeyConstraint(["line_id"], ["sales_quote_lines.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_sales_quote_line_taxes_line", "sales_quote_line_taxes", ["company_id", "line_id"], unique=False)
    for table in RLS_TABLES:
        _enable_rls(table)
    if _role_exists():  # evidence: appended (and deleted with a draft quote), never changed (0041 §4.1)
        op.execute(f"REVOKE UPDATE ON sales_quote_events FROM {APP_ROLE}")
    # the USER role (everything a plain user could do before roles, tests/test_permissions.py) gets the new screen
    for permission in QUOTE_PERMISSIONS:
        op.execute(
            sa.text(
                "INSERT INTO role_permissions (role_id, permission) SELECT id, :p FROM roles WHERE code = 'USER' "
                "ON CONFLICT DO NOTHING"
            ).bindparams(p=permission)
        )


def downgrade():
    op.execute(sa.text("DELETE FROM role_permissions WHERE permission LIKE 'sales.quotes:%'"))
    op.drop_index("ix_sales_quote_line_taxes_line", table_name="sales_quote_line_taxes")
    op.drop_table("sales_quote_line_taxes")
    op.drop_index("uq_sales_quote_links_token", table_name="sales_quote_links")
    op.drop_index("ix_sales_quote_links_revision", table_name="sales_quote_links")
    op.drop_table("sales_quote_links")
    op.drop_index("ix_sales_quote_lines_revision", table_name="sales_quote_lines")
    op.drop_index(
        "ix_sales_quote_lines_product", table_name="sales_quote_lines", postgresql_where=sa.text("product <> ''")
    )
    op.drop_table("sales_quote_lines")
    op.drop_index("ix_sales_quote_events_quote", table_name="sales_quote_events")
    op.drop_table("sales_quote_events")
    op.drop_index("uq_sales_quote_revisions_revision", table_name="sales_quote_revisions")
    op.drop_index(
        "uq_sales_quote_revisions_accepted",
        table_name="sales_quote_revisions",
        postgresql_where=sa.text("status = 'accepted'"),
    )
    op.drop_index(
        "ix_sales_quote_revisions_expiry",
        table_name="sales_quote_revisions",
        postgresql_where=sa.text("status = 'sent'"),
    )
    op.drop_table("sales_quote_revisions")
    op.drop_index("uq_sales_quotes_number", table_name="sales_quotes", postgresql_where=sa.text("quote_no <> ''"))
    op.drop_index("ix_sales_quotes_status", table_name="sales_quotes")
    op.drop_index("ix_sales_quotes_salesperson", table_name="sales_quotes")
    op.drop_index(
        "ix_sales_quotes_opportunity", table_name="sales_quotes", postgresql_where=sa.text("opportunity <> 0")
    )
    op.drop_index("ix_sales_quotes_customer", table_name="sales_quotes")
    op.drop_index("ix_sales_quotes_branch", table_name="sales_quotes")
    op.drop_table("sales_quotes")
    op.drop_index("ix_record_attachments_record", table_name="record_attachments")
    op.drop_table("record_attachments")
    op.drop_index("uq_sales_settings_company", table_name="sales_settings")
    op.drop_table("sales_settings")
