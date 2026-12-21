"""Agent Keys (docs/decisions/0034): named API keys that act as an administrator, and the log of their calls.

- agent_keys: name (unique, ignoring case), prefix (the first 8 characters of the secret part, shown in the lists),
  key_hash (SHA-256 hex of the whole key: the key itself is never stored), who created it and when, an optional
  expiry, the revocation (when, by whom), the last use (at most once a minute) and the fixed one-minute window of
  the rate limit (rate_window, rate_count).
- agent_key_activity: every request made with a key, reads included: method, path, query (secret-looking values
  redacted), status, IP, duration, record. Never a body. Purged after ERP_AGENT_LOG_DAYS days (default 365).

New tables only: the downgrade drops them (the keys and their log are lost, which only stops the keys working).

Revision ID: 0043
Revises: 0042
Create Date: 2026-12-21
"""

import sqlalchemy as sa
from alembic import op

revision = "0043"
down_revision = "0042"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "agent_keys",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(length=60), nullable=False),
        sa.Column("prefix", sa.String(length=8), nullable=False),
        sa.Column("key_hash", sa.String(length=64), nullable=False),
        sa.Column("created_by", sa.String(length=80), server_default="", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_by", sa.String(length=80), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_ip", sa.String(length=64), nullable=True),
        sa.Column("rate_window", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rate_count", sa.Integer(), server_default="0", nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("key_hash"),
    )
    op.create_index("ix_agent_keys_prefix", "agent_keys", ["prefix"], unique=False)
    op.create_index("uq_agent_keys_name_lower", "agent_keys", [sa.text("lower(name)")], unique=True)
    op.create_table(
        "agent_key_activity",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("key_id", sa.BigInteger(), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("method", sa.String(length=10), server_default="", nullable=False),
        sa.Column("path", sa.Text(), server_default="", nullable=False),
        sa.Column("query", sa.Text(), server_default="", nullable=False),
        sa.Column("status", sa.Integer(), server_default="0", nullable=False),
        sa.Column("ip", sa.String(length=64), server_default="", nullable=False),
        sa.Column("duration_ms", sa.Integer(), server_default="0", nullable=False),
        sa.Column("record", sa.Text(), server_default="", nullable=False),
        sa.ForeignKeyConstraint(["key_id"], ["agent_keys.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_agent_key_activity_at", "agent_key_activity", ["at"], unique=False)
    op.create_index("ix_agent_key_activity_key_at", "agent_key_activity", ["key_id", "at"], unique=False)


def downgrade():
    op.drop_index("ix_agent_key_activity_key_at", table_name="agent_key_activity")
    op.drop_index("ix_agent_key_activity_at", table_name="agent_key_activity")
    op.drop_table("agent_key_activity")
    op.drop_index("uq_agent_keys_name_lower", table_name="agent_keys")
    op.drop_index("ix_agent_keys_prefix", table_name="agent_keys")
    op.drop_table("agent_keys")
