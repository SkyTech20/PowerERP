"""Plans, their modules, limits and prices, and the subscriptions of the accounts (docs/decisions/0038 section 5).

- plans: code (unique, [A-Z0-9_-]{1,30}), names and descriptions FR / EN, public (shown in My plan), active, sort,
  stripe_product_id (unique when set).
- plan_modules (plan_id, module), plan_limits (plan_id, key, value; -1 = unlimited): the keys are checked against the
  catalogs in the service (they grow), the value here (>= -1).
- plan_prices: an amount every interval_count interval_unit (day, week, month, year; 1..365), CAD, labels FR / EN,
  active, sort, stripe_price_id (unique when set). A changed price is a new row.
- account_subscriptions: the plan and price bought by an account, with the snapshot of what was bought (modules,
  limits, interval, amount), its status (active, past_due, suspended, cancelled, expired), source (manual, stripe),
  period, ended_at; one live subscription (active, past_due, suspended) per plan and account. The plan and the price
  of a subscription cannot be deleted (RESTRICT).
- subscription_events: the history (requested, activated, renewed, suspended, resumed, cancelled, expired, stripe);
  stripe_event_id unique when set (the webhook's idempotency, later).

New tables only, no plan is seeded (the operator creates them): the downgrade drops them.

Revision ID: 0046
Revises: 0044
Create Date: 2026-12-21
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0046"
# 0045 (branch columns, task T4 of decision 0038) goes between 0044 and this one: it sets its own down_revision to
# "0044" and changes this one to "0045" (no database has 0046 yet).
down_revision = "0044"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)
UNITS = "interval_unit IN ('day', 'week', 'month', 'year')"


def _stripe_index(name, table, column):
    op.create_index(name, table, [column], unique=True, postgresql_where=sa.text(f"{column} IS NOT NULL"))


def upgrade():
    op.create_table(
        "plans",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("code", sa.String(length=30), nullable=False),
        sa.Column("name_en", sa.String(length=100), nullable=False),
        sa.Column("name_fr", sa.String(length=100), nullable=False),
        sa.Column("desc_en", sa.Text(), server_default="", nullable=False),
        sa.Column("desc_fr", sa.Text(), server_default="", nullable=False),
        sa.Column("public", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("active", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("sort", sa.Integer(), server_default="0", nullable=False),
        sa.Column("stripe_product_id", sa.String(length=255), nullable=True),
        sa.Column("created_at", TS, server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", TS, server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("code ~ '^[A-Z0-9_-]{1,30}$'", name="ck_plans_code"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code"),
    )
    _stripe_index("uq_plans_stripe_product", "plans", "stripe_product_id")

    op.create_table(
        "plan_modules",
        sa.Column("plan_id", sa.BigInteger(), nullable=False),
        sa.Column("module", sa.String(length=20), nullable=False),
        sa.ForeignKeyConstraint(["plan_id"], ["plans.id"], name="fk_plan_modules_plan", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("plan_id", "module"),
    )
    op.create_table(
        "plan_limits",
        sa.Column("plan_id", sa.BigInteger(), nullable=False),
        sa.Column("key", sa.String(length=40), nullable=False),
        sa.Column("value", sa.Integer(), nullable=False),
        sa.CheckConstraint("value >= -1", name="ck_plan_limits_value"),
        sa.ForeignKeyConstraint(["plan_id"], ["plans.id"], name="fk_plan_limits_plan", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("plan_id", "key"),
    )
    op.create_table(
        "plan_prices",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("plan_id", sa.BigInteger(), nullable=False),
        sa.Column("interval_unit", sa.String(length=5), nullable=False),
        sa.Column("interval_count", sa.Integer(), server_default="1", nullable=False),
        sa.Column("amount", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("currency", sa.String(length=3), server_default="CAD", nullable=False),
        sa.Column("label_en", sa.String(length=100), server_default="", nullable=False),
        sa.Column("label_fr", sa.String(length=100), server_default="", nullable=False),
        sa.Column("active", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("sort", sa.Integer(), server_default="0", nullable=False),
        sa.Column("stripe_price_id", sa.String(length=255), nullable=True),
        sa.CheckConstraint(UNITS, name="ck_plan_prices_interval_unit"),
        sa.CheckConstraint("interval_count BETWEEN 1 AND 365", name="ck_plan_prices_interval_count"),
        sa.CheckConstraint("amount >= 0", name="ck_plan_prices_amount"),
        sa.CheckConstraint("currency IN ('CAD')", name="ck_plan_prices_currency"),
        sa.ForeignKeyConstraint(["plan_id"], ["plans.id"], name="fk_plan_prices_plan", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_plan_prices_plan", "plan_prices", ["plan_id"], unique=False)
    _stripe_index("uq_plan_prices_stripe_price", "plan_prices", "stripe_price_id")

    op.create_table(
        "account_subscriptions",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("account_id", sa.BigInteger(), nullable=False),
        sa.Column("plan_id", sa.BigInteger(), nullable=False),
        sa.Column("plan_price_id", sa.BigInteger(), nullable=False),
        sa.Column("plan_code", sa.String(length=30), nullable=False),
        sa.Column("plan_name_en", sa.String(length=100), nullable=False),
        sa.Column("plan_name_fr", sa.String(length=100), nullable=False),
        sa.Column("modules", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False),
        sa.Column("limits", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False),
        sa.Column("interval_unit", sa.String(length=5), nullable=False),
        sa.Column("interval_count", sa.Integer(), nullable=False),
        sa.Column("amount", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("currency", sa.String(length=3), server_default="CAD", nullable=False),
        sa.Column("status", sa.String(length=10), server_default="active", nullable=False),
        sa.Column("source", sa.String(length=10), server_default="manual", nullable=False),
        sa.Column("current_period_start", TS, server_default=sa.text("now()"), nullable=False),
        sa.Column("current_period_end", TS, nullable=True),
        sa.Column("cancel_at_period_end", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("ended_at", TS, nullable=True),
        sa.Column("stripe_subscription_id", sa.String(length=255), nullable=True),
        sa.Column("stripe_subscription_item_id", sa.String(length=255), nullable=True),
        sa.Column("notes", sa.Text(), server_default="", nullable=False),
        sa.Column("created_by", sa.String(length=80), server_default="", nullable=False),
        sa.Column("created_at", TS, server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", TS, server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "status IN ('active', 'past_due', 'suspended', 'cancelled', 'expired')",
            name="ck_account_subscriptions_status",
        ),
        sa.CheckConstraint("source IN ('manual', 'stripe')", name="ck_account_subscriptions_source"),
        sa.CheckConstraint(UNITS, name="ck_account_subscriptions_interval_unit"),
        sa.CheckConstraint("interval_count BETWEEN 1 AND 365", name="ck_account_subscriptions_interval_count"),
        sa.CheckConstraint("amount >= 0", name="ck_account_subscriptions_amount"),
        sa.CheckConstraint("currency IN ('CAD')", name="ck_account_subscriptions_currency"),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], name="fk_account_subscriptions_account"),
        sa.ForeignKeyConstraint(
            ["plan_id"], ["plans.id"], name="fk_account_subscriptions_plan", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["plan_price_id"], ["plan_prices.id"], name="fk_account_subscriptions_price", ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_account_subscriptions_live",
        "account_subscriptions",
        ["account_id", "plan_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('active', 'past_due', 'suspended')"),
    )
    op.create_index("ix_account_subscriptions_account", "account_subscriptions", ["account_id"], unique=False)
    op.create_index(
        "ix_account_subscriptions_period",
        "account_subscriptions",
        ["current_period_end"],
        unique=False,
        postgresql_where=sa.text("status IN ('active', 'past_due')"),
    )
    _stripe_index("uq_account_subscriptions_stripe_subscription", "account_subscriptions", "stripe_subscription_id")
    _stripe_index("uq_account_subscriptions_stripe_item", "account_subscriptions", "stripe_subscription_item_id")

    op.create_table(
        "subscription_events",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("subscription_id", sa.BigInteger(), nullable=True),
        sa.Column("account_id", sa.BigInteger(), nullable=False),
        sa.Column("at", TS, server_default=sa.text("now()"), nullable=False),
        sa.Column("event", sa.String(length=20), nullable=False),
        sa.Column("from_status", sa.String(length=10), server_default="", nullable=False),
        sa.Column("to_status", sa.String(length=10), server_default="", nullable=False),
        sa.Column("by", sa.String(length=80), server_default="", nullable=False),
        sa.Column("details", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False),
        sa.Column("stripe_event_id", sa.String(length=255), nullable=True),
        sa.CheckConstraint(
            "event IN ('requested', 'activated', 'renewed', 'suspended', 'resumed', 'cancelled', 'expired', "
            "'stripe')",
            name="ck_subscription_events_event",
        ),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], name="fk_subscription_events_account"),
        sa.ForeignKeyConstraint(
            ["subscription_id"],
            ["account_subscriptions.id"],
            name="fk_subscription_events_subscription",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_subscription_events_account_at", "subscription_events", ["account_id", "at"], unique=False
    )
    op.create_index(
        "ix_subscription_events_subscription_at", "subscription_events", ["subscription_id", "at"], unique=False
    )
    _stripe_index("uq_subscription_events_stripe_event", "subscription_events", "stripe_event_id")


def downgrade():
    op.drop_table("subscription_events")
    op.drop_table("account_subscriptions")
    op.drop_table("plan_prices")
    op.drop_table("plan_limits")
    op.drop_table("plan_modules")
    op.drop_table("plans")
