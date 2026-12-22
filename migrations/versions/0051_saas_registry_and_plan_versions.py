"""SaaS v2, step "expand" 1 (docs/decisions/0040 §2-§3 and §15, task T1): the registry and the plan versions.

- catalog_categories (code [a-z_]{1,20}), catalog_modules (id "01".."42", key, category null = shared, release status
  released / beta / unreleased, internal, depends_on JSON array), catalog_features (key, module null, kind access /
  limit / quota: meter and period set exactly for a quota, technical_keys JSON array), catalog_history (the row before
  and after each console edit). Every registry row has a version (>= 1).
- plans: kind (tier, addon, pack, onboarding, enterprise; the 0038 plans become tier), tier_rank 0..4 (unique among
  the tiers, only a tier or enterprise has one), self_service, assisted_onboarding, trial_days 0..365, trial_eligible
  (needs trial_days > 0).
- plan_versions: version >= 1 unique per plan, status draft / published / retired, at most one published per plan
  (partial unique), published_at set once out of draft; (plan_id, id) unique: the target of the composite foreign keys
  that keep a price / subscription on a version of its own plan.
- plan_features (plan_version_id, feature_key, value >= -1 or null): the unit of a plan version.
- plan_prices: plan_version_id (composite FK (plan_id, plan_version_id)), purpose base / seat / warehouse / run_pack /
  onboarding, billing recurring / one_time (the interval columns null exactly for one_time, and one_time exactly for
  run_pack / onboarding), effective_from / effective_to, account_id (a negotiated Enterprise price), tax_behavior
  (exclusive), stripe_lookup_key (unique when set: the allowlist of Stripe prices). interval_unit / interval_count
  become nullable (the existing rows are recurring: they keep their values).

Global tables (no company_id, no row-level security): read by every company, written by the platform operator. No
data here: the backfill (plan_modules / plan_limits -> version 1) is in 0052, the seed is task T3.

Downgrade: the new tables and columns go; the one-time prices of the registry seed (lookup key, no account) are
deleted (the seed makes them again); it stops when another one-time price exists (its interval cannot be made up).

Revision ID: 0051
Revises: 0050
Create Date: 2026-12-22
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0051"
down_revision = "0050"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)
JSONB = postgresql.JSONB(astext_type=sa.Text())
FEATURE_KEY = r"^[a-z][a-z0-9_]*(\.[A-Za-z0-9_]+)+$"


def _now():
    return sa.Column("updated_at", TS, server_default=sa.text("now()"), nullable=False)


def upgrade():
    op.create_table(
        "catalog_categories",
        sa.Column("code", sa.String(length=20), nullable=False),
        sa.Column("name_en", sa.String(length=100), nullable=False),
        sa.Column("name_fr", sa.String(length=100), nullable=False),
        sa.Column("sort", sa.Integer(), server_default="0", nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        _now(),
        sa.CheckConstraint("code ~ '^[a-z_]{1,20}$'", name="ck_catalog_categories_code"),
        sa.CheckConstraint("version >= 1", name="ck_catalog_categories_version"),
        sa.PrimaryKeyConstraint("code"),
    )
    op.create_table(
        "catalog_modules",
        sa.Column("id", sa.String(length=2), nullable=False),
        sa.Column("key", sa.String(length=40), nullable=False),
        sa.Column("category_code", sa.String(length=20), nullable=True),
        sa.Column("name_en", sa.String(length=150), nullable=False),
        sa.Column("name_fr", sa.String(length=150), nullable=False),
        sa.Column("desc_en", sa.Text(), server_default="", nullable=False),
        sa.Column("desc_fr", sa.Text(), server_default="", nullable=False),
        sa.Column("release_status", sa.String(length=12), server_default="released", nullable=False),
        sa.Column("internal", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("depends_on", JSONB, server_default="[]", nullable=False),
        sa.Column("sort", sa.Integer(), server_default="0", nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        _now(),
        sa.CheckConstraint("id ~ '^(0[1-9]|[1-3][0-9]|4[0-2])$'", name="ck_catalog_modules_id"),
        sa.CheckConstraint("key ~ '^[a-z][a-z0-9_]{0,39}$'", name="ck_catalog_modules_key"),
        sa.CheckConstraint(
            "release_status IN ('released', 'beta', 'unreleased')", name="ck_catalog_modules_release_status"
        ),
        sa.CheckConstraint("jsonb_typeof(depends_on) = 'array'", name="ck_catalog_modules_depends_on"),
        sa.CheckConstraint("version >= 1", name="ck_catalog_modules_version"),
        sa.ForeignKeyConstraint(["category_code"], ["catalog_categories.code"], name="fk_catalog_modules_category"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("key"),
    )
    op.create_index("ix_catalog_modules_category", "catalog_modules", ["category_code"])
    op.create_table(
        "catalog_features",
        sa.Column("key", sa.String(length=60), nullable=False),
        sa.Column("module_id", sa.String(length=2), nullable=True),
        sa.Column("code", sa.String(length=10), server_default="", nullable=False),
        sa.Column("name_en", sa.String(length=150), nullable=False),
        sa.Column("name_fr", sa.String(length=150), nullable=False),
        sa.Column("kind", sa.String(length=6), nullable=False),
        sa.Column("meter", sa.String(length=10), nullable=True),
        sa.Column("period", sa.String(length=5), server_default="none", nullable=False),
        sa.Column("technical_keys", JSONB, server_default="[]", nullable=False),
        sa.Column("release_status", sa.String(length=12), server_default="released", nullable=False),
        sa.Column("sort", sa.Integer(), server_default="0", nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        _now(),
        sa.CheckConstraint(f"key ~ '{FEATURE_KEY}'", name="ck_catalog_features_key"),
        sa.CheckConstraint("kind IN ('access', 'limit', 'quota')", name="ck_catalog_features_kind"),
        sa.CheckConstraint("period IN ('none', 'month', 'trial')", name="ck_catalog_features_period"),
        sa.CheckConstraint(
            "meter IS NULL OR meter IN ('quotes', 'invoices', 'ai_runs')", name="ck_catalog_features_meter"
        ),
        sa.CheckConstraint(
            "(kind = 'quota') = (meter IS NOT NULL) AND (kind = 'quota') = (period <> 'none')",
            name="ck_catalog_features_quota",
        ),
        sa.CheckConstraint(
            "release_status IN ('released', 'beta', 'unreleased')", name="ck_catalog_features_release_status"
        ),
        sa.CheckConstraint("jsonb_typeof(technical_keys) = 'array'", name="ck_catalog_features_technical_keys"),
        sa.CheckConstraint("version >= 1", name="ck_catalog_features_version"),
        sa.ForeignKeyConstraint(["module_id"], ["catalog_modules.id"], name="fk_catalog_features_module"),
        sa.PrimaryKeyConstraint("key"),
    )
    op.create_index("ix_catalog_features_module", "catalog_features", ["module_id"])
    op.create_table(
        "catalog_history",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("entity", sa.String(length=10), nullable=False),
        sa.Column("entity_key", sa.String(length=60), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("before", JSONB, nullable=True),
        sa.Column("after", JSONB, nullable=True),
        sa.Column("changed_by_id", sa.BigInteger(), nullable=True),
        sa.Column("at", TS, server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("entity IN ('category', 'module', 'feature')", name="ck_catalog_history_entity"),
        sa.ForeignKeyConstraint(["changed_by_id"], ["users.id"], name="fk_catalog_history_user", ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_catalog_history_entity", "catalog_history", ["entity", "entity_key", "version"])

    # plans: kind, rank and trial terms
    op.add_column("plans", sa.Column("kind", sa.String(length=12), server_default="tier", nullable=False))
    op.add_column("plans", sa.Column("tier_rank", sa.Integer(), nullable=True))
    op.add_column("plans", sa.Column("self_service", sa.Boolean(), server_default="false", nullable=False))
    op.add_column("plans", sa.Column("assisted_onboarding", sa.Boolean(), server_default="false", nullable=False))
    op.add_column("plans", sa.Column("trial_days", sa.Integer(), server_default="0", nullable=False))
    op.add_column("plans", sa.Column("trial_eligible", sa.Boolean(), server_default="false", nullable=False))
    op.create_check_constraint(
        "ck_plans_kind", "plans", "kind IN ('tier', 'addon', 'pack', 'onboarding', 'enterprise')"
    )
    op.create_check_constraint("ck_plans_tier_rank", "plans", "tier_rank BETWEEN 0 AND 4")
    op.create_check_constraint(
        "ck_plans_tier_rank_kind", "plans", "tier_rank IS NULL OR kind IN ('tier', 'enterprise')"
    )
    op.create_check_constraint("ck_plans_trial_days", "plans", "trial_days BETWEEN 0 AND 365")
    op.create_check_constraint("ck_plans_trial_eligible", "plans", "NOT trial_eligible OR trial_days > 0")
    op.create_index(
        "uq_plans_tier_rank",
        "plans",
        ["tier_rank"],
        unique=True,
        postgresql_where=sa.text("kind = 'tier' AND tier_rank IS NOT NULL"),
    )

    op.create_table(
        "plan_versions",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("plan_id", sa.BigInteger(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=10), server_default="draft", nullable=False),
        sa.Column("effective_from", TS, nullable=True),
        sa.Column("effective_to", TS, nullable=True),
        sa.Column("published_by_id", sa.BigInteger(), nullable=True),
        sa.Column("published_at", TS, nullable=True),
        sa.Column("created_at", TS, server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("version >= 1", name="ck_plan_versions_version"),
        sa.CheckConstraint("status IN ('draft', 'published', 'retired')", name="ck_plan_versions_status"),
        sa.CheckConstraint("status = 'draft' OR published_at IS NOT NULL", name="ck_plan_versions_published_at"),
        sa.CheckConstraint(
            "effective_to IS NULL OR effective_from IS NULL OR effective_to > effective_from",
            name="ck_plan_versions_effective",
        ),
        sa.ForeignKeyConstraint(["plan_id"], ["plans.id"], name="fk_plan_versions_plan", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["published_by_id"], ["users.id"], name="fk_plan_versions_published_by", ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("plan_id", "version", name="uq_plan_versions_plan_version"),
        sa.UniqueConstraint("plan_id", "id", name="uq_plan_versions_plan_id"),
    )
    op.create_index(
        "uq_plan_versions_published",
        "plan_versions",
        ["plan_id"],
        unique=True,
        postgresql_where=sa.text("status = 'published'"),
    )
    op.create_table(
        "plan_features",
        sa.Column("plan_version_id", sa.BigInteger(), nullable=False),
        sa.Column("feature_key", sa.String(length=60), nullable=False),
        sa.Column("value", sa.Integer(), nullable=True),
        sa.CheckConstraint("value >= -1", name="ck_plan_features_value"),
        sa.ForeignKeyConstraint(
            ["plan_version_id"], ["plan_versions.id"], name="fk_plan_features_version", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["feature_key"], ["catalog_features.key"], name="fk_plan_features_feature"),
        sa.PrimaryKeyConstraint("plan_version_id", "feature_key"),
    )
    op.create_index("ix_plan_features_feature", "plan_features", ["feature_key"])

    # plan_prices: version, purpose, billing, effective dates, negotiated account, tax behaviour, lookup key
    op.add_column("plan_prices", sa.Column("plan_version_id", sa.BigInteger(), nullable=True))
    op.add_column("plan_prices", sa.Column("purpose", sa.String(length=12), server_default="base", nullable=False))
    op.add_column("plan_prices", sa.Column("billing", sa.String(length=10), server_default="recurring", nullable=False))
    op.add_column("plan_prices", sa.Column("effective_from", TS, nullable=True))
    op.add_column("plan_prices", sa.Column("effective_to", TS, nullable=True))
    op.add_column("plan_prices", sa.Column("account_id", sa.BigInteger(), nullable=True))
    op.add_column(
        "plan_prices", sa.Column("tax_behavior", sa.String(length=10), server_default="exclusive", nullable=False)
    )
    op.add_column("plan_prices", sa.Column("stripe_lookup_key", sa.String(length=200), nullable=True))
    op.alter_column("plan_prices", "interval_unit", existing_type=sa.String(length=5), nullable=True)
    op.alter_column(
        "plan_prices", "interval_count", existing_type=sa.Integer(), existing_server_default="1", nullable=True
    )
    op.create_foreign_key(
        "fk_plan_prices_version",
        "plan_prices",
        "plan_versions",
        ["plan_id", "plan_version_id"],
        ["plan_id", "id"],
    )
    op.create_foreign_key("fk_plan_prices_account", "plan_prices", "accounts", ["account_id"], ["id"])
    op.create_check_constraint(
        "ck_plan_prices_purpose", "plan_prices", "purpose IN ('base', 'seat', 'warehouse', 'run_pack', 'onboarding')"
    )
    op.create_check_constraint("ck_plan_prices_billing", "plan_prices", "billing IN ('recurring', 'one_time')")
    op.create_check_constraint(
        "ck_plan_prices_interval",
        "plan_prices",
        "(billing = 'recurring' AND interval_unit IS NOT NULL AND interval_count IS NOT NULL) "
        "OR (billing = 'one_time' AND interval_unit IS NULL AND interval_count IS NULL)",
    )
    op.create_check_constraint(
        "ck_plan_prices_purpose_billing",
        "plan_prices",
        "(purpose IN ('run_pack', 'onboarding')) = (billing = 'one_time')",
    )
    op.create_check_constraint(
        "ck_plan_prices_effective",
        "plan_prices",
        "effective_to IS NULL OR effective_from IS NULL OR effective_to > effective_from",
    )
    op.create_check_constraint(
        "ck_plan_prices_tax_behavior", "plan_prices", "tax_behavior IN ('exclusive', 'inclusive')"
    )
    op.create_index(
        "ix_plan_prices_version",
        "plan_prices",
        ["plan_version_id"],
        postgresql_where=sa.text("plan_version_id IS NOT NULL"),
    )
    op.create_index(
        "ix_plan_prices_account", "plan_prices", ["account_id"], postgresql_where=sa.text("account_id IS NOT NULL")
    )
    op.create_index(
        "uq_plan_prices_lookup_key",
        "plan_prices",
        ["stripe_lookup_key"],
        unique=True,
        postgresql_where=sa.text("stripe_lookup_key IS NOT NULL"),
    )


def downgrade():
    # the one-time prices of the registry seed (powererp/seed/registry.py: a lookup key, no negotiated account) are
    # made again by the seed after an upgrade; any other one stops the downgrade
    op.execute(
        "DELETE FROM plan_prices WHERE billing = 'one_time' AND account_id IS NULL AND stripe_lookup_key IS NOT NULL"
    )
    one_time = op.get_bind().execute(sa.text("SELECT count(*) FROM plan_prices WHERE billing = 'one_time'")).scalar()
    if one_time:
        raise RuntimeError(
            f"0051 downgrade: {one_time} one-time prices have no interval; delete them before going below 0051"
        )
    op.drop_index("uq_plan_prices_lookup_key", table_name="plan_prices")
    op.drop_index("ix_plan_prices_account", table_name="plan_prices")
    op.drop_index("ix_plan_prices_version", table_name="plan_prices")
    for name in (
        "ck_plan_prices_tax_behavior",
        "ck_plan_prices_effective",
        "ck_plan_prices_purpose_billing",
        "ck_plan_prices_interval",
        "ck_plan_prices_billing",
        "ck_plan_prices_purpose",
    ):
        op.drop_constraint(name, "plan_prices", type_="check")
    op.drop_constraint("fk_plan_prices_account", "plan_prices", type_="foreignkey")
    op.drop_constraint("fk_plan_prices_version", "plan_prices", type_="foreignkey")
    op.alter_column(
        "plan_prices", "interval_count", existing_type=sa.Integer(), existing_server_default="1", nullable=False
    )
    op.alter_column("plan_prices", "interval_unit", existing_type=sa.String(length=5), nullable=False)
    for col in (
        "stripe_lookup_key",
        "tax_behavior",
        "account_id",
        "effective_to",
        "effective_from",
        "billing",
        "purpose",
        "plan_version_id",
    ):
        op.drop_column("plan_prices", col)

    op.drop_index("ix_plan_features_feature", table_name="plan_features")
    op.drop_table("plan_features")
    op.drop_index("uq_plan_versions_published", table_name="plan_versions")
    op.drop_table("plan_versions")

    op.drop_index("uq_plans_tier_rank", table_name="plans")
    for name in (
        "ck_plans_trial_eligible",
        "ck_plans_trial_days",
        "ck_plans_tier_rank_kind",
        "ck_plans_tier_rank",
        "ck_plans_kind",
    ):
        op.drop_constraint(name, "plans", type_="check")
    for col in ("trial_eligible", "trial_days", "assisted_onboarding", "self_service", "tier_rank", "kind"):
        op.drop_column("plans", col)

    op.drop_index("ix_catalog_history_entity", table_name="catalog_history")
    op.drop_table("catalog_history")
    op.drop_index("ix_catalog_features_module", table_name="catalog_features")
    op.drop_table("catalog_features")
    op.drop_index("ix_catalog_modules_category", table_name="catalog_modules")
    op.drop_table("catalog_modules")
    op.drop_table("catalog_categories")
