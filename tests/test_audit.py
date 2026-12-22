"""The audit trail and the login lockout (step 4): security events, every change kept with its screen and record,
the reads and calculations left out, secrets masked, the lockout and the unlock, the screen's API and export."""

import io
import uuid

import pytest
from conftest import ADMIN_PASSWORD


def _user(admin, password="Secret-123", role="USER"):
    name = "u" + uuid.uuid4().hex[:8]
    r = admin.post("/api/users", json={"username": name, "name": name, "role": role, "password": password})
    assert r.status_code == 201, r.get_json()
    return r.get_json()


def _events(admin, **f):
    query = "&".join(f"{k}={v}" for k, v in f.items())
    return admin.get(f"/api/audit?size=500&{query}").get_json()["items"]


def test_logins_good_and_bad_are_kept(app, admin):
    u = _user(admin)
    c = app.test_client()
    assert c.post("/api/auth/login", json={"username": u["username"], "password": "nope"}).status_code == 401
    assert c.post("/api/auth/login", json={"username": "ghost", "password": "x"}).status_code == 401
    assert c.post("/api/auth/login", json={"username": u["username"], "password": "Secret-123"}).status_code == 200
    assert c.post("/api/auth/logout").status_code == 200
    mine = [(e["event"], e["details"].get("reason")) for e in _events(admin, kind="security", user=u["username"])]
    assert mine == [("logout", None), ("login_ok", None), ("login_failed", "bad_password")]  # newest first
    ghost = _events(admin, user="ghost")[0]
    assert (ghost["event"], ghost["details"]["reason"], ghost["ip"]) == ("login_failed", "unknown_user", "127.0.0.1")
    assert all("nope" not in str(e) and "Secret-123" not in str(e) for e in _events(admin))  # never a password


def test_lockout_after_failed_logins_and_unlock(app, admin, monkeypatch):
    monkeypatch.setenv("ERP_LOCKOUT_ATTEMPTS", "3")
    monkeypatch.setenv("ERP_LOCKOUT_MINUTES", "10")
    u = _user(admin)
    c = app.test_client()
    bad = {"username": u["username"], "password": "wrong1"}
    assert [c.post("/api/auth/login", json=bad).status_code for _ in range(2)] == [401, 401]
    r = c.post("/api/auth/login", json=bad)
    # the attempt that locks answers like any wrong password (docs/decisions/0014: no account enumeration)
    assert (r.status_code, r.get_json()) == (401, {"error": "bad_login"})
    assert c.post("/api/auth/login", json=bad).get_json() == {"error": "bad_login"}  # locked, wrong password
    # locked: even the right password is refused; only the right password learns that the account is locked
    good = {"username": u["username"], "password": "Secret-123"}
    r = c.post("/api/auth/login", json=good)
    assert (r.status_code, r.get_json()["error"], r.get_json()["detail"]) == (423, "locked", "10")
    row = admin.get(f"/api/users/{u['id']}").get_json()
    assert row["locked"] is True and row["locked_until"]
    listed = [x for x in admin.get("/api/users?size=500").get_json()["items"] if x["id"] == u["id"]][0]
    assert listed["locked"] is True
    events = [e["event"] for e in _events(admin, user=u["username"])]
    assert events[:4] == ["login_locked", "login_failed", "locked", "login_failed"]
    # the administrator unlocks: the user logs in again at once
    r = admin.post(f"/api/users/{u['id']}/unlock")
    assert r.status_code == 200 and r.get_json()["locked"] is False and r.get_json()["failed_logins"] == 0
    assert c.post("/api/auth/login", json=good).status_code == 200
    unlocked = _events(admin, event="unlocked", user=u["username"])[0]
    assert unlocked["details"]["by"] == "admin"


def test_a_good_login_forgets_the_failed_ones(app, admin, monkeypatch):
    monkeypatch.setenv("ERP_LOCKOUT_ATTEMPTS", "2")
    u = _user(admin)
    c = app.test_client()
    bad = {"username": u["username"], "password": "wrong1"}
    good = {"username": u["username"], "password": "Secret-123"}
    assert c.post("/api/auth/login", json=bad).status_code == 401
    assert c.post("/api/auth/login", json=good).status_code == 200
    assert c.post("/api/auth/login", json=bad).status_code == 401  # 1 in a row again: not locked
    assert c.post("/api/auth/login", json=good).status_code == 200


def test_lockout_off(app, admin, monkeypatch):
    monkeypatch.setenv("ERP_LOCKOUT_ATTEMPTS", "0")
    u = _user(admin)
    c = app.test_client()
    for _ in range(8):
        assert c.post("/api/auth/login", json={"username": u["username"], "password": "x"}).status_code == 401


def test_changes_are_kept_reads_and_calculations_are_not(client, admin):
    r = client.post("/api/customers", json={"cCode": "AUDIT-1", "cName": "Audit test", "cTaxGroup": "QC"})
    assert r.status_code == 201, r.get_json()
    client.put("/api/customers/AUDIT-1", json={**r.get_json(), "cName": "Audit test 2"})
    client.get("/api/customers/AUDIT-1")
    client.post("/api/production-orders/calc", json={"cProduct": "PAIN-BL-675", "dQty": "10"})  # a view: not kept
    client.post("/api/customers", json={"cCode": ""})  # refused (400): nothing changed, not kept
    rows = _events(admin, kind="change", q="audit-1")
    assert [(e["event"], e["screen"], e["record"], e["username"], e["method"]) for e in rows] == [
        ("edit", "sales.customers", "AUDIT-1", "api", "PUT"),
        ("create", "sales.customers", "AUDIT-1", "api", "POST"),
    ]
    assert rows[1]["details"]["sent"]["cName"] == "Audit test"
    assert not _events(admin, q="production-orders/calc")


def test_actions_and_secrets(app, admin):
    u = _user(admin, password="Secret-123")
    events = _events(admin, kind="change", screen="admin.users")
    created = [e for e in events if e["record"] == u["username"]][0]
    assert created["event"] == "create" and created["details"]["sent"]["password"] == "***"
    c = app.test_client()
    c.post("/api/auth/login", json={"username": u["username"], "password": "Secret-123"})
    assert c.post("/api/auth/password", json={"current": "bad", "password": "Secret-456"}).status_code == 400
    assert c.post("/api/auth/password", json={"current": "Secret-123", "password": "Secret-456"}).status_code == 200
    mine = [e["event"] for e in _events(admin, user=u["username"])]
    assert mine[:2] == ["password_changed", "password_failed"]
    # an action of a document: its name is the event
    o = admin.post("/api/production-orders", json={"cProduct": "PAIN-BL-675", "dQty": "100"}).get_json()
    admin.post(f"/api/production-orders/{o['iNo']}/release", json={"cComment": "go"})
    rel = _events(admin, screen="prod.orders", event="release")[0]
    assert (rel["record"], rel["username"], rel["details"]["sent"]) == (str(o["iNo"]), "admin", {"cComment": "go"})


def test_access_denied_is_a_security_event(app, admin):
    u = _user(admin)
    admin.put(f"/api/users/{u['id']}", json={**u, "role": "SALES"})
    c = app.test_client()
    c.post("/api/auth/login", json={"username": u["username"], "password": "Secret-123"})
    assert c.get("/api/audit").status_code == 403
    assert c.delete("/api/suppliers/TECBUR").status_code == 403
    denied = _events(admin, event="access_denied", user=u["username"])
    assert {e["path"] for e in denied} == {"/api/audit", "/api/suppliers/TECBUR"}


def test_filters_and_export(admin):
    from openpyxl import load_workbook

    admin.post("/api/auth/logout")
    admin.post("/api/auth/login", json={"username": "admin", "password": ADMIN_PASSWORD})
    page = admin.get("/api/audit?kind=security&size=1").get_json()
    assert page["size"] == 1 and page["total"] >= 2 and len(page["items"]) == 1
    assert page["items"][0]["event"] == "login_ok"
    assert admin.get("/api/audit?from=2000-01-01&to=2000-01-02").get_json()["total"] == 0
    f = admin.get("/api/audit/filters").get_json()
    assert "admin" in f["users"] and f["events"]["security"][0] == "login_ok"
    r = admin.get("/api/audit/export?kind=security&lang=fr")
    assert r.status_code == 200 and "audit-log.xlsx" in r.headers["Content-Disposition"]
    ws = load_workbook(io.BytesIO(r.data)).active
    assert ws.title == "Journal d'audit" and ws["B1"].value == "Utilisateur"
    assert ws["D2"].value == "login_ok" and ws["B2"].value == "admin"


@pytest.mark.parametrize("value, kept", [("x" * 400, "x" * 300 + "..."), (list(range(60))[:3], [0, 1, 2])])
def test_mask_cuts_long_values(value, kept):
    from powererp.modules.audit.service import mask

    assert mask({"v": value, "apiKey": "k", "cPassword": "p", "empty_password": ""})["v"] == kept
    assert mask({"apiKey": "k", "cPassword": "p", "empty_password": ""}) == {
        "apiKey": "***",
        "cPassword": "***",
        "empty_password": "",
    }


def test_export_never_runs_a_formula_and_is_kept(app, admin):
    """H3: a user name typed as a formula is written as text; M12: the export itself is a security event."""
    from openpyxl import load_workbook

    app.test_client().post("/api/auth/login", json={"username": "=1+2", "password": "x"})
    r = admin.get("/api/audit/export?user==1%2B2")
    ws = load_workbook(io.BytesIO(r.data)).active
    assert ws["B2"].value == "'=1+2" and ws["D2"].value == "login_failed"
    [e] = _events(admin, event="audit_exported")
    assert (e["username"], e["details"]["filters"]) == ("admin", {"user": "=1+2"})


# ---------------------------------------------------------------- per account (docs/decisions/0038 §2, §3)


def _rows(**where):
    """The audit rows in the database itself (account_id, company_id, username, event)."""
    from sqlalchemy import text

    from powererp import database

    cond = " AND ".join(f"{k} = :{k}" for k in where) or "true"
    with database.engine.connect() as con:
        return [
            tuple(r)
            for r in con.execute(
                text(f"SELECT account_id, company_id, username, event FROM audit_log WHERE {cond} ORDER BY id"), where
            )
        ]


def test_each_account_keeps_and_reads_only_its_own_log(tenants, admin, admin_b, agent_a):
    """B's logins and changes carry B's account and company; A's screen, filters and export never show them."""
    from openpyxl import load_workbook

    r = admin_b.post("/api/customers", json={"cCode": "AUD-B", "cName": "Audit B", "cTaxGroup": "QC"})
    assert r.status_code == 201, r.get_json()
    r = agent_a.post("/api/customers", json={"cCode": "AUD-A", "cName": "Audit A", "cTaxGroup": "QC"})
    assert r.status_code == 201, r.get_json()
    b, a = tenants.b, tenants.a
    assert (b.account_id, None, "bossb", "login_ok") in _rows(username="bossb", event="login_ok")
    assert _rows(record="AUD-B") == [(b.account_id, b.company_id, "bossb", "create")]
    assert _rows(record="AUD-A") == [(a.account_id, a.company_id, "agent:tenant-a", "create")]
    # B reads its own rows, A never sees them
    mine = [e for e in admin_b.get("/api/audit?size=500").get_json()["items"]]
    assert {"bossb"} == {e["username"] for e in mine if e["username"] != "agent"}
    a_log = admin.get("/api/audit?size=500").get_json()
    assert a_log["total"] > 0 and not [e for e in a_log["items"] if e["username"] == "bossb"]
    assert "AUD-B" not in str(a_log) and "AUD-A" in str(a_log)
    assert admin.get("/api/audit?user=bossb").get_json()["total"] == 0
    assert "bossb" not in admin.get("/api/audit/filters").get_json()["users"]
    assert "bossb" in admin_b.get("/api/audit/filters").get_json()["users"]
    ws = load_workbook(io.BytesIO(admin.get("/api/audit/export").data)).active
    assert "bossb" not in {row[1] for row in ws.iter_rows(min_row=2, values_only=True)}


def test_a_refused_login_has_no_account_and_only_single_tenancy_shows_it(app, admin, monkeypatch):
    c = app.test_client()
    assert c.post("/api/auth/login", json={"username": "ghost-z", "password": "x"}).status_code == 401
    assert _rows(username="ghost-z") == [(None, None, "ghost-z", "login_failed")]
    assert admin.get("/api/audit?user=ghost-z").get_json()["total"] == 1  # single tenancy: as before
    monkeypatch.setenv("ERP_TENANCY", "saas")
    r = admin.get("/api/audit?user=ghost-z")
    assert r.status_code == 200 and r.get_json()["total"] == 0  # SaaS: the platform's, never an account's
    assert "ghost-z" not in admin.get("/api/audit/filters").get_json()["users"]
