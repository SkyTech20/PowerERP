"""SaaS v2, step "expand" 2 and "backfill" (docs/decisions/0040 §3-§6 and §15, task T2): subscriptions per company.

Expand:
- account_subscriptions: company_id (composite FK (account_id, company_id): a company of the same account), kind
  tier / trial / legacy (default legacy: the 0038 code keeps writing legacy rows), plan_version_id (composite FK
  (plan_id, plan_version_id)), features (snapshot; null = not pinned, follows the published version), billing_anchor,
  pending_change, provider_synced_at, payment_failed_at; statuses + trialing, unpaid; sources + free, trial;
  plan_price_id nullable (Free and the trial have no price: CHECK price set unless source free / trial).
  uq_account_subscriptions_live (one live per plan and account) now holds for the legacy rows only;
  uq_account_subscriptions_company_live: **one live tier / trial per company** (trialing, active, past_due, unpaid).
  (company_id, id) unique: the target of subscription_items.
- subscription_events: company_id (composite FK) and the events of 0040 §3.
- New company tables, under row-level security (enable_rls() of 0050): subscription_items, checkout_sessions,
  trial_history, usage_buckets (CHECK used + reserved <= allowance, never negative), usage_events (UNIQUE (company_id,
  meter, request_id)), purchases. Composite FKs (company_id, x) -> (company_id, id) keep every link inside one company.
- billing_events (the webhook inbox, event_id UNIQUE): global, no RLS (the company is known only after reading it).
- user_companies: kind internal / external, seat_state active / suspended, suspended_reason.
- companies: country (CA only), industry, staff_range, first_objective, onboarding_step (default done: the companies
  already there finished their setup; sign-up sets the first step itself), stripe_customer_id (unique when set),
  billing_email. accounts: max_companies (1, or -1 = unlimited).

Backfill (idempotent: a second run adds nothing):
1. A FREE plan (tier, rank 0, self-service, Gratuit) when none exists; the seed (task T3) completes it.
2. plan_modules / plan_limits -> a published version 1 of every plan, with its prices: the old keys become the features
   legacy.module.<key> and legacy.limit.<key> (registered in catalog_features, no module). The contract step (M4) drops
   them with plan_modules / plan_limits.
3. account_subscriptions of 0038 -> kind legacy, company_id = the account's main company (its first), pinned to
   version 1 of their plan.
4. Every company of an account that is not closed without a live tier / trial gets a Free subscription (kind tier,
   source free, active, 0 CAD, open-ended, plan_version_id and features null: it follows the published FREE version)
   and its event free_started.
5. user_companies rows (internal, active seat, every branch) for the users with all_companies, per company of their
   account; companies.country = 'CA'; accounts.max_companies = at least the number of companies they have.
6. Then the CHECK company_id NOT NULL for kinds tier / trial.

Downgrade: the Free / trial / tier rows and their events, the user_companies rows of the all_companies users and the
legacy features go; then the new tables, columns and checks. The FREE plan and the plan versions stay (0051 drops the
versions; a new upgrade reuses them).

Revision ID: 0052
Revises: 0051
Create Date: 2026-12-22
"""

import importlib.util
from pathlib import Path

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0052"
down_revision = "0051"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)
JSONB = postgresql.JSONB(astext_type=sa.Text())
UUID = postgresql.UUID(as_uuid=False)
BY = "migration 0052"

# the new company tables under row-level security
RLS_TABLES = (
    "subscription_items",
    "checkout_sessions",
    "trial_history",
    "purchases",
    "usage_buckets",
    "usage_events",
)

OLD_STATUSES = "status IN ('active', 'past_due', 'suspended', 'cancelled', 'expired')"
NEW_STATUSES = "status IN ('active', 'past_due', 'suspended', 'cancelled', 'expired', 'trialing', 'unpaid')"
OLD_SOURCES = "source IN ('manual', 'stripe')"
NEW_SOURCES = "source IN ('manual', 'stripe', 'free', 'trial')"
OLD_EVENTS = (
    "requested",
    "activated",
    "renewed",
    "suspended",
    "resumed",
    "cancelled",
    "expired",
    "stripe",
)
NEW_EVENTS = OLD_EVENTS + (
    "free_started",
    "trial_started",
    "trial_notice",
    "trial_expired",
    "checkout_started",
    "upgraded",
    "downgrade_scheduled",
    "items_changed",
    "payment_failed",
    "dunning_notice",
    "read_only",
    "restored",
    "reconciled",
    "replaced",
)
LIVE_TIER = "kind IN ('tier', 'trial') AND status IN ('trialing', 'active', 'past_due', 'unpaid')"


def _in(column, values):
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _enable_rls(table):
    """The same SQL as enable_rls() of 0050 (loaded from that file: its name starts with a digit)."""
    path = Path(__file__).with_name("0050_row_level_security.py")
    spec = importlib.util.spec_from_file_location("powererp_migration_0050", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.enable_rls(table)


def _expand():
    # accounts, companies, user_companies
    op.add_column("accounts", sa.Column("max_companies", sa.Integer(), server_default="1", nullable=False))
    op.create_check_constraint("ck_accounts_max_companies", "accounts", "max_companies = -1 OR max_companies >= 1")

    op.add_column("companies", sa.Column("country", sa.String(length=2), server_default="CA", nullable=False))
    op.add_column("companies", sa.Column("industry", sa.String(length=40), server_default="", nullable=False))
    op.add_column("companies", sa.Column("staff_range", sa.String(length=20), server_default="", nullable=False))
    op.add_column("companies", sa.Column("first_objective", sa.String(length=40), server_default="", nullable=False))
    op.add_column(
        "companies", sa.Column("onboarding_step", sa.String(length=20), server_default="done", nullable=False)
    )
    op.add_column("companies", sa.Column("stripe_customer_id", sa.String(length=255), nullable=True))
    op.add_column("companies", sa.Column("billing_email", sa.String(length=200), server_default="", nullable=False))
    op.create_check_constraint("ck_companies_country", "companies", "country = 'CA'")
    op.create_check_constraint(
        "ck_companies_onboarding_step",
        "companies",
        "onboarding_step IN ('company', 'needs', 'plan', 'first_session', 'maestro', 'done')",
    )
    op.create_index(
        "uq_companies_stripe_customer",
        "companies",
        ["stripe_customer_id"],
        unique=True,
        postgresql_where=sa.text("stripe_customer_id IS NOT NULL"),
    )

    op.add_column("user_companies", sa.Column("kind", sa.String(length=8), server_default="internal", nullable=False))
    op.add_column(
        "user_companies", sa.Column("seat_state", sa.String(length=10), server_default="active", nullable=False)
    )
    op.add_column(
        "user_companies", sa.Column("suspended_reason", sa.String(length=40), server_default="", nullable=False)
    )
    op.create_check_constraint("ck_user_companies_kind", "user_companies", "kind IN ('internal', 'external')")
    op.create_check_constraint(
        "ck_user_companies_seat_state", "user_companies", "seat_state IN ('active', 'suspended')"
    )
    op.create_check_constraint(
        "ck_user_companies_suspended", "user_companies", "seat_state = 'suspended' OR suspended_reason = ''"
    )

    # account_subscriptions
    t = "account_subscriptions"
    op.add_column(t, sa.Column("company_id", sa.BigInteger(), nullable=True))
    op.add_column(t, sa.Column("kind", sa.String(length=8), server_default="legacy", nullable=False))
    op.add_column(t, sa.Column("plan_version_id", sa.BigInteger(), nullable=True))
    op.add_column(t, sa.Column("features", JSONB, nullable=True))
    op.add_column(t, sa.Column("billing_anchor", TS, nullable=True))
    op.add_column(t, sa.Column("pending_change", JSONB, nullable=True))
    op.add_column(t, sa.Column("provider_synced_at", TS, nullable=True))
    op.add_column(t, sa.Column("payment_failed_at", TS, nullable=True))
    op.alter_column(t, "plan_price_id", existing_type=sa.BigInteger(), nullable=True)
    op.drop_constraint("ck_account_subscriptions_status", t, type_="check")
    op.create_check_constraint("ck_account_subscriptions_status", t, NEW_STATUSES)
    op.drop_constraint("ck_account_subscriptions_source", t, type_="check")
    op.create_check_constraint("ck_account_subscriptions_source", t, NEW_SOURCES)
    op.create_check_constraint("ck_account_subscriptions_kind", t, "kind IN ('tier', 'trial', 'legacy')")
    op.create_check_constraint(
        "ck_account_subscriptions_price", t, "plan_price_id IS NOT NULL OR source IN ('free', 'trial')"
    )
    op.create_foreign_key(
        "fk_account_subscriptions_company", t, "companies", ["account_id", "company_id"], ["account_id", "id"]
    )
    op.create_foreign_key(
        "fk_account_subscriptions_version", t, "plan_versions", ["plan_id", "plan_version_id"], ["plan_id", "id"]
    )
    op.create_unique_constraint("uq_account_subscriptions_company_id", t, ["company_id", "id"])
    op.drop_index("uq_account_subscriptions_live", table_name=t)
    op.create_index(
        "uq_account_subscriptions_live",
        t,
        ["account_id", "plan_id"],
        unique=True,
        postgresql_where=sa.text("kind = 'legacy' AND status IN ('active', 'past_due', 'suspended')"),
    )
    op.create_index(
        "uq_account_subscriptions_company_live", t, ["company_id"], unique=True, postgresql_where=sa.text(LIVE_TIER)
    )
    op.create_index(
        "ix_account_subscriptions_plan_version",
        t,
        ["plan_version_id"],
        postgresql_where=sa.text("plan_version_id IS NOT NULL"),
    )

    # subscription_events
    t = "subscription_events"
    op.add_column(t, sa.Column("company_id", sa.BigInteger(), nullable=True))
    op.drop_constraint("ck_subscription_events_event", t, type_="check")
    op.create_check_constraint("ck_subscription_events_event", t, _in("event", NEW_EVENTS))
    op.create_foreign_key(
        "fk_subscription_events_company", t, "companies", ["account_id", "company_id"], ["account_id", "id"]
    )
    op.create_index(
        "ix_subscription_events_company_at",
        t,
        ["company_id", "at"],
        postgresql_where=sa.text("company_id IS NOT NULL"),
    )

    # the new company tables
    op.create_table(
        "subscription_items",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("subscription_id", sa.BigInteger(), nullable=False),
        sa.Column("plan_price_id", sa.BigInteger(), nullable=False),
        sa.Column("purpose", sa.String(length=10), nullable=False),
        sa.Column("quantity", sa.Integer(), server_default="0", nullable=False),
        sa.Column("pending_quantity", sa.Integer(), nullable=True),
        sa.Column("stripe_subscription_item_id", sa.String(length=255), nullable=True),
        sa.Column("created_at", TS, server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", TS, server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("purpose IN ('seat', 'warehouse')", name="ck_subscription_items_purpose"),
        sa.CheckConstraint("quantity >= 0", name="ck_subscription_items_quantity"),
        sa.CheckConstraint("pending_quantity >= 0", name="ck_subscription_items_pending_quantity"),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], name="fk_subscription_items_company"),
        sa.ForeignKeyConstraint(
            ["company_id", "subscription_id"],
            ["account_subscriptions.company_id", "account_subscriptions.id"],
            name="fk_subscription_items_subscription",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["plan_price_id"], ["plan_prices.id"], name="fk_subscription_items_price", ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("company_id", "subscription_id", "purpose", name="uq_subscription_items_purpose"),
    )
    op.create_index(
        "uq_subscription_items_stripe_item",
        "subscription_items",
        ["stripe_subscription_item_id"],
        unique=True,
        postgresql_where=sa.text("stripe_subscription_item_id IS NOT NULL"),
    )

    op.create_table(
        "checkout_sessions",
        sa.Column("id", UUID, server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("requested_by_id", sa.BigInteger(), nullable=True),
        sa.Column("kind", sa.String(length=12), nullable=False),
        sa.Column("request", JSONB, server_default="{}", nullable=False),
        sa.Column("quote", JSONB, server_default="{}", nullable=False),
        sa.Column("stripe_session_id", sa.String(length=255), nullable=True),
        sa.Column("status", sa.String(length=10), server_default="open", nullable=False),
        sa.Column("created_at", TS, server_default=sa.text("now()"), nullable=False),
        sa.Column("expires_at", TS, nullable=True),
        sa.CheckConstraint(
            "kind IN ('subscription', 'change', 'run_pack', 'onboarding')", name="ck_checkout_sessions_kind"
        ),
        sa.CheckConstraint(
            "status IN ('open', 'completed', 'expired', 'cancelled')", name="ck_checkout_sessions_status"
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], name="fk_checkout_sessions_company"),
        sa.ForeignKeyConstraint(
            ["requested_by_id"], ["users.id"], name="fk_checkout_sessions_user", ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("company_id", "id", name="uq_checkout_sessions_company_id"),
    )
    op.create_index("ix_checkout_sessions_company", "checkout_sessions", ["company_id", "created_at"])
    op.create_index(
        "uq_checkout_sessions_open",
        "checkout_sessions",
        ["company_id"],
        unique=True,
        postgresql_where=sa.text("status = 'open' AND kind IN ('subscription', 'change')"),
    )
    op.create_index(
        "uq_checkout_sessions_stripe_session",
        "checkout_sessions",
        ["stripe_session_id"],
        unique=True,
        postgresql_where=sa.text("stripe_session_id IS NOT NULL"),
    )

    op.create_table(
        "trial_history",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("account_id", sa.BigInteger(), nullable=False),
        sa.Column("plan_version_id", sa.BigInteger(), nullable=False),
        sa.Column("started_by_id", sa.BigInteger(), nullable=True),
        sa.Column("started_at", TS, nullable=False),
        sa.Column("ends_at", TS, nullable=False),
        sa.Column("ended_at", TS, nullable=True),
        sa.Column("outcome", sa.String(length=10), nullable=True),
        sa.Column("notices", JSONB, server_default="{}", nullable=False),
        sa.CheckConstraint("ends_at > started_at", name="ck_trial_history_ends"),
        sa.CheckConstraint(
            "outcome IS NULL OR outcome IN ('converted', 'expired', 'cancelled')", name="ck_trial_history_outcome"
        ),
        sa.CheckConstraint("(outcome IS NULL) = (ended_at IS NULL)", name="ck_trial_history_ended"),
        sa.CheckConstraint("jsonb_typeof(notices) = 'object'", name="ck_trial_history_notices"),
        sa.ForeignKeyConstraint(
            ["account_id", "company_id"], ["companies.account_id", "companies.id"], name="fk_trial_history_company"
        ),
        sa.ForeignKeyConstraint(
            ["plan_version_id"], ["plan_versions.id"], name="fk_trial_history_version", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["started_by_id"], ["users.id"], name="fk_trial_history_user", ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("company_id", name="uq_trial_history_company"),
    )
    op.create_index(
        "ix_trial_history_running", "trial_history", ["ends_at"], postgresql_where=sa.text("ended_at IS NULL")
    )

    op.create_table(
        "purchases",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("plan_price_id", sa.BigInteger(), nullable=False),
        sa.Column("purpose", sa.String(length=12), nullable=False),
        sa.Column("quantity", sa.Integer(), server_default="1", nullable=False),
        sa.Column("amount", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("currency", sa.String(length=3), server_default="CAD", nullable=False),
        sa.Column("status", sa.String(length=10), server_default="pending", nullable=False),
        sa.Column("confirmed_by_id", sa.BigInteger(), nullable=True),
        sa.Column("checkout_session_id", UUID, nullable=True),
        sa.Column("stripe_payment_intent_id", sa.String(length=255), nullable=True),
        sa.Column("created_at", TS, server_default=sa.text("now()"), nullable=False),
        sa.Column("paid_at", TS, nullable=True),
        sa.CheckConstraint("purpose IN ('run_pack', 'onboarding')", name="ck_purchases_purpose"),
        sa.CheckConstraint("quantity > 0", name="ck_purchases_quantity"),
        sa.CheckConstraint("amount >= 0", name="ck_purchases_amount"),
        sa.CheckConstraint("currency IN ('CAD')", name="ck_purchases_currency"),
        sa.CheckConstraint("status IN ('pending', 'paid', 'failed', 'refunded')", name="ck_purchases_status"),
        sa.CheckConstraint("status <> 'paid' OR paid_at IS NOT NULL", name="ck_purchases_paid_at"),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], name="fk_purchases_company"),
        sa.ForeignKeyConstraint(["plan_price_id"], ["plan_prices.id"], name="fk_purchases_price", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["confirmed_by_id"], ["users.id"], name="fk_purchases_user", ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["company_id", "checkout_session_id"],
            ["checkout_sessions.company_id", "checkout_sessions.id"],
            name="fk_purchases_checkout",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("company_id", "id", name="uq_purchases_company_id"),
    )
    op.create_index("ix_purchases_company", "purchases", ["company_id", "created_at"])
    op.create_index(
        "uq_purchases_stripe_payment_intent",
        "purchases",
        ["stripe_payment_intent_id"],
        unique=True,
        postgresql_where=sa.text("stripe_payment_intent_id IS NOT NULL"),
    )

    op.create_table(
        "usage_buckets",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("meter", sa.String(length=10), nullable=False),
        sa.Column("source", sa.String(length=5), nullable=False),
        sa.Column("period_start", TS, nullable=False),
        sa.Column("period_end", TS, nullable=False),
        sa.Column("allowance", sa.Integer(), nullable=False),
        sa.Column("used", sa.Integer(), server_default="0", nullable=False),
        sa.Column("reserved", sa.Integer(), server_default="0", nullable=False),
        sa.Column("purchase_id", sa.BigInteger(), nullable=True),
        sa.Column("created_at", TS, server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", TS, server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("meter IN ('quotes', 'invoices', 'ai_runs')", name="ck_usage_buckets_meter"),
        sa.CheckConstraint("source IN ('free', 'paid', 'trial', 'pack')", name="ck_usage_buckets_source"),
        sa.CheckConstraint("period_end > period_start", name="ck_usage_buckets_period"),
        sa.CheckConstraint("allowance >= 0", name="ck_usage_buckets_allowance"),
        sa.CheckConstraint(
            "used >= 0 AND reserved >= 0 AND used + reserved <= allowance", name="ck_usage_buckets_balance"
        ),
        sa.CheckConstraint("(source = 'pack') = (purchase_id IS NOT NULL)", name="ck_usage_buckets_pack"),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], name="fk_usage_buckets_company"),
        sa.ForeignKeyConstraint(
            ["company_id", "purchase_id"], ["purchases.company_id", "purchases.id"], name="fk_usage_buckets_purchase"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("company_id", "id", name="uq_usage_buckets_company_id"),
    )
    # one bucket per company, meter, source, period start and pack (NULLS NOT DISTINCT: one included bucket)
    op.execute(
        "ALTER TABLE usage_buckets ADD CONSTRAINT uq_usage_buckets_period "
        "UNIQUE NULLS NOT DISTINCT (company_id, meter, source, period_start, purchase_id)"
    )
    op.create_index("ix_usage_buckets_meter_end", "usage_buckets", ["company_id", "meter", "period_end"])

    op.create_table(
        "usage_events",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("meter", sa.String(length=10), nullable=False),
        sa.Column("request_id", sa.String(length=128), nullable=False),
        sa.Column("bucket_id", sa.BigInteger(), nullable=False),
        sa.Column("quantity", sa.Integer(), server_default="1", nullable=False),
        sa.Column("state", sa.String(length=10), server_default="reserved", nullable=False),
        sa.Column("ref_type", sa.String(length=30), server_default="", nullable=False),
        sa.Column("ref_id", sa.String(length=64), server_default="", nullable=False),
        sa.Column("result_ref", sa.String(length=255), server_default="", nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=True),
        sa.Column("reserved_at", TS, server_default=sa.text("now()"), nullable=False),
        sa.Column("finalized_at", TS, nullable=True),
        sa.CheckConstraint("meter IN ('quotes', 'invoices', 'ai_runs')", name="ck_usage_events_meter"),
        sa.CheckConstraint("state IN ('reserved', 'consumed', 'released')", name="ck_usage_events_state"),
        sa.CheckConstraint("quantity > 0", name="ck_usage_events_quantity"),
        sa.CheckConstraint("(state = 'reserved') = (finalized_at IS NULL)", name="ck_usage_events_finalized"),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], name="fk_usage_events_company"),
        sa.ForeignKeyConstraint(
            ["company_id", "bucket_id"], ["usage_buckets.company_id", "usage_buckets.id"], name="fk_usage_events_bucket"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_usage_events_user", ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("company_id", "meter", "request_id", name="uq_usage_events_request"),
    )
    op.create_index("ix_usage_events_company_meter_at", "usage_events", ["company_id", "meter", "reserved_at"])
    op.create_index("ix_usage_events_bucket", "usage_events", ["company_id", "bucket_id"])
    op.create_index(
        "ix_usage_events_reserved", "usage_events", ["reserved_at"], postgresql_where=sa.text("state = 'reserved'")
    )

    op.create_table(
        "billing_events",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("provider", sa.String(length=10), server_default="stripe", nullable=False),
        sa.Column("event_id", sa.String(length=255), nullable=False),
        sa.Column("type", sa.String(length=100), nullable=False),
        sa.Column("mode", sa.String(length=4), nullable=False),
        sa.Column("provider_created_at", TS, nullable=True),
        sa.Column("received_at", TS, server_default=sa.text("now()"), nullable=False),
        sa.Column("processed_at", TS, nullable=True),
        sa.Column("status", sa.String(length=10), server_default="received", nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=True),
        sa.Column("object_id", sa.String(length=255), server_default="", nullable=False),
        sa.Column("error", sa.Text(), server_default="", nullable=False),
        sa.CheckConstraint("provider IN ('stripe')", name="ck_billing_events_provider"),
        sa.CheckConstraint("mode IN ('test', 'live')", name="ck_billing_events_mode"),
        sa.CheckConstraint(
            "status IN ('received', 'applied', 'stale', 'ignored', 'failed')", name="ck_billing_events_status"
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], name="fk_billing_events_company"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("event_id", name="uq_billing_events_event"),
    )
    op.create_index(
        "ix_billing_events_attention",
        "billing_events",
        ["status", "received_at"],
        postgresql_where=sa.text("status IN ('failed', 'stale')"),
    )
    op.create_index(
        "ix_billing_events_company",
        "billing_events",
        ["company_id", "received_at"],
        postgresql_where=sa.text("company_id IS NOT NULL"),
    )

    for table in RLS_TABLES:
        _enable_rls(table)


BACKFILL = (
    # 1. the FREE plan (the seed of task T3 completes it: features, prices, lookup keys)
    """
INSERT INTO plans (code, name_en, name_fr, public, active, sort, kind, tier_rank, self_service)
SELECT 'FREE', 'Free', 'Gratuit', true, true, 0, 'tier', 0, true
WHERE NOT EXISTS (SELECT 1 FROM plans WHERE code = 'FREE')
""",
    """
UPDATE plans SET tier_rank = 0, self_service = true
WHERE code = 'FREE' AND kind = 'tier' AND tier_rank IS NULL
  AND NOT EXISTS (SELECT 1 FROM plans o WHERE o.kind = 'tier' AND o.tier_rank = 0)
""",
    # 2. plan_modules / plan_limits -> version 1 of every plan (published: the 0038 plans are live), with its prices
    """
INSERT INTO plan_versions (plan_id, version, status, effective_from, published_at)
SELECT p.id, 1, 'published', p.created_at, now() FROM plans p
WHERE NOT EXISTS (SELECT 1 FROM plan_versions v WHERE v.plan_id = p.id)
""",
    """
INSERT INTO catalog_features (key, name_en, name_fr, kind, technical_keys, sort)
SELECT DISTINCT 'legacy.module.' || m.module, 'Module ' || m.module || ' (0038)', 'Module ' || m.module || ' (0038)',
       'access', jsonb_build_array(m.module), 900
FROM plan_modules m
ON CONFLICT (key) DO NOTHING
""",
    """
INSERT INTO catalog_features (key, name_en, name_fr, kind, sort)
SELECT DISTINCT 'legacy.limit.' || l.key, 'Limit ' || l.key || ' (0038)', 'Limite ' || l.key || ' (0038)', 'limit', 950
FROM plan_limits l
ON CONFLICT (key) DO NOTHING
""",
    """
INSERT INTO plan_features (plan_version_id, feature_key, value)
SELECT v.id, 'legacy.module.' || m.module, NULL
FROM plan_modules m JOIN plan_versions v ON v.plan_id = m.plan_id AND v.version = 1
ON CONFLICT DO NOTHING
""",
    """
INSERT INTO plan_features (plan_version_id, feature_key, value)
SELECT v.id, 'legacy.limit.' || l.key, l.value
FROM plan_limits l JOIN plan_versions v ON v.plan_id = l.plan_id AND v.version = 1
ON CONFLICT DO NOTHING
""",
    """
UPDATE plan_prices pp SET plan_version_id = v.id
FROM plan_versions v
WHERE pp.plan_version_id IS NULL AND pp.account_id IS NULL AND v.plan_id = pp.plan_id AND v.version = 1
""",
    # 3. the 0038 subscriptions: legacy, on the account's main company (its first), pinned to version 1
    """
UPDATE account_subscriptions s
SET kind = 'legacy',
    company_id = (SELECT min(c.id) FROM companies c WHERE c.account_id = s.account_id),
    plan_version_id = (SELECT v.id FROM plan_versions v WHERE v.plan_id = s.plan_id AND v.version = 1)
WHERE s.kind = 'legacy' AND s.company_id IS NULL
""",
    # 4. a Free subscription for every company of an account that is not closed and has no live tier / trial
    f"""
INSERT INTO account_subscriptions (
    account_id, company_id, plan_id, plan_price_id, plan_code, plan_name_en, plan_name_fr, modules, limits,
    interval_unit, interval_count, amount, currency, status, source, kind, current_period_start, created_by)
SELECT c.account_id, c.id, p.id, NULL, p.code, p.name_en, p.name_fr, '[]'::jsonb, '{{}}'::jsonb,
       'month', 1, 0, 'CAD', 'active', 'free', 'tier', now(), '{BY}'
FROM companies c
JOIN accounts a ON a.id = c.account_id AND a.status <> 'closed'
CROSS JOIN (SELECT id, code, name_en, name_fr FROM plans WHERE code = 'FREE') p
WHERE NOT EXISTS (
    SELECT 1 FROM account_subscriptions s
    WHERE s.company_id = c.id AND s.kind IN ('tier', 'trial') AND s.status IN ('trialing', 'active', 'past_due', 'unpaid')
)
""",
    f"""
INSERT INTO subscription_events (subscription_id, account_id, company_id, event, to_status, by, details)
SELECT s.id, s.account_id, s.company_id, 'free_started', 'active', '{BY}', '{{"backfill": true}}'::jsonb
FROM account_subscriptions s
WHERE s.source = 'free' AND s.created_by = '{BY}'
  AND NOT EXISTS (SELECT 1 FROM subscription_events e WHERE e.subscription_id = s.id AND e.event = 'free_started')
""",
    # 5. memberships of the all_companies users (a seat counts once per company), country, max_companies
    """
INSERT INTO user_companies (account_id, user_id, company_id, all_branches, kind, seat_state)
SELECT u.account_id, u.id, c.id, true, 'internal', 'active'
FROM users u JOIN companies c ON c.account_id = u.account_id
WHERE u.all_companies AND u.deleted_at IS NULL
ON CONFLICT (user_id, company_id) DO NOTHING
""",
    "UPDATE companies SET country = 'CA' WHERE country IS DISTINCT FROM 'CA'",
    """
UPDATE accounts a SET max_companies = n.companies
FROM (SELECT account_id, count(*) AS companies FROM companies GROUP BY account_id) n
WHERE n.account_id = a.id AND a.max_companies <> -1 AND a.max_companies < n.companies
""",
)


def upgrade():
    _expand()
    bind = op.get_bind()
    for statement in BACKFILL:
        bind.execute(sa.text(statement))
    # 6. a tier / trial always has its company (after the backfill: the legacy rows may have none)
    op.create_check_constraint(
        "ck_account_subscriptions_company", "account_subscriptions", "kind = 'legacy' OR company_id IS NOT NULL"
    )


def downgrade():
    bind = op.get_bind()
    for statement in (
        "DELETE FROM subscription_events WHERE subscription_id IN "
        "(SELECT id FROM account_subscriptions WHERE kind <> 'legacy')",
        f"DELETE FROM subscription_events WHERE NOT ({_in('event', OLD_EVENTS)})",
        "DELETE FROM account_subscriptions WHERE kind <> 'legacy'",
        "DELETE FROM user_companies uc USING users u WHERE u.id = uc.user_id AND u.all_companies",
    ):
        bind.execute(sa.text(statement))

    for table in ("billing_events", "usage_events", "usage_buckets", "purchases", "trial_history"):
        op.drop_table(table)
    op.drop_table("checkout_sessions")
    op.drop_table("subscription_items")

    t = "subscription_events"
    op.drop_index("ix_subscription_events_company_at", table_name=t)
    op.drop_constraint("fk_subscription_events_company", t, type_="foreignkey")
    op.drop_constraint("ck_subscription_events_event", t, type_="check")
    op.create_check_constraint("ck_subscription_events_event", t, _in("event", OLD_EVENTS))
    op.drop_column(t, "company_id")

    t = "account_subscriptions"
    op.drop_index("ix_account_subscriptions_plan_version", table_name=t)
    op.drop_index("uq_account_subscriptions_company_live", table_name=t)
    op.drop_index("uq_account_subscriptions_live", table_name=t)
    op.create_index(
        "uq_account_subscriptions_live",
        t,
        ["account_id", "plan_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('active', 'past_due', 'suspended')"),
    )
    op.drop_constraint("uq_account_subscriptions_company_id", t, type_="unique")
    op.drop_constraint("fk_account_subscriptions_version", t, type_="foreignkey")
    op.drop_constraint("fk_account_subscriptions_company", t, type_="foreignkey")
    for name in (
        "ck_account_subscriptions_company",
        "ck_account_subscriptions_price",
        "ck_account_subscriptions_kind",
        "ck_account_subscriptions_source",
        "ck_account_subscriptions_status",
    ):
        op.drop_constraint(name, t, type_="check")
    op.create_check_constraint("ck_account_subscriptions_status", t, OLD_STATUSES)
    op.create_check_constraint("ck_account_subscriptions_source", t, OLD_SOURCES)
    op.alter_column(t, "plan_price_id", existing_type=sa.BigInteger(), nullable=False)
    for col in (
        "payment_failed_at",
        "provider_synced_at",
        "pending_change",
        "billing_anchor",
        "features",
        "plan_version_id",
        "kind",
        "company_id",
    ):
        op.drop_column(t, col)

    for name in ("ck_user_companies_suspended", "ck_user_companies_seat_state", "ck_user_companies_kind"):
        op.drop_constraint(name, "user_companies", type_="check")
    for col in ("suspended_reason", "seat_state", "kind"):
        op.drop_column("user_companies", col)

    op.drop_index("uq_companies_stripe_customer", table_name="companies")
    op.drop_constraint("ck_companies_onboarding_step", "companies", type_="check")
    op.drop_constraint("ck_companies_country", "companies", type_="check")
    for col in (
        "billing_email",
        "stripe_customer_id",
        "onboarding_step",
        "first_objective",
        "staff_range",
        "industry",
        "country",
    ):
        op.drop_column("companies", col)
    op.drop_constraint("ck_accounts_max_companies", "accounts", type_="check")
    op.drop_column("accounts", "max_companies")

    # the backfilled registry rows (the versions stay: 0051 drops them, and a new upgrade reuses them)
    bind.execute(sa.text("DELETE FROM plan_features WHERE feature_key LIKE 'legacy.%'"))
    bind.execute(sa.text("DELETE FROM catalog_features WHERE key LIKE 'legacy.%'"))
