"""API foundations (docs/decisions/0042): idempotency keys, the outbox, the correlation id of the audit log.

- idempotency_keys: one `Idempotency-Key` per company (UNIQUE (company_id, key)), the hash of the request, its status
  (in_progress / done) and the answer kept; index on created_at for the 48-hour purge.
- outbox_events: the events written with a business change and sent by the dispatcher: type, payload, correlation
  id, status (pending / published / failed), attempts, last error, next attempt, published_at.
- audit_log: correlation_id (the X-Request-Id; '' for the rows before), before / after (the record around a change,
  null when not given); a partial index on correlation_id.

New tables are empty and the new columns have defaults: the downgrade drops them.

Revision ID: 0048
Revises: 0047
Create Date: 2026-12-22
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0048"
down_revision = "0047"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)
JSONB = postgresql.JSONB(astext_type=sa.Text())


def upgrade():
    op.create_table(
        "idempotency_keys",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("key", sa.String(length=255), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=12), server_default="in_progress", nullable=False),
        sa.Column("response_status", sa.Integer(), nullable=True),
        sa.Column("response", JSONB, nullable=True),
        sa.Column("created_at", TS, server_default=sa.text("now()"), nullable=False),
        sa.Column("completed_at", TS, nullable=True),
        sa.CheckConstraint("status IN ('in_progress', 'done')", name="ck_idempotency_keys_status"),
        sa.ForeignKeyConstraint(
            ["company_id"], ["companies.id"], name="fk_idempotency_keys_company", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("company_id", "key", name="uq_idempotency_keys_company_key"),
    )
    op.create_index("ix_idempotency_keys_created", "idempotency_keys", ["created_at"], unique=False)

    op.create_table(
        "outbox_events",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("type", sa.String(length=80), nullable=False),
        sa.Column("payload", JSONB, server_default="{}", nullable=False),
        sa.Column("correlation_id", sa.String(length=128), server_default="", nullable=False),
        sa.Column("status", sa.String(length=10), server_default="pending", nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("last_error", sa.Text(), server_default="", nullable=False),
        sa.Column("created_at", TS, server_default=sa.text("now()"), nullable=False),
        sa.Column("next_attempt_at", TS, server_default=sa.text("now()"), nullable=False),
        sa.Column("published_at", TS, nullable=True),
        sa.CheckConstraint("status IN ('pending', 'published', 'failed')", name="ck_outbox_events_status"),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], name="fk_outbox_events_company", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_outbox_events_company", "outbox_events", ["company_id", "status", "id"], unique=False)
    op.create_index(
        "ix_outbox_events_due",
        "outbox_events",
        ["next_attempt_at", "id"],
        unique=False,
        postgresql_where=sa.text("status = 'pending'"),
    )
    op.create_index(
        "ix_outbox_events_published",
        "outbox_events",
        ["published_at"],
        unique=False,
        postgresql_where=sa.text("status = 'published'"),
    )

    op.add_column("audit_log", sa.Column("correlation_id", sa.String(length=128), server_default="", nullable=False))
    op.add_column("audit_log", sa.Column("before", JSONB, nullable=True))
    op.add_column("audit_log", sa.Column("after", JSONB, nullable=True))
    op.create_index(
        "ix_audit_log_correlation",
        "audit_log",
        ["correlation_id"],
        unique=False,
        postgresql_where=sa.text("correlation_id <> ''"),
    )


def downgrade():
    op.drop_index("ix_audit_log_correlation", table_name="audit_log")
    op.drop_column("audit_log", "after")
    op.drop_column("audit_log", "before")
    op.drop_column("audit_log", "correlation_id")
    op.drop_index("ix_outbox_events_published", table_name="outbox_events")
    op.drop_index("ix_outbox_events_due", table_name="outbox_events")
    op.drop_index("ix_outbox_events_company", table_name="outbox_events")
    op.drop_table("outbox_events")
    op.drop_index("ix_idempotency_keys_created", table_name="idempotency_keys")
    op.drop_table("idempotency_keys")
