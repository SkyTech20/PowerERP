"""Administration > API keys: the Agent Keys (docs/decisions/0034).

A key created by a logged-in administrator, shown once and kept hashed; "Authorization: Bearer <key>" acts as the
administrator "agent:<name>" everywhere but the management of the keys; revoked / expired / wrong keys get 401; the
address is throttled; every call is logged (no body, secrets redacted); a rate limit per key.
"""

import hashlib
import logging
import re
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from conftest import API_KEY, PW
from sqlalchemy import text

from powererp import database

URL = "/api/admin/agent-keys"
FAKE_PG_DUMP = Path(__file__).resolve().parent / "tools" / "fake_pg_dump.py"


def make_key(admin, name="robot-1", **extra):
    r = admin.post(URL, json={"name": name, **extra})
    assert r.status_code == 201, r.get_json()
    return r.get_json()


def agent(app, key):
    """A client that sends only the Agent Key: no cookie and no X-Requested-With (no CSRF check with a bearer)."""
    c = app.test_client()
    c.environ_base.pop("HTTP_X_REQUESTED_WITH", None)
    c.environ_base["HTTP_AUTHORIZATION"] = f"Bearer {key}"
    return c


def activity(key_id):
    with database.session_scope() as s:
        return [
            dict(r)
            for r in s.execute(
                text("SELECT * FROM agent_key_activity WHERE key_id = :k ORDER BY id"), {"k": key_id}
            ).mappings()
        ]


# ---------------------------------------------------------------- the key: shown once, kept hashed
def test_the_key_is_shown_once_and_stored_hashed(admin):
    k = make_key(admin)
    key = k["key"]
    assert re.fullmatch(r"perp_ak_[A-Za-z0-9_-]{43}", key)
    assert k["prefix"] == key[8:16] and k["status"] == "active" and k["createdBy"] == "admin"
    assert k["expiresAt"] is None and k["lastUsedAt"] is None
    with database.session_scope() as s:
        row = dict(s.execute(text("SELECT * FROM agent_keys WHERE id = :i"), {"i": k["id"]}).mappings().one())
    assert row["key_hash"] == hashlib.sha256(key.encode()).hexdigest()
    assert all(key not in str(v) for v in row.values())  # the key itself is nowhere in the row
    listed = admin.get(URL).get_json()
    assert listed["total"] == 1
    [item] = listed["items"]
    assert "key" not in item and "key_hash" not in item and "keyHash" not in item
    assert key not in str(listed)
    # the creation is in the audit log, without the key
    log = admin.get("/api/audit?event=agent_key_created").get_json()["items"]
    assert log and log[0]["username"] == "admin" and log[0]["details"]["name"] == "robot-1"
    assert log[0]["details"]["prefix"] == k["prefix"]
    with database.session_scope() as s:
        dumped = s.execute(text("SELECT string_agg(audit_log::text, ' ') FROM audit_log")).scalar()
    assert key not in (dumped or "")


def test_name_and_expiry_are_checked(admin):
    assert admin.post(URL, json={}).get_json() == {"error": "required", "field": "name"}
    assert admin.post(URL, json={"name": "a b"}).get_json() == {"error": "invalid_value", "field": "name"}
    assert admin.post(URL, json={"name": "x" * 61}).get_json()["error"] == "invalid_value"
    make_key(admin, "dup")
    r = admin.post(URL, json={"name": "DUP"})
    assert (r.status_code, r.get_json()) == (409, {"error": "duplicate", "field": "name"})
    r = admin.post(URL, json={"name": "old", "expiresAt": "2020-01-01"})
    assert (r.status_code, r.get_json()) == (422, {"error": "invalid_date", "field": "expiresAt"})
    assert admin.post(URL, json={"name": "bad", "expiresAt": "soon"}).get_json()["error"] == "invalid_date"
    k = make_key(admin, "dated", expiresAt="2099-12-31")
    assert k["expiresOn"] == "2099-12-31" and k["status"] == "active"


# ---------------------------------------------------------------- what the key may do
def test_a_bearer_works_on_normal_and_administrator_routes(app, admin):
    k = make_key(admin, "robot")
    c = agent(app, k["key"])
    assert c.get("/api/suppliers").status_code == 200
    # users, roles, audit log: the administrator routes
    r = c.post("/api/users", json={"username": "made-by-agent", "name": "M", "role": "USER"})
    assert r.status_code == 201, r.get_json()
    r = c.post("/api/roles", json={"cCode": "AGROLE", "cDescFR": "Rôle", "permissions": ["pur.po:view"]})
    assert r.status_code == 201, r.get_json()
    r = c.put("/api/roles/AGROLE", json={"cDescFR": "Rôle 2", "permissions": ["pur.po:view", "pur.po:edit"]})
    assert r.status_code == 200 and r.get_json()["permissions"] == ["pur.po:view", "pur.po:edit"]
    assert c.get("/api/audit").status_code == 200
    assert c.get("/api/lookups/roles").status_code == 200
    # the changes are in the audit log under agent:<name>
    log = admin.get("/api/audit?user=agent:robot&kind=change").get_json()["items"]
    assert {e["event"] for e in log} >= {"create", "edit"}
    assert {e["screen"] for e in log} >= {"admin.users", "admin.roles"}
    # the role history names the agent too
    history = admin.get("/api/roles/AGROLE/history").get_json()
    assert any(h["cUser"] == "agent:robot" for h in history)


def test_a_change_needs_no_csrf_header_and_is_named_after_the_agent(app, admin):
    k = make_key(admin, "csrf-free")
    c = agent(app, k["key"])
    assert "HTTP_X_REQUESTED_WITH" not in c.environ_base
    r = c.post("/api/suppliers", json={"cCode": "AGSUP", "cName": "Agent supplier"})
    assert r.status_code == 201, r.get_json()
    assert c.delete("/api/suppliers/AGSUP").status_code == 200
    log = admin.get("/api/audit?user=agent:csrf-free").get_json()["items"]
    assert [(e["event"], e["record"]) for e in log if e["kind"] == "change"] == [
        ("delete", "AGSUP"),
        ("create", "AGSUP"),
    ]


def test_the_destructive_administrator_routes_are_reachable(app, admin, tmp_path, monkeypatch):
    k = make_key(admin, "ops")
    c = agent(app, k["key"])
    # backup now (a fake pg_dump), in the folder the administrator chose: the key reads the settings and runs a backup,
    # but cannot change the folder nor download a file (a dump holds the password hashes of the users)
    monkeypatch.setenv("PG_DUMP", f"{sys.executable} {FAKE_PG_DUMP}")
    settings = {"enabled": False, "intervalHours": 24, "path": str(tmp_path), "keep": 3}
    r = c.put("/api/admin/backup", json=settings)
    assert r.status_code == 403 and r.get_json() == {"error": "forbidden"}
    assert admin.put("/api/admin/backup", json=settings).status_code == 200
    assert c.get("/api/admin/backup").get_json()["settings"]["path"] == str(tmp_path)
    r = c.post("/api/admin/backup/run")
    assert r.status_code == 200, r.get_json()
    name = r.get_json()["status"]["lastFile"]
    r = c.get(f"/api/admin/backup/files/{name}")
    assert r.status_code == 403 and r.get_json() == {"error": "forbidden"}
    assert admin.get(f"/api/admin/backup/files/{name}").status_code == 200
    # Law 25: anonymize a (deactivated) user
    u = admin.post("/api/users", json={"username": "leaver", "name": "Lee", "role": "USER", "password": "Secret-123"})
    u = u.get_json()
    assert admin.put(f"/api/users/{u['id']}", json={**u, "active": False}).status_code == 200
    r = c.post(f"/api/privacy/user/{u['id']}/anonymize")
    assert r.status_code == 200, r.get_json()
    # the demo data reset and the clear are gone (decision 0044, SaaS only): no route
    assert c.post("/api/reset").status_code == 404
    assert c.post("/api/clear").status_code == 404


def test_the_agent_gets_what_the_administrator_gets_no_more(app, admin):
    """The checks inside the routes see an administrator (current_is_admin, current_can), named agent:<name>."""
    from powererp.core.security import current_can, current_is_admin, current_username

    k = make_key(admin, "inside")
    with app.test_request_context("/api/suppliers", headers={"Authorization": f"Bearer {k['key']}"}):
        app.preprocess_request()
        assert current_is_admin() is True
        assert current_can("inv.movements:reserve") is True  # as an administrator (not an extra of the API key)
        assert current_username() == "agent:inside"
    # the account routes of a person do not apply to a key (no user behind it)
    c = agent(app, k["key"])
    assert c.post("/api/auth/password", json={"current": "x", "password": "Another-123"}).status_code == 401


def test_cgi_bin_works_with_an_agent_key(app, admin, anon):
    k = make_key(admin, "skyai-agent")
    assert anon.get(f"{PW}/getSupplierTerm.p?COMPANY=MA2&SupplierCode=lumpro").status_code == 401
    r = agent(app, k["key"]).get(f"{PW}/getSupplierTerm.p?COMPANY=MA2&SupplierCode=lumpro")
    assert r.status_code == 200 and b"<ttSupplier>" in r.data
    last = activity(k["id"])[-1]
    assert last["path"].startswith("/cgi-bin/")
    assert last["query"] == "COMPANY=MA2&SupplierCode=lumpro"  # the business codes of the feed are not redacted


# ---------------------------------------------------------------- refused keys
def test_revoked_and_expired_keys_get_401(app, admin):
    k = make_key(admin, "short-lived")
    c = agent(app, k["key"])
    assert c.get("/api/suppliers").status_code == 200
    r = admin.post(f"{URL}/{k['id']}/revoke")
    assert r.status_code == 200 and r.get_json()["status"] == "revoked" and r.get_json()["revokedBy"] == "admin"
    r = c.get("/api/suppliers")
    assert (r.status_code, r.get_json()) == (401, {"error": "invalid_key"})
    assert admin.post(f"{URL}/{k['id']}/revoke").get_json() == {"error": "already_revoked"}
    assert admin.post(f"{URL}/999999/revoke").status_code == 404
    log = admin.get("/api/audit?event=agent_key_revoked").get_json()["items"]
    assert log[0]["details"] == {"name": "short-lived", "prefix": k["prefix"]}

    e = make_key(admin, "expiring", expiresAt="2099-01-01")
    with database.session_scope() as s:
        s.execute(
            text("UPDATE agent_keys SET expires_at = :t WHERE id = :i"),
            {"t": datetime.now(UTC) - timedelta(seconds=1), "i": e["id"]},
        )
    r = agent(app, e["key"]).get("/api/suppliers")
    assert (r.status_code, r.get_json()) == (401, {"error": "invalid_key"})
    statuses = {i["name"]: i["status"] for i in admin.get(URL).get_json()["items"]}
    assert statuses == {"short-lived": "revoked", "expiring": "expired"}
    assert [i["name"] for i in admin.get(f"{URL}?status=expired").get_json()["items"]] == ["expiring"]


def test_a_wrong_key_gets_401_and_the_address_is_throttled(app, admin, monkeypatch):
    monkeypatch.setenv("ERP_LOGIN_IP_ATTEMPTS", "3")
    good = make_key(admin, "good")
    wrong = good["key"][:-4] + ("AAAA" if not good["key"].endswith("AAAA") else "BBBB")
    for bad in (wrong, "perp_ak_short", "something-else"):
        r = agent(app, bad).get("/api/suppliers")
        assert (r.status_code, r.get_json()) == (401, {"error": "invalid_key"})
    for _ in range(2):  # over the limit: 429, and nothing more is written to the audit log
        r = agent(app, wrong).get("/api/suppliers")
        assert (r.status_code, r.get_json()) == (429, {"error": "too_many_attempts"})
    # a valid key is looked up first: it is never blocked by the failures of its address (only its rate limit)
    assert agent(app, good["key"]).get("/api/suppliers").status_code == 200
    log = admin.get("/api/audit?event=agent_key_failed").get_json()["items"]
    assert len(log) == 3 and {e["details"]["reason"] for e in log} == {"invalid_key"}
    assert all(e["ip"] == "127.0.0.1" and e["username"] == "agent" for e in log)


def test_a_wrong_key_never_falls_back_to_the_session_or_the_api_key(app, admin):
    r = admin.get("/api/suppliers", headers={"Authorization": "Bearer perp_ak_nope"})
    assert r.status_code == 401  # a cookie sent along does not rescue a wrong bearer
    # a valid X-API-Key keeps its own rules, whatever the Authorization header holds
    r = app.test_client().get("/api/suppliers", headers={"X-API-Key": API_KEY, "Authorization": "Bearer x"})
    assert r.status_code == 200


# ---------------------------------------------------------------- the management: a logged-in administrator only
def test_the_management_is_for_a_logged_in_administrator_only(app, admin, client, anon, login):
    k = make_key(admin, "boss-key")
    routes = [("get", URL), ("post", URL), ("post", f"{URL}/{k['id']}/revoke"), ("get", f"{URL}/{k['id']}/activity")]
    c = agent(app, k["key"])
    user = login(["ap.suppliers:view"])
    for method, url in routes:
        body = {"json": {"name": "sneaky"}} if method == "post" else {}
        assert getattr(c, method)(url, **body).get_json() == {"error": "forbidden"}, url  # the Agent Key
        assert getattr(client, method)(url, **body).status_code == 403, url  # ERP_API_KEY
        assert getattr(user, method)(url, **body).status_code == 403, url  # a non-administrator
        assert getattr(anon, method)(url, **body).status_code == 401, url
    assert [i["name"] for i in admin.get(URL).get_json()["items"]] == ["boss-key"]
    assert admin.get(URL).get_json()["items"][0]["status"] == "active"
    # the refusals of the key are logged as its activity and in the audit log
    assert [a["status"] for a in activity(k["id"])] == [403, 403, 403, 403]
    denied = admin.get("/api/audit?event=access_denied&user=agent:boss-key").get_json()["items"]
    assert len(denied) == 4


# ---------------------------------------------------------------- activity and audit
def test_every_call_is_logged_without_body_and_with_secrets_redacted(app, admin):
    k = make_key(admin, "logged")
    c = agent(app, k["key"])
    assert c.get("/api/suppliers?q=lum&token=S3cr3t-T0ken&password=hunter2&page=1").status_code == 200
    r = c.post("/api/suppliers", json={"cCode": "", "cName": "Body-Marker-123"})
    assert r.status_code == 422  # a failed write
    rows = activity(k["id"])
    assert [(a["method"], a["path"], a["status"]) for a in rows] == [
        ("GET", "/api/suppliers", 200),
        ("POST", "/api/suppliers", 422),
    ]
    assert rows[0]["query"] == "q=lum&token=***&password=***&page=1"
    assert all(a["ip"] == "127.0.0.1" and a["duration_ms"] >= 0 for a in rows)
    dumped = " ".join(str(v) for a in rows for v in a.values())
    assert "S3cr3t" not in dumped and "hunter2" not in dumped and "Body-Marker-123" not in dumped
    # the activity route: paged, filters, newest first
    page = admin.get(f"{URL}/{k['id']}/activity").get_json()
    assert page["total"] == 2 and page["key"]["name"] == "logged"
    assert [a["status"] for a in page["items"]] == [422, 200]
    assert admin.get(f"{URL}/{k['id']}/activity?status=4xx").get_json()["total"] == 1
    assert admin.get(f"{URL}/{k['id']}/activity?method=get").get_json()["total"] == 1
    assert admin.get(f"{URL}/{k['id']}/activity?path=SUPPL").get_json()["total"] == 2
    assert admin.get(f"{URL}/{k['id']}/activity?path=nothing").get_json()["total"] == 0
    today = datetime.now(UTC).date().isoformat()
    assert admin.get(f"{URL}/{k['id']}/activity?from={today}&to={today}").get_json()["total"] == 2
    assert admin.get(f"{URL}/{k['id']}/activity?from=2020-01-01&to=2020-01-02").get_json()["total"] == 0
    assert admin.get(f"{URL}/{k['id']}/activity?size=1&page=2").get_json()["items"][0]["status"] == 200
    assert admin.get(f"{URL}/{k['id']}/activity?from=x").get_json() == {"error": "invalid_date", "field": "from"}
    assert admin.get(f"{URL}/{k['id']}/activity?method=FLY").get_json()["error"] == "invalid_choice"
    assert admin.get(f"{URL}/{k['id']}/activity?status=abc").get_json()["error"] == "invalid_value"
    assert admin.get(f"{URL}/999999/activity").status_code == 404
    # the last use: date and address
    item = admin.get(URL).get_json()["items"][0]
    assert item["lastUsedAt"] and item["lastUsedIp"] == "127.0.0.1"


def test_the_record_of_a_change_is_logged(app, admin):
    k = make_key(admin, "recorder")
    c = agent(app, k["key"])
    assert c.post("/api/suppliers", json={"cCode": "RECSUP", "cName": "x"}).status_code == 201
    assert c.get("/api/suppliers/RECSUP").status_code == 200
    assert [a["record"] for a in activity(k["id"])] == ["RECSUP", "RECSUP"]


def test_old_activity_is_purged(app, admin, monkeypatch):
    k = make_key(admin, "old-logs")
    agent(app, k["key"]).get("/api/suppliers")
    with database.session_scope() as s:
        s.execute(
            text("UPDATE agent_key_activity SET at = now() - interval '400 days' WHERE key_id = :k"), {"k": k["id"]}
        )
    agent(app, k["key"]).get("/api/suppliers")
    assert len(activity(k["id"])) == 2
    monkeypatch.setenv("ERP_AGENT_LOG_DAYS", "0")  # 0: kept for good
    assert admin.get(f"{URL}/{k['id']}/activity").get_json()["total"] == 2
    monkeypatch.setenv("ERP_AGENT_LOG_DAYS", "365")
    assert admin.get(f"{URL}/{k['id']}/activity").get_json()["total"] == 1
    assert len(activity(k["id"])) == 1


def test_a_logging_failure_never_breaks_the_request(app, admin, monkeypatch, caplog):
    from powererp.container import container_of

    k = make_key(admin, "fragile")
    keys = container_of(app).get("agent_keys")

    def broken(row):
        raise RuntimeError("disk full")

    monkeypatch.setattr(keys.repo, "add_activity", broken)
    with caplog.at_level(logging.ERROR):
        assert agent(app, k["key"]).get("/api/suppliers").status_code == 200
    assert "activity of GET /api/suppliers not recorded" in caplog.text


# ---------------------------------------------------------------- rate limit
def test_the_rate_limit_gives_429_with_retry_after(app, admin, monkeypatch):
    monkeypatch.setenv("ERP_AGENT_RATE_LIMIT", "3")
    k = make_key(admin, "busy")
    c = agent(app, k["key"])
    statuses = [c.get("/api/suppliers").status_code for _ in range(3)]
    r = c.get("/api/suppliers")
    if r.status_code == 200:  # the minute changed between two calls: one more window
        statuses.append(200)
        r = next(x for x in (c.get("/api/suppliers") for _ in range(4)) if x.status_code == 429)
    assert statuses[:3] == [200, 200, 200]
    assert (r.status_code, r.get_json()) == (429, {"error": "rate_limited"})
    assert 1 <= int(r.headers["Retry-After"]) <= 60
    assert activity(k["id"])[-1]["status"] == 429  # the refused call is logged too
    # another key has its own budget
    assert agent(app, make_key(admin, "calm")["key"]).get("/api/suppliers").status_code == 200


# ---------------------------------------------------------------- the key never leaks into the logs
def test_the_key_never_appears_in_the_logs(app, admin, caplog):
    with caplog.at_level(logging.DEBUG):
        k = make_key(admin, "quiet")
        c = agent(app, k["key"])
        c.get("/api/suppliers")
        c.post("/api/suppliers", json={"cCode": ""})
        c.get(URL)
        admin.post(f"{URL}/{k['id']}/revoke")
        c.get("/api/suppliers")
    assert k["key"] not in caplog.text
    assert k["key"][8:] not in caplog.text


# ---------------------------------------------------------------- the session cookie never counts with a key
def test_a_cookie_sent_with_a_key_is_ignored(app, admin):
    k = make_key(admin, "cookie-proof")
    # an administrator's cookie plus a valid key: the management stays closed (the key is the caller)
    for method, url in (("get", URL), ("post", URL), ("head", URL), ("get", f"{URL}/{k['id']}/activity")):
        r = getattr(admin, method)(url, headers={"Authorization": f"Bearer {k['key']}"})
        assert r.status_code == 403, (method, url)
    assert agent(app, k["key"]).head(URL).status_code == 403
    # a second administrator signed in: with the key, deleting themselves is not "self_delete" and changing
    # themselves sets no cookie (the session is not read nor saved)
    r = admin.post("/api/users", json={"username": "boss2", "name": "B", "role": "ADMIN", "password": "Secret-123"})
    boss2 = r.get_json()
    c = app.test_client()
    assert c.post("/api/auth/login", json={"username": "boss2", "password": "Secret-123"}).status_code == 200
    bearer = {"Authorization": f"Bearer {k['key']}"}
    r = c.put(f"/api/users/{boss2['id']}", json={"name": "Boss two"}, headers=bearer)
    assert r.status_code == 200 and "Set-Cookie" not in r.headers
    r = c.delete(f"/api/users/{boss2['id']}", headers=bearer)
    # not self_delete: the key is the caller, and a key never deletes an administrator (decision 0051)
    assert (r.status_code, r.get_json()) == (403, {"error": "agent_admin_protected"})


def test_other_authorization_headers_fall_through_to_the_cookie(admin, anon):
    assert admin.get("/api/users", headers={"Authorization": "Basic YWRtaW46eA=="}).status_code == 200
    assert admin.get("/api/users", headers={"Authorization": "Bearer"}).status_code == 200
    assert anon.get("/api/users", headers={"Authorization": "Basic YWRtaW46eA=="}).status_code == 401


def test_a_bearer_on_auth_me_is_no_user(app, admin):
    """/api/auth/me is open (the login screen asks it): a key is not a person, there is no user to answer."""
    k = make_key(admin, "who-am-i")
    r = agent(app, k["key"]).get("/api/auth/me")
    assert (r.status_code, r.get_json()) == (401, {"error": "unauthorized"})
    assert activity(k["id"]) == []  # an open path: the key is not even read


def test_an_exception_that_escapes_is_logged_as_500(app, admin, monkeypatch):
    k = make_key(admin, "crash")

    def boom(*a, **kw):
        raise RuntimeError("boom")

    monkeypatch.setitem(app.view_functions, "suppliers.supplier_collection", boom)
    with pytest.raises(RuntimeError):  # TESTING: PROPAGATE_EXCEPTIONS, no after_request; the teardown keeps it
        agent(app, k["key"]).get("/api/suppliers")
    assert [(a["path"], a["status"]) for a in activity(k["id"])] == [("/api/suppliers", 500)]


# ---------------------------------------------------------------- B3: a key never sets a password (user, 2026-12-21)
def test_a_key_never_sets_a_password(app, admin):
    k = make_key(admin, "hr-bot")
    c = agent(app, k["key"])
    body = {"username": "newhire", "name": "New hire", "role": "USER"}
    for pw in ("Secret-123", ""):
        r = c.post("/api/users", json={**body, "password": pw})
        assert (r.status_code, r.get_json()) == (403, {"error": "agent_no_password", "field": "password"})
    r = c.post("/api/users", json=body)
    assert r.status_code == 201, r.get_json()
    u = r.get_json()
    assert u["hasPassword"] is False
    # no password: no sign-in, whatever is typed
    for pw in ("", "!", "Secret-123"):
        r = app.test_client().post("/api/auth/login", json={"username": "newhire", "password": pw})
        assert (r.status_code, r.get_json()["error"]) == (401, "bad_login")
    # the key may still edit, switch off and on, but not set a password nor make an administrator (decision 0051)
    r = c.put(f"/api/users/{u['id']}", json={"password": "Secret-123"})
    assert (r.status_code, r.get_json()["error"]) == (403, "agent_no_password")
    r = c.put(f"/api/users/{u['id']}", json={"role": "ADMIN"})
    assert (r.status_code, r.get_json()) == (403, {"error": "agent_admin_protected", "field": "role"})
    for change in ({"active": False}, {"active": True, "name": "Renamed"}):
        r = c.put(f"/api/users/{u['id']}", json=change)
        assert r.status_code == 200, (change, r.get_json())
    assert r.get_json()["role"] == "USER" and r.get_json()["hasPassword"] is False
    # nor the password of an existing user (the administrator)
    me = admin.get("/api/auth/me").get_json()
    assert c.put(f"/api/users/{me['id']}", json={"password": "Hijacked-123"}).status_code == 403
    # a human administrator sets it: then the user signs in
    r = admin.put(f"/api/users/{u['id']}", json={"password": "Welcome-123"})
    assert r.status_code == 200 and r.get_json()["hasPassword"] is True
    r = app.test_client().post("/api/auth/login", json={"username": "newhire", "password": "Welcome-123"})
    assert r.status_code == 200
    assert admin.get(f"/api/users/{me['id']}").get_json()["hasPassword"] is True
    assert c.delete(f"/api/users/{u['id']}").status_code == 200


def test_the_last_administrator_who_can_sign_in_stays(app, admin):
    """An administrator without a password does not count, so the human administrator (the only one who can sign in)
    cannot be deleted, demoted or switched off by anyone; by a key, no administrator can (decision 0051)."""
    k = make_key(admin, "takeover")
    c = agent(app, k["key"])
    r = c.post("/api/users", json={"username": "ghost", "name": "Ghost", "role": "USER"})
    assert r.status_code == 201 and r.get_json()["hasPassword"] is False
    ghost = admin.put(f"/api/users/{r.get_json()['id']}", json={"role": "ADMIN"}).get_json()
    assert ghost["role"] == "ADMIN" and ghost["hasPassword"] is False
    me = admin.get("/api/auth/me").get_json()
    for client, refusal in ((c, (403, "agent_admin_protected")), (admin, (409, "last_admin"))):
        for change in ({"role": "USER"}, {"active": False}):
            r = client.put(f"/api/users/{me['id']}", json=change)
            assert (r.status_code, r.get_json()["error"]) == refusal, change
    r = c.delete(f"/api/users/{me['id']}")
    assert (r.status_code, r.get_json()["error"]) == (403, "agent_admin_protected")
    assert admin.get(f"/api/users/{me['id']}").get_json()["role"] == "ADMIN"
    # the administrator without a password may go: it is not the one who can sign in
    assert admin.put(f"/api/users/{ghost['id']}", json={"role": "USER"}).status_code == 200
    assert c.delete(f"/api/users/{ghost['id']}").status_code == 200


def test_an_anonymized_hash_is_no_password(admin):
    r = admin.post("/api/users", json={"username": "gone", "name": "Gone", "role": "USER", "password": "Secret-123"})
    u = r.get_json()
    assert u["hasPassword"] is True
    with database.session_scope() as s:  # what privacy writes: "!" + random
        s.execute(text("UPDATE users SET password_hash = '!0a1b2c' WHERE id = :id"), {"id": u["id"]})
    assert admin.get(f"/api/users/{u['id']}").get_json()["hasPassword"] is False


def test_a_stored_reserved_name_does_not_block_an_edit(admin):
    """A user saved under a name reserved later (before 0034) can still be edited, as long as the name stays."""
    r = admin.post(
        "/api/users", json={"username": "old-agent", "name": "Old", "role": "USER", "password": "Secret-123"}
    )
    u = r.get_json()
    with database.session_scope() as s:
        s.execute(text("UPDATE users SET username = 'agent' WHERE id = :id"), {"id": u["id"]})
    r = admin.put(f"/api/users/{u['id']}", json={"username": "agent", "name": "Renamed"})
    assert r.status_code == 200 and r.get_json()["name"] == "Renamed"
    r = admin.put(f"/api/users/{u['id']}", json={"username": "system", "name": "Renamed"})
    assert (r.status_code, r.get_json()["field"]) == (422, "username")


# ---------------------------------------------------------------- B1 / B2: the names the ERP writes itself
def test_reserved_user_names_are_refused(admin):
    for name in ("agent", "API", "system", "agent:robot", "Agent:Bob"):
        r = admin.post("/api/users", json={"username": name, "name": "x", "role": "USER", "password": "Secret-123"})
        assert (r.status_code, r.get_json()) == (422, {"error": "invalid_value", "field": "username"}), name
    me = admin.get("/api/auth/me").get_json()
    r = admin.put(f"/api/users/{me['id']}", json={"username": "agent:me"})
    assert (r.status_code, r.get_json()["field"]) == (422, "username")
    assert (
        admin.post(
            "/api/users", json={"username": "agentsmith", "name": "x", "role": "USER", "password": "Secret-123"}
        ).status_code
        == 201
    )  # only "agent" itself and "agent:..." are reserved


def test_the_trail_of_an_agent_is_no_person(app, admin):
    k = make_key(admin, "trail")
    agent(app, k["key"]).post("/api/suppliers", json={"cCode": "TRAILSUP", "cName": "x"})
    agent(app, "perp_ak_wrong").get("/api/suppliers")  # an "agent" row in the audit log
    found = admin.get("/api/privacy/search?q=agent").get_json()["items"]
    assert not [p for p in found if p["kind"] == "former"]
    for ref in ("agent:trail", "agent", "Agent:Trail"):
        assert admin.post(f"/api/privacy/former/{ref}/anonymize").status_code == 404, ref
        assert admin.get(f"/api/privacy/former/{ref}").status_code == 404, ref
