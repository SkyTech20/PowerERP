"""The contacts of the customers in one list (GET /api/v1/crm/contacts, screen crm.contacts; docs/decisions/0046 D3)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import func, select, text, update

from powererp import database
from powererp.core import permissions as P
from powererp.core import tenant
from powererp.models import AuditEvent, Role, User
from powererp.modules.auth import roles

URL = "/api/v1/crm/contacts"
VIEW = ["crm.contacts:view"]
FIELDS = {"cUid", "cContact", "cTitle", "cPhone", "cMobile", "cEmail", "cCustomer", "cCustomerName", "lBilling"}


def only_features(sub, *keys):
    """This subscription opens these features and no other one (the tier before it ended long ago: not even readable)."""
    with database.session_scope() as s:
        values = {"f": json.dumps(dict.fromkeys(keys, 1)), "s": sub}
        s.execute(text("UPDATE account_subscriptions SET features = CAST(:f AS jsonb) WHERE id = :s"), values)
        s.execute(
            text("UPDATE account_subscriptions SET ended_at = now() - interval '900 days' WHERE ended_at IS NOT NULL")
        )


def _customer(admin, code, *names, **body):
    contacts = [n if isinstance(n, dict) else {"cName": n} for n in names]
    payload = {"cCode": code, "cName": f"{code} inc.", "cTaxGroup": "QC", "contacts": contacts, **body}
    r = admin.post("/api/customers", json=payload)
    assert r.status_code == 201, r.get_json()
    return r.get_json()


def _get(c, **query):
    r = c.get(URL, query_string=query)
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def _names(c, **query):
    return [x["cContact"] for x in _get(c, size=200, **query)["items"]]


@pytest.fixture
def zed(admin):
    """Customer ZED: Ann (billing), Bob, cid."""
    ann = {"cName": "Ann 100%", "cTitle": "Buyer", "cPhone": "418-555-0143", "cEmail": "ann_z@zed.test"}
    ann |= {"lBilling": True, "cMobile": "418-555-0999"}
    return _customer(admin, "ZED", "cid", ann, "Bob")


def test_the_fields_are_those_of_the_contact_and_its_customer(admin, zed):
    uid = next(c["cUid"] for c in zed["contacts"] if c["cName"].startswith("Ann"))
    body = _get(admin, customer="zed")
    assert (body["total"], body["page"], body["size"]) == (3, 1, 25)
    assert all(set(x) == FIELDS for x in body["items"])
    assert body["items"][0] == {
        "cUid": uid,
        "cContact": "Ann 100%",
        "cTitle": "Buyer",
        "cPhone": "418-555-0143",
        "cMobile": "418-555-0999",
        "cEmail": "ann_z@zed.test",
        "cCustomer": "ZED",
        "cCustomerName": "ZED inc.",
        "lBilling": True,
    }


def test_search_takes_the_wildcards_as_typed(admin, zed):
    _customer(admin, "YAK", {"cName": "Yves", "cEmail": "annxz@yak.test"})
    assert _names(admin, q="100%") == ["Ann 100%"]
    assert _names(admin, q="ann_z") == ["Ann 100%"]  # "_" is not "any character"
    assert _names(admin, q="%", customer="YAK") == []
    assert _names(admin, q="\\") == []
    assert _names(admin, q="BUYER", customer="ZED") == _names(admin, q="555-0143") == ["Ann 100%"]
    assert _names(admin, q="yak inc") == ["Yves"] and len(_names(admin, q="zed")) == 3
    assert _names(admin, customer="ZE") == []  # a code, not a part of one


def test_pages_and_sort(admin, zed):
    assert _names(admin, customer="ZED") == ["Ann 100%", "Bob", "cid"]  # whatever the case
    assert _names(admin, customer="ZED", sort="-cContact") == ["cid", "Bob", "Ann 100%"]
    same = _customer(admin, "SAME", *["Twin"] * 5)
    pages = [_get(admin, customer="SAME", size=2, page=p) for p in (1, 2, 3, 4)]
    assert [len(p["items"]) for p in pages] == [2, 2, 1, 0] and {p["total"] for p in pages} == {5}
    uids = [x["cUid"] for p in pages for x in p["items"]]
    assert sorted(uids) == sorted(c["cUid"] for c in same["contacts"])  # none twice, none missing
    assert _get(admin, size=9999)["size"] == 200 and _get(admin, page=-3)["page"] == 1
    for query, error in (
        ({"sort": "cSecret"}, ("invalid_choice", "sort")),
        ({"sort": "--cContact"}, ("invalid_choice", "sort")),
        ({"page": "x"}, ("invalid_value", "page")),
        ({"size": "9" * 30}, ("invalid_value", "size")),
        ({"q": "\x00"}, ("invalid_value", "q")),
    ):
        r = admin.get(URL, query_string=query)
        assert (r.status_code, r.get_json()["error"], r.get_json()["field"]) == (422, *error), query


def test_only_the_active_customers(admin, zed):
    for status, seen in (("on_hold", 3), ("prospect", 3), ("archived", 0), ("active", 3)):
        assert admin.put("/api/customers/ZED", json={"cStatus": status}).status_code == 200
        assert len(_names(admin, customer="ZED")) == seen, status


def test_a_merged_customer_stays_out_even_made_active_again(admin):
    """The rule on cMergedInto is not the one on lActive: its contacts are already those of the master."""
    versions = {c: _customer(admin, c, f"{c} person")["iVersion"] for c in ("QMASTER", "QOTHER")}
    body = {"master": "QMASTER", "others": ["QOTHER"], "versions": versions}
    r = admin.post("/api/v1/customers/merge", json=body, headers={"Idempotency-Key": "ct-merge"})
    assert r.status_code == 200, r.get_json()
    with database.session_scope() as s:
        s.execute(text("UPDATE customers SET active = true, status = 'active' WHERE code = 'QOTHER'"))
    assert _names(admin, customer="QOTHER") == []
    assert _names(admin, customer="QMASTER") == ["QMASTER person", "QOTHER person"]


def test_the_record_scope_of_the_customers(admin, login):
    rep = login(VIEW)
    name = rep.get("/api/auth/me").get_json()["username"]
    _customer(admin, "MINE", "Qx mine", cSalesperson=name)
    _customer(admin, "FREE", "Qx free")
    assert admin.post("/api/v1/crm/teams", json={"cCode": "EAST", "cDescFR": "Est"}).status_code == 201
    _customer(admin, "THEIRS", "Qx theirs", cSalesperson="admin", cTeam="EAST")

    def scope(kind):
        with database.session_scope() as s:
            role_id = s.scalar(select(User.role_id).where(User.username == name))
            s.execute(update(Role).where(Role.id == role_id).values(record_scope=kind))

    assert _names(rep, q="Qx") == ["Qx free", "Qx mine"]
    assert _get(rep, q="Qx")["total"] == 2 and _names(rep, customer="THEIRS") == []
    scope("team")
    assert _names(rep, q="Qx") == ["Qx free", "Qx mine"]
    members = {"members": [{"cUser": name, "lActive": True}]}
    assert admin.put("/api/v1/crm/teams/EAST", json=members).status_code == 200
    assert _names(rep, q="Qx") == ["Qx free", "Qx mine", "Qx theirs"]
    scope("all")
    assert len(_names(rep, q="Qx")) == 3


def test_another_company_never_shows(app, tenants):
    a, b = tenants.login(app, "admin", "admin-test-pw"), tenants.login(app, "bossb")
    _customer(b, "BONLY", "Secret of B")
    assert _names(b, q="Secret of B") == ["Secret of B"]
    assert _get(a, q="Secret of B")["total"] == 0 and _get(a, customer="BONLY")["total"] == 0


def test_the_screen_is_a_permission_of_its_own_and_read_only(login, anon):
    assert login(["sales.customers:view", "crm.pipeline:view"]).get(URL).status_code == 403
    c = login(VIEW)
    assert c.get(URL).status_code == 200 and c.get("/api/customers").status_code == 403
    assert anon.get(URL).status_code == 401
    assert c.post(URL, json={}).status_code == 405
    assert P.SCREEN_BY_KEY["crm.contacts"].actions == ("view",)
    assert P.features_needed("sales.crm_contacts", "GET", {}) == [("sales.contacts", "master", "view")]
    # the customers screen still opens with the base module of a 0038 plan
    assert P.legacy_modules_of("sales.contacts") == ("master",)


def test_the_plan_opens_it_with_the_customers(admin, plan_tier):
    with database.unit_of_work():
        company = tenant.company_id()
    sub = plan_tier(company, "FREE")
    only_features(sub, "sales.contacts")  # without the CRM
    assert admin.get(URL).status_code == 200
    only_features(sub, "crm.basic")
    r = admin.get(URL)
    assert (r.status_code, r.get_json()["field"]) == (403, "sales.contacts")


# ------------------------------------------------------------------ Law 25
def test_reading_leaves_no_personal_data_in_the_audit_log(admin, zed):
    def events():
        with database.session_scope() as s:
            return s.scalar(select(func.count()).select_from(AuditEvent))

    before = events()
    assert _names(admin, q="ann_z@zed.test") == ["Ann 100%"]
    assert events() == before


def test_an_anonymized_contact_leaves_the_list(admin, zed):
    found = admin.get("/api/privacy/search?q=ann_z@zed.test").get_json()
    rows = found["items"] if isinstance(found, dict) else found
    person = next(p for p in rows if p.get("kind") == "contact")
    r = admin.post(f"/api/privacy/{person['kind']}/{person['ref']}/anonymize", json={"confirm": True})
    assert r.status_code == 200, r.get_json()
    assert _names(admin, q="ann_z") == [] and "Ann 100%" not in _names(admin, customer="ZED")


# ------------------------------------------------------------------ roles
def test_every_default_role_that_sees_the_customers_sees_the_contacts(admin):
    known = [set(p["permissions"]) for p in roles.presets()] + [set(r["permissions"]) for r in roles.DEMO_ROLES]
    known += [set(r["permissions"]) for r in admin.get("/api/roles").get_json()["items"]]
    assert sum("sales.customers:view" in perms for perms in known) >= 6
    for perms in known:
        assert ("crm.contacts:view" in perms) == ("sales.customers:view" in perms)


def test_migration_0068_gives_the_screen_to_the_roles_of_the_customers(app, login):
    login(["sales.customers:view", "crm.contacts:view"])  # R1 already has it
    login(["sales.customers:view"])
    login(["crm.pipeline:view", "sales.customers:edit"])  # no view: nothing
    cfg = database.alembic_config()
    q = text(
        "SELECT r.code FROM role_permissions p JOIN roles r ON r.id = p.role_id WHERE p.permission = :p "
        "AND r.code IN ('R1', 'R2', 'R3') ORDER BY 1"
    )
    with database.engine.connect() as con:
        cfg.attributes["connection"] = con
        change = con.begin()

        def having(permission):
            return list(con.execute(q, {"p": permission}).scalars())

        try:
            command.downgrade(cfg, "0067")
            assert having("crm.contacts:view") == [] and having("sales.customers:view") == ["R1", "R2"]
            con.execute(  # a role may hold it already (given by hand before the upgrade)
                text(
                    "INSERT INTO role_permissions (role_id, permission) "
                    "SELECT id, 'crm.contacts:view' FROM roles WHERE code = 'R1'"
                )
            )
            command.upgrade(cfg, "0068")
            assert having("crm.contacts:view") == ["R1", "R2"]
        finally:
            change.rollback()


def test_0068_has_one_parent():
    path = Path(__file__).resolve().parent.parent / "migrations" / "versions" / "0068_crm_contacts_screen.py"
    spec = importlib.util.spec_from_file_location("m0068", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert (module.revision, module.down_revision) == ("0068", "0067")
