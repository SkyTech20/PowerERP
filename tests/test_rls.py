"""PostgreSQL row-level security (docs/decisions/0038 §2 and §8 test 4, migration 0050).

The tests run as the owner of the tables (which row-level security does not limit); here the statements run as the
application role powererp_app (SET ROLE, inside one transaction, or a whole engine for the app tests):
- the catalog: every table with a NOT NULL company_id is under RLS with the policy, or in the exclusion list of §2;
  the role's privileges (no owner rights, no TRUNCATE, no UPDATE / DELETE on the evidence tables);
- without app.company_id a query sees no row; with company A it never sees B (nor B with A); an insert of another
  company is refused;
- the context is set at the begin of every transaction (a second transaction of a request, a unit of work, a
  tenant.use() inside an open transaction), and the application works under RLS through its API;
- EXPLAIN: a key lookup of the Store is an index condition on (company_id, <col>_ci) under RLS.
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Iterator

import pytest
from conftest import ADMIN_PASSWORD
from sqlalchemy import Connection, create_engine, event, select, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from powererp import database
from powererp.core import tenant
from powererp.models.master import SPECS
from powererp.models.stock import stock_balances
from powererp.store import ci, store

APP_ROLE = "powererp_app"

# The tables with a NOT NULL company_id that stay out of RLS (0038 §2): read across the companies of an account or
# before the tenant is known. Covered by the application's filter and the statement auditor (tests/conftest.py).
NOT_UNDER_RLS = {
    "branches": "context resolution and the switcher read every branch of the account",
    "user_companies": "context resolution: the companies of a sub-user",
    "user_branches": "context resolution: the branches of a sub-user",
    "agent_keys": "found by hash before the tenant is known",
    "account_exports": "listed for the whole account",
}
# nullable company_id, not under RLS either: rows written with no company (refused logins, account mails)
NULL_COMPANY = {"audit_log", "mail_log"}

ACCESS_DENIED = re.compile(r"row-level security|permission denied", re.I)


def _company_tables(con: Connection) -> dict[str, tuple[bool, bool]]:
    """{table: (company_id NOT NULL, relrowsecurity)} of the public tables with a company_id."""
    rows = con.execute(
        text(
            "SELECT c.relname, a.attnotnull, c.relrowsecurity FROM pg_class c "
            "JOIN pg_namespace n ON n.oid = c.relnamespace AND n.nspname = 'public' "
            "JOIN pg_attribute a ON a.attrelid = c.oid AND a.attname = 'company_id' AND NOT a.attisdropped "
            "WHERE c.relkind = 'r'"
        )
    ).all()
    return {r[0]: (bool(r[1]), bool(r[2])) for r in rows}


def _rls_tables(con: Connection) -> list[str]:
    return sorted(t for t, (_nn, rls) in _company_tables(con).items() if rls)


@pytest.fixture
def as_app(app) -> Iterator[Connection]:
    """A connection of the test database in one transaction as powererp_app (rolled back at the end)."""
    assert database.engine is not None
    with database.engine.connect() as con:
        con.execute(text(f"SET LOCAL ROLE {APP_ROLE}"))
        yield con
        con.rollback()


def _set_company(con: Connection, company_id: int | None, account_id: int | None = None) -> None:
    database.set_context(con, None if company_id is None else (company_id, account_id or 0))


def _owner_count(table: str, company_id: int) -> int:
    engine = database.owner_engine or database.engine
    assert engine is not None
    with engine.connect() as con:
        return int(con.execute(text(f"SELECT count(*) FROM {table} WHERE company_id = :c"), {"c": company_id}).scalar())


# ---------------------------------------------------------------- catalog


def test_every_company_table_is_under_rls_or_excluded(app):
    assert database.engine is not None
    with database.engine.connect() as con:
        tables = _company_tables(con)
        policies = {
            r[0]
            for r in con.execute(
                text("SELECT tablename FROM pg_policies WHERE schemaname = 'public' AND policyname = 'tenant_company'")
            )
        }
    missing = sorted(t for t, (nn, rls) in tables.items() if nn and not rls and t not in NOT_UNDER_RLS)
    assert not missing, f"NOT NULL company_id without row-level security (0038 §2; migration 0050): {missing}"
    excluded_with_rls = sorted(t for t in [*NOT_UNDER_RLS, *NULL_COMPANY] if tables.get(t, (False, False))[1])
    assert not excluded_with_rls, f"excluded from RLS on purpose (0038 §2), yet under it: {excluded_with_rls}"
    rls = {t for t, (_nn, on) in tables.items() if on}
    assert rls and rls == policies, f"every RLS table has the policy tenant_company: {sorted(rls ^ policies)}"
    assert {"products", "stock_balances", "doc_sequences", "company_profile", "ap_invoices"} <= rls
    assert not set(NOT_UNDER_RLS) - set(tables), "a table of the exclusion list is gone: update NOT_UNDER_RLS"


def test_the_application_role_has_no_owner_rights(app):
    assert database.engine is not None
    with database.engine.connect() as con:
        role = con.execute(
            text("SELECT rolsuper, rolbypassrls, rolcreaterole, rolcreatedb FROM pg_roles WHERE rolname = :r"),
            {"r": APP_ROLE},
        ).one()
        assert not any(role), "powererp_app: no superuser, BYPASSRLS, CREATEROLE nor CREATEDB"
        owned = con.execute(
            text("SELECT count(*) FROM pg_tables WHERE schemaname = 'public' AND tableowner = :r"), {"r": APP_ROLE}
        ).scalar()
        assert owned == 0

        def can(table: str, privilege: str) -> bool:
            return bool(
                con.execute(
                    text("SELECT has_table_privilege(:r, :t, :p)"), {"r": APP_ROLE, "t": table, "p": privilege}
                ).scalar()
            )

        for table in ("products", "stock_balances", "users", "audit_log", "settings"):
            assert can(table, "SELECT") and can(table, "INSERT"), table
        for table in ("audit_log", "policy_acceptances"):  # evidence: only the owner's purge / anonymization
            assert not can(table, "UPDATE") and not can(table, "DELETE"), table
        assert can("products", "UPDATE") and can("products", "DELETE")
        assert not can("alembic_version", "SELECT")
        truncatable = con.execute(
            text(
                "SELECT count(*) FROM information_schema.table_privileges "
                "WHERE grantee = :r AND privilege_type = 'TRUNCATE'"
            ),
            {"r": APP_ROLE},
        ).scalar()
        assert truncatable == 0, "TRUNCATE ignores row-level security: never granted"
        assert con.execute(
            text("SELECT has_sequence_privilege(:r, 'stock_movement_no_seq', 'USAGE')"), {"r": APP_ROLE}
        ).scalar()


# ---------------------------------------------------------------- isolation


def test_without_the_context_every_rls_table_reads_no_row(app, as_app):
    tables = _rls_tables(as_app)
    assert database.engine is not None
    with database.engine.connect() as owner:  # the demo has rows: the 0 below is the policy, not an empty table
        assert owner.execute(text("SELECT count(*) FROM products")).scalar() > 0
    for table in tables:
        assert as_app.execute(text(f"SELECT count(*) FROM {table}")).scalar() == 0, table
    _set_company(as_app, None)  # set to "" (what a tenant.use() leaves outside any tenant): still nothing
    for table in tables:
        assert as_app.execute(text(f"SELECT count(*) FROM {table}")).scalar() == 0, table


def test_company_a_never_sees_company_b(app, tenants, as_app):
    tables = _rls_tables(as_app)
    own = {(t, cid): _owner_count(t, cid) for t in tables for cid in (tenants.a.company_id, tenants.b.company_id)}
    assert own[("products", tenants.a.company_id)] > 0 and own[("products", tenants.b.company_id)] > 0
    for side, other in ((tenants.a, tenants.b), (tenants.b, tenants.a)):
        _set_company(as_app, side.company_id, side.account_id)
        for table in tables:
            mine, every = as_app.execute(
                text(f"SELECT count(*) FILTER (WHERE company_id = :c), count(*) FROM {table}"), {"c": side.company_id}
            ).one()
            assert mine == every == own[(table, side.company_id)], (table, side.company_id)
            theirs = as_app.execute(
                text(f"SELECT count(*) FROM {table} WHERE company_id = :o"), {"o": other.company_id}
            ).scalar()
            assert theirs == 0, table


def test_a_row_of_another_company_is_refused(app, tenants, as_app):
    a, b = tenants.a.company_id, tenants.b.company_id
    _set_company(as_app, a, tenants.a.account_id)
    with pytest.raises(DBAPIError, match=ACCESS_DENIED), as_app.begin_nested():
        as_app.execute(text("INSERT INTO uoms (company_id, code) VALUES (:c, 'RLS-B')"), {"c": b})
    as_app.execute(text("INSERT INTO uoms (company_id, code) VALUES (:c, 'RLS-A')"), {"c": a})
    with pytest.raises(DBAPIError, match=ACCESS_DENIED), as_app.begin_nested():  # moving a row to B (WITH CHECK)
        as_app.execute(text("UPDATE uoms SET company_id = :b WHERE code = 'RLS-A'"), {"b": b})
    # the upsert of the stock balances (ON CONFLICT on the <col>_ci key) works under RLS, ignoring case
    upsert = text(
        "INSERT INTO stock_balances (company_id, product, warehouse, location, lot, serial, qty, reserved) "
        "VALUES (:c, :p, 'WH', '', '', '', 1, 0) ON CONFLICT (company_id, product_ci, warehouse_ci, location_ci, "
        "lot_ci, serial_ci) DO UPDATE SET qty = stock_balances.qty + EXCLUDED.qty RETURNING qty"
    )
    as_app.execute(upsert, {"c": a, "p": "Rls-Item"})
    assert as_app.execute(upsert, {"c": a, "p": "RLS-ITEM"}).scalar() == 2


def test_evidence_tables_cannot_be_changed_by_the_application_role(app, as_app):
    for sql in ("UPDATE audit_log SET ip = '' WHERE false", "DELETE FROM policy_acceptances WHERE false"):
        with pytest.raises(DBAPIError, match="permission denied"), as_app.begin_nested():
            as_app.execute(text(sql))


# ---------------------------------------------------------------- the context of every transaction (the app itself)


@pytest.fixture
def app_role(app) -> Iterator[None]:
    """The application connected as powererp_app (every connection runs SET ROLE), the owner's engine kept for the
    owner's work (database.separate_owner() is then true)."""
    owner = database.engine
    assert owner is not None
    role_engine = create_engine(owner.url, poolclass=NullPool)

    @event.listens_for(role_engine, "connect")
    def _role(dbapi_con, _record):
        with dbapi_con.cursor() as cur:
            cur.execute(f"SET ROLE {APP_ROLE}")
        dbapi_con.commit()

    saved = (database.engine, database.owner_engine)
    database.engine, database.owner_engine = role_engine, owner
    database.SessionLocal.configure(bind=role_engine)
    try:
        yield
    finally:
        database.engine, database.owner_engine = saved
        database.SessionLocal.configure(bind=owner)
        role_engine.dispose()


def test_every_transaction_gets_the_tenant(app, tenants, app_role):
    assert database.separate_owner()
    a, b = tenants.a, tenants.b
    products = _owner_count("products", a.company_id)
    with tenant.use(a.company_id), database.unit_of_work():
        assert len(store("products").all(lines=False)) == products
        with database.session_scope() as second:  # a second transaction (the own_transaction=True writes)
            assert second.execute(text("SELECT count(*) FROM products")).scalar() == products
        with tenant.use(b.company_id):  # inside the open transaction: B's rows at once, then A's again
            assert len(store("products").all(lines=False)) == _owner_count("products", b.company_id)
        assert len(store("products").all(lines=False)) == products
    with app.test_request_context("/api/products"):
        from flask import g

        g._erp_tenant = tenant.choose(tenant.allowed_for_company(a.company_id))
        with database.session_scope() as s:  # a second transaction of the same request still works in A
            assert s.execute(text("SELECT count(*) FROM products")).scalar() == products
            q = text("SELECT count(*) FROM products WHERE company_id = :b")
            assert s.execute(q, {"b": b.company_id}).scalar() == 0


def test_the_api_works_under_rls(app, tenants, app_role):
    """Each account through the API as powererp_app: its own rows and never the other's, a write and a key lookup
    ignoring case, and the privacy work (the owner's session: it reads every company of the account and the
    anonymization updates audit_log, which the application role may not)."""
    a_client = tenants.login(app, "admin", ADMIN_PASSWORD)
    b_client = tenants.login(app, tenants.admin_b)
    for c, side in ((a_client, tenants.a), (b_client, tenants.b)):
        r = c.get("/api/products?size=1000")
        assert r.status_code == 200, r.get_json()
        assert len(r.get_json()["items"]) == _owner_count("products", side.company_id)
        r = c.post("/api/uom", json={"cCode": "RLSU", "cDescFR": "RLS", "cDescEN": "RLS"})
        assert r.status_code == 201, r.get_json()
        assert c.get("/api/uom/rlsu").status_code == 200  # the key lookup ignoring case (code_ci)
    assert database.owner_engine is not None
    with database.owner_engine.connect() as con:
        rows = con.execute(text("SELECT company_id FROM uoms WHERE code = 'RLSU' ORDER BY company_id")).scalars().all()
    assert rows == sorted([tenants.a.company_id, tenants.b.company_id])
    name = "rls" + uuid.uuid4().hex[:8]
    body = {"username": name, "name": f"Jo {name}", "email": f"{name}@mail.example", "password": "Secret-123"}
    r = a_client.post("/api/users", json=body)
    assert r.status_code == 201, r.get_json()
    user = r.get_json()
    assert a_client.put(f"/api/users/{user['id']}", json={**user, "active": False}).status_code == 200
    found = a_client.get(f"/api/privacy/search?q={name}").get_json()["items"]
    assert [p["ref"] for p in found if p["kind"] == "user"] == [str(user["id"])]
    r = a_client.post(f"/api/privacy/user/{user['id']}/anonymize")
    assert r.status_code == 200, r.get_json()
    log = a_client.get("/api/audit?size=500").get_json()["items"]
    assert name not in json.dumps(log)


def test_the_owner_url_must_name_the_same_database(app):
    assert database.engine is not None
    url = database.engine.url.render_as_string(hide_password=False)
    other = database.engine.url.set(database="another_database").render_as_string(hide_password=False)
    with pytest.raises(ValueError, match="ERP_OWNER_DATABASE_URL"):
        database.init(url, migrate=False, owner_url=other)
    assert database.engine is not None and database.engine.url.database != "another_database"  # nothing changed


# ---------------------------------------------------------------- EXPLAIN: the key lookups stay index conditions


def _plan(con: Connection, stmt) -> str:
    sql = str(stmt.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
    return "\n".join(r[0] for r in con.execute(text("EXPLAIN " + sql)))


def _index_cond(plan: str) -> str:
    return "\n".join(line for line in plan.splitlines() if "Index Cond" in line)


def test_a_key_lookup_is_an_index_condition_under_rls(app, as_app):
    """As in the T1 measurement: a company with many products, the Store's key lookup is an index condition on
    (company_id, code_ci) of uq_products_key, not a filter over the company; the stock balances' key too."""
    with database.unit_of_work():
        cid, account = tenant.company_id(), tenant.account_id()
        lookup = select(SPECS["products"].table.c.id).where(*store("products")._where_key(["RLS-P5"], True))
        balances = stock_balances
        balance = select(balances.c.id).where(*tenant.scope(balances), ci(balances.c.product) == "rls-p5")
    as_app.execute(text("RESET ROLE"))  # the owner fills the company (rolled back at the end) and analyzes it
    as_app.execute(
        text("INSERT INTO products (company_id, code) SELECT :c, 'RLS-P' || g FROM generate_series(1, 5000) g"),
        {"c": cid},
    )
    as_app.execute(text("ANALYZE products"))
    as_app.execute(text(f"SET LOCAL ROLE {APP_ROLE}"))
    _set_company(as_app, cid, account)
    plan = _plan(as_app, lookup)
    cond = _index_cond(plan)
    assert "uq_products_key" in plan and "code_ci" in cond and "company_id" in cond, plan
    assert "lower(" not in plan, plan
    as_app.execute(text("SET LOCAL enable_seqscan = off"))  # few balances in the demo: show the index it can use
    plan = _plan(as_app, balance)
    cond = _index_cond(plan)
    assert "product_ci" in cond and "company_id" in cond, plan
