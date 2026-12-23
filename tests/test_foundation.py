"""Foundation of the ERP: row locks and conditional updates (store), failed commits, start-up lock, settings in the
transaction of the caller, the seed that never replaces business data (docs/decisions/0003, 0006)."""

from __future__ import annotations

import logging
import threading
import time

import psycopg
import pytest
from conftest import clear_data, demo_data
from flask import Flask, request
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError, OperationalError
from sqlalchemy.orm import Session

from powererp import database
from powererp import settings as db
from powererp import store as store_mod
from powererp.container import container_of
from powererp.core import tenant
from powererp.core.errors import AppError, register_error_handlers
from powererp.store import store


def _sql(query, **params):
    with database.engine.connect() as con:
        return con.execute(text(query), params).all()


def _a_product():
    code, status = _sql("SELECT code, status FROM products ORDER BY id LIMIT 1")[0]
    return code, status


# ---------------------------------------------------------------- row locks (decision 0003)


def test_get_for_update_locks_the_row_until_the_end_of_the_transaction(app):
    code, _status = _a_product()
    with database.unit_of_work():
        row = store("products").get_for_update(code)
        assert row is not None and row["cCode"] == code and "lines" in row
        with database.engine.connect() as other:  # another request trying to lock the same document
            with pytest.raises(OperationalError) as err:
                other.execute(text("SELECT 1 FROM products WHERE code = :c FOR UPDATE NOWAIT"), {"c": code})
            assert getattr(err.value.orig, "sqlstate", None) == "55P03"  # lock not available
            other.rollback()
    with database.engine.connect() as other:  # committed: free again
        assert other.execute(text("SELECT 1 FROM products WHERE code = :c FOR UPDATE NOWAIT"), {"c": code}).all()
        other.rollback()


def test_get_for_update_of_an_unknown_key_is_none(app):
    with database.unit_of_work():
        assert store("products").get_for_update("NO-SUCH-PRODUCT") is None


def test_lock_row_of_a_repository_table(app):
    from powererp.models import purchasing as m

    po_no = _sql("SELECT po_no FROM purchase_orders ORDER BY id LIMIT 1")[0][0]
    t = m.purchase_orders
    with database.unit_of_work():
        row = store_mod.lock_row(t, t.c.company_id == tenant.company_id(), t.c.po_no == po_no)
        assert row is not None and row["po_no"] == po_no
        assert store_mod.lock_row(t, t.c.po_no == "NO-SUCH-PO") is None


def test_update_if_changes_the_row_only_while_the_status_is_the_expected_one(app):
    code, status = _a_product()
    other = "inactive" if status != "inactive" else "active"
    with database.unit_of_work():
        store("products").update_if([code], {"cStatus": status}, {"cStatus": other})
    assert _sql("SELECT status FROM products WHERE code = :c", c=code) == [(other,)]
    with pytest.raises(AppError) as err, database.unit_of_work():
        store("products").update_if([code], {"cStatus": status}, {"cStatus": "x"})  # already changed
    assert (err.value.code, err.value.field, err.value.status) == ("conflict", "cStatus", 409)
    with database.unit_of_work():  # one of several accepted values
        store("products").update_if([code], {"cStatus": (status, other)}, {"cStatus": status})
    assert _sql("SELECT status FROM products WHERE code = :c", c=code) == [(status,)]


def test_update_if_of_a_repository_table(app):
    from powererp.models import purchasing as m

    t = m.ap_invoices
    inv_id, status = _sql("SELECT id, status FROM ap_invoices ORDER BY id LIMIT 1")[0]
    with database.unit_of_work():
        store_mod.update_if(t, [t.c.id == inv_id], {"status": status}, {"status": status}, field="cStatus")
    with pytest.raises(AppError) as err, database.unit_of_work():
        store_mod.update_if(t, [t.c.id == inv_id], {"status": "no-such-status"}, {"status": "x"}, field="cStatus")
    assert (err.value.code, err.value.field, err.value.status) == ("conflict", "cStatus", 409)


def test_update_if_none_empty_and_case(app):
    code, status = _a_product()
    with database.unit_of_work():
        # a text field never set is "" (or NULL in older rows): None matches both
        store("products").update_if([code], {"cStatus": (status, None)}, {"cStatus": status})
        with pytest.raises(ValueError):
            store("products").update_if([code], {"cStatus": ()}, {"cStatus": status})
    t = store("products").t
    with database.unit_of_work():  # IS NULL in the generic helper
        store_mod.update_if(t, [t.c.code == code], {"status": (status, None)}, {"status": status})
    try:
        with database.unit_of_work():
            store("products").insert({"cCode": "ZZCASE", "cDescFR": "a"})
            store("products").insert({"cCode": "zzcase", "cDescFR": "b"})
    except IntegrityError:
        return  # codes unique ignoring case: nothing more to check
    with pytest.raises(ValueError), database.unit_of_work():
        store("products").update_if(["ZZCASE"], {"cStatus": "active"}, {"cDescFR": "x"})
    assert _sql("SELECT count(*) FROM products WHERE desc_fr = 'x'") == [(0,)]


def test_a_composite_key_needs_every_part(app):
    with database.unit_of_work(), pytest.raises(TypeError):
        store("locations").get("ENT-01")  # (cWarehouse, cCode)


def test_a_value_of_the_wrong_kind_is_invalid_value(client):
    with pytest.raises(AppError) as err, database.unit_of_work():
        store("products").insert({"cCode": "BADNUM", "cDescFR": "x", "dPrice1": "abc"})
    assert (err.value.code, err.value.field) == ("invalid_value", "dPrice1")
    with pytest.raises(AppError) as err, database.unit_of_work():
        store("products").insert({"cCode": "BADNUM", "cDescFR": "x", "dPrice1": "NaN"})
    assert err.value.field == "dPrice1"


def test_single_tenant_default_is_per_engine(app, monkeypatch):
    """The single-tenant default (first company, main branch) is cached per engine, needs no session once known
    (scheduler threads, scripts), and is never shared between two databases opened one after the other."""
    from dataclasses import replace

    with database.unit_of_work():
        t = tenant.current()
    assert tenant._single[database.engine] == t and t.branch_id is not None
    other = create_engine(database.engine.url)
    try:
        assert other not in tenant._single
        tenant._single[other] = replace(t, company_id=t.company_id + 1000)  # another database, another id
        assert tenant.company_id() == t.company_id  # no session needed once known
        monkeypatch.setattr(database, "engine", other)
        assert tenant.company_id() == t.company_id + 1000
    finally:
        monkeypatch.undo()
        tenant._single.pop(other, None)
        other.dispose()
    assert tenant.company_id() == t.company_id
    assert not hasattr(store_mod, "company_id") and not hasattr(store_mod, "account_id")


# ---------------------------------------------------------------- failed commits


def _mini_app(monkeypatch, error):
    """A bare app with the commit of powererp.database and an after_request hook registered before it (like the
    audit trail): the hook must still run, and see the error response."""
    mini = Flask("mini")
    register_error_handlers(mini)
    seen = []

    @mini.after_request
    def audit_like(response):
        seen.append(response.status_code)
        return response

    database.init_app(mini)

    @mini.route("/write", methods=["POST"])
    @mini.route("/cgi-bin/write.p", methods=["POST"])
    def write():
        database.current().execute(text("SELECT 1"))
        return {"ok": True}

    def failing_commit(self):
        raise error

    monkeypatch.setattr(Session, "commit", failing_commit)
    return mini, seen


def test_a_commit_refused_by_a_conflict_is_409(app, monkeypatch):
    mini, seen = _mini_app(monkeypatch, IntegrityError("INSERT", {}, psycopg.errors.UniqueViolation("dup")))
    r = mini.test_client().post("/write")
    assert r.status_code == 409 and r.get_json() == {"error": "conflict"}
    assert seen == [409]


def test_a_serialization_failure_at_commit_is_409(app, monkeypatch):
    err = OperationalError("COMMIT", {}, psycopg.errors.SerializationFailure("retry"))
    mini, seen = _mini_app(monkeypatch, err)
    assert mini.test_client().post("/write").status_code == 409
    assert seen == [409]


def test_another_commit_failure_is_500(app, monkeypatch):
    mini, seen = _mini_app(monkeypatch, OperationalError("COMMIT", {}, Exception("connection lost")))
    r = mini.test_client().post("/write")
    assert r.status_code == 500 and r.get_json() == {"error": "server_error"}
    assert seen == [500]


def test_a_lock_not_available_during_a_request_is_409(app):
    """A conflict raised by a statement (not by the commit) is 409 too, and the request is rolled back."""
    code, _status = _a_product()
    mini = Flask("mini-lock")
    register_error_handlers(mini)
    database.init_app(mini)

    @mini.route("/lock", methods=["POST"])
    def lock():
        s = database.current()
        s.execute(text("UPDATE products SET desc_fr = 'changed' WHERE code = :c"), {"c": code + "-none"})
        s.execute(text("SELECT 1 FROM products WHERE code = :c FOR UPDATE NOWAIT"), {"c": code})
        return {"ok": True}

    with database.engine.connect() as holder:
        holder.execute(text("SELECT 1 FROM products WHERE code = :c FOR UPDATE"), {"c": code})
        r = mini.test_client().post("/lock")
        holder.rollback()
    assert r.status_code == 409 and r.get_json() == {"error": "conflict"}


def test_another_database_error_during_a_request_is_a_json_500(app):
    mini = Flask("mini-error")
    register_error_handlers(mini)
    database.init_app(mini)

    @mini.route("/bad")
    def bad():
        database.current().execute(text("SELECT no_such_column FROM products"))
        return {"ok": True}

    r = mini.test_client().get("/bad")
    assert r.status_code == 500 and r.get_json() == {"error": "server_error"}


@pytest.mark.parametrize("state", ["23505", "40001", "40P01", "55P03"])
def test_conflict_states(state):
    from powererp.core.errors import is_conflict

    class Orig(Exception):
        sqlstate = state

    assert is_conflict(DBAPIError("SELECT", {}, Orig()))
    assert not is_conflict(DBAPIError("SELECT", {}, Exception()))


def test_too_large_answers_xml_on_the_powerware_services():
    mini = Flask("mini-413")
    mini.config["MAX_CONTENT_LENGTH"] = 50
    register_error_handlers(mini)

    @mini.route("/cgi-bin/service.p", methods=["POST"])
    @mini.route("/api/thing", methods=["POST"])
    def read_body():
        return {"size": len(request.get_data())}

    c = mini.test_client()
    r = c.post("/cgi-bin/service.p", data="x" * 500, content_type="application/xml")
    assert r.status_code == 413 and r.mimetype == "application/xml"
    assert b"<cErreur>too_large</cErreur>" in r.get_data()
    r = c.post("/api/thing", data="x" * 500, content_type="application/json")
    assert r.status_code == 413 and r.get_json() == {"error": "too_large"}


def test_a_refused_value_is_422_an_unreadable_body_400_and_the_powerware_services_keep_400():
    """Decision 0042: an AppError is 422 by default, 400 for BAD_REQUEST_CODES; its own status wins; under /cgi-bin/
    (SkyAI contract) a 422 is still answered 400. The body keeps the format of decision 0033."""
    assert AppError("required", "cCode").status == 422
    assert AppError("invalid_body").status == 400 and AppError("mail_failed").status == 400
    assert AppError("duplicate", "cCode", status=409).status == 409
    assert AppError("invalid_body", status=422).status == 422
    mini = Flask("mini-422")
    register_error_handlers(mini)

    @mini.route("/cgi-bin/service.p", methods=["POST"])
    @mini.route("/api/thing", methods=["POST"])
    def refuse():
        code = request.args.get("code", "required")
        raise AppError(code, "cCode" if code == "required" else None, status=409 if code == "duplicate" else None)

    c = mini.test_client()
    r = c.post("/api/thing")
    assert (r.status_code, r.get_json()) == (422, {"error": "required", "field": "cCode"})
    assert c.post("/api/thing?code=invalid_body").status_code == 400
    assert c.post("/api/thing?code=duplicate").status_code == 409
    r = c.post("/cgi-bin/service.p")
    assert (r.status_code, r.get_json()) == (400, {"error": "required", "field": "cCode"})
    assert c.post("/cgi-bin/service.p?code=duplicate").status_code == 409


# ---------------------------------------------------------------- start-up


def test_startup_lock_is_held_for_the_block(app):
    def try_lock():
        with database.engine.connect() as con:
            got = con.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": database.STARTUP_LOCK_KEY}).scalar()
            if got:
                con.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": database.STARTUP_LOCK_KEY})
            con.commit()
            return got

    with database.startup_lock():
        assert try_lock() is False  # a second process starting now waits
    assert try_lock() is True


def test_startup_lock_waits_for_the_other_process(app, monkeypatch, caplog):
    monkeypatch.setattr(database, "STARTUP_LOCK_POLL", 0.05)
    holder = database.engine.connect()
    holder.execute(text("SELECT pg_advisory_lock(:k)"), {"k": database.STARTUP_LOCK_KEY})
    holder.commit()

    def release():
        time.sleep(0.3)
        holder.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": database.STARTUP_LOCK_KEY})
        holder.commit()

    t = threading.Thread(target=release)
    t.start()
    started = time.monotonic()
    with caplog.at_level(logging.WARNING, logger="powererp.database"), database.startup_lock():
        waited = time.monotonic() - started
    t.join()
    holder.close()
    assert waited >= 0.25
    assert "waiting for the start-up lock" in caplog.text


def test_setdefault_setting_keeps_the_first_value(app):
    assert db.setdefault_setting("test_first", "a") == "a"
    assert db.setdefault_setting("test_first", "b") == "a"
    assert db.get_setting("test_first") == "a"


def test_secret_key_is_created_once(app, monkeypatch):
    from powererp.modules.auth.service import AuthService

    monkeypatch.delenv("ERP_SECRET_KEY")
    with database.session_scope() as s:
        s.execute(text("DELETE FROM settings WHERE key = 'secret_key'"))
    first = AuthService.secret_key()
    assert len(first) == 64 and AuthService.secret_key() == first


def test_settings_use_the_transaction_of_the_unit_of_work(app):
    with pytest.raises(RuntimeError, match="boom"), database.unit_of_work():
        db.set_setting("test_uow", "x")
        assert db.get_setting("test_uow") == "x"  # seen inside the transaction
        raise RuntimeError("boom")
    assert db.get_setting("test_uow") is None  # rolled back with it
    with pytest.raises(RuntimeError, match="boom"), database.unit_of_work():
        db.set_setting("test_uow", "y", own_transaction=True)  # e.g. the status of a backup
        raise RuntimeError("boom")
    assert db.get_setting("test_uow") == "y"


def test_a_setting_written_by_a_failed_request_is_not_kept(app, admin, monkeypatch):
    """The reset with another scenario writes demo_scenario / dataset in the transaction of the request: when the
    seed that follows fails, they are rolled back, and the scenario in memory is put back (decision 0006)."""
    lifecycle = container_of(app).get("lifecycle")
    before = (db.get_setting("demo_scenario"), db.get_setting("dataset"), lifecycle.scenario, lifecycle.snapshot())
    other = next(s for s in lifecycle.choices if s != lifecycle.scenario)

    def failing_seed():
        assert db.get_setting("demo_scenario") == other  # _switch did write it, in this request
        raise AppError("seed_failed")

    monkeypatch.setattr(lifecycle, "seed", failing_seed)
    with pytest.raises(AppError) as failed:
        demo_data(app, other)  # one transaction, as the request of the old POST /api/reset (decision 0044)
    assert failed.value.code == "seed_failed"
    after = (db.get_setting("demo_scenario"), db.get_setting("dataset"), lifecycle.scenario, lifecycle.snapshot())
    assert after == before


# ---------------------------------------------------------------- the seed never replaces business data (0006)


def _demo(app):
    from powererp.seed.demo import DemoData

    return container_of(app), DemoData.load("demo", db.get_setting("demo_scenario"))


def test_another_dataset_does_not_replace_the_data(client, app, caplog):
    from powererp.factory import _seed_or_migrate

    c, demo = _demo(app)
    client.post("/api/gl-accounts", json={"cCode": "7777", "cDesc": "Kept"})
    db.set_setting("dataset", "older-dataset")
    with caplog.at_level(logging.WARNING, logger="powererp.factory"):
        _seed_or_migrate(c, demo)
    assert _sql("SELECT description FROM gl_accounts WHERE code = '7777'") == [("Kept",)]
    assert db.get_setting("dataset") == "older-dataset"
    assert "ERP_RESEED" in caplog.text
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="powererp.factory"):
        _seed_or_migrate(c, demo)  # the next start: no second warning for the same dataset
    assert "not loaded over it" not in caplog.text


def test_erp_reseed_is_one_shot_per_token(client, app, monkeypatch, caplog):
    from powererp.factory import _seed_or_migrate

    c, demo = _demo(app)
    monkeypatch.setenv("ERP_RESEED", "token-a")
    client.post("/api/gl-accounts", json={"cCode": "7777", "cDesc": "Kept"})
    with caplog.at_level(logging.WARNING, logger="powererp.factory"):
        _seed_or_migrate(c, demo)
    assert _sql("SELECT description FROM gl_accounts WHERE code = '7777'") == []
    assert db.get_setting("reseed_token") == "token-a" and "REPLACES" in caplog.text
    client.post("/api/gl-accounts", json={"cCode": "7777", "cDesc": "Kept"})
    _seed_or_migrate(c, demo)  # the variable left set: the next starts keep the data
    assert _sql("SELECT description FROM gl_accounts WHERE code = '7777'") == [("Kept",)]
    monkeypatch.setenv("ERP_RESEED", "0")
    _seed_or_migrate(c, demo)
    assert _sql("SELECT description FROM gl_accounts WHERE code = '7777'") == [("Kept",)]
    monkeypatch.setenv("ERP_RESEED", "token-b")
    _seed_or_migrate(c, demo)
    assert _sql("SELECT description FROM gl_accounts WHERE code = '7777'") == []


def test_kept_data_still_gets_the_json_of_an_older_database(client, app):
    from powererp.factory import _seed_or_migrate

    c, demo = _demo(app)
    db.set_setting("dataset", "older-dataset")
    db.save_datasets({"gl": [{"cCode": "7778", "cDesc": "Legacy"}]})
    _seed_or_migrate(c, demo)
    assert _sql("SELECT description FROM gl_accounts WHERE code = '7778'") == [("Legacy",)]
    assert db.load_datasets() == {}
    assert db.get_setting("dataset") == "older-dataset"


def test_an_empty_database_is_seeded_and_keeps_the_json_of_an_older_database(app):
    """Seeding never drops legacy_datasets: the JSON documents are moved into the tables, and only those."""
    from powererp.factory import _seed_or_migrate

    c, demo = _demo(app)
    with database.unit_of_work():
        c.get("lifecycle").clear()
    db.set_setting("dataset", "")
    db.save_datasets({"gl": [{"cCode": "7777", "cDesc": "Legacy"}], "unknown_table": [{"x": 1}]})
    _seed_or_migrate(c, demo)
    assert db.get_setting("dataset") == demo.name
    assert _sql("SELECT count(*) FROM suppliers")[0][0] > 0  # seeded
    assert _sql("SELECT description FROM gl_accounts WHERE code = '7777'") == [("Legacy",)]  # moved
    assert set(db.load_datasets()) == {"unknown_table"}  # what was not moved stays


def test_a_failed_seed_changes_nothing(client, app, monkeypatch):
    """The seed, the move of the JSON documents and the settings are one transaction."""
    from powererp.factory import _seed_or_migrate

    c, demo = _demo(app)
    lifecycle = c.get("lifecycle")
    with database.unit_of_work():
        lifecycle.clear()
    db.set_setting("dataset", "")
    real_seed = lifecycle.seed

    def seed_then_fail():
        real_seed()
        raise RuntimeError("seed failed")

    monkeypatch.setattr(lifecycle, "seed", seed_then_fail)
    with pytest.raises(RuntimeError):
        _seed_or_migrate(c, demo)
    assert db.get_setting("dataset") == ""
    assert _sql("SELECT count(*) FROM suppliers")[0][0] == 0


# ---------------------------------------------------------------- review fixes (final)


def test_the_movement_sequence_is_never_lowered(app):
    """setval() is not undone by a rollback: a reset that fails later must not leave numbers already used."""
    from powererp import stock

    with database.unit_of_work():
        first = stock.next_movement_no()
        stock.set_next_movement_no(1)  # lower: ignored
        assert stock.next_movement_no() == first + 1
        stock.set_next_movement_no(first + 100)  # higher: taken
        assert stock.next_movement_no() == first + 100


def test_supplier_invoices_without_a_number_are_not_duplicates(app):
    from powererp.modules.purchasing import repository as purch

    with database.unit_of_work():
        for no in (991, 992):
            purch.inv_put({"id": no, "cNoFourn": "LUMPRO", "cNoFacture": "", "dDateFacture": "2026-11-01", "lines": []})
    assert _sql("SELECT count(*) FROM ap_invoices WHERE invoice_no IN (991, 992)") == [(2,)]
    with pytest.raises(IntegrityError), database.unit_of_work():
        for no, number in ((993, "DUP-1"), (994, "dup-1")):
            purch.inv_put({"id": no, "cNoFourn": "LUMPRO", "cNoFacture": number, "dDateFacture": "2026-11-01"})


def test_a_database_error_on_the_powerware_services_answers_xml():
    mini = Flask("mini-pw")
    register_error_handlers(mini)

    class Orig(Exception):
        sqlstate = "40P01"

    @mini.route("/cgi-bin/service.p")
    def deadlock():
        raise OperationalError("SELECT", {}, Orig())

    @mini.route("/cgi-bin/broken.p")
    def broken():
        raise OperationalError("SELECT", {}, Exception("gone"))

    c = mini.test_client()
    r = c.get("/cgi-bin/service.p")
    assert r.status_code == 409 and r.mimetype == "application/xml"
    assert b"<cErreur>conflict</cErreur>" in r.get_data()
    r = c.get("/cgi-bin/broken.p")
    assert r.status_code == 500 and b"<cErreur>server_error</cErreur>" in r.get_data()


def test_a_commit_failure_on_the_powerware_services_answers_xml(app, monkeypatch):
    """SkyAI reads the XML ttError of the PowerWARE services, also when the commit of the request fails."""
    mini, seen = _mini_app(monkeypatch, IntegrityError("INSERT", {}, psycopg.errors.UniqueViolation("dup")))
    r = mini.test_client().post("/cgi-bin/write.p")
    assert r.status_code == 409 and r.mimetype == "application/xml"
    assert b"<ttError><cErreur>conflict</cErreur></ttError>" in r.get_data()
    assert seen == [409]
    mini, seen = _mini_app(monkeypatch, OperationalError("COMMIT", {}, Exception("connection lost")))
    r = mini.test_client().post("/cgi-bin/write.p")
    assert r.status_code == 500 and b"<cErreur>server_error</cErreur>" in r.get_data()
    assert seen == [500]


def test_clear_puts_the_reference_tables_back_to_standard_and_has_data_ignores_them():
    """The units of measure are the same for every company: a clear leaves the standard ones, and they do not make
    an ERP look used (the start-up still seeds a cleared database). docs/decisions/0020"""
    from powererp.modules.system import DataLifecycle

    class Repo:
        def __init__(self, rows):
            self.rows = list(rows)

        def all(self):
            return self.rows

        def clear(self):
            self.rows = []

        def replace_all(self, rows):
            self.rows = list(rows)

    lifecycle, units, suppliers = DataLifecycle(), Repo([{"cCode": "M"}, {"cCode": "PALETTE"}]), Repo([{"cCode": "S1"}])
    lifecycle.add(units, "inv_uom", [{"cCode": "M"}, {"cCode": "KG"}], clear_to=lambda: [{"cCode": "UN"}])
    lifecycle.add(suppliers, "suppliers", [{"cCode": "S1"}])
    assert lifecycle.has_data()
    lifecycle.clear()
    assert units.rows == [{"cCode": "UN"}] and suppliers.rows == []  # the unit added by hand is gone
    assert not lifecycle.has_data()
    lifecycle.seed()  # reset: the demo units are loaded again
    assert [u["cCode"] for u in units.rows] == ["M", "KG"] and suppliers.rows


def test_a_cleared_database_is_seeded_again_although_it_has_the_standard_units(client, admin, app):
    """docs/decisions/0020: the standard units left by a clear do not make it look used (0006)."""
    from powererp.factory import _seed_or_migrate

    c, demo = _demo(app)
    clear_data(app)
    assert _sql("SELECT count(*) FROM suppliers")[0][0] == 0
    assert _sql("SELECT count(*) FROM uoms")[0][0] > 0
    db.set_setting("dataset", "older-dataset")
    _seed_or_migrate(c, demo)
    assert _sql("SELECT count(*) FROM suppliers")[0][0] > 0
    assert db.get_setting("dataset") == demo.name


# ------------------------------------------------------------------ B2 of the API audit: no HTML error page under /api
def test_an_http_error_under_the_api_is_json(admin, client):
    from conftest import PW

    r = admin.delete("/api/health")
    assert (r.status_code, r.mimetype, r.get_json()) == (405, "application/json", {"error": "method_not_allowed"})
    assert "GET" in r.headers["Allow"]
    r = client.patch("/api/products/CLAV-SF", json={})
    assert (r.status_code, r.get_json()) == (405, {"error": "method_not_allowed"})
    r = client.delete(PW + "/getStats.p")  # the PowerWARE services answer their XML ttError
    assert (r.status_code, r.mimetype) == (405, "application/xml")
    assert b"<ttError><cErreur>method_not_allowed</cErreur></ttError>" in r.get_data()
    r = admin.post("/")  # the page keeps Werkzeug's answer
    assert r.status_code == 405 and r.mimetype == "text/html"


def test_an_unexpected_error_is_logged_and_answered_500_json(caplog):
    mini = Flask("mini-bug")
    mini.config["PROPAGATE_EXCEPTIONS"] = False  # as in production (the tests propagate by default)
    register_error_handlers(mini)

    @mini.route("/api/bug")
    @mini.route("/cgi-bin/bug.p")
    def bug():
        raise AttributeError("'str' object has no attribute 'get'")

    @mini.route("/api/bad", methods=["POST"])
    def bad():
        return {"got": request.get_json()}  # not silent: a malformed body is Werkzeug's 400

    c = mini.test_client()
    with caplog.at_level(logging.ERROR, logger="powererp.core.errors"):
        r = c.get("/api/bug")
    assert (r.status_code, r.mimetype, r.get_json()) == (500, "application/json", {"error": "server_error"})
    assert "GET /api/bug: unexpected error" in caplog.text and "AttributeError" in caplog.text  # with the traceback
    r = c.get("/cgi-bin/bug.p")
    assert r.status_code == 500 and b"<cErreur>server_error</cErreur>" in r.get_data()
    r = c.post("/api/bad", data="{nope", content_type="application/json")
    assert (r.status_code, r.get_json()) == (400, {"error": "bad_request"})


def test_an_unexpected_error_still_reaches_the_tests_and_the_debugger():
    mini = Flask("mini-propagate")
    mini.config["TESTING"] = True  # PROPAGATE_EXCEPTIONS left unset: Flask propagates under TESTING or debug
    register_error_handlers(mini)

    @mini.route("/api/bug")
    def bug():
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError, match="boom"):
        mini.test_client().get("/api/bug")


def test_http_error_code_names():
    from werkzeug.exceptions import BadRequest, InternalServerError, MethodNotAllowed, UnsupportedMediaType

    from powererp.core.errors import http_error_code

    assert http_error_code(MethodNotAllowed()) == "method_not_allowed"
    assert http_error_code(BadRequest()) == "bad_request"
    assert http_error_code(UnsupportedMediaType()) == "unsupported_media_type"
    assert http_error_code(InternalServerError()) == "server_error"  # as the other server errors
