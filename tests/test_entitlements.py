"""Entitlements, limits and the module gate (docs/decisions/0038 section 5, tests 5, 6 and 7 of section 8)."""

from datetime import UTC, date, datetime, timedelta

import pytest
from conftest import ADMIN_PASSWORD
from sqlalchemy import delete, select, update
from test_plans import account_id, make_operator, new_plan, subscribe

from powererp import database
from powererp.core import entitlements as E
from powererp.core import permissions as P
from powererp.core.errors import AppError
from powererp.core.modules import LIMITS, MODULE_KEYS, combine_limits, missing_requirement
from powererp.models import Account, AccountSubscription

NOW = datetime(2027, 6, 1, 12, tzinfo=UTC)


def sub(status="active", modules=("master",), limits=None, end=None, ended=None):
    return E.Subscription(status, tuple(modules), limits or {}, end, ended)


def compute(subs, **kw):
    kw.setdefault("grace_days", 7)
    kw.setdefault("readonly_days", 365)
    return E.compute(subs, NOW, **kw)


# ------------------------------------------------------------------ the rule (pure)
def test_no_subscription_opens_nothing_and_gives_the_default_limits():
    ent = compute([])
    assert ent.write == frozenset() and ent.read_only == {} and ent.limits == LIMITS


def test_active_within_its_period_writes():
    ent = compute([sub(modules=("master", "inv"), end=NOW + timedelta(days=1)), sub(modules=("crm",))])
    assert ent.write == {"master", "inv", "crm"}  # the second one is open-ended


def test_limits_add_up_and_minus_one_is_unlimited():
    ent = compute(
        [
            sub(limits={"max_branches": 3, "max_users": 5}),
            sub(modules=(), limits={"max_branches": 5}),  # an add-on pack
            sub(modules=(), limits={"max_users": -1}),
        ]
    )
    assert ent.limits["max_branches"] == 8 and ent.limits["max_users"] == -1
    assert ent.limits["max_companies"] == LIMITS["max_companies"]  # set by none: the default
    assert combine_limits([{"max_branches": -1}, {"max_branches": 2}, {"bogus": 1}])["max_branches"] == -1


def test_ended_subscriptions_give_no_limits():
    ent = compute([sub(status="cancelled", limits={"max_branches": 9}, ended=NOW - timedelta(days=1))])
    assert ent.limits["max_branches"] == LIMITS["max_branches"]


def test_past_due_keeps_writing_during_the_grace_days():
    end = NOW - timedelta(days=3)
    assert compute([sub(status="past_due", end=end)]).write == {"master"}
    later = compute([sub(status="past_due", end=end)], grace_days=2)
    assert later.write == frozenset() and later.read_only == {"master": (end + timedelta(days=2 + 365)).date()}


def test_an_active_subscription_past_its_period_is_read_only():
    end = NOW - timedelta(days=1)
    ent = compute([sub(end=end)])
    assert ent.write == frozenset() and ent.read_only == {"master": (end + timedelta(days=365)).date()}


def test_read_only_window_and_its_end():
    ended = NOW - timedelta(days=100)
    ent = compute([sub(status="expired", modules=("master", "prod"), ended=ended)], readonly_days=365)
    assert ent.read_only == {
        "master": (ended + timedelta(days=365)).date(),
        "prod": (ended + timedelta(days=365)).date(),
    }
    assert compute([sub(status="expired", ended=ended)], readonly_days=100).read_only == {}  # locked now
    # a module still written by another plan is not read only
    both = compute([sub(status="cancelled", modules=("master", "prod"), ended=ended), sub(modules=("master",))])
    assert both.write == {"master"} and set(both.read_only) == {"prod"}
    # the latest end wins
    two = compute([sub(status="expired", ended=ended), sub(status="cancelled", ended=NOW - timedelta(days=1))])
    assert two.read_only["master"] == (NOW - timedelta(days=1) + timedelta(days=365)).date()


def test_a_suspended_account_reads_every_module_it_had():
    ent = compute([sub(modules=("master", "inv"))], account_status="suspended")
    assert ent.write == frozenset() and ent.read_only == {"master": None, "inv": None}


def test_purge_date_after_the_last_end():
    ended = NOW - timedelta(days=10)
    ent = compute([sub(status="expired", ended=ended)], purge_days=365)
    assert ent.purge_after == (ended + timedelta(days=365)).date()
    assert compute([sub()], purge_days=365).purge_after is None  # writing: no purge
    stored = date(2030, 1, 1)
    assert compute([sub(status="expired", ended=ended)], purge_days=365, purge_after=stored).purge_after == stored


def test_module_requirements():
    assert missing_requirement(["master", "ap", "pur", "inv"]) is None
    assert missing_requirement(["master", "ap"]) == ("ap", "pur")
    assert missing_requirement(["crm"]) == ("crm", "master")
    assert missing_requirement([]) is None


def test_check_raises_the_right_code():
    ent = E.Entitlement(frozenset({"master"}), {"inv": date(2030, 1, 1)}, dict(LIMITS))
    E.check(ent, [("master", "edit")])
    E.check(ent, [("inv", "view")])
    with pytest.raises(AppError) as err:
        E.check(ent, [("inv", "create")])
    assert (err.value.code, err.value.field) == ("module_read_only", "inv")
    with pytest.raises(AppError) as err:
        E.check(ent, [("prod", "view")])
    assert (err.value.code, err.value.field, err.value.status) == ("module_locked", "prod", 403)
    stopped = E.Entitlement(frozenset(), {"master": None}, dict(LIMITS), account_status="suspended")
    with pytest.raises(AppError) as err:
        E.check(stopped, [("master", "edit")])
    assert err.value.code == "account_suspended"


# ------------------------------------------------------------------ the classification of every endpoint
def test_every_screen_names_a_module_of_the_catalog():
    assert all(s.plan for s in P.SCREENS)  # the 0038 module, for the legacy subscriptions (features: test_capabilities)
    assert {s.module_key for s in P.SCREENS} <= set(MODULE_KEYS)
    assert set(P.ENDPOINT_MODULES.values()) <= set(MODULE_KEYS)


def test_every_api_endpoint_has_a_module_or_is_in_the_account_area(app):
    missing = sorted(
        r.endpoint
        for r in app.url_map.iter_rules()
        if (r.rule.startswith("/api/") or r.rule.startswith("/cgi-bin/"))
        and r.endpoint != P.LOOKUP_ENDPOINT
        and any(P.modules_needed(r.endpoint, m, {}) == [] for m in r.methods - {"HEAD", "OPTIONS"})
    )
    assert missing == []


def test_the_billing_endpoints_named_in_permissions_exist(app):
    endpoints = {r.endpoint for r in app.url_map.iter_rules()}
    named = {e for e in P.PLATFORM_ENDPOINTS | P.OPEN_ENDPOINTS | P.ADMIN_ENDPOINTS if e.startswith("billing.")}
    assert named and named <= endpoints


def test_a_view_sent_as_post_stays_a_view_and_powerware_is_ap():
    assert P.modules_needed("purchasing.po_calc", "POST", {}) == [("pur", "view")]
    assert P.modules_needed("suppliers.supplier_item", "PUT", {}) == [("master", "edit")]
    reads = P.modules_needed("suppliers.supplier_item", "GET", {})
    assert ("master", "view") in reads and ("pur", "view") in reads and ("ap", "view") in reads
    assert P.modules_needed("powerware.ap_create_po", "POST", {}) == [("ap", "create")]
    assert P.modules_needed("powerware.get_po_details", "GET", {}) == [("ap", "view")]
    # admin.taxes, inv.items, sales.customers (master) and the quote editor (sales.quotes, wave 7: module sales)
    assert P.modules_needed(P.LOOKUP_ENDPOINT, "GET", {"kind": "taxgroups"}) == [
        ("master", "view"),
        ("master", "view"),
        ("master", "view"),
        ("sales", "view"),
    ]
    assert P.modules_needed(P.LOOKUP_ENDPOINT, "GET", {"kind": "roles"}) is None
    assert P.modules_needed("auth.users_collection", "POST", {}) is None  # the account area
    assert P.modules_needed("nobody.knows", "GET", {}) == []


# ------------------------------------------------------------------ single-tenant mode: no visible change
def test_single_tenant_mode_opens_everything_without_limits(app, admin):
    with app.test_request_context():
        ent = E.of_account(account_id())
        assert ent.write == set(MODULE_KEYS) and all(v == -1 for v in ent.limits.values())
        assert E.limit(account_id(), "max_branches") == -1 and E.me_fields(account_id()) == {}
    with database.unit_of_work():
        E.check_limit(account_id(), "max_branches", adding=100)  # never refused
    assert admin.get("/api/products").status_code == 200  # no plan at all


# ------------------------------------------------------------------ SaaS mode: the gate
@pytest.fixture
def operator_client(app):
    """A second session of the administrator, made operator (the plans are set up through it). Signed in before
    the switch to SaaS: there the login is by verified e-mail only (decision 0038)."""
    make_operator()
    c = app.test_client()
    assert c.post("/api/auth/login", json={"username": "admin", "password": ADMIN_PASSWORD}).status_code == 200
    return c


def legacy_only():
    """No company has a tier of decision 0040 (its Free row and events deleted): the 0038 rules alone, as these
    tests check them (the tiers: tests/test_capabilities.py)."""
    from powererp.models import SubscriptionEvent

    tiers = select(AccountSubscription.id).where(AccountSubscription.kind.in_(("tier", "trial")))
    with database.session_scope() as s:
        s.execute(delete(SubscriptionEvent).where(SubscriptionEvent.subscription_id.in_(tiers)))
        s.execute(delete(AccountSubscription).where(AccountSubscription.kind.in_(("tier", "trial"))))


@pytest.fixture
def saas(monkeypatch, admin, operator_client):
    """ERP_TENANCY=saas, once `admin` and `operator_client` are signed in (their sessions go on); the 0038 plans
    only (legacy_only)."""
    legacy_only()
    monkeypatch.setenv("ERP_TENANCY", "saas")


def test_no_plan_opens_only_the_account_area(saas, admin):
    r = admin.get("/api/products")
    assert r.status_code == 403 and r.get_json() == {"error": "module_locked", "field": "master"}
    assert admin.get("/api/purchase-orders").get_json() == {"error": "module_locked", "field": "pur"}
    assert admin.get("/api/lookups/taxgroups").get_json()["error"] == "module_locked"
    for url in ("/api/auth/me", "/api/account/plan", "/api/users", "/api/roles", "/api/help/toc"):
        assert admin.get(url).status_code == 200, url
    assert admin.post("/api/auth/lang", json={"lang": "fr"}).status_code == 200
    r = admin.get("/api/summary")  # the home screen answers, with no figure of a module the plans do not open
    assert r.status_code == 200 and r.get_json() == {}


def test_the_dashboard_shows_only_the_figures_of_the_plans_modules(saas, admin, operator_client):
    plan = new_plan(operator_client, code="STOCK", modules=("master", "inv"))
    assert subscribe(operator_client, plan).status_code == 201
    figures = admin.get("/api/summary").get_json()
    assert {"products", "warehouses", "stockValue", "suppliers", "glAccounts"} <= set(figures)  # master + inv
    for key in ("invoices", "openInvoices", "openInvoicesAmount", "purchaseOrders", "unbilledPOs", "receptions"):
        assert key not in figures, key  # ap and pur are not in the plan


def test_the_dashboard_keeps_every_figure_in_single_mode(admin):
    figures = admin.get("/api/summary").get_json()
    assert {"products", "invoices", "purchaseOrders", "receptions"} <= set(figures)


def test_a_plan_opens_its_modules_in_write(saas, admin, operator_client):
    plan = new_plan(operator_client, code="STOCK", modules=("master", "inv"))
    assert subscribe(operator_client, plan).status_code == 201
    assert admin.get("/api/products").status_code == 200
    assert admin.get("/api/stock-counts").status_code == 200
    assert admin.get("/api/purchase-orders").get_json() == {"error": "module_locked", "field": "pur"}
    assert admin.post("/api/products", json={}).status_code == 422  # in write: the rules of the form answer


def test_a_suspended_subscription_is_read_only(saas, admin, operator_client, app):
    from test_agent_keys import agent, make_key

    plan = new_plan(operator_client, code="BUY", modules=("master", "inv", "pur"))
    sub = subscribe(operator_client, plan).get_json()
    key = make_key(admin, "gate-robot")["key"]
    operator_client.post(f"/api/platform/subscriptions/{sub['id']}/suspend", json={})
    robot = agent(app, key)
    for c in (admin, robot):  # a session and a key alike
        assert c.get("/api/purchase-orders").status_code == 200
        r = c.post("/api/purchase-orders", json={"cPO": "990777"})
        assert r.status_code == 403 and r.get_json() == {"error": "module_read_only", "field": "pur"}
        assert c.post("/api/purchase-orders/calc", json={}).status_code in (200, 400)  # a view sent as POST
        assert c.delete("/api/products/NOPE").get_json()["error"] == "module_read_only"
    me = admin.get("/api/account/plan").get_json()
    assert me["modules"] == [] and set(me["readOnly"]) == {"master", "inv", "pur"}


def test_a_suspended_account_answers_account_suspended(saas, admin, operator_client):
    sub = subscribe(operator_client, new_plan(operator_client, code="STOCK", modules=("master", "inv")))
    assert sub.status_code == 201
    operator_client.post(f"/api/platform/accounts/{account_id()}/suspend")
    assert admin.get("/api/products").status_code == 200
    r = admin.post("/api/products", json={})
    assert r.status_code == 403 and r.get_json() == {"error": "account_suspended"}
    assert admin.get("/api/account/plan").status_code == 200  # the account routes answer
    assert admin.post("/api/auth/lang", json={"lang": "en"}).status_code == 200


def test_an_expired_plan_past_the_read_only_window_is_locked(saas, admin, operator_client):
    sub = subscribe(operator_client, new_plan(operator_client, code="STOCK", modules=("master", "inv"))).get_json()
    long_ago = datetime.now(UTC) - timedelta(days=400)
    with database.session_scope() as s:
        s.execute(
            update(AccountSubscription)
            .where(AccountSubscription.id == sub["id"])
            .values(status="expired", ended_at=long_ago, current_period_end=long_ago)
        )
    assert admin.get("/api/products").get_json() == {"error": "module_locked", "field": "master"}
    operator_client.put("/api/platform/settings", json={"readonlyDays": 500})
    assert admin.get("/api/products").status_code == 200  # the window is a platform setting


def test_me_fields_and_limits(saas, app, operator_client):
    plan = new_plan(operator_client, code="STOCK", modules=("master", "inv"), limits={"max_branches": 2})
    subscribe(operator_client, plan)
    new_plan(operator_client, code="PROD", modules=("master", "inv", "prod"))
    aid = account_id()
    with app.test_request_context():
        fields = E.me_fields(aid, "en")
        assert fields["modules"] == ["master", "inv"] and fields["readOnly"] == {}
        assert fields["locked"]["prod"] == [{"code": "PROD", "name": "Prod"}] and fields["locked"]["crm"] == []
        assert fields["limits"]["max_branches"] == {"limit": 2, "used": 1}
        assert fields["limits"]["max_users"]["limit"] is None and fields["limits"]["max_users"]["used"] >= 1
        assert E.limit(aid, "max_branches") == 2


def test_check_limit(saas, app, operator_client):
    aid = account_id()
    with database.unit_of_work():
        with pytest.raises(AppError) as err:
            E.check_limit(aid, "max_branches")  # no plan: the default, 1, and the main branch exists
        assert (err.value.code, err.value.field, err.value.status) == ("limit_reached", "max_branches", 409)
        assert err.value.to_dict()["detail"] == {"limit": 1, "used": 1}
        E.check_limit(aid, "max_users", adding=50)  # unlimited by default
    subscribe(operator_client, new_plan(operator_client, code="PLUS", modules=("master",), limits={"max_branches": 2}))
    with database.unit_of_work():
        E.check_limit(aid, "max_branches")
        with pytest.raises(AppError):
            E.check_limit(aid, "max_branches", adding=2)
    with database.session_scope() as s:
        assert s.scalar(select(Account.status).where(Account.id == aid)) == "active"
