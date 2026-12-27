"""The plan registry seed and the capability service (docs/decisions/0040 §1-§3 and §7, tasks T3 and T4).

QA-29: every module x every self-service plan gives the answer of the registry table (lowest tier, higher tiers
inherit), 06 is never granted to a customer, an unreleased module is never usable (menu, API, legacy plans).
QA-41: a Free company works in Sales only; converting a quote into an order (feature sales.orders, 09B) is refused
by the backend; the account settings stay open.
"""

from datetime import timedelta
from decimal import Decimal

import pytest
from conftest import ADMIN_PASSWORD, set_tier_value
from sqlalchemy import delete, func, insert, select, update
from test_plans import account_id, make_operator, new_plan, subscribe

from powererp import database
from powererp.core import capabilities as C
from powererp.core import entitlements as E
from powererp.core import permissions as P
from powererp.core.errors import AppError
from powererp.models import (
    AccountSubscription,
    CatalogCategory,
    CatalogFeature,
    CatalogModule,
    Company,
    Plan,
    PlanFeature,
    PlanPrice,
    PlanVersion,
    SubscriptionItem,
)
from powererp.seed import registry as R

TIERS = ("FREE", "TEAM", "BUSINESS", "INDUSTRY")
RANK = {code: n for n, code in enumerate(TIERS)}
# the registry table of decision 0040 §2: module -> lowest tier (None: never), released or not
LOWEST = {
    **{m: "FREE" for m in ("01", "02", "03", "04", "05", "07", "08", "09", "10", "39", "42")},
    **{m: "TEAM" for m in ("11", "12", "19", "21", "31", "32", "33", "34", "40")},
    **{
        m: "BUSINESS"
        for m in ("13", "14", "15", "16", "17", "18", "20", "22", "23", "24", "35", "36", "37", "38", "41")
    },
    **{m: "INDUSTRY" for m in ("25", "26", "27", "28", "29", "30")},
    "06": None,
}
UNRELEASED = {
    "11",
    "12",
    "15",
    "17",
    "18",
    "19",
    "21",
    "23",
    "24",
    "27",
    "32",
    "33",
    "34",
    "35",
    "36",
    "37",
    "38",
    "42",
}
# the sub-features whose tier is not their module's (0040 §2, 0041 §12.1)
FEATURE_TIER = {
    "sales.orders": "TEAM",
    "sales.quote_links": "TEAM",  # the acceptance links of a sent quote (0041 §4.5, migration 0066)
    "crm.advanced": "TEAM",
    "sales.pricing_advanced": "TEAM",
    "sales.recurring_invoices": "TEAM",
    "sales.reservations": "BUSINESS",
    **{
        f"agent.A{n}": ("FREE" if n == 1 else "TEAM" if n <= 3 else "BUSINESS" if n <= 6 else "INDUSTRY")
        for n in range(1, 10)
    },
}


def company_id():
    with database.session_scope() as s:
        return s.scalar(select(Company.id).where(Company.account_id == account_id()).order_by(Company.id).limit(1))


def version_of(s, code):
    return s.execute(
        select(PlanVersion.id, PlanVersion.plan_id)
        .join(Plan, Plan.id == PlanVersion.plan_id)
        .where(Plan.code == code, PlanVersion.status == "published")
    ).one()


def set_tier(code, status="active", kind="tier", company=None):
    """The live tier of the main company becomes `code` (its published version)."""
    company = company or company_id()
    with database.session_scope() as s:
        v = version_of(s, code)
        price = s.scalar(
            select(PlanPrice.id).where(PlanPrice.plan_version_id == v.id, PlanPrice.purpose == "base").limit(1)
        )
        source = "free" if code == "FREE" else "trial" if kind == "trial" else "manual"
        s.execute(
            update(AccountSubscription)
            .where(
                AccountSubscription.company_id == company,
                AccountSubscription.kind.in_(("tier", "trial")),
                AccountSubscription.status.in_(C.LIVE_STATUSES),
            )
            .values(
                plan_id=v.plan_id,
                plan_code=code,
                plan_version_id=v.id,
                plan_price_id=None if source in ("free", "trial") else price,
                source=source,
                kind=kind,
                status=status,
            )
        )


def tier_caps(code, company=None):
    set_tier(code, company=company)
    with database.session_scope():
        return C._load(company or company_id())


@pytest.fixture
def saas(monkeypatch, admin):
    """ERP_TENANCY=saas once `admin` is signed in (its session goes on)."""
    monkeypatch.setenv("ERP_TENANCY", "saas")


@pytest.fixture
def operator_client(app):
    make_operator()
    c = app.test_client()
    assert c.post("/api/auth/login", json={"username": "admin", "password": ADMIN_PASSWORD}).status_code == 200
    return c


# ------------------------------------------------------------------ T3: the seed
def test_the_registry_holds_the_categories_modules_and_features():
    with database.session_scope() as s:
        assert {r for (r,) in s.execute(select(CatalogCategory.code))} == {
            "sales",
            "finance",
            "people",
            "supply",
            "commerce",
            "manufacturing",
        }
        modules = {r.id: r for r in s.scalars(select(CatalogModule))}
        assert sorted(modules) == [f"{n:02d}" for n in range(1, 43)]
        assert modules["06"].internal and not any(m.internal for k, m in modules.items() if k != "06")
        assert {k for k, m in modules.items() if m.release_status == "unreleased"} == UNRELEASED
        features = {r.key: r for r in s.scalars(select(CatalogFeature))}
        assert (features["sales.quotes"].code, features["sales.orders"].code) == ("09A", "09B")
        assert features["sales.quotes"].module_id == features["sales.orders"].module_id == "09"
        assert features["quota.quotes_month"].meter == "quotes" and features["trial.ai_runs_total"].period == "trial"
        for key in permissions_features():
            assert key in features, key  # every screen's feature is seeded


def permissions_features():
    prefixes = {feature for _prefix, feature in P.ENDPOINT_FEATURE_PREFIXES}
    return (
        set(P.SCREEN_FEATURES.values()) | set(P.MENU_FEATURES.values()) | set(P.ENDPOINT_FEATURES.values()) | prefixes
    )


def test_every_screen_has_a_seeded_feature():
    assert {s.key for s in P.SCREENS} <= set(P.SCREEN_FEATURES)
    assert set(P.ENDPOINT_MODULES) <= set(P.ENDPOINT_FEATURES)
    keys = {f.key for f in R.features()}
    assert permissions_features() <= keys


def test_the_tiers_their_versions_limits_and_trial():
    with database.session_scope() as s:
        plans = {r.code: r for r in s.scalars(select(Plan).where(Plan.code.in_((*TIERS, "ENTERPRISE"))))}
        assert {c: p.tier_rank for c, p in plans.items()} == {**RANK, "ENTERPRISE": 4}
        assert plans["ENTERPRISE"].kind == "enterprise" and not plans["ENTERPRISE"].self_service
        assert (plans["BUSINESS"].trial_days, plans["BUSINESS"].trial_eligible) == (30, True)
        assert plans["INDUSTRY"].assisted_onboarding and plans["FREE"].trial_days == 0
        values = {}
        for code in TIERS:
            v = version_of(s, code)
            values[code] = dict(
                s.execute(
                    select(PlanFeature.feature_key, PlanFeature.value).where(PlanFeature.plan_version_id == v.id)
                ).all()
            )
        assert [values[c]["limit.warehouses"] for c in TIERS] == [1, 1, 2, 5]  # per plan (answer of 2026-12-22)
        assert [values[c]["limit.seats"] for c in TIERS] == [1, 5, 10, 20]
        assert [values[c]["quota.ai_runs_month"] for c in TIERS] == [3, 100, 500, 1500]
        assert [values[c]["quota.quotes_month"] for c in TIERS] == [10, -1, -1, -1]
        assert [values[c]["quota.invoices_month"] for c in TIERS] == [5, -1, -1, -1]
        assert values["FREE"]["limit.contacts"] == 100 and values["BUSINESS"]["trial.ai_runs_total"] == 30
        assert "module.06" not in set().union(*values.values())
        enterprise = version_of(s, "ENTERPRISE")
        assert s.scalar(select(func.count()).where(PlanFeature.plan_version_id == enterprise.id)) == 0  # QA-39


def price(s, code, purpose, interval):
    v = version_of(s, code)
    q = select(PlanPrice.amount).where(
        PlanPrice.plan_version_id == v.id,
        PlanPrice.purpose == purpose,
        PlanPrice.account_id.is_(None),
        PlanPrice.interval_unit == interval if interval else PlanPrice.interval_unit.is_(None),
    )
    return s.scalar(q)


def test_the_prices_reproduce_the_checks_of_the_decision():
    with database.session_scope() as s:
        # QA-30: Business + 12 seats + 3 warehouses = 249 + 2 x 20 + 1 x 39 = 328 / month, 3,280 / year
        month = price(s, "BUSINESS", "base", "month") + 2 * price(s, "BUSINESS", "seat", "month")
        month += price(s, "BUSINESS", "warehouse", "month")
        year = price(s, "BUSINESS", "base", "year") + 2 * price(s, "BUSINESS", "seat", "year")
        year += price(s, "BUSINESS", "warehouse", "year")
        assert (month, year) == (Decimal("328.00"), Decimal("3280.00"))
        assert price(s, "TEAM", "base", "year") + price(s, "TEAM", "seat", "year") == Decimal("940.00")
        assert price(s, "INDUSTRY", "base", "year") + price(s, "INDUSTRY", "seat", "year") == Decimal("6240.00")
        assert price(s, "TEAM", "warehouse", "month") is None  # not sold on Team
        assert price(s, "BUSINESS", "run_pack", None) == Decimal("29.00")
        assert price(s, "INDUSTRY", "onboarding", None) == Decimal("5000.00")
        rows = s.execute(select(PlanPrice).where(PlanPrice.stripe_lookup_key.is_not(None))).scalars().all()
        assert "business_base_month_v1" in {p.stripe_lookup_key for p in rows}
        for p in rows:
            assert (p.billing == "one_time") == (p.interval_unit is None) == (p.interval_count is None)


def test_the_seed_is_idempotent_and_never_replaces_negotiated_or_published_numbers():
    with database.session_scope() as s:
        team = version_of(s, "TEAM")
        s.execute(
            update(PlanFeature)
            .where(PlanFeature.plan_version_id == team.id, PlanFeature.feature_key == "limit.seats")
            .values(value=7)
        )  # the operator's number
        business = version_of(s, "BUSINESS")
        s.execute(
            insert(PlanPrice).values(
                plan_id=business.plan_id,
                plan_version_id=business.id,
                interval_unit="month",
                interval_count=1,
                amount=Decimal("199.00"),
                purpose="base",
                billing="recurring",
                account_id=account_id(),
            )
        )  # a negotiated price
        s.execute(update(CatalogModule).where(CatalogModule.id == "37").values(name_fr="Boutique"))
    with database.unit_of_work() as s:
        assert set(R.seed(s).values()) == {0}
    with database.session_scope() as s:
        assert (
            s.scalar(
                select(PlanFeature.value).where(
                    PlanFeature.plan_version_id == version_of(s, "TEAM").id, PlanFeature.feature_key == "limit.seats"
                )
            )
            == 7
        )
        assert s.scalar(select(PlanPrice.amount).where(PlanPrice.account_id == account_id())) == Decimal("199.00")
        assert s.scalar(select(CatalogModule.name_fr).where(CatalogModule.id == "37")) == "Boutique"
        assert s.scalar(select(func.count()).select_from(PlanVersion).join(Plan).where(Plan.code == "TEAM")) == 1


def test_a_new_database_gets_everything_and_the_free_rows_are_pinned():
    with database.session_scope() as s:
        free = version_of(s, "FREE")
        rows = s.execute(select(AccountSubscription.plan_version_id).where(AccountSubscription.source == "free")).all()
        assert rows and all(r.plan_version_id == free.id for r in rows)
        # the registry emptied (a database where the seed never ran): everything comes back
        s.execute(update(AccountSubscription).where(AccountSubscription.source == "free").values(plan_version_id=None))
        tiers = select(Plan.id).where(Plan.code.in_(("TEAM", "BUSINESS", "INDUSTRY", "ENTERPRISE")))
        s.execute(delete(PlanPrice).where(PlanPrice.plan_id.in_(tiers)))
        s.execute(delete(Plan).where(Plan.id.in_(tiers)))
        s.execute(delete(PlanPrice).where(PlanPrice.plan_version_id == free.id))
        s.execute(delete(PlanFeature).where(PlanFeature.plan_version_id == free.id))
    with database.unit_of_work() as s:
        counts = R.seed(s)
        assert counts["plans"] == 4 and counts["versions"] == 4 and counts["pinned"] >= 1
    with database.session_scope() as s:
        assert version_of(s, "FREE").id == free.id  # the empty version 1 filled in place
        assert s.scalar(select(PlanPrice.amount).where(PlanPrice.stripe_lookup_key == "team_base_month_v1")) == Decimal(
            "79.00"
        )


# ------------------------------------------------------------------ QA-29: modules x plans
@pytest.mark.parametrize("tier", TIERS)
@pytest.mark.parametrize("module", sorted(LOWEST))
def test_qa29_each_module_in_each_plan(module, tier):
    caps = tier_caps(tier)
    keys = [f.key for f in caps.registry.features.values() if f.module_id == module and f.kind == "access"]
    assert keys, module
    for key in keys:
        lowest = FEATURE_TIER.get(key, LOWEST[module])
        if module == "06" or module in UNRELEASED:
            expected = C.UNAVAILABLE
        elif RANK[lowest] <= RANK[tier]:
            expected = C.WRITE
        else:
            expected = C.UPGRADE
        assert caps.feature(key) == expected, (module, tier, key)
        error = caps.decide(key, "create")
        assert (error.code if error else None) == {
            C.WRITE: None,
            C.UPGRADE: "upgrade_required",
            C.UNAVAILABLE: "feature_unavailable",
        }[expected]
        if expected == C.UPGRADE:
            assert error.to_dict()["detail"] == {"plans": [lowest]}  # the cheapest plan that has it


def test_qa29_module_06_is_never_granted_even_when_a_plan_names_it(saas):
    with database.session_scope() as s:
        s.execute(insert(PlanFeature).values(plan_version_id=version_of(s, "FREE").id, feature_key="module.06"))
    caps = tier_caps("FREE")
    assert caps.feature("module.06") == C.UNAVAILABLE
    with database.session_scope():
        with pytest.raises(AppError) as err:
            C.check(company_id(), "module.06", "view")
    assert (err.value.code, err.value.status, err.value.field) == ("feature_unavailable", 403, "module.06")


def test_qa29_an_unreleased_module_is_never_usable_menu_api_or_legacy_plan(operator_client, saas, admin):
    set_tier("BUSINESS")
    plan = new_plan(operator_client, code="BUY", modules=("master", "inv", "pur"))
    assert subscribe(operator_client, plan).status_code == 201  # a 0038 plan opens "pur" too
    assert admin.get("/api/purchase-orders").status_code == 200
    with database.session_scope() as s:
        s.execute(update(CatalogModule).where(CatalogModule.id == "13").values(release_status="unreleased"))
    r = admin.get("/api/purchase-orders")
    assert r.status_code == 403 and r.get_json() == {"error": "feature_unavailable", "field": "module.13"}
    caps = admin.get("/api/account/capabilities").get_json()
    assert caps["features"]["module.13"] == "unavailable" and caps["screens"]["pur.po"] == "unavailable"
    assert caps["features"]["module.37"] == "unavailable"  # coming: never usable


# ------------------------------------------------------------------ QA-41: Free = Sales only
def test_qa41_free_works_in_sales_only(saas, admin):
    for url in ("/api/customers", "/api/products", "/api/sales-invoices", "/api/lookups/customers"):
        assert admin.get(url).status_code == 200, url
    r = admin.get("/api/purchase-orders")
    assert r.status_code == 403
    assert r.get_json() == {"error": "upgrade_required", "field": "module.13", "detail": {"plans": ["BUSINESS"]}}
    assert admin.get("/api/production-orders").get_json()["detail"] == {"plans": ["INDUSTRY"]}
    assert admin.get("/api/stock-counts").get_json()["error"] == "upgrade_required"
    assert admin.get("/api/price-lists").get_json() == {
        "error": "upgrade_required",
        "field": "sales.pricing_advanced",
        "detail": {"plans": ["TEAM"]},
    }


def test_qa41_order_conversion_is_refused_by_the_backend(saas, admin, monkeypatch):
    with database.session_scope():
        with pytest.raises(AppError) as err:
            C.check(company_id(), "sales.orders", "convert")
        C.check(company_id(), "sales.quotes", "create")  # 09A is Free
    assert err.value.to_dict() == {"error": "upgrade_required", "field": "sales.orders", "detail": {"plans": ["TEAM"]}}
    # a route whose feature is not its screen's (the quote's conversion: ENDPOINT_FEATURES) is gated on it: here the
    # posting of an invoice stands for it, as the conversion route of decision 0041 will
    monkeypatch.setitem(P.ENDPOINT_FEATURES, "sales.sales_invoice_post", "sales.orders")
    assert P.features_needed("sales.sales_invoice_post", "POST", {"no": "1"}) == [("sales.orders", "sales", "post")]
    r = admin.post("/api/sales-invoices/1/post", json={})
    assert r.status_code == 403 and r.get_json()["error"] == "upgrade_required"
    assert r.get_json()["field"] == "sales.orders"
    set_tier("TEAM")
    assert admin.post("/api/sales-invoices/1/post", json={}).status_code != 403  # Team converts


def test_qa41_account_settings_stay_open(saas, admin):
    for url in (
        "/api/users",
        "/api/roles",
        "/api/account/plan",
        "/api/account/capabilities",
        "/api/auth/me",
        "/api/companies",
        "/api/help/toc",
    ):
        assert admin.get(url).status_code == 200, url
    assert admin.post("/api/auth/lang", json={"lang": "fr"}).status_code == 200


def test_capabilities_body_of_a_free_company(saas, admin):
    body = admin.get("/api/account/capabilities?lang=fr").get_json()
    assert body["company"]["id"] == company_id()
    sub = body["subscription"]
    assert (sub["plan"], sub["kind"], sub["status"], sub["interval"]) == ("FREE", "tier", "active", None)
    assert sub["trialAvailable"] is True and sub["readOnlyReason"] is None
    f = body["features"]
    assert f["sales.quotes"] == f["sales.invoices"] == f["sales.contacts"] == "write"
    assert f["sales.orders"] == f["module.13"] == "upgrade" and f["module.37"] == "unavailable"
    assert body["upgrade"]["sales.orders"] == ["TEAM"] and "sales.quotes" not in body["upgrade"]
    assert body["screens"]["sales.invoices"] == "write" and body["screens"]["pur.po"] == "upgrade"
    assert body["screens"]["admin.companies"] == "write"
    assert body["plans"]["BUSINESS"] == "Opérations"
    assert body["limits"]["seats"]["limit"] == 1 and body["limits"]["warehouses"]["limit"] == 1
    assert body["usage"]["quotes"]["allowance"] == 10 and body["usage"]["invoices"]["allowance"] == 5
    assert body["usage"]["ai_runs"]["allowance"] == 3 and body["usage"]["ai_runs"]["packs"] == []
    me = admin.get("/api/auth/me").get_json()
    assert me["capabilities"]["subscription"]["plan"] == "FREE"


def test_the_role_shows_forbidden(login, monkeypatch):
    clerk = login(["sales.invoices:view"])  # signed in before the switch: SaaS signs in by verified e-mail
    monkeypatch.setenv("ERP_TENANCY", "saas")
    body = clerk.get("/api/account/capabilities").get_json()
    assert body["features"]["sales.invoices"] == "write" and body["features"]["sales.contacts"] == "forbidden"


def test_a_legacy_subscription_keeps_working_beside_the_tier(operator_client, saas, admin):
    plan = new_plan(operator_client, code="STOCK", modules=("master", "inv"))
    assert subscribe(operator_client, plan).status_code == 201
    assert admin.get("/api/stock-counts").status_code == 200  # inv: the legacy plan
    assert admin.get("/api/purchase-orders").get_json()["error"] == "upgrade_required"
    body = admin.get("/api/account/capabilities").get_json()
    assert body["screens"]["inv.count"] == "write" and body["features"]["module.14"] == "upgrade"


def test_a_live_legacy_plan_never_gets_the_free_numbers(operator_client, saas, admin):
    """A paid 0038 plan beside the company's Free row (every company has one since 0052): check / allows /
    check_limit / allowance follow the legacy plan as the request gate does: its 0038 limit (the larger of the two),
    no limit where 0038 had none, no quota on the documents of its modules. Its end gives the Free numbers back."""
    plan = new_plan(operator_client, code="LEGACYPRO", modules=("master", "sales", "quotes", "pur", "inv"))
    assert subscribe(operator_client, plan).status_code == 201  # max_users 5 (plan_body)
    cid = company_id()
    with database.unit_of_work():
        assert C.of_company(cid).tier.plan_code == "FREE"
        assert C.limit(cid, "seats") == 5  # max_users of the legacy plan, not Free's 1
        assert C.limit(cid, "warehouses") is None and C.limit(cid, "contacts") is None  # none in 0038
        C.check_limit(cid, "warehouses", adding=5)
        C.check_limit(cid, "seats")
        C.check(cid, "limit.warehouses")
        assert C.allows(cid, "module.13") and C.allows(cid, "module.14")  # pur, inv
        assert not C.allows(cid, "module.25")  # prod: neither the tier nor the legacy plan
        assert C.allowance(cid, "quotes") is None and C.allowance(cid, "invoices") is None
        C.check(cid, "quota.invoices_month", "consume")
        body = C.body(cid, account_id())
        assert body["limits"]["seats"]["limit"] == 5 and body["usage"]["quotes"]["allowance"] is None
    with database.session_scope() as s:
        s.execute(
            update(AccountSubscription)
            .where(AccountSubscription.account_id == account_id(), AccountSubscription.kind == "legacy")
            .values(status="cancelled", ended_at=func.now() - timedelta(days=400))
        )
    with database.unit_of_work():
        assert C.limit(cid, "seats") == 1 and C.limit(cid, "warehouses") == 1
        assert not C.allows(cid, "module.13")
        assert C.allowance(cid, "invoices") == 5


def test_a_legacy_plan_in_its_read_window_lifts_no_number(saas):
    caps = C.Capabilities(
        company_id=1,
        registry=C.Registry({}, {}),
        tier=None,
        legacy=C.Legacy(read_only=frozenset({"inv"}), limits={"max_users": -1}),
    )
    assert caps.legacy is not None and caps.legacy.limit("seats") == 0
    assert caps.allowance("invoices") == 0


# ------------------------------------------------------------------ read / export mode, limits, single mode
def test_unpaid_is_read_and_export_mode(saas, admin):
    set_tier("TEAM", status="unpaid")
    assert admin.get("/api/customers").status_code == 200
    r = admin.post("/api/customers", json={"cCode": "NEW1", "cName": "New"})
    assert r.status_code == 403
    assert r.get_json() == {
        "error": "module_read_only",
        "field": "sales.contacts",
        "detail": {"reason": "payment_failed"},
    }
    assert admin.get("/api/account/capabilities").get_json()["subscription"]["readOnlyReason"] == "payment_failed"


def test_an_expired_trial_leaves_its_features_readable(saas, admin, clock):
    set_tier("FREE")
    with database.session_scope() as s:
        v = version_of(s, "BUSINESS")
        live = s.execute(
            select(AccountSubscription.account_id, AccountSubscription.company_id).where(
                AccountSubscription.company_id == company_id(), AccountSubscription.status == "active"
            )
        ).one()
        s.execute(
            insert(AccountSubscription).values(
                account_id=live.account_id,
                company_id=live.company_id,
                plan_id=v.plan_id,
                plan_version_id=v.id,
                plan_code="BUSINESS",
                plan_name_en="Business",
                plan_name_fr="Opérations",
                interval_unit="month",
                interval_count=1,
                amount=0,
                status="expired",
                source="trial",
                kind="trial",
                ended_at=clock.now() - timedelta(days=1),
            )
        )
    assert admin.get("/api/purchase-orders").status_code == 200  # read / export
    r = admin.post("/api/purchase-orders", json={"cPO": "990777"})
    assert r.get_json() == {"error": "module_read_only", "field": "module.13", "detail": {"reason": "trial_expired"}}
    clock.advance(days=400)  # past readonly_days (365)
    assert admin.get("/api/purchase-orders").get_json()["error"] == "upgrade_required"


def test_check_limit_and_items(saas):
    with database.unit_of_work():
        used = C.used(company_id(), "warehouses")
        assert used >= 1
        with pytest.raises(AppError) as err:
            C.check_limit(company_id(), "warehouses")
        assert err.value.to_dict() == {
            "error": "limit_reached",
            "field": "warehouses",
            "detail": {"limit": 1, "used": used},
        }
    set_tier("BUSINESS")
    with database.session_scope() as s:
        sub = s.execute(
            select(AccountSubscription.id, AccountSubscription.plan_id).where(
                AccountSubscription.company_id == company_id(), AccountSubscription.status == "active"
            )
        ).one()
        wh = s.scalar(
            select(PlanPrice.id).where(
                PlanPrice.plan_version_id == version_of(s, "BUSINESS").id, PlanPrice.purpose == "warehouse"
            )
        )
        s.execute(
            insert(SubscriptionItem).values(
                company_id=company_id(), subscription_id=sub.id, plan_price_id=wh, purpose="warehouse", quantity=used
            )
        )
    with database.unit_of_work():
        assert C.limit(company_id(), "warehouses") == 2 + used
        C.check_limit(company_id(), "warehouses", adding=2)
        assert C.limit(company_id(), "branches") is None
        assert E.limit_or_none(account_id(), "max_branches") is not None  # no tenant here: the 0038 limit


def test_a_limit_check_holds_the_other_checks_but_not_the_inserts_of_the_company(saas):
    """The lock is FOR NO KEY UPDATE: a row that names the company (its foreign key) is written meanwhile, a second
    check waits."""
    from sqlalchemy import text
    from sqlalchemy.exc import OperationalError

    set_tier("BUSINESS")
    cid = company_id()
    with database.unit_of_work():
        C.check_limit(cid, "seats")
        with database.engine.connect() as other:
            other.execute(text("SELECT 1 FROM companies WHERE id = :c FOR KEY SHARE NOWAIT"), {"c": cid})
            with pytest.raises(OperationalError):
                other.execute(text("SELECT 1 FROM companies WHERE id = :c FOR NO KEY UPDATE NOWAIT"), {"c": cid})
            other.rollback()


def test_a_paid_tier_raises_the_0038_branch_limit(saas, admin):
    set_tier("TEAM")
    r = admin.post("/api/branches", json={"code": "QC2", "name": "Québec 2"})
    assert r.status_code != 409 or r.get_json().get("error") != "limit_reached"


def test_quota_check_uses_the_allowance(saas):
    calls = []

    class Meter:
        def state(self, company_id, meter, allowance):
            return C.MeterState(used=4, reserved=0, resets_at=None)

        def ensure_available(self, company_id, meter, allowance, quantity=1):
            calls.append((meter, allowance, quantity))
            raise C.quota_exhausted(meter, allowance, allowance, None)

    previous = C._meter  # the usage module's (modules/usage registers it at app start)
    C.register_meter(Meter())
    try:
        with database.session_scope():
            with pytest.raises(AppError) as err:
                C.check(company_id(), "quota.quotes_month", "consume")
            assert err.value.status == 409 and err.value.to_dict()["detail"]["limit"] == 10
            assert calls == [("quotes", 10, 1)]
            assert C.allowance(company_id(), "invoices") == 5
            body = C.body(company_id(), account_id())
            assert body["usage"]["quotes"]["remaining"] == 6
        set_tier("TEAM")
        with database.session_scope():
            C.check(company_id(), "quota.quotes_month", "consume")  # unlimited: the meter is not asked
            assert C.allowance(company_id(), "quotes") is None and len(calls) == 1
    finally:
        C.register_meter(previous)


def test_a_job_rechecks_at_execution(saas):
    ran = []

    @C.gated("sales.orders")
    def handler(event):
        ran.append(event.company_id)

    class Event:
        company_id = company_id()

    with database.session_scope():
        handler(Event())
    assert ran == []  # Free: skipped
    set_tier("TEAM")
    with database.session_scope():
        handler(Event())
    assert ran == [company_id()]


def test_the_agent_keys_limit_is_the_plans_value(saas, admin):
    """0040 wave 5 (client answer): the Agent Keys limit is limit.agent_keys of the plan, set by the operator (the
    seed's numbers are defaults): lower than the 0038 default too, -1 unlimited."""
    set_tier_value(company_id(), "limit.agent_keys", 1)
    assert admin.post("/api/admin/agent-keys", json={"name": "one"}).status_code == 201
    r = admin.post("/api/admin/agent-keys", json={"name": "two"})
    assert (r.status_code, r.get_json()) == (
        409,
        {"error": "limit_reached", "field": "max_agent_keys", "detail": {"limit": 1, "used": 1}},
    )
    set_tier_value(company_id(), "limit.agent_keys", -1)
    assert admin.post("/api/admin/agent-keys", json={"name": "two"}).status_code == 201
    with database.unit_of_work():
        assert C.limit(company_id(), "agent_keys") is None
        C.check_limit(company_id(), "agent_keys", adding=50)


def test_the_cgi_bin_feeds_are_module_41_external_api():
    """0040 §2: the /cgi-bin/ feeds (and Agent Keys) are module 41, External API and integrations (Business); the
    legacy plans keep opening them through the `ap` module."""
    needed = P.features_needed("powerware.anything", "POST", {})
    assert needed == [("module.41", "ap", needed[0][2])]
    assert P.legacy_modules_of("module.41") == ("ap",)
    assert {f.key: f.lowest for f in R.features()}["module.41"] == "BUSINESS"


def test_single_tenant_mode_is_unchanged(admin):
    with database.session_scope():
        C.check(company_id(), "sales.orders", "create")
        C.check_limit(company_id(), "warehouses", adding=100)
        assert C.allowance(company_id(), "quotes") is None
    assert "capabilities" not in admin.get("/api/auth/me").get_json()
    body = admin.get("/api/account/capabilities").get_json()
    assert body["subscription"] is None and body["features"]["sales.orders"] == "write"
    assert body["features"]["module.37"] == "unavailable"
    with database.session_scope() as s:
        name = s.scalar(select(Company.name).where(Company.id == company_id()))
    assert body["company"] == {"id": company_id(), "name": name} and name
    assert admin.get("/api/purchase-orders").status_code == 200


def test_decide_is_a_pure_rule():
    reg = C.Registry(
        {
            "a.x": C.FeatureDef("a.x", "01", "access", None, "released"),
            "b.y": C.FeatureDef("b.y", "02", "access", None, "released"),
        },
        {"01": C.ModuleDef("01", "released", False), "02": C.ModuleDef("02", "released", False)},
        (C.Offer("TEAM", 1, "Team", "Équipe", frozenset({"a.x", "b.y"})),),
    )
    tier = C.Tier(1, 1, "FREE", "Free", "Gratuit", 0, "tier", "active", "free", {"a.x": None})
    caps = C.Capabilities(5, reg, tier)
    assert caps.decide("a.x", "create") is None and caps.decide("b.y", "view").code == "upgrade_required"
    suspended = C.Capabilities(5, reg, tier, account_status="suspended")
    assert suspended.decide("a.x", "view") is None and suspended.decide("a.x", "edit").code == "account_suspended"
    ended = C.Capabilities(5, reg, tier, ended={"b.y": "downgraded"})
    assert ended.decide("b.y", "export") is None
    assert ended.decide("b.y", "edit").to_dict()["detail"] == {"reason": "downgraded"}
