"""Sign-up requests, user tokens, account exports, legal policy versions and acceptances, mail log
(docs/decisions/0038 sections 3, 4, 4b and 5).

- signup_requests: a sign-up waiting for its e-mail (nothing else exists before): payload, password hash, token hash
  (unique), ip, user agent, the policy versions accepted, locale, marketing consent, expiry, used_at. Indexes for
  the token lookup, the "3 links per hour" count per e-mail and the purge.
- user_tokens: invite / reset tokens (SHA-256 kept, unique), single use, with their expiry.
- account_exports: one company's data export (Law 25 portability); one queued export per account (partial unique).
  (account_id, company_id) -> companies (account_id, id).
- policy_versions: terms / privacy, version, locale fr / en, HTML content, draft / published, effective date; unique
  (policy, version, locale) and one draft per policy and locale.
- policy_acceptances: who accepted which version (legal evidence): the user and the version are RESTRICT; index
  (user_id, policy, version) for the gate on every request.
- mail_log: one row per mail (never an address nor a body); account_id null before there is an account; indexes for
  the platform sender's daily cap per company and the 90-day purge.

New tables only, empty (the draft texts are loaded by the app at start): the downgrade drops them.

Revision ID: 0047
Revises: 0046
Create Date: 2026-12-21
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0047"
down_revision = "0046"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)


def upgrade():
    op.create_table(
        "signup_requests",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("email", sa.String(length=200), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("ip", sa.String(length=64), server_default="", nullable=False),
        sa.Column("user_agent", sa.Text(), server_default="", nullable=False),
        sa.Column("policies", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False),
        sa.Column("locale", sa.String(length=5), server_default="fr", nullable=False),
        sa.Column("marketing_consent", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("created_at", TS, server_default=sa.text("now()"), nullable=False),
        sa.Column("expires_at", TS, nullable=False),
        sa.Column("used_at", TS, nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("uq_signup_requests_token", "signup_requests", ["token_hash"], unique=True)
    op.create_index(
        "ix_signup_requests_email_created", "signup_requests", [sa.text("lower(email)"), "created_at"], unique=False
    )
    op.create_index("ix_signup_requests_expires", "signup_requests", ["expires_at"], unique=False)

    op.create_table(
        "user_tokens",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("purpose", sa.String(length=10), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", TS, nullable=False),
        sa.Column("used_at", TS, nullable=True),
        sa.Column("created_at", TS, server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("purpose IN ('invite', 'reset')", name="ck_user_tokens_purpose"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_user_tokens_user", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash"),
    )
    op.create_index("ix_user_tokens_user_purpose", "user_tokens", ["user_id", "purpose"], unique=False)

    op.create_table(
        "account_exports",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("account_id", sa.BigInteger(), nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("requested_by", sa.String(length=80), server_default="", nullable=False),
        sa.Column("status", sa.String(length=10), server_default="queued", nullable=False),
        sa.Column("file_path", sa.Text(), server_default="", nullable=False),
        sa.Column("size", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("created_at", TS, server_default=sa.text("now()"), nullable=False),
        sa.Column("expires_at", TS, nullable=True),
        sa.CheckConstraint("status IN ('queued', 'ready', 'failed')", name="ck_account_exports_status"),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], name="fk_account_exports_account"),
        sa.ForeignKeyConstraint(
            ["account_id", "company_id"],
            ["companies.account_id", "companies.id"],
            name="fk_account_exports_company",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_account_exports_queued",
        "account_exports",
        ["account_id"],
        unique=True,
        postgresql_where=sa.text("status = 'queued'"),
    )
    op.create_index(
        "ix_account_exports_account_created", "account_exports", ["account_id", "created_at"], unique=False
    )

    op.create_table(
        "policy_versions",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("policy", sa.String(length=10), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("locale", sa.String(length=2), nullable=False),
        sa.Column("content", sa.Text(), server_default="", nullable=False),
        sa.Column("status", sa.String(length=10), server_default="draft", nullable=False),
        sa.Column("effective_at", TS, nullable=True),
        sa.Column("created_by", sa.String(length=80), server_default="", nullable=False),
        sa.Column("created_at", TS, server_default=sa.text("now()"), nullable=False),
        sa.Column("published_by", sa.String(length=80), server_default="", nullable=False),
        sa.Column("published_at", TS, nullable=True),
        sa.CheckConstraint("policy IN ('terms', 'privacy')", name="ck_policy_versions_policy"),
        sa.CheckConstraint("locale IN ('fr', 'en')", name="ck_policy_versions_locale"),
        sa.CheckConstraint("status IN ('draft', 'published')", name="ck_policy_versions_status"),
        sa.CheckConstraint("version >= 1", name="ck_policy_versions_version"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("policy", "version", "locale", name="uq_policy_versions_key"),
    )
    op.create_index(
        "uq_policy_versions_draft",
        "policy_versions",
        ["policy", "locale"],
        unique=True,
        postgresql_where=sa.text("status = 'draft'"),
    )

    op.create_table(
        "policy_acceptances",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("account_id", sa.BigInteger(), nullable=False),
        sa.Column("policy", sa.String(length=10), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("locale", sa.String(length=2), nullable=False),
        sa.Column("accepted_at", TS, server_default=sa.text("now()"), nullable=False),
        sa.Column("ip", sa.String(length=64), server_default="", nullable=False),
        sa.Column("user_agent", sa.Text(), server_default="", nullable=False),
        sa.Column("source", sa.String(length=10), nullable=False),
        sa.CheckConstraint("source IN ('signup', 'app', 'invite')", name="ck_policy_acceptances_source"),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], name="fk_policy_acceptances_account"),
        sa.ForeignKeyConstraint(
            ["policy", "version", "locale"],
            ["policy_versions.policy", "policy_versions.version", "policy_versions.locale"],
            name="fk_policy_acceptances_version",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_policy_acceptances_user", ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_policy_acceptances_user", "policy_acceptances", ["user_id", "policy", "version"], unique=False
    )

    op.create_table(
        "mail_log",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("account_id", sa.BigInteger(), nullable=True),
        sa.Column("company_id", sa.BigInteger(), nullable=True),
        sa.Column("at", TS, server_default=sa.text("now()"), nullable=False),
        sa.Column("kind", sa.String(length=30), nullable=False),
        sa.Column("sender", sa.String(length=10), nullable=False),
        sa.Column("recipients", sa.Integer(), server_default="0", nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("error", sa.String(length=60), server_default="", nullable=False),
        sa.CheckConstraint("sender IN ('platform', 'company')", name="ck_mail_log_sender"),
        sa.CheckConstraint("status IN ('sent', 'failed')", name="ck_mail_log_status"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_mail_log_cap",
        "mail_log",
        ["company_id", "at"],
        unique=False,
        postgresql_where=sa.text("sender = 'platform'"),
    )
    op.create_index("ix_mail_log_at", "mail_log", ["at"], unique=False)


def downgrade():
    op.drop_table("mail_log")
    op.drop_table("policy_acceptances")
    op.drop_table("policy_versions")
    op.drop_table("account_exports")
    op.drop_table("user_tokens")
    op.drop_table("signup_requests")
