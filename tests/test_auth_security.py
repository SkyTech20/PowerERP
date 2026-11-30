"""Login and session security (docs/decisions/0014): the second signature counted like a login, the lockout counter
under concurrent requests, the same answer for unknown / inactive / locked users, the throttle per address, the end
of the sessions (logout, password, deactivation), the address of the audit log, partial user changes, the password
policy, the API key that is not an administrator, and the generated administrator password."""

import threading
import uuid

import pytest
from conftest import API_KEY

from powererp.container import container_of

PW = "Secret-123"


def _user(admin, **extra):
    name = "s" + uuid.uuid4().hex[:8]
    r = admin.post("/api/users", json={"username": name, "name": name, "role": "USER", "password": PW, **extra})
    assert r.status_code == 201, r.get_json()
    return r.get_json()


def _login(app, username, password=PW, ip=None):
    c = app.test_client()
    if ip:
        c.environ_base["REMOTE_ADDR"] = ip
    return c, c.post("/api/auth/login", json={"username": username, "password": password})


def _events(admin, **f):
    query = "&".join(f"{k}={v}" for k, v in f.items())
    return admin.get(f"/api/audit?size=500&{query}").get_json()["items"]


# ---------------------------------------------------------------- H1 second signature
def test_failed_second_signatures_lock_the_account(app, admin, monkeypatch):
    from powererp.core.errors import AppError

    monkeypatch.setenv("ERP_LOCKOUT_ATTEMPTS", "3")
    u = _user(admin)
    auth = container_of(app).get("auth")
    with app.test_request_context("/api/production-orders/1/records", method="POST"):
        for _ in range(3):
            with pytest.raises(AppError) as e:
                auth.signer(u["username"], "wrong-password")
            assert (e.value.code, e.value.field) == ("bad_signature", "cSecondPassword")
        with pytest.raises(AppError) as e:  # locked now: even the right password is refused
            auth.signer(u["username"], PW)
        assert e.value.code == "bad_signature"
    assert admin.get(f"/api/users/{u['id']}").get_json()["locked"] is True
    assert _login(app, u["username"])[1].status_code == 423  # the login is locked too
    assert {"signature_failed", "locked"} <= {e["event"] for e in _events(admin, user=u["username"])}


def test_a_good_second_signature(app, admin):
    u = _user(admin)
    with app.test_request_context("/api/production-orders/1/records", method="POST"):
        who = container_of(app).get("auth").signer(u["username"].upper(), PW)
    assert who == {"username": u["username"], "role": "USER", "is_admin": False}


# ---------------------------------------------------------------- M5 lockout counter
def test_failed_logins_at_the_same_time_are_all_counted(app, admin, monkeypatch):
    monkeypatch.setenv("ERP_LOCKOUT_ATTEMPTS", "100")
    u = _user(admin)
    codes = []

    def attempt(i):
        codes.append(_login(app, u["username"], "wrong-password", ip=f"10.1.0.{i}")[1].status_code)

    threads = [threading.Thread(target=attempt, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert codes == [401] * 8
    assert admin.get(f"/api/users/{u['id']}").get_json()["failed_logins"] == 8


# ---------------------------------------------------------------- M6 enumeration and throttle
def test_unknown_inactive_and_locked_users_get_the_same_answer(app, admin, monkeypatch):
    monkeypatch.setenv("ERP_LOCKOUT_ATTEMPTS", "2")
    off = _user(admin)
    admin.put(f"/api/users/{off['id']}", json={"active": False})
    locked = _user(admin)
    for _ in range(2):
        _login(app, locked["username"], "wrong-password")
    answers = [
        _login(app, "nobody-" + uuid.uuid4().hex[:6], PW)[1],
        _login(app, off["username"], PW)[1],  # inactive, right password
        _login(app, locked["username"], "wrong-password")[1],  # locked, wrong password
        _login(app, _user(admin)["username"], "wrong-password")[1],
    ]
    assert [(r.status_code, r.get_json()) for r in answers] == [(401, {"error": "bad_login"})] * 4
    r = _login(app, locked["username"], PW)[1]  # only the right password learns that it is locked
    assert (r.status_code, r.get_json()["error"]) == (423, "locked")


def test_the_address_is_throttled_after_too_many_failures(app, admin, monkeypatch):
    monkeypatch.setenv("ERP_LOGIN_IP_ATTEMPTS", "3")
    monkeypatch.setenv("ERP_LOCKOUT_ATTEMPTS", "0")
    u = _user(admin)
    for name in ("ghost1", "ghost2", u["username"]):  # spraying several accounts
        assert _login(app, name, "wrong-password", ip="10.9.9.9")[1].status_code == 401
    r = _login(app, u["username"], PW, ip="10.9.9.9")[1]  # even the right password: not checked
    assert (r.status_code, r.get_json()) == (429, {"error": "too_many_attempts"})
    assert _login(app, u["username"], PW, ip="10.9.9.10")[1].status_code == 200  # another address
    with app.test_request_context("/x", method="POST", environ_base={"REMOTE_ADDR": "10.9.9.9"}):
        from powererp.core.errors import AppError

        with pytest.raises(AppError) as e:
            container_of(app).get("auth").signer(u["username"], PW)
        assert (e.value.code, e.value.status) == ("too_many_attempts", 429)
    throttled = _events(admin, event="login_failed", user=u["username"])[0]
    assert (throttled["details"]["reason"], throttled["ip"]) == ("throttled", "10.9.9.9")


def test_throttle_off(app, admin, monkeypatch):
    monkeypatch.setenv("ERP_LOGIN_IP_ATTEMPTS", "0")
    for _ in range(25):
        assert _login(app, "ghost", "x", ip="10.8.8.8")[1].status_code == 401


# ---------------------------------------------------------------- M7 sessions
def test_a_password_change_ends_the_other_sessions(app, admin):
    u = _user(admin)
    a, _ = _login(app, u["username"])
    b, _ = _login(app, u["username"])
    assert a.post("/api/auth/password", json={"current": PW, "password": "Other-pass-1"}).status_code == 200
    assert a.get("/api/auth/me").status_code == 200  # the session that changed it goes on
    assert b.get("/api/auth/me").status_code == 401
    assert b.get("/api/suppliers").status_code == 401


def test_logout_ends_every_session_even_a_copied_cookie(app, admin):
    u = _user(admin)
    a, _ = _login(app, u["username"])
    cookie = a.get_cookie("powererp_session").value
    b = app.test_client()
    b.set_cookie("powererp_session", cookie)  # a stolen copy of the cookie
    assert b.get("/api/auth/me").status_code == 200
    a.post("/api/auth/logout")
    assert b.get("/api/auth/me").status_code == 401
    assert _login(app, u["username"])[1].status_code == 200  # logging in again works


def test_deactivation_and_a_new_password_by_the_administrator_end_the_sessions(app, admin):
    u = _user(admin)
    c, _ = _login(app, u["username"])
    assert admin.put(f"/api/users/{u['id']}", json={"password": "New-pass-123"}).status_code == 200
    assert c.get("/api/auth/me").status_code == 401
    c, _ = _login(app, u["username"], "New-pass-123")
    assert admin.put(f"/api/users/{u['id']}", json={"active": False}).status_code == 200
    assert c.get("/api/auth/me").status_code == 401
    # the administrator changing their own password on the users screen stays logged in
    me = admin.get("/api/auth/me").get_json()
    assert admin.put(f"/api/users/{me['id']}", json={"password": "Admin-new-pw-1"}).status_code == 200
    assert admin.get("/api/auth/me").status_code == 200


# ---------------------------------------------------------------- M9 address of the audit log
def test_x_forwarded_for_is_ignored_without_a_trusted_proxy(app, admin, monkeypatch):
    c = app.test_client()
    c.post("/api/auth/login", json={"username": "spoof", "password": "x"}, headers={"X-Forwarded-For": "1.2.3.4"})
    assert _events(admin, user="spoof")[0]["ip"] == "127.0.0.1"


def test_a_trusted_proxy_gives_the_client_address(admin, monkeypatch):
    """ERP_TRUSTED_PROXIES=1: the factory wraps the app in ProxyFix; the address is the hop the proxy added."""
    from conftest import TEST_DATABASE_URL
    from werkzeug.middleware.proxy_fix import ProxyFix

    from powererp.factory import create_app, trusted_proxies

    monkeypatch.setenv("ERP_TRUSTED_PROXIES", "1")
    behind = create_app(TEST_DATABASE_URL)
    assert isinstance(behind.wsgi_app, ProxyFix)
    c = behind.test_client()
    xff = {"X-Forwarded-For": "6.6.6.6, 5.5.5.5"}  # the client wrote 6.6.6.6; the proxy added 5.5.5.5
    assert c.post("/api/auth/login", json={"username": "behind", "password": "x"}, headers=xff).status_code == 401
    assert _events(admin, user="behind")[0]["ip"] == "5.5.5.5"
    for value, n in (("", 0), ("2", 2), ("x", 0), ("-1", 0)):
        monkeypatch.setenv("ERP_TRUSTED_PROXIES", value)
        assert trusted_proxies() == n
    assert not isinstance(create_app(TEST_DATABASE_URL).wsgi_app, ProxyFix)  # 0 (here "-1"): no ProxyFix


# ---------------------------------------------------------------- L14 partial changes, L18 password policy
def test_a_partial_change_keeps_the_other_fields(app, admin):
    u = _user(admin, email="x@mail.example", role="SALES", lang="fr")
    r = admin.put(f"/api/users/{u['id']}", json={"name": "Renamed"})
    row = r.get_json()
    assert (row["name"], row["email"], row["role"], row["lang"], row["active"]) == (
        "Renamed",
        "x@mail.example",
        "SALES",
        "fr",
        True,
    )


def test_password_policy(app, admin):
    name = "p" + uuid.uuid4().hex[:12]  # longer than the minimum: the user name itself is refused as "weak"
    for pw, code in (("short-1", "password_short"), (name.upper(), "password_weak"), ("x" * 12, "password_weak")):
        r = admin.post("/api/users", json={"username": name, "name": "T", "password": pw})
        assert (r.status_code, r.get_json()["error"], r.get_json()["field"]) == (400, code, "password"), pw
    u = _user(admin)
    c, _ = _login(app, u["username"])
    r = c.post("/api/auth/password", json={"current": PW, "password": u["username"]})
    assert r.get_json()["error"] in ("password_short", "password_weak")


# ---------------------------------------------------------------- the API key is not an administrator
def test_the_api_key_is_not_an_administrator_inside_the_routes(app, admin):
    from powererp.core.security import current_can, current_is_admin, current_username

    with app.test_request_context("/api/suppliers", headers={"X-API-Key": API_KEY}):
        assert (current_is_admin(), current_can("inv.items:view"), current_username()) == (False, True, "api")
    with app.test_request_context("/api/suppliers"):
        assert current_is_admin() is False  # nobody logged in
    assert current_is_admin() is True  # outside a request: the start-up


# ---------------------------------------------------------------- L18 generated administrator password
def test_a_generated_admin_password_is_written_to_a_file_not_to_the_log(app, tmp_path, monkeypatch, caplog):
    """ensure_admin on a database without users, without ERP_ADMIN_PASSWORD: the password is in the file only."""
    import logging

    from sqlalchemy import text

    from powererp import database
    from powererp.modules.auth.service import AuthService

    where = tmp_path / "secret" / "admin.txt"
    monkeypatch.setenv("ERP_ADMIN_PASSWORD_FILE", str(where))
    monkeypatch.delenv("ERP_ADMIN_PASSWORD", raising=False)
    with database.session_scope() as s:  # the tables are put back before the next test
        s.execute(text("DELETE FROM users"))
    with caplog.at_level(logging.DEBUG):
        AuthService.ensure_admin()
    lines = where.read_text(encoding="utf-8").splitlines()
    password = [x.split(": ", 1)[1] for x in lines if x.startswith("password: ")][0]
    assert len(password) >= 10 and password not in caplog.text and str(where) in caplog.text
    assert _login(app, "admin", password)[1].status_code == 200  # the password works
    AuthService.ensure_admin()  # a user exists: nothing created, the file is not rewritten
    assert where.read_text(encoding="utf-8").splitlines() == lines


def test_the_start_fails_when_the_password_file_cannot_be_written(tmp_path, monkeypatch):
    from sqlalchemy import func, select, text

    from powererp import database
    from powererp.models import User
    from powererp.modules.auth.service import AuthService

    monkeypatch.setenv("ERP_ADMIN_PASSWORD_FILE", str(tmp_path))  # a folder: cannot be written
    monkeypatch.delenv("ERP_ADMIN_PASSWORD", raising=False)
    with database.session_scope() as s:
        s.execute(text("DELETE FROM users"))
    with pytest.raises(RuntimeError, match="ERP_ADMIN_PASSWORD"):
        AuthService.ensure_admin()
    with database.session_scope() as s:
        assert s.scalar(select(func.count()).select_from(User)) == 0  # nothing created


# ---------------------------------------------------------------- change of the own password: counted like a login
def test_guessing_the_current_password_locks_and_is_throttled(app, admin, monkeypatch):
    monkeypatch.setenv("ERP_LOCKOUT_ATTEMPTS", "3")
    u = _user(admin)
    c, _ = _login(app, u["username"], ip="10.7.7.7")
    bad = {"current": "guess-guess", "password": "Brand-new-pw1"}
    assert [c.post("/api/auth/password", json=bad).get_json()["error"] for _ in range(3)] == ["bad_password"] * 3
    r = c.post("/api/auth/password", json={"current": PW, "password": "Brand-new-pw1"})  # locked now
    assert (r.status_code, r.get_json()["error"]) == (423, "locked")
    assert admin.get(f"/api/users/{u['id']}").get_json()["locked"] is True
    assert {"password_failed", "locked"} <= {e["event"] for e in _events(admin, user=u["username"])}
    # the throttle of the address counts these failures too
    monkeypatch.setenv("ERP_LOGIN_IP_ATTEMPTS", "3")
    r = c.post("/api/auth/password", json=bad)
    assert (r.status_code, r.get_json()["error"]) == (429, "too_many_attempts")
