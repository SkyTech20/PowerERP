"""Plans, their modules, limits and prices, and the subscriptions of the accounts (docs/decisions/0038 section 5).

The operator registers the plans (what they unlock, their limits, their prices); an account subscribes to a plan at
one of its prices. A subscription keeps a snapshot of what was bought (modules, limits, interval, amount), so a later
edit of the plan never changes it. A price that changes is a new row (the old one inactive): the shape of a Stripe
recurring Price. The module and limit keys are checked against the catalogs in the service, not here (they grow).
"""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base

INTERVAL_UNITS = ("day", "week", "month", "year")
SUBSCRIPTION_STATUSES = ("active", "past_due", "suspended", "cancelled", "expired")
SUBSCRIPTION_SOURCES = ("manual", "stripe")
SUBSCRIPTION_EVENTS = ("requested", "activated", "renewed", "suspended", "resumed", "cancelled", "expired", "stripe")
CURRENCIES = ("CAD",)


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _unique_when_set(name: str, column: str) -> Index:
    """A Stripe id: unique when there is one (null until Stripe is connected)."""
    return Index(name, column, unique=True, postgresql_where=text(f"{column} IS NOT NULL"))


class Plan(Base):
    """A plan: the modules it unlocks (plan_modules), its limits (plan_limits) and its prices (plan_prices)."""

    __tablename__ = "plans"
    __table_args__ = (
        CheckConstraint("code ~ '^[A-Z0-9_-]{1,30}$'", name="ck_plans_code"),
        _unique_when_set("uq_plans_stripe_product", "stripe_product_id"),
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
        CheckConstraint(_in("interval_unit", INTERVAL_UNITS), name="ck_plan_prices_interval_unit"),
        CheckConstraint("interval_count BETWEEN 1 AND 365", name="ck_plan_prices_interval_count"),
        CheckConstraint("amount >= 0", name="ck_plan_prices_amount"),
        CheckConstraint(_in("currency", CURRENCIES), name="ck_plan_prices_currency"),
        _unique_when_set("uq_plan_prices_stripe_price", "stripe_price_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    plan_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("plans.id", name="fk_plan_prices_plan", ondelete="CASCADE")
    )
    interval_unit: Mapped[str] = mapped_column(String(5))
    interval_count: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    currency: Mapped[str] = mapped_column(String(3), default="CAD", server_default="CAD")
    label_en: Mapped[str] = mapped_column(String(100), default="", server_default="")
    label_fr: Mapped[str] = mapped_column(String(100), default="", server_default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    sort: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    stripe_price_id: Mapped[str | None] = mapped_column(String(255))


class AccountSubscription(Base):
    """A plan an account subscribed to, at one price, with the snapshot of what was bought. One live subscription
    (active, past_due, suspended) per plan and account. ended_at: when it stopped giving write access (the start of
    the read-only window)."""

    __tablename__ = "account_subscriptions"
    __table_args__ = (
        Index(
            "uq_account_subscriptions_live",
            "account_id",
            "plan_id",
            unique=True,
            postgresql_where=text("status IN ('active', 'past_due', 'suspended')"),
        ),
        Index("ix_account_subscriptions_account", "account_id"),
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
    plan_price_id: Mapped[int] = mapped_column(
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


class SubscriptionEvent(Base):
    """The history of the subscriptions of an account: requests (no subscription yet), activations, renewals,
    suspensions... and later the Stripe events (stripe_event_id: the webhook's idempotency)."""

    __tablename__ = "subscription_events"
    __table_args__ = (
        Index("ix_subscription_events_account_at", "account_id", "at"),
        Index("ix_subscription_events_subscription_at", "subscription_id", "at"),
        CheckConstraint(_in("event", SUBSCRIPTION_EVENTS), name="ck_subscription_events_event"),
        _unique_when_set("uq_subscription_events_stripe_event", "stripe_event_id"),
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
