"""The SaaS v2 data model (docs/decisions/0040 §2-§6 and §15; migrations 0051 registry and plan versions, 0052
subscriptions per company with the backfill).

- the backfill on a database with data (the two-tenant set plus a 0038 plan and subscription): version 1 of the plan
  with its modules and limits as features, the legacy subscription on the account's main company, one Free
  subscription per company, the memberships of the all_companies users, max_companies; a second run adds nothing;
- the constraints: one live tier / trial per company, the usage bucket balance (used + reserved <= allowance, never
  negative), the request id of a usage event unique per company and meter, the composite keys that keep a link inside
  one company, one published version per plan, the interval of a one-time price;
- the new company tables are under row-level security.

Every test runs in one transaction of the owner and rolls it back.
"""

from __future__ import annotations

import importlib.util
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from powererp import database

MIGRATIONS = Path(__file__).resolve().parent.parent / "migrations" / "versions"
COMPANY_TABLES = (
    "subscription_items",
    "checkout_sessions",
    "trial_history",
    "purchases",
    "usage_buckets",
    "usage_events",
)
LIVE_TIER = "kind IN ('tier', 'trial') AND status IN ('trialing', 'active', 'past_due', 'unpaid')"


@pytest.fixture
def con(app) -> Iterator[Connection]:
    """The owner's connection in one transaction, rolled back at the end (schema changes included)."""
    assert database.engine is not None
    with database.engine.connect() as c:
        trans = c.begin()
        try:
            yield c
        finally:
            trans.rollback()


def _one(con: Connection, sql: str, **params):
    return con.execute(text(sql), params).scalar()


def _rows(con: Connection, sql: str, **params) -> list[tuple]:
    return [tuple(r) for r in con.execute(text(sql), params).all()]


def _refused(con: Connection, sql: str, constraint: str, **params) -> None:
    """The statement fails on `constraint` (in a savepoint: the test goes on)."""
    with pytest.raises((IntegrityError, DBAPIError)) as err:
        with con.begin_nested():
            con.execute(text(sql), params)
    assert constraint in str(err.value), str(err.value)


def _free_plan(con: Connection) -> int:
    return int(_one(con, "SELECT id FROM plans WHERE code = 'FREE'"))


def _alembic(con: Connection, command_name: str, revision: str) -> None:
    from alembic import command

    cfg = database.alembic_config()
    cfg.attributes["connection"] = con
    getattr(command, command_name)(cfg, revision)


# ---------------------------------------------------------------- the backfill (0052)


def test_the_backfill_on_a_database_with_data(tenants, con):
    a, a2, b = tenants.a, tenants.a2, tenants.b
    _alembic(con, "downgrade", "0050")
    assert _one(con, "SELECT to_regclass('public.usage_buckets')") is None
    # a 0038 plan with modules, limits and a price, subscribed by account A
    plan = _one(
        con,
        "INSERT INTO plans (code, name_en, name_fr) VALUES ('PRO38', 'Pro', 'Pro') RETURNING id",
    )
    con.execute(
        text("INSERT INTO plan_modules (plan_id, module) VALUES (:p, 'master'), (:p, 'gl')"),
        {"p": plan},
    )
    con.execute(text("INSERT INTO plan_limits (plan_id, key, value) VALUES (:p, 'max_branches', 3)"), {"p": plan})
    price = _one(
        con,
        "INSERT INTO plan_prices (plan_id, interval_unit, interval_count, amount) VALUES (:p, 'month', 1, 49) "
        "RETURNING id",
        p=plan,
    )
    legacy = _one(
        con,
        "INSERT INTO account_subscriptions (account_id, plan_id, plan_price_id, plan_code, plan_name_en, "
        "plan_name_fr, modules, limits, interval_unit, interval_count, amount) VALUES (:a, :p, :pr, 'PRO38', 'Pro', "
        "'Pro', '[\"master\", \"gl\"]', '{\"max_branches\": 3}', 'month', 1, 49) RETURNING id",
        a=a.account_id,
        p=plan,
        pr=price,
    )
    con.execute(
        text("INSERT INTO subscription_events (subscription_id, account_id, event) VALUES (:s, :a, 'activated')"),
        {"s": legacy, "a": a.account_id},
    )
    sub_access_before = _rows(
        con,
        "SELECT company_id, all_branches FROM user_companies WHERE user_id = :u ORDER BY 1",
        u=tenants.sub_user_id,
    )

    _alembic(con, "upgrade", "0052")

    # 2. version 1 of the plan (published) with the old modules and limits, and its price
    v1, status = con.execute(
        text("SELECT id, status FROM plan_versions WHERE plan_id = :p AND version = 1"), {"p": plan}
    ).one()
    assert status == "published"
    features = dict(_rows(con, "SELECT feature_key, value FROM plan_features WHERE plan_version_id = :v", v=v1))
    assert features == {"legacy.module.master": None, "legacy.module.gl": None, "legacy.limit.max_branches": 3}
    assert _one(con, "SELECT kind FROM catalog_features WHERE key = 'legacy.limit.max_branches'") == "limit"
    assert _one(con, "SELECT plan_version_id FROM plan_prices WHERE id = :i", i=price) == v1
    # 3. the 0038 subscription: legacy, on the main company of its account, pinned to version 1
    main_a = _one(con, "SELECT min(id) FROM companies WHERE account_id = :a", a=a.account_id)
    assert main_a == a.company_id
    row = con.execute(
        text("SELECT kind, company_id, plan_version_id, status FROM account_subscriptions WHERE id = :i"),
        {"i": legacy},
    ).one()
    assert tuple(row) == ("legacy", a.company_id, v1, "active")
    # 4. one Free subscription per company (A1, A2, B), with its event
    free = _rows(
        con,
        f"SELECT company_id, account_id, plan_code, source, amount, plan_price_id, plan_version_id "
        f"FROM account_subscriptions WHERE {LIVE_TIER} ORDER BY company_id",
    )
    expected = sorted((side.company_id, side.account_id, "FREE", "free", 0, None, None) for side in (a, a2, b))
    assert [(c, acc, code, src, int(amt), pr, v) for c, acc, code, src, amt, pr, v in free] == expected
    assert _one(
        con,
        "SELECT count(*) FROM subscription_events e JOIN account_subscriptions s ON s.id = e.subscription_id "
        "WHERE e.event = 'free_started' AND s.source = 'free' AND e.company_id = s.company_id",
    ) == len(expected)
    # 5. the all_companies users have a membership per company of their account; the sub-user keeps its own
    admin_a = _one(con, "SELECT id FROM users WHERE account_id = :a AND username = 'admin'", a=a.account_id)
    assert _rows(
        con,
        "SELECT company_id, all_branches, kind, seat_state FROM user_companies WHERE user_id = :u ORDER BY 1",
        u=admin_a,
    ) == [(a.company_id, True, "internal", "active"), (a2.company_id, True, "internal", "active")]
    assert _rows(con, "SELECT company_id FROM user_companies WHERE user_id = :u", u=tenants.admin_b_id) == [
        (b.company_id,)
    ]
    assert (
        _rows(
            con,
            "SELECT company_id, all_branches FROM user_companies WHERE user_id = :u ORDER BY 1",
            u=tenants.sub_user_id,
        )
        == sub_access_before
    )
    assert dict(
        _rows(con, "SELECT id, max_companies FROM accounts WHERE id IN (:a, :b)", a=a.account_id, b=b.account_id)
    ) == {
        a.account_id: 2,
        b.account_id: 1,
    }
    assert _rows(con, "SELECT DISTINCT country, onboarding_step FROM companies") == [("CA", "done")]

    # a second run of the backfill adds nothing
    counts = (
        "SELECT (SELECT count(*) FROM account_subscriptions), (SELECT count(*) FROM plan_versions), "
        "(SELECT count(*) FROM plan_features), (SELECT count(*) FROM user_companies), "
        "(SELECT count(*) FROM subscription_events), (SELECT count(*) FROM plans)"
    )
    before = _rows(con, counts)
    for statement in _migration_0052().BACKFILL:
        con.execute(text(statement))
    assert _rows(con, counts) == before

    # and the round trip: down to 0051 removes the v2 rows, up again gives the same
    _alembic(con, "downgrade", "0051")
    assert _one(con, "SELECT count(*) FROM account_subscriptions") == 1  # the legacy one
    _alembic(con, "upgrade", "0052")
    assert _rows(con, counts) == before


def _migration_0052():
    path = MIGRATIONS / "0052_saas_company_subscriptions.py"
    spec = importlib.util.spec_from_file_location("migration_0052_for_tests", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_a_new_database_starts_with_a_free_plan_and_its_first_company_on_free(app, con):
    assert _rows(con, "SELECT code, kind, tier_rank, self_service FROM plans WHERE code = 'FREE'") == [
        ("FREE", "tier", 0, True)
    ]
    first = _one(con, "SELECT min(id) FROM companies")
    assert _rows(
        con, f"SELECT plan_code, source FROM account_subscriptions WHERE company_id = :c AND {LIVE_TIER}", c=first
    ) == [("FREE", "free")]


# ---------------------------------------------------------------- the constraints


def _subscription(con: Connection, side, **over) -> int:
    values = {
        "a": side.account_id,
        "c": side.company_id,
        "p": _free_plan(con),
        "kind": "tier",
        "status": "active",
        "source": "free",
    }
    values.update(over)
    return int(
        _one(
            con,
            "INSERT INTO account_subscriptions (account_id, company_id, plan_id, plan_code, plan_name_en, "
            "plan_name_fr, interval_unit, interval_count, amount, status, source, kind) VALUES (:a, :c, :p, 'FREE', "
            "'Free', 'Gratuit', 'month', 1, 0, :status, :source, :kind) RETURNING id",
            **values,
        )
    )


def _end_free(con: Connection, company_id: int) -> None:
    con.execute(
        text(
            f"UPDATE account_subscriptions SET status = 'expired', ended_at = now() WHERE company_id = :c AND {LIVE_TIER}"
        ),
        {"c": company_id},
    )


def test_one_live_tier_per_company(tenants, con):
    a, b = tenants.a, tenants.b
    _end_free(con, a.company_id)
    _end_free(con, b.company_id)
    _subscription(con, a)
    _refused(
        con,
        "INSERT INTO account_subscriptions (account_id, company_id, plan_id, plan_code, plan_name_en, plan_name_fr, "
        "interval_unit, interval_count, amount, status, source, kind) "
        "VALUES (:a, :c, :p, 'FREE', 'Free', 'Gratuit', 'month', 1, 0, 'trialing', 'trial', 'trial')",
        "uq_account_subscriptions_company_live",
        a=a.account_id,
        c=a.company_id,
        p=_free_plan(con),
    )
    # an ended tier does not count, and another company has its own
    _subscription(con, a, status="expired")
    _subscription(con, b)
    # a tier / trial always has its company; a price is required unless Free / trial
    _refused(
        con,
        "INSERT INTO account_subscriptions (account_id, plan_id, plan_code, plan_name_en, plan_name_fr, "
        "interval_unit, interval_count, amount, status, source, kind) "
        "VALUES (:a, :p, 'FREE', 'Free', 'Gratuit', 'month', 1, 0, 'expired', 'free', 'tier')",
        "ck_account_subscriptions_company",
        a=a.account_id,
        p=_free_plan(con),
    )
    _refused(
        con,
        "INSERT INTO account_subscriptions (account_id, company_id, plan_id, plan_code, plan_name_en, plan_name_fr, "
        "interval_unit, interval_count, amount, status, source, kind) "
        "VALUES (:a, :c, :p, 'FREE', 'Free', 'Gratuit', 'month', 1, 0, 'expired', 'manual', 'legacy')",
        "ck_account_subscriptions_price",
        a=a.account_id,
        c=a.company_id,
        p=_free_plan(con),
    )
    # never a company of another account
    _refused(
        con,
        "INSERT INTO account_subscriptions (account_id, company_id, plan_id, plan_code, plan_name_en, plan_name_fr, "
        "interval_unit, interval_count, amount, status, source, kind) "
        "VALUES (:a, :c, :p, 'FREE', 'Free', 'Gratuit', 'month', 1, 0, 'expired', 'free', 'tier')",
        "fk_account_subscriptions_company",
        a=a.account_id,
        c=b.company_id,
        p=_free_plan(con),
    )


def _bucket(con: Connection, company_id: int, allowance: int = 3, source: str = "free", **over) -> int:
    values = {"c": company_id, "allowance": allowance, "source": source, "start": "2027-01-01T05:00:00Z"}
    values.update(over)
    return int(
        _one(
            con,
            "INSERT INTO usage_buckets (company_id, meter, source, period_start, period_end, allowance) "
            "VALUES (:c, 'ai_runs', :source, :start, CAST(:start AS timestamptz) + interval '1 month', :allowance) "
            "RETURNING id",
            **values,
        )
    )


CONSUME = (
    "UPDATE usage_buckets SET used = used + 1 WHERE id = :b AND company_id = :c AND used + reserved < allowance "
    "RETURNING used"
)


def test_a_bucket_never_goes_over_its_allowance_nor_below_zero(tenants, con):
    c = tenants.a.company_id
    bucket = _bucket(con, c, allowance=2)
    assert _one(con, CONSUME, b=bucket, c=c) == 1
    con.execute(text("UPDATE usage_buckets SET reserved = 1 WHERE id = :b"), {"b": bucket})
    assert _one(con, CONSUME, b=bucket, c=c) is None  # 1 used + 1 reserved: the last unit is taken
    _refused(con, "UPDATE usage_buckets SET used = used + 1 WHERE id = :b", "ck_usage_buckets_balance", b=bucket)
    _refused(
        con, "UPDATE usage_buckets SET used = -1, reserved = 0 WHERE id = :b", "ck_usage_buckets_balance", b=bucket
    )
    _refused(con, "UPDATE usage_buckets SET allowance = 1 WHERE id = :b", "ck_usage_buckets_balance", b=bucket)
    # one included bucket per company, meter, source and period (NULLS NOT DISTINCT on purchase_id)
    _refused(
        con,
        "INSERT INTO usage_buckets (company_id, meter, source, period_start, period_end, allowance) "
        "VALUES (:c, 'ai_runs', 'free', '2027-01-01T05:00:00Z', '2027-02-01T05:00:00Z', 3)",
        "uq_usage_buckets_period",
        c=c,
    )
    # a pack bucket needs its purchase, an included one has none
    _refused(
        con,
        "INSERT INTO usage_buckets (company_id, meter, source, period_start, period_end, allowance) "
        "VALUES (:c, 'ai_runs', 'pack', '2027-01-01T05:00:00Z', '2027-02-01T05:00:00Z', 100)",
        "ck_usage_buckets_pack",
        c=c,
    )


def test_a_usage_request_id_counts_once_per_company_and_meter(tenants, con):
    a, b = tenants.a.company_id, tenants.b.company_id
    bucket_a, bucket_b = _bucket(con, a), _bucket(con, b)
    insert = "INSERT INTO usage_events (company_id, meter, request_id, bucket_id) VALUES (:c, :m, :r, :b) RETURNING id"
    assert _one(con, insert, c=a, m="ai_runs", r="req-1", b=bucket_a)
    _refused(con, insert, "uq_usage_events_request", c=a, m="ai_runs", r="req-1", b=bucket_a)
    assert _one(con, insert, c=b, m="ai_runs", r="req-1", b=bucket_b)  # another company: its own request
    # a bucket of another company is refused (composite key)
    _refused(con, insert, "fk_usage_events_bucket", c=a, m="ai_runs", r="req-2", b=bucket_b)
    # finalized_at is set exactly when the event leaves reserved
    _refused(
        con,
        "UPDATE usage_events SET state = 'consumed' WHERE company_id = :c AND request_id = 'req-1'",
        "ck_usage_events_finalized",
        c=a,
    )


def test_an_item_stays_on_a_subscription_of_its_company(tenants, con):
    a, b = tenants.a, tenants.b
    sub_a = _one(con, f"SELECT id FROM account_subscriptions WHERE company_id = :c AND {LIVE_TIER}", c=a.company_id)
    plan = _free_plan(con)
    price = _one(
        con,
        "INSERT INTO plan_prices (plan_id, interval_unit, interval_count, amount, purpose) "
        "VALUES (:p, 'month', 1, 20, 'seat') RETURNING id",
        p=plan,
    )
    insert = (
        "INSERT INTO subscription_items (company_id, subscription_id, plan_price_id, purpose, quantity) "
        "VALUES (:c, :s, :p, 'seat', 2)"
    )
    con.execute(text(insert), {"c": a.company_id, "s": sub_a, "p": price})
    _refused(con, insert, "uq_subscription_items_purpose", c=a.company_id, s=sub_a, p=price)
    _refused(con, insert, "fk_subscription_items_subscription", c=b.company_id, s=sub_a, p=price)


def test_one_published_version_per_plan_and_one_time_prices_have_no_interval(app, con):
    plan = _free_plan(con)
    # the registry seed (task T3) gave FREE its prices and pinned the Free subscriptions to its version
    con.execute(text("UPDATE account_subscriptions SET plan_version_id = NULL WHERE plan_id = :p"), {"p": plan})
    con.execute(text("DELETE FROM plan_prices WHERE plan_id = :p"), {"p": plan})
    con.execute(text("DELETE FROM plan_versions WHERE plan_id = :p"), {"p": plan})
    add = "INSERT INTO plan_versions (plan_id, version, status, published_at) VALUES (:p, :v, :s, now())"
    con.execute(text(add), {"p": plan, "v": 1, "s": "published"})
    con.execute(text(add), {"p": plan, "v": 2, "s": "draft"})
    _refused(con, add, "uq_plan_versions_published", p=plan, v=3, s="published")
    _refused(con, add, "uq_plan_versions_plan_version", p=plan, v=2, s="draft")
    _refused(
        con,
        "INSERT INTO plan_prices (plan_id, interval_unit, interval_count, amount, purpose, billing) "
        "VALUES (:p, 'month', 1, 29, 'run_pack', 'one_time')",
        "ck_plan_prices_interval",
        p=plan,
    )
    _refused(
        con,
        "INSERT INTO plan_prices (plan_id, interval_unit, interval_count, amount, purpose, billing) "
        "VALUES (:p, NULL, NULL, 29, 'seat', 'one_time')",
        "ck_plan_prices_purpose_billing",
        p=plan,
    )
    con.execute(
        text(
            "INSERT INTO plan_prices (plan_id, interval_unit, interval_count, amount, purpose, billing, "
            "stripe_lookup_key) VALUES (:p, NULL, NULL, 29, 'run_pack', 'one_time', 'run_pack_100_v1')"
        ),
        {"p": plan},
    )
    _refused(
        con,
        "INSERT INTO plan_prices (plan_id, interval_unit, interval_count, amount, stripe_lookup_key) "
        "VALUES (:p, 'month', 1, 0, 'run_pack_100_v1')",
        "uq_plan_prices_lookup_key",
        p=plan,
    )


def test_a_trial_once_per_company(tenants, con):
    a = tenants.a
    plan = _free_plan(con)
    version = _one(
        con,
        "INSERT INTO plan_versions (plan_id, version, status, published_at) VALUES (:p, 99, 'draft', now()) "
        "RETURNING id",
        p=plan,
    )
    add = (
        "INSERT INTO trial_history (company_id, account_id, plan_version_id, started_at, ends_at) "
        "VALUES (:c, :a, :v, now(), now() + interval '30 days')"
    )
    con.execute(text(add), {"c": a.company_id, "a": a.account_id, "v": version})
    _refused(con, add, "uq_trial_history_company", c=a.company_id, a=a.account_id, v=version)
    _refused(
        con,
        "UPDATE trial_history SET outcome = 'expired' WHERE company_id = :c",
        "ck_trial_history_ended",
        c=a.company_id,
    )


def test_the_new_company_tables_are_under_row_level_security(app, con):
    rows = dict(
        con.execute(
            text(
                "SELECT c.relname, c.relrowsecurity FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = 'public' AND c.relname = ANY(:names)"
            ),
            {"names": list(COMPANY_TABLES)},
        ).all()
    )
    assert rows == {t: True for t in COMPANY_TABLES}
    policies = {
        r[0]
        for r in con.execute(
            text("SELECT tablename FROM pg_policies WHERE policyname = 'tenant_company' AND tablename = ANY(:n)"),
            {"n": list(COMPANY_TABLES)},
        )
    }
    assert policies == set(COMPANY_TABLES)
    # the global tables: no company, no row-level security
    for table in ("catalog_features", "plan_versions", "plan_features", "billing_events"):
        assert _one(con, "SELECT relrowsecurity FROM pg_class WHERE relname = :t", t=table) is False


# ---------------------------------------------------------------- the 0038 screens do not list the v2 plans
def test_the_0038_plan_screens_skip_the_v2_plans_and_one_time_prices(admin):
    """A seeded pack plan (one-time price, no interval) and an add-on: My plan and the operator's list still answer
    and show neither; the 0038 flow cannot sell them (decision 0040)."""
    from test_plans import PLANS, make_operator

    with database.session_scope() as s:
        for code, kind in (("PACK100", "pack"), ("ADDSEAT", "addon")):
            pid = s.execute(
                text(
                    "INSERT INTO plans (code, name_en, name_fr, public, active, sort, kind) "
                    "VALUES (:c, :c, :c, true, true, 1, :k) RETURNING id"
                ),
                {"c": code, "k": kind},
            ).scalar_one()
            purpose, billing, unit, count = (
                ("run_pack", "one_time", None, None) if kind == "pack" else ("seat", "recurring", "month", 1)
            )
            s.execute(
                text(
                    "INSERT INTO plan_prices (plan_id, interval_unit, interval_count, amount, purpose, billing) "
                    "VALUES (:p, :u, :n, 29, :purpose, :billing)"
                ),
                {"p": pid, "u": unit, "n": count, "purpose": purpose, "billing": billing},
            )
    r = admin.get("/api/account/plan")
    assert r.status_code == 200, r.get_json()
    assert not {"PACK100", "ADDSEAT", "FREE"} & {p["code"] for p in r.get_json()["available"]}
    assert admin.post("/api/account/plan/request", json={"planCode": "PACK100", "priceId": 1}).status_code == 404
    make_operator()
    r = admin.get(PLANS)
    assert r.status_code == 200, r.get_json()
    assert not {"PACK100", "ADDSEAT", "FREE"} & {p["code"] for p in r.get_json()}
