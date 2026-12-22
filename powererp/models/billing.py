"""Plans, their modules, limits and prices, and the subscriptions (docs/decisions/0038 section 5, and the SaaS v2 model of
docs/decisions/0040 sections 2-6).

The operator registers the plans (what they unlock, their limits, their prices); an account subscribes to a plan at
one of its prices. A subscription keeps a snapshot of what was bought (modules, limits, interval, amount), so a later
edit of the plan never changes it. A price that changes is a new row (the old one inactive): the shape of a Stripe
recurring Price. The module and limit keys are checked against the catalogs in the service, not here (they grow).

SaaS v2 (0040): the registry (catalog_categories -> catalog_modules -> catalog_features, history in catalog_history),
plan versions with their features (plan_versions, plan_features), one live tier (or trial) subscription per company
(account_subscriptions.kind tier / trial; the 0038 rows are kind legacy), its seat / warehouse items, checkouts,
trials, usage buckets and events, one-time purchases and the Stripe webhook inbox (billing_events). The company tables
are under row-level security (migration 0052); the catalog and plan tables are global (no company).
"""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base

INTERVAL_UNITS = ("day", "week", "month", "year")
SUBSCRIPTION_STATUSES = ("active", "past_due", "suspended", "cancelled", "expired", "trialing", "unpaid")
SUBSCRIPTION_SOURCES = ("manual", "stripe", "free", "trial")
SUBSCRIPTION_KINDS = ("tier", "trial", "legacy")
# the statuses of a live tier / trial: one per company (uq_account_subscriptions_company_live)
LIVE_TIER_STATUSES = ("trialing", "active", "past_due", "unpaid")
SUBSCRIPTION_EVENTS = (
    "requested",
    "activated",
    "renewed",
    "suspended",
    "resumed",
    "cancelled",
    "expired",
    "stripe",
    # 0040 section 3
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
CURRENCIES = ("CAD",)
# registry and plans (0040 sections 2-3)
RELEASE_STATUSES = ("released", "beta", "unreleased")
FEATURE_KINDS = ("access", "limit", "quota")
FEATURE_PERIODS = ("none", "month", "trial")
METERS = ("quotes", "invoices", "ai_runs")
CATALOG_ENTITIES = ("category", "module", "feature")
PLAN_KINDS = ("tier", "addon", "pack", "onboarding", "enterprise")
PLAN_VERSION_STATUSES = ("draft", "published", "retired")
PRICE_PURPOSES = ("base", "seat", "warehouse", "run_pack", "onboarding")
PRICE_BILLINGS = ("recurring", "one_time")
TAX_BEHAVIORS = ("exclusive", "inclusive")
# subscriptions per company (0040 sections 3-6)
ITEM_PURPOSES = ("seat", "warehouse")
CHECKOUT_KINDS = ("subscription", "change", "run_pack", "onboarding")
CHECKOUT_STATUSES = ("open", "completed", "expired", "cancelled")
TRIAL_OUTCOMES = ("converted", "expired", "cancelled")
BUCKET_SOURCES = ("free", "paid", "trial", "pack")
USAGE_STATES = ("reserved", "consumed", "released")
PURCHASE_PURPOSES = ("run_pack", "onboarding")
PURCHASE_STATUSES = ("pending", "paid", "failed", "refunded")
BILLING_PROVIDERS = ("stripe",)
BILLING_MODES = ("test", "live")
BILLING_EVENT_STATUSES = ("received", "applied", "stale", "ignored", "failed")
FEATURE_KEY = r"^[a-z][a-z0-9_]*(\.[A-Za-z0-9_]+)+$"  # sales.quotes, module.37, agent.A1, limit.seats


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _unique_when_set(name: str, column: str) -> Index:
    """A Stripe id: unique when there is one (null until Stripe is connected)."""
    return Index(name, column, unique=True, postgresql_where=text(f"{column} IS NOT NULL"))


class CatalogCategory(Base):
    """A customer-facing category of modules (0040 §2: sales, finance, people, supply, commerce, manufacturing).
    version: +1 at every console edit (the old row goes to catalog_history)."""

    __tablename__ = "catalog_categories"
    __table_args__ = (
        CheckConstraint("code ~ '^[a-z_]{1,20}$'", name="ck_catalog_categories_code"),
        CheckConstraint("version >= 1", name="ck_catalog_categories_version"),
    )

    code: Mapped[str] = mapped_column(String(20), primary_key=True)
    name_en: Mapped[str] = mapped_column(String(100))
    name_fr: Mapped[str] = mapped_column(String(100))
    sort: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CatalogModule(Base):
    """One of the 42 stable modules (id "01".."42"): its category (null = shared), names, release status
    (unreleased: shown as "coming", never usable), internal (06: never granted by a plan), the module ids it depends on
    (depends_on, a JSON array of ids)."""

    __tablename__ = "catalog_modules"
    __table_args__ = (
        Index("ix_catalog_modules_category", "category_code"),
        CheckConstraint("id ~ '^(0[1-9]|[1-3][0-9]|4[0-2])$'", name="ck_catalog_modules_id"),
        CheckConstraint("key ~ '^[a-z][a-z0-9_]{0,39}$'", name="ck_catalog_modules_key"),
        CheckConstraint(_in("release_status", RELEASE_STATUSES), name="ck_catalog_modules_release_status"),
        CheckConstraint("jsonb_typeof(depends_on) = 'array'", name="ck_catalog_modules_depends_on"),
        CheckConstraint("version >= 1", name="ck_catalog_modules_version"),
    )

    id: Mapped[str] = mapped_column(String(2), primary_key=True)
    key: Mapped[str] = mapped_column(String(40), unique=True)
    category_code: Mapped[str | None] = mapped_column(
        String(20), ForeignKey("catalog_categories.code", name="fk_catalog_modules_category")
    )
    name_en: Mapped[str] = mapped_column(String(150))
    name_fr: Mapped[str] = mapped_column(String(150))
    desc_en: Mapped[str] = mapped_column(Text, default="", server_default="")
    desc_fr: Mapped[str] = mapped_column(Text, default="", server_default="")
    release_status: Mapped[str] = mapped_column(String(12), default="released", server_default="released")
    internal: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    depends_on: Mapped[list] = mapped_column(JSONB, default=list, server_default="[]")
    sort: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CatalogFeature(Base):
    """A feature, the unit of a plan (0040 §2): access (open or not), limit (a count held at any time) or quota (a
    metered amount per period: meter and period are set exactly for a quota). technical_keys: the keys of
    core/modules.py it opens. module_id null: not tied to one module (limit.seats, agent.A1...)."""

    __tablename__ = "catalog_features"
    __table_args__ = (
        Index("ix_catalog_features_module", "module_id"),
        CheckConstraint(f"key ~ '{FEATURE_KEY}'", name="ck_catalog_features_key"),
        CheckConstraint(_in("kind", FEATURE_KINDS), name="ck_catalog_features_kind"),
        CheckConstraint(_in("period", FEATURE_PERIODS), name="ck_catalog_features_period"),
        CheckConstraint(f"meter IS NULL OR {_in('meter', METERS)}", name="ck_catalog_features_meter"),
        CheckConstraint(
            "(kind = 'quota') = (meter IS NOT NULL) AND (kind = 'quota') = (period <> 'none')",
            name="ck_catalog_features_quota",
        ),
        CheckConstraint(_in("release_status", RELEASE_STATUSES), name="ck_catalog_features_release_status"),
        CheckConstraint("jsonb_typeof(technical_keys) = 'array'", name="ck_catalog_features_technical_keys"),
        CheckConstraint("version >= 1", name="ck_catalog_features_version"),
    )

    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    module_id: Mapped[str | None] = mapped_column(
        String(2), ForeignKey("catalog_modules.id", name="fk_catalog_features_module")
    )
    code: Mapped[str] = mapped_column(String(10), default="", server_default="")  # 09A, 09B
    name_en: Mapped[str] = mapped_column(String(150))
    name_fr: Mapped[str] = mapped_column(String(150))
    kind: Mapped[str] = mapped_column(String(6))
    meter: Mapped[str | None] = mapped_column(String(10))
    period: Mapped[str] = mapped_column(String(5), default="none", server_default="none")
    technical_keys: Mapped[list] = mapped_column(JSONB, default=list, server_default="[]")
    release_status: Mapped[str] = mapped_column(String(12), default="released", server_default="released")
    sort: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CatalogHistory(Base):
    """The versions of the registry: every console edit of a category, module or feature writes the row before and
    after it (the spec's versioned Category / Module / Feature)."""

    __tablename__ = "catalog_history"
    __table_args__ = (
        Index("ix_catalog_history_entity", "entity", "entity_key", "version"),
        CheckConstraint(_in("entity", CATALOG_ENTITIES), name="ck_catalog_history_entity"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    entity: Mapped[str] = mapped_column(String(10))
    entity_key: Mapped[str] = mapped_column(String(60))
    version: Mapped[int] = mapped_column(Integer)
    before: Mapped[dict | None] = mapped_column(JSONB)
    after: Mapped[dict | None] = mapped_column(JSONB)
    changed_by_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", name="fk_catalog_history_user", ondelete="SET NULL")
    )
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Plan(Base):
    """A plan: the modules it unlocks (plan_modules), its limits (plan_limits) and its prices (plan_prices); in SaaS v2
    its kind (tier, addon, pack, onboarding, enterprise), tier_rank (0 Free .. 3 Industry, 4 Enterprise), versions
    (plan_versions) and trial terms."""

    __tablename__ = "plans"
    __table_args__ = (
        CheckConstraint("code ~ '^[A-Z0-9_-]{1,30}$'", name="ck_plans_code"),
        _unique_when_set("uq_plans_stripe_product", "stripe_product_id"),
        Index(
            "uq_plans_tier_rank",
            "tier_rank",
            unique=True,
            postgresql_where=text("kind = 'tier' AND tier_rank IS NOT NULL"),
        ),
        CheckConstraint(_in("kind", PLAN_KINDS), name="ck_plans_kind"),
        CheckConstraint("tier_rank BETWEEN 0 AND 4", name="ck_plans_tier_rank"),
        CheckConstraint("tier_rank IS NULL OR kind IN ('tier', 'enterprise')", name="ck_plans_tier_rank_kind"),
        CheckConstraint("trial_days BETWEEN 0 AND 365", name="ck_plans_trial_days"),
        CheckConstraint("NOT trial_eligible OR trial_days > 0", name="ck_plans_trial_eligible"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(30), unique=True)
    name_en: Mapped[str] = mapped_column(String(100))
    name_fr: Mapped[str] = mapped_column(String(100))
    desc_en: Mapped[str] = mapped_column(Text, default="", server_default="")
    desc_fr: Mapped[str] = mapped_column(Text, default="", server_default="")
    public: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")  # shown in My plan
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    sort: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    stripe_product_id: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # SaaS v2 (0040 §3)
    kind: Mapped[str] = mapped_column(String(12), default="tier", server_default="tier")
    tier_rank: Mapped[int | None] = mapped_column(Integer)
    self_service: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    assisted_onboarding: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    trial_days: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    trial_eligible: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")


class PlanVersion(Base):
    """A version of a plan: its features (plan_features) and prices. draft (editable) -> published (at most one per
    plan) -> retired. A change of numbers is a new version; a published version is never edited."""

    __tablename__ = "plan_versions"
    __table_args__ = (
        UniqueConstraint("plan_id", "version", name="uq_plan_versions_plan_version"),
        UniqueConstraint("plan_id", "id", name="uq_plan_versions_plan_id"),  # target of (plan_id, plan_version_id)
        Index("uq_plan_versions_published", "plan_id", unique=True, postgresql_where=text("status = 'published'")),
        CheckConstraint("version >= 1", name="ck_plan_versions_version"),
        CheckConstraint(_in("status", PLAN_VERSION_STATUSES), name="ck_plan_versions_status"),
        CheckConstraint("status = 'draft' OR published_at IS NOT NULL", name="ck_plan_versions_published_at"),
        CheckConstraint(
            "effective_to IS NULL OR effective_from IS NULL OR effective_to > effective_from",
            name="ck_plan_versions_effective",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    plan_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("plans.id", name="fk_plan_versions_plan", ondelete="CASCADE")
    )
    version: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(10), default="draft", server_default="draft")
    effective_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    effective_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    published_by_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", name="fk_plan_versions_published_by", ondelete="SET NULL")
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PlanFeature(Base):
    """A feature a plan version gives: value null for an access feature, the number of a limit / quota (-1 =
    unlimited). A missing access feature = not included."""

    __tablename__ = "plan_features"
    __table_args__ = (
        Index("ix_plan_features_feature", "feature_key"),
        CheckConstraint("value >= -1", name="ck_plan_features_value"),
    )

    plan_version_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("plan_versions.id", name="fk_plan_features_version", ondelete="CASCADE"),
        primary_key=True,
    )
    feature_key: Mapped[str] = mapped_column(
        String(60), ForeignKey("catalog_features.key", name="fk_plan_features_feature"), primary_key=True
    )
    value: Mapped[int | None] = mapped_column(Integer)


class PlanModule(Base):
    """A module a plan unlocks (a key of powererp/core/modules.py)."""

    __tablename__ = "plan_modules"

    plan_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("plans.id", name="fk_plan_modules_plan", ondelete="CASCADE"), primary_key=True
    )
    module: Mapped[str] = mapped_column(String(20), primary_key=True)


class PlanLimit(Base):
    """A limit a plan gives (max_branches, max_users...): -1 = unlimited. Limits of several plans add up."""

    __tablename__ = "plan_limits"
    __table_args__ = (CheckConstraint("value >= -1", name="ck_plan_limits_value"),)

    plan_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("plans.id", name="fk_plan_limits_plan", ondelete="CASCADE"), primary_key=True
    )
    key: Mapped[str] = mapped_column(String(40), primary_key=True)
    value: Mapped[int] = mapped_column(Integer)


class PlanPrice(Base):
    """A price of a plan: an amount every interval_count interval_unit ("every 3 months"). Never changed once
    subscribed: a new amount or interval is a new row."""

    __tablename__ = "plan_prices"
    __table_args__ = (
        Index("ix_plan_prices_plan", "plan_id"),
        Index("ix_plan_prices_version", "plan_version_id", postgresql_where=text("plan_version_id IS NOT NULL")),
        Index("ix_plan_prices_account", "account_id", postgresql_where=text("account_id IS NOT NULL")),
        CheckConstraint(_in("interval_unit", INTERVAL_UNITS), name="ck_plan_prices_interval_unit"),
        CheckConstraint("interval_count BETWEEN 1 AND 365", name="ck_plan_prices_interval_count"),
        CheckConstraint("amount >= 0", name="ck_plan_prices_amount"),
        CheckConstraint(_in("currency", CURRENCIES), name="ck_plan_prices_currency"),
        _unique_when_set("uq_plan_prices_stripe_price", "stripe_price_id"),
        _unique_when_set("uq_plan_prices_lookup_key", "stripe_lookup_key"),
        ForeignKeyConstraint(
            ["plan_id", "plan_version_id"],
            ["plan_versions.plan_id", "plan_versions.id"],
            name="fk_plan_prices_version",
        ),  # never a version of another plan
        CheckConstraint(_in("purpose", PRICE_PURPOSES), name="ck_plan_prices_purpose"),
        CheckConstraint(_in("billing", PRICE_BILLINGS), name="ck_plan_prices_billing"),
        CheckConstraint(
            "(billing = 'recurring' AND interval_unit IS NOT NULL AND interval_count IS NOT NULL) "
            "OR (billing = 'one_time' AND interval_unit IS NULL AND interval_count IS NULL)",
            name="ck_plan_prices_interval",
        ),
        CheckConstraint(
            "(purpose IN ('run_pack', 'onboarding')) = (billing = 'one_time')", name="ck_plan_prices_purpose_billing"
        ),
        CheckConstraint(
            "effective_to IS NULL OR effective_from IS NULL OR effective_to > effective_from",
            name="ck_plan_prices_effective",
        ),
        CheckConstraint(_in("tax_behavior", TAX_BEHAVIORS), name="ck_plan_prices_tax_behavior"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    plan_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("plans.id", name="fk_plan_prices_plan", ondelete="CASCADE")
    )
    # null when billing = one_time (0040 §3)
    interval_unit: Mapped[str | None] = mapped_column(String(5))
    interval_count: Mapped[int | None] = mapped_column(Integer, default=1, server_default="1")
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    currency: Mapped[str] = mapped_column(String(3), default="CAD", server_default="CAD")
    label_en: Mapped[str] = mapped_column(String(100), default="", server_default="")
    label_fr: Mapped[str] = mapped_column(String(100), default="", server_default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    sort: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    stripe_price_id: Mapped[str | None] = mapped_column(String(255))
    # SaaS v2 (0040 §3)
    plan_version_id: Mapped[int | None] = mapped_column(BigInteger)
    purpose: Mapped[str] = mapped_column(String(12), default="base", server_default="base")
    billing: Mapped[str] = mapped_column(String(10), default="recurring", server_default="recurring")
    effective_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    effective_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # a negotiated (Enterprise) price of one account: never touched by the seed
    account_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("accounts.id", name="fk_plan_prices_account"))
    tax_behavior: Mapped[str] = mapped_column(String(10), default="exclusive", server_default="exclusive")
    stripe_lookup_key: Mapped[str | None] = mapped_column(String(200))  # the allowlist of Stripe prices


class AccountSubscription(Base):
    """A plan subscribed to, at one price, with the snapshot of what was bought. ended_at: when it stopped giving write
    access (the start of the read-only window).

    kind legacy (0038): a plan of an account (company_id = its main company after migration 0052), one live
    (active, past_due, suspended) per plan and account. kind tier / trial (0040 §4): the tier of one company, at most
    one live (trialing, active, past_due, unpaid) per company; Free and the trial have no price (plan_price_id null).
    features: the snapshot of the plan version's features and the items (null: not pinned yet, follows the published
    version of the plan)."""

    __tablename__ = "account_subscriptions"
    __table_args__ = (
        Index(
            "uq_account_subscriptions_live",
            "account_id",
            "plan_id",
            unique=True,
            postgresql_where=text("kind = 'legacy' AND status IN ('active', 'past_due', 'suspended')"),
        ),
        Index(
            "uq_account_subscriptions_company_live",
            "company_id",
            unique=True,
            postgresql_where=text(
                "kind IN ('tier', 'trial') AND status IN ('trialing', 'active', 'past_due', 'unpaid')"
            ),
        ),
        UniqueConstraint("company_id", "id", name="uq_account_subscriptions_company_id"),  # target of the items
        Index("ix_account_subscriptions_account", "account_id"),
        Index(
            "ix_account_subscriptions_plan_version",
            "plan_version_id",
            postgresql_where=text("plan_version_id IS NOT NULL"),
        ),
        ForeignKeyConstraint(
            ["account_id", "company_id"],
            ["companies.account_id", "companies.id"],
            name="fk_account_subscriptions_company",
        ),  # never a company of another account
        ForeignKeyConstraint(
            ["plan_id", "plan_version_id"],
            ["plan_versions.plan_id", "plan_versions.id"],
            name="fk_account_subscriptions_version",
        ),  # never a version of another plan
        CheckConstraint(_in("kind", SUBSCRIPTION_KINDS), name="ck_account_subscriptions_kind"),
        CheckConstraint("kind = 'legacy' OR company_id IS NOT NULL", name="ck_account_subscriptions_company"),
        CheckConstraint(
            "plan_price_id IS NOT NULL OR source IN ('free', 'trial')", name="ck_account_subscriptions_price"
        ),
        Index(
            "ix_account_subscriptions_period",
            "current_period_end",
            postgresql_where=text("status IN ('active', 'past_due')"),
        ),
        CheckConstraint(_in("status", SUBSCRIPTION_STATUSES), name="ck_account_subscriptions_status"),
        CheckConstraint(_in("source", SUBSCRIPTION_SOURCES), name="ck_account_subscriptions_source"),
        CheckConstraint(_in("interval_unit", INTERVAL_UNITS), name="ck_account_subscriptions_interval_unit"),
        CheckConstraint("interval_count BETWEEN 1 AND 365", name="ck_account_subscriptions_interval_count"),
        CheckConstraint("amount >= 0", name="ck_account_subscriptions_amount"),
        CheckConstraint(_in("currency", CURRENCIES), name="ck_account_subscriptions_currency"),
        _unique_when_set("uq_account_subscriptions_stripe_subscription", "stripe_subscription_id"),
        _unique_when_set("uq_account_subscriptions_stripe_item", "stripe_subscription_item_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("accounts.id", name="fk_account_subscriptions_account")
    )
    plan_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("plans.id", name="fk_account_subscriptions_plan", ondelete="RESTRICT")
    )
    plan_price_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("plan_prices.id", name="fk_account_subscriptions_price", ondelete="RESTRICT")
    )
    # snapshot of what was bought
    plan_code: Mapped[str] = mapped_column(String(30))
    plan_name_en: Mapped[str] = mapped_column(String(100))
    plan_name_fr: Mapped[str] = mapped_column(String(100))
    modules: Mapped[list] = mapped_column(JSONB, default=list, server_default="[]")
    limits: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    interval_unit: Mapped[str] = mapped_column(String(5))
    interval_count: Mapped[int] = mapped_column(Integer)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    currency: Mapped[str] = mapped_column(String(3), default="CAD", server_default="CAD")
    # state
    status: Mapped[str] = mapped_column(String(10), default="active", server_default="active")
    source: Mapped[str] = mapped_column(String(10), default="manual", server_default="manual")
    current_period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    current_period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # null = open-ended
    cancel_at_period_end: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    stripe_subscription_id: Mapped[str | None] = mapped_column(String(255))
    stripe_subscription_item_id: Mapped[str | None] = mapped_column(String(255))
    notes: Mapped[str] = mapped_column(Text, default="", server_default="")
    created_by: Mapped[str] = mapped_column(String(80), default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # SaaS v2 (0040 §3): the company that carries a tier / trial
    company_id: Mapped[int | None] = mapped_column(BigInteger)
    kind: Mapped[str] = mapped_column(String(8), default="legacy", server_default="legacy")
    plan_version_id: Mapped[int | None] = mapped_column(BigInteger)
    features: Mapped[dict | None] = mapped_column(JSONB)
    billing_anchor: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    pending_change: Mapped[dict | None] = mapped_column(JSONB)  # scheduled downgrade / interval / quantities
    provider_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    payment_failed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SubscriptionEvent(Base):
    """The history of the subscriptions of an account: requests (no subscription yet), activations, renewals,
    suspensions... and later the Stripe events (stripe_event_id: the webhook's idempotency)."""

    __tablename__ = "subscription_events"
    __table_args__ = (
        Index("ix_subscription_events_account_at", "account_id", "at"),
        Index("ix_subscription_events_subscription_at", "subscription_id", "at"),
        Index("ix_subscription_events_company_at", "company_id", "at", postgresql_where=text("company_id IS NOT NULL")),
        CheckConstraint(_in("event", SUBSCRIPTION_EVENTS), name="ck_subscription_events_event"),
        _unique_when_set("uq_subscription_events_stripe_event", "stripe_event_id"),
        ForeignKeyConstraint(
            ["account_id", "company_id"],
            ["companies.account_id", "companies.id"],
            name="fk_subscription_events_company",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    subscription_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("account_subscriptions.id", name="fk_subscription_events_subscription", ondelete="RESTRICT"),
    )
    account_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("accounts.id", name="fk_subscription_events_account")
    )
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    event: Mapped[str] = mapped_column(String(20))
    from_status: Mapped[str] = mapped_column(String(10), default="", server_default="")
    to_status: Mapped[str] = mapped_column(String(10), default="", server_default="")
    by: Mapped[str] = mapped_column(String(80), default="", server_default="")  # user name, stripe, system
    details: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    stripe_event_id: Mapped[str | None] = mapped_column(String(255))
    company_id: Mapped[int | None] = mapped_column(BigInteger)  # 0040: the company of a tier / trial event


# ---------------------------------------------------------------- subscriptions per company (0040 §3-§6)
# Every table below with a company_id is under row-level security (migration 0052); the composite foreign keys
# (company_id, x) -> (company_id, id) make the database refuse a link to another company's row.


class SubscriptionItem(Base):
    """The extra seats or warehouses of a tier subscription (quantity above what the plan includes); pending_quantity:
    the quantity of a scheduled change (applied at renewal)."""

    __tablename__ = "subscription_items"
    __table_args__ = (
        UniqueConstraint("company_id", "subscription_id", "purpose", name="uq_subscription_items_purpose"),
        _unique_when_set("uq_subscription_items_stripe_item", "stripe_subscription_item_id"),
        ForeignKeyConstraint(
            ["company_id", "subscription_id"],
            ["account_subscriptions.company_id", "account_subscriptions.id"],
            name="fk_subscription_items_subscription",
            ondelete="CASCADE",
        ),
        CheckConstraint(_in("purpose", ITEM_PURPOSES), name="ck_subscription_items_purpose"),
        CheckConstraint("quantity >= 0", name="ck_subscription_items_quantity"),
        CheckConstraint("pending_quantity >= 0", name="ck_subscription_items_pending_quantity"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    company_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("companies.id", name="fk_subscription_items_company")
    )
    subscription_id: Mapped[int] = mapped_column(BigInteger)
    plan_price_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("plan_prices.id", name="fk_subscription_items_price", ondelete="RESTRICT")
    )
    purpose: Mapped[str] = mapped_column(String(10))
    quantity: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    pending_quantity: Mapped[int | None] = mapped_column(Integer)
    stripe_subscription_item_id: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CheckoutSession(Base):
    """A Stripe Checkout started by a company (id: the Stripe idempotency key). At most one open subscription / change
    checkout per company (409 checkout_open). request / quote: what was asked and the quote shown."""

    __tablename__ = "checkout_sessions"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_checkout_sessions_company_id"),  # target of purchases
        Index("ix_checkout_sessions_company", "company_id", "created_at"),
        Index(
            "uq_checkout_sessions_open",
            "company_id",
            unique=True,
            postgresql_where=text("status = 'open' AND kind IN ('subscription', 'change')"),
        ),
        _unique_when_set("uq_checkout_sessions_stripe_session", "stripe_session_id"),
        CheckConstraint(_in("kind", CHECKOUT_KINDS), name="ck_checkout_sessions_kind"),
        CheckConstraint(_in("status", CHECKOUT_STATUSES), name="ck_checkout_sessions_status"),
    )

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True, server_default=text("gen_random_uuid()"))
    company_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("companies.id", name="fk_checkout_sessions_company"))
    requested_by_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", name="fk_checkout_sessions_user", ondelete="SET NULL")
    )
    kind: Mapped[str] = mapped_column(String(12))
    request: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    quote: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    stripe_session_id: Mapped[str | None] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(10), default="open", server_default="open")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TrialHistory(Base):
    """The Business trial of a company: once per company (company_id UNIQUE: 409 trial_used). outcome and ended_at
    are set together; notices: {"d7": ts, "d23": ts, "d28": ts} (each sent once)."""

    __tablename__ = "trial_history"
    __table_args__ = (
        UniqueConstraint("company_id", name="uq_trial_history_company"),
        Index("ix_trial_history_running", "ends_at", postgresql_where=text("ended_at IS NULL")),
        ForeignKeyConstraint(
            ["account_id", "company_id"],
            ["companies.account_id", "companies.id"],
            name="fk_trial_history_company",
        ),
        CheckConstraint("ends_at > started_at", name="ck_trial_history_ends"),
        CheckConstraint(f"outcome IS NULL OR {_in('outcome', TRIAL_OUTCOMES)}", name="ck_trial_history_outcome"),
        CheckConstraint("(outcome IS NULL) = (ended_at IS NULL)", name="ck_trial_history_ended"),
        CheckConstraint("jsonb_typeof(notices) = 'object'", name="ck_trial_history_notices"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    company_id: Mapped[int] = mapped_column(BigInteger)
    account_id: Mapped[int] = mapped_column(BigInteger)
    plan_version_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("plan_versions.id", name="fk_trial_history_version", ondelete="RESTRICT")
    )
    started_by_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", name="fk_trial_history_user", ondelete="SET NULL")
    )
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    outcome: Mapped[str | None] = mapped_column(String(10))
    notices: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")


class Purchase(Base):
    """A one-time purchase of a company (a run pack, an onboarding fee), confirmed by the owner each time."""

    __tablename__ = "purchases"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_purchases_company_id"),  # target of the pack buckets
        Index("ix_purchases_company", "company_id", "created_at"),
        _unique_when_set("uq_purchases_stripe_payment_intent", "stripe_payment_intent_id"),
        ForeignKeyConstraint(
            ["company_id", "checkout_session_id"],
            ["checkout_sessions.company_id", "checkout_sessions.id"],
            name="fk_purchases_checkout",
        ),
        CheckConstraint(_in("purpose", PURCHASE_PURPOSES), name="ck_purchases_purpose"),
        CheckConstraint("quantity > 0", name="ck_purchases_quantity"),
        CheckConstraint("amount >= 0", name="ck_purchases_amount"),
        CheckConstraint(_in("currency", CURRENCIES), name="ck_purchases_currency"),
        CheckConstraint(_in("status", PURCHASE_STATUSES), name="ck_purchases_status"),
        CheckConstraint("status <> 'paid' OR paid_at IS NOT NULL", name="ck_purchases_paid_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    company_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("companies.id", name="fk_purchases_company"))
    plan_price_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("plan_prices.id", name="fk_purchases_price", ondelete="RESTRICT")
    )
    purpose: Mapped[str] = mapped_column(String(12))
    quantity: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    currency: Mapped[str] = mapped_column(String(3), default="CAD", server_default="CAD")
    status: Mapped[str] = mapped_column(String(10), default="pending", server_default="pending")
    confirmed_by_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", name="fk_purchases_user", ondelete="SET NULL")
    )  # the owner who confirmed it
    checkout_session_id: Mapped[str | None] = mapped_column(UUID(as_uuid=False))
    stripe_payment_intent_id: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class UsageBucket(Base):
    """An allowance of a meter for a period (0040 §6): included (free / paid / trial) or a pack (purchase_id). The
    CHECK keeps the balance from going negative: a consume is one conditional UPDATE (used + reserved < allowance)."""

    __tablename__ = "usage_buckets"
    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "meter",
            "source",
            "period_start",
            "purchase_id",
            name="uq_usage_buckets_period",
            postgresql_nulls_not_distinct=True,
        ),
        UniqueConstraint("company_id", "id", name="uq_usage_buckets_company_id"),  # target of the events
        Index("ix_usage_buckets_meter_end", "company_id", "meter", "period_end"),
        ForeignKeyConstraint(
            ["company_id", "purchase_id"],
            ["purchases.company_id", "purchases.id"],
            name="fk_usage_buckets_purchase",
        ),
        CheckConstraint(_in("meter", METERS), name="ck_usage_buckets_meter"),
        CheckConstraint(_in("source", BUCKET_SOURCES), name="ck_usage_buckets_source"),
        CheckConstraint("period_end > period_start", name="ck_usage_buckets_period"),
        CheckConstraint("allowance >= 0", name="ck_usage_buckets_allowance"),
        CheckConstraint(
            "used >= 0 AND reserved >= 0 AND used + reserved <= allowance", name="ck_usage_buckets_balance"
        ),
        CheckConstraint("(source = 'pack') = (purchase_id IS NOT NULL)", name="ck_usage_buckets_pack"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    company_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("companies.id", name="fk_usage_buckets_company"))
    meter: Mapped[str] = mapped_column(String(10))
    source: Mapped[str] = mapped_column(String(5))
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    allowance: Mapped[int] = mapped_column(Integer)
    used: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    reserved: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    purchase_id: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class UsageEvent(Base):
    """One use of a meter: reserved -> consumed (finalize) or released. request_id is unique per company and meter:
    a retry of a consumed request returns the stored result (result_ref) and charges nothing."""

    __tablename__ = "usage_events"
    __table_args__ = (
        UniqueConstraint("company_id", "meter", "request_id", name="uq_usage_events_request"),
        Index("ix_usage_events_company_meter_at", "company_id", "meter", "reserved_at"),
        Index("ix_usage_events_bucket", "company_id", "bucket_id"),
        Index("ix_usage_events_reserved", "reserved_at", postgresql_where=text("state = 'reserved'")),
        ForeignKeyConstraint(
            ["company_id", "bucket_id"],
            ["usage_buckets.company_id", "usage_buckets.id"],
            name="fk_usage_events_bucket",
        ),
        CheckConstraint(_in("meter", METERS), name="ck_usage_events_meter"),
        CheckConstraint(_in("state", USAGE_STATES), name="ck_usage_events_state"),
        CheckConstraint("quantity > 0", name="ck_usage_events_quantity"),
        CheckConstraint("(state = 'reserved') = (finalized_at IS NULL)", name="ck_usage_events_finalized"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    company_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("companies.id", name="fk_usage_events_company"))
    meter: Mapped[str] = mapped_column(String(10))
    request_id: Mapped[str] = mapped_column(String(128))
    bucket_id: Mapped[int] = mapped_column(BigInteger)
    quantity: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    state: Mapped[str] = mapped_column(String(10), default="reserved", server_default="reserved")
    ref_type: Mapped[str] = mapped_column(String(30), default="", server_default="")
    ref_id: Mapped[str] = mapped_column(String(64), default="", server_default="")
    result_ref: Mapped[str] = mapped_column(String(255), default="", server_default="")
    user_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", name="fk_usage_events_user", ondelete="SET NULL")
    )
    reserved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finalized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class BillingEvent(Base):
    """The webhook inbox (0040 §9): one row per provider event (event_id UNIQUE: a replay is a no-op). Global (not
    under row-level security): company_id is filled once the event is matched to a company."""

    __tablename__ = "billing_events"
    __table_args__ = (
        UniqueConstraint("event_id", name="uq_billing_events_event"),
        Index(
            "ix_billing_events_attention",
            "status",
            "received_at",
            postgresql_where=text("status IN ('failed', 'stale')"),
        ),
        Index(
            "ix_billing_events_company", "company_id", "received_at", postgresql_where=text("company_id IS NOT NULL")
        ),
        CheckConstraint(_in("provider", BILLING_PROVIDERS), name="ck_billing_events_provider"),
        CheckConstraint(_in("mode", BILLING_MODES), name="ck_billing_events_mode"),
        CheckConstraint(_in("status", BILLING_EVENT_STATUSES), name="ck_billing_events_status"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    provider: Mapped[str] = mapped_column(String(10), default="stripe", server_default="stripe")
    event_id: Mapped[str] = mapped_column(String(255))
    type: Mapped[str] = mapped_column(String(100))
    mode: Mapped[str] = mapped_column(String(4))
    provider_created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(10), default="received", server_default="received")
    company_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("companies.id", name="fk_billing_events_company")
    )
    object_id: Mapped[str] = mapped_column(String(255), default="", server_default="")
    error: Mapped[str] = mapped_column(Text, default="", server_default="")
