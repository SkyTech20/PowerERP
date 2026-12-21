"""Login, access control and user administration."""

import uuid

from conftest import ADMIN_PASSWORD, PW


def _name():
    return "u" + uuid.uuid4().hex[:8]


def test_health_is_open(anon):
    assert anon.get("/api/health").get_json() == {"ok": True}


def test_api_needs_login(anon):
    assert anon.get("/api/suppliers").status_code == 401
    assert anon.get("/api/auth/me").status_code == 401


def test_api_key_opens_the_api(client):
    assert client.get("/api/suppliers").status_code == 200


def test_wrong_api_key_is_refused(app):
    c = app.test_client()
    assert c.get("/api/suppliers", headers={"X-API-Key": "wrong"}).status_code == 401


def test_powerware_services_need_the_key_when_set(anon, client):
    url = PW + "/getSupplierTerm.p?COMPANY=MA2"
    assert anon.get(url).status_code == 401
    assert client.get(url).status_code == 200


def test_powerware_services_are_closed_without_a_key(anon, monkeypatch):
    """docs/decisions/0005: no ERP_API_KEY, no access (ERP_POWERWARE_OPEN=1 is the explicit opt-out)."""
    url = PW + "/getSupplierTerm.p?COMPANY=MA2"
    monkeypatch.delenv("ERP_API_KEY")
    monkeypatch.delenv("ERP_POWERWARE_OPEN", raising=False)
    assert anon.get(url).status_code == 401
    monkeypatch.setenv("ERP_POWERWARE_OPEN", "1")
    assert anon.get(url).status_code == 200


def test_a_logged_in_session_does_not_open_the_powerware_services(admin, monkeypatch):
    monkeypatch.delenv("ERP_API_KEY")
    assert admin.get(PW + "/getSupplierTerm.p?COMPANY=MA2").status_code == 401


def test_api_key_is_refused_on_the_administrator_routes(client):
    assert client.get("/api/suppliers").status_code == 200
    assert client.post("/api/gl-accounts", json={"cCode": "8801", "cDesc": "Key"}).status_code == 201
    for method, url in (
        ("get", "/api/users"),
        ("get", "/api/roles"),
        ("get", "/api/admin/backup"),
        ("post", "/api/admin/backup/run"),
        ("get", "/api/audit"),
        ("get", "/api/privacy/policy"),
        ("put", "/api/admin/company"),
        ("post", "/api/reset"),
        ("post", "/api/clear"),
    ):
        r = getattr(client, method)(url, json={}) if method != "get" else client.get(url)
        assert r.status_code == 403, (method, url, r.status_code)
        assert r.get_json() == {"error": "forbidden"}


def _without_csrf_header(c):
    c.environ_base.pop("HTTP_X_REQUESTED_WITH", None)
    return c


def test_a_change_with_the_session_cookie_needs_the_header_of_the_screens(admin):
    _without_csrf_header(admin)
    body = {"cCode": "8802", "cDesc": "Csrf"}
    r = admin.post("/api/gl-accounts", json=body)
    assert r.status_code == 403 and r.get_json() == {"error": "csrf"}
    assert admin.get("/api/gl-accounts/8802").status_code == 404  # nothing saved; reads are not checked
    assert admin.post("/api/gl-accounts", json=body, headers={"Origin": "http://evil.example"}).status_code == 403
    assert admin.post("/api/gl-accounts", json=body, headers={"X-Requested-With": "XMLHttpRequest"}).status_code == 403
    assert admin.post("/api/gl-accounts", json=body, headers={"X-Requested-With": "PowerERP"}).status_code == 201


def test_a_same_origin_change_passes_the_csrf_check(admin):
    _without_csrf_header(admin)
    r = admin.post("/api/gl-accounts", json={"cCode": "8803", "cDesc": "O"}, headers={"Origin": "http://localhost"})
    assert r.status_code == 201
    r = admin.put(
        "/api/gl-accounts/8803", json={"cCode": "8803", "cDesc": "R"}, headers={"Referer": "http://localhost/#gl"}
    )
    assert r.status_code == 200
    assert admin.delete("/api/gl-accounts/8803", headers={"Origin": "null"}).status_code == 403


def test_api_key_calls_and_login_are_not_csrf_checked(app, client):
    assert (
        _without_csrf_header(client).post("/api/gl-accounts", json={"cCode": "8804", "cDesc": "K"}).status_code == 201
    )
    c = _without_csrf_header(app.test_client())
    assert c.post("/api/auth/login", json={"username": "admin", "password": ADMIN_PASSWORD}).status_code == 200


def test_request_bodies_are_limited(app, admin, monkeypatch):
    assert app.config["MAX_CONTENT_LENGTH"] == 10 * 1024 * 1024
    monkeypatch.setitem(app.config, "MAX_CONTENT_LENGTH", 200)
    r = admin.post("/api/gl-accounts", json={"cCode": "8805", "cDesc": "x" * 500})
    assert r.status_code == 413 and r.get_json() == {"error": "too_large"}


def test_max_content_length_setting(monkeypatch):
    from powererp.factory import max_content_length

    monkeypatch.setenv("ERP_MAX_CONTENT_LENGTH", "2048")
    assert max_content_length() == 2048
    for bad in ("abc", "0", "-5", ""):
        monkeypatch.setenv("ERP_MAX_CONTENT_LENGTH", bad)
        assert max_content_length() == 10 * 1024 * 1024


def test_login_ok_and_me(admin):
    me = admin.get("/api/auth/me").get_json()
    assert me["username"] == "admin" and me["role"] == "ADMIN" and me["isAdmin"] is True
    assert "password_hash" not in me


def test_login_bad_password(anon):
    r = anon.post("/api/auth/login", json={"username": "admin", "password": "nope"})
    assert r.status_code == 401 and r.get_json()["error"] == "bad_login"


def test_logout(admin):
    admin.post("/api/auth/logout")
    assert admin.get("/api/auth/me").status_code == 401


def test_admin_creates_user_and_user_cannot_manage_users(admin, app):
    name = _name()
    r = admin.post("/api/users", json={"username": name, "name": "Test", "role": "user", "password": "Secret-123"})
    assert r.status_code == 201
    assert "password_hash" not in r.get_json()

    u = app.test_client()
    assert u.post("/api/auth/login", json={"username": name, "password": "Secret-123"}).status_code == 200
    assert u.get("/api/suppliers").status_code == 200
    assert u.get("/api/users").status_code == 403


def test_user_rules(admin):
    name = _name()
    assert (
        admin.post("/api/users", json={"username": name, "name": "T", "password": "123"}).get_json()["error"]
        == "password_short"
    )
    assert admin.post("/api/users", json={"username": name, "name": "T"}).get_json() == {
        "error": "required",
        "field": "password",
    }
    assert (
        admin.post(
            "/api/users", json={"username": name, "name": "T", "role": "boss", "password": "Secret-123"}
        ).status_code
        == 400
    )
    assert admin.post("/api/users", json={"username": name, "name": "T", "password": "Secret-123"}).status_code == 201
    dup = admin.post("/api/users", json={"username": name.upper(), "name": "T", "password": "Secret-123"})
    assert dup.status_code == 409


def test_inactive_user_cannot_login(admin, app):
    name = _name()
    uid = admin.post("/api/users", json={"username": name, "name": "T", "password": "Secret-123"}).get_json()["id"]
    assert admin.put(f"/api/users/{uid}", json={"name": "T", "active": False}).status_code == 200
    r = app.test_client().post("/api/auth/login", json={"username": name, "password": "Secret-123"})
    assert r.status_code == 401


def test_cannot_delete_self_or_last_admin(admin):
    me = admin.get("/api/auth/me").get_json()
    assert admin.delete(f"/api/users/{me['id']}").get_json()["error"] == "self_delete"
    r = admin.put(f"/api/users/{me['id']}", json={"name": "Administrator", "role": "user"})
    assert r.status_code == 409 and r.get_json()["error"] == "last_admin"


def test_change_own_password(admin, app):
    name = _name()
    admin.post("/api/users", json={"username": name, "name": "T", "password": "Secret-123"})
    u = app.test_client()
    u.post("/api/auth/login", json={"username": name, "password": "Secret-123"})
    assert (
        u.post("/api/auth/password", json={"current": "bad", "password": "Secret-456"}).get_json()["error"]
        == "bad_password"
    )
    assert u.post("/api/auth/password", json={"current": "Secret-123", "password": "Secret-456"}).status_code == 200
    u.post("/api/auth/logout")
    assert u.post("/api/auth/login", json={"username": name, "password": "Secret-456"}).status_code == 200


def test_admin_password_from_env_works(anon):
    assert anon.post("/api/auth/login", json={"username": "admin", "password": ADMIN_PASSWORD}).status_code == 200


def test_language_of_the_user(admin, anon, client):
    assert admin.post("/api/auth/lang", json={"lang": "fr"}).get_json() == {"ok": True}
    assert admin.get("/api/auth/me").get_json()["lang"] == "fr"
    # an unknown language was answered 200 and dropped (S5 of the API audit)
    for lang in ("de", "", None):
        r = admin.post("/api/auth/lang", json={"lang": lang})
        assert (r.status_code, r.get_json()) == (400, {"error": "invalid_choice", "field": "lang"}), lang
    assert admin.get("/api/auth/me").get_json()["lang"] == "fr"
    assert admin.post("/api/auth/lang", json={"lang": "en"}).status_code == 200
    assert anon.post("/api/auth/lang", json={"lang": "fr"}).status_code == 401
    assert client.post("/api/auth/lang", json={"lang": "fr"}).status_code == 401  # the API key is no user


def test_role_list_pages_when_asked_and_lists_every_role_otherwise(admin):
    every = admin.get("/api/roles").get_json()  # the Roles screen shows every role
    assert every["total"] >= 2 and (every["page"], every["size"], len(every["items"])) == (
        1,
        every["total"],
        every["total"],
    )
    page = admin.get("/api/roles?size=1&page=2").get_json()
    assert (page["total"], page["page"], page["size"]) == (every["total"], 2, 1)
    assert page["items"] == every["items"][1:2]
