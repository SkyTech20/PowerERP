"""Phase 1, account and platform security (docs/decisions/0051): the closing of an account and its cancellation, the
Agent Keys and the administrators, a company's own mail server, the security headers, the version of the company
profile, an id larger than any id."""

import base64
import hashlib
import re
from datetime import date, timedelta

import pytest
from conftest import API_KEY, give_seats
from sqlalchemy import select, text, update
from sqlalchemy.exc import DBAPIError
from test_agent_keys import agent, make_key
from test_signup import PW, FakeSMTP, go_online, sign_up, text_of
from werkzeug.routing import IntegerConverter

from powererp import database, settings
from powererp.container import container_of
from powererp.core import clock as business_clock
from powererp.core import mail, netguard, permissions
from powererp.models import Account, AuditEvent, CompanyMailSettings, User

CLOSE, CANCEL = "/api/account/close", "/api/v1/account/close/cancel"
NAME = "Érablière Nord inc."


@pytest.fixture
def online(app, admin, monkeypatch):
    return go_online(app, admin, monkeypatch)


@pytest.fixture
def owner(online):
    """(the signed-in owner of a new account, the answer of its verification)."""
    c, out, _token = sign_up(online)
    FakeSMTP.sent = []
    return c, out


@pytest.fixture
def operator(online, admin):
    with database.session_scope() as s:
        s.execute(update(User).where(User.username == "admin").values(platform_role="operator"))
    return admin


def account(account_id):
    with database.session_scope() as s:
        a = s.get(Account, account_id)
        return a.status, a.purge_after, a.closing_from


def set_account(account_id, **values):
    with database.session_scope() as s:
        s.execute(update(Account).where(Account.id == account_id).values(**values))


def purge(app):
    with database.as_owner():
        return container_of(app).get("jobs").jobs["account.purge"].run()


def close(c, **over):
    return c.post(CLOSE, json={"confirm": NAME, "password": PW, **over})


def second_admin(online, c, company_id):
    """Another administrator of the owner's account, invited, signed in."""
    give_seats(company_id)
    body = {"username": "paul", "name": "Paul", "email": "paul@erabliere.example", "role": "ADMIN"}
    r = c.post("/api/users", json=body)
    assert r.status_code == 201, r.get_json()
    token = re.search(r"#invite=([A-Za-z0-9_-]+)", text_of(FakeSMTP.sent[-1])).group(1)
    p = online.test_client()
    accepted = [{"policy": "terms", "version": 1}, {"policy": "privacy", "version": 1}]
    r = p.post("/api/auth/invite/accept", json={"token": token, "password": PW, "accepted": accepted, "locale": "fr"})
    assert r.status_code == 204, r.get_json()
    FakeSMTP.sent = []
    return p, body["email"]


# ---------------------------------------------------------------- 1. closing an account
def test_the_owner_closes_with_the_name_and_the_password_and_the_purge_is_30_days_later(app, owner, clock):
    c, out = owner
    aid = out["account"]["id"]
    for body, error in (
        ({"confirm": "wrong"}, {"error": "invalid_value", "field": "confirm"}),
        ({"password": ""}, {"error": "required", "field": "password"}),
        ({"password": None}, {"error": "required", "field": "password"}),
        ({"password": ["x"]}, {"error": "required", "field": "password"}),
        ({"password": "not-the-password-1"}, {"error": "bad_password", "field": "password"}),
    ):
        r = close(c, **body)
        assert (r.status_code, r.get_json()) == (422, error), body
    assert account(aid)[0] == "active" and FakeSMTP.sent == []
    due = business_clock.today() + timedelta(days=30)
    r = close(c)
    assert (r.status_code, r.get_json()) == (202, {"status": "closing", "purgeOn": due.isoformat()})
    assert account(aid) == ("closing", due, "active")
    [msg] = FakeSMTP.sent
    assert msg["To"] == out["user"]["email"] and due.isoformat() in text_of(msg)
    # read only, but the owner still signs in and exports
    assert c.get("/api/products").status_code == 200
    r = c.post("/api/categories", json={"cCode": "X", "cDescFR": "x"})
    assert (r.status_code, r.get_json()["error"]) == (403, "account_suspended")
    login = app.test_client().post("/api/auth/login", json={"username": out["user"]["email"], "password": PW})
    assert login.status_code == 200
    assert c.post("/api/account/exports", json={}).status_code == 202
    assert close(c).get_json() == {"error": "invalid_status", "detail": "closing"}


def test_the_purge_waits_for_the_date(app, owner, clock):
    c, out = owner
    aid = out["account"]["id"]
    assert close(c).status_code == 202
    assert aid not in purge(app)["purged"]
    clock.advance(days=29)
    assert aid not in purge(app)["purged"] and account(aid)[0] == "closing"
    clock.advance(days=1)
    assert aid in purge(app)["purged"] and account(aid)[0] == "closed"


def test_an_account_already_closing_keeps_its_stored_date(app, owner, clock):
    _c, out = owner
    aid = out["account"]["id"]
    set_account(aid, status="closing", purge_after=business_clock.today() + timedelta(days=2))
    assert aid not in purge(app)["purged"]
    clock.advance(days=2)
    assert aid in purge(app)["purged"]


def test_the_wrong_password_locks_the_owner_like_a_sign_in(owner, monkeypatch):
    c, out = owner
    monkeypatch.setenv("ERP_LOCKOUT_ATTEMPTS", "3")
    codes = [close(c, password=f"guess-number-{n}").get_json()["error"] for n in range(3)]
    assert codes == ["bad_password"] * 3
    r = close(c)  # the right password, too late
    assert (r.status_code, r.get_json()["error"]) == (423, "locked")
    assert account(out["account"]["id"])[0] == "active"


def test_only_the_owner_in_a_session_closes_or_cancels(app, online, owner):
    c, out = owner
    aid = out["account"]["id"]
    paul, email = second_admin(online, c, out["company"]["id"])
    key = make_key(c, "closer")["key"]
    robot = agent(app, key)
    api_key = {"X-API-Key": API_KEY}
    r = close(paul)  # an administrator, its own right password
    assert (r.status_code, r.get_json()) == (403, {"error": "forbidden", "field": "owner"})
    for r in (close(robot), app.test_client().post(CLOSE, json={"confirm": NAME, "password": PW}, headers=api_key)):
        assert r.status_code in (401, 403)
    assert app.test_client().post(CLOSE, json={"confirm": NAME, "password": PW}).status_code == 401
    assert account(aid)[0] == "active"
    assert c.post(CANCEL).get_json() == {"error": "invalid_status", "detail": "active"}
    assert close(c).status_code == 202
    assert {m["To"] for m in FakeSMTP.sent} == {out["user"]["email"], email}  # both administrators are told
    assert paul.post(CANCEL).status_code == 403
    assert robot.post(CANCEL).status_code == 403
    assert app.test_client().post(CANCEL).status_code == 401
    assert account(aid)[0] == "closing"
    # a request another site makes the owner's browser send
    c.environ_base.pop("HTTP_X_REQUESTED_WITH", None)
    assert (c.post(CANCEL).status_code, close(c).status_code) == (403, 403)
    c.environ_base["HTTP_X_REQUESTED_WITH"] = "PowerERP"
    FakeSMTP.sent = []
    r = c.post(CANCEL)
    assert (r.status_code, r.get_json()) == (200, {"status": "active"})
    assert account(aid) == ("active", None, "")
    assert {m["To"] for m in FakeSMTP.sent} == {out["user"]["email"], email}
    assert business_clock.today().isoformat() in text_of(FakeSMTP.sent[0])


def test_a_cancelled_closing_is_not_purged_and_the_events_are_kept(app, owner, clock):
    c, out = owner
    aid = out["account"]["id"]
    close(c)
    assert c.post(CANCEL).status_code == 200
    clock.advance(days=60)
    assert aid not in purge(app)["purged"]
    assert c.post("/api/categories", json={"cCode": "X", "cDescFR": "x"}).status_code == 201  # it works again
    with database.session_scope() as s:
        events = set(s.scalars(select(AuditEvent.event).where(AuditEvent.account_id == aid)))
    assert {"account_close_requested", "account_close_cancelled"} <= events


def test_the_operator_cancels_and_a_suspended_account_stays_suspended(owner, operator):
    c, out = owner
    aid = out["account"]["id"]
    url = f"/api/platform/accounts/{aid}/cancel-closing"
    assert operator.post(f"/api/platform/accounts/{aid}/suspend").status_code == 200
    assert operator.post(url).get_json() == {"error": "invalid_status", "detail": "suspended"}
    assert close(c).status_code == 202
    assert c.post(url).status_code == 403  # the owner is not the operator
    # neither suspend nor resume leaves the closing
    for action in ("suspend", "resume"):
        assert operator.post(f"/api/platform/accounts/{aid}/{action}").status_code == 409
    FakeSMTP.sent = []
    r = operator.post(url)
    assert r.status_code == 200 and (r.get_json()["status"], r.get_json()["purgeAfter"]) == ("suspended", None)
    [msg] = FakeSMTP.sent
    assert msg["To"] == out["user"]["email"] and "admin" not in text_of(msg)
    # closing and cancelling is no way out of a suspension
    assert close(c).status_code == 202 and c.post(CANCEL).get_json() == {"status": "suspended"}
    assert operator.post("/api/platform/accounts/999999/cancel-closing").status_code == 404


def test_the_purge_checks_the_locked_row_again(app, owner, clock, monkeypatch):
    """The owner cancels, or a member comes back, between the list of the due accounts and their purge."""
    c, out = owner
    aid = out["account"]["id"]
    close(c)
    clock.advance(days=31)
    closure = container_of(app).get("account_closure")
    due = closure.repo.closing_due

    def cancelled_meanwhile(today):
        found = due(today)
        assert aid in found
        set_account(aid, status="active", purge_after=None, closing_from="")
        return found

    monkeypatch.setattr(closure.repo, "closing_due", cancelled_meanwhile)
    assert aid not in purge(app)["purged"] and account(aid)[0] == "active"
    with database.as_owner():
        old = business_clock.utcnow() - timedelta(days=400)
        assert closure._purge(aid, closure.now(), "inactive", old) is False  # signed in since
    assert account(aid)[0] == "active"


def test_a_new_plan_keeps_the_date_of_a_closing(owner, operator):
    c, out = owner
    aid = out["account"]["id"]
    due = close(c).get_json()["purgeOn"]
    plan = {
        "code": "P1",
        "nameFr": "P1",
        "nameEn": "P1",
        "modules": ["master"],
        "prices": [{"amount": "10", "currency": "CAD", "interval": {"unit": "month", "count": 1}}],
    }
    made = operator.post("/api/platform/plans", json=plan)
    assert made.status_code == 201, made.get_json()
    body = {"planCode": "P1", "priceId": made.get_json()["prices"][0]["id"]}
    r = operator.post(f"/api/platform/accounts/{aid}/subscriptions", json=body)
    assert r.status_code == 201, r.get_json()
    assert account(aid)[:2] == ("closing", date.fromisoformat(due))


def test_the_job_of_inactivity_leaves_an_account_closed_meanwhile(app, owner):
    """The inactivity job read the account before its owner closed it: the purge date of the closing stays."""
    c, out = owner
    aid = out["account"]["id"]
    set_account(aid, purge_after=business_clock.today() + timedelta(days=3))  # was announced; the owner is back
    job = container_of(app).get("inactivity")
    with database.as_owner(), database.unit_of_work():
        [read] = [a for a in job.due() if a["id"] == aid]
    due = date.fromisoformat(close(c).get_json()["purgeOn"])
    for status in ("closing", "closed"):
        set_account(aid, status=status)
        with database.as_owner(), database.unit_of_work():
            job.process(read)
        assert account(aid)[:2] == (status, due)


def test_the_account_of_a_platform_operator_is_not_closed(owner):
    c, out = owner
    with database.session_scope() as s:
        s.execute(update(User).where(User.id == out["user"]["id"]).values(platform_role="operator"))
    r = close(c)
    assert (r.status_code, r.get_json()) == (409, {"error": "platform_account"})
    assert account(out["account"]["id"])[0] != "closing"


def test_a_single_client_server_has_no_closing(admin):
    assert admin.post(CLOSE, json={"confirm": "x", "password": "y"}).status_code == 404
    assert admin.post(CANCEL).status_code == 404


# ---------------------------------------------------------------- 2. an Agent Key and the administrators
PROTECTED = {"error": "agent_admin_protected"}


@pytest.fixture
def robot(app, admin):
    return agent(app, make_key(admin, "robot")["key"])


@pytest.fixture
def boss(admin):
    body = {"username": "boss", "name": "B", "role": "ADMIN", "password": "Secret-123", "email": "boss@example.com"}
    r = admin.post("/api/users", json=body)
    assert r.status_code == 201
    return r.get_json()


def test_a_key_never_creates_nor_makes_an_administrator(robot, admin):
    for role in ("ADMIN", "admin", " Admin "):
        r = robot.post("/api/users", json={"username": "x", "name": "X", "role": role})
        assert (r.status_code, r.get_json()) == (403, {**PROTECTED, "field": "role"}), role
    r = robot.post("/api/users", json={"username": "x", "name": "X", "role": "USER"})
    assert r.status_code == 201
    uid = r.get_json()["id"]
    for path in ("/api/users/", "/api/v1/users/"):
        r = robot.put(f"{path}{uid}", json={"role": "admin"})
        assert (r.status_code, r.get_json()) == (403, {**PROTECTED, "field": "role"})
    assert admin.get(f"/api/users/{uid}").get_json()["isAdmin"] is False


def test_a_key_never_changes_an_administrator(robot, admin, boss):
    url = f"/api/users/{boss['id']}"
    for change, field in (
        ({"email": "thief@example.com"}, "email"),
        ({"email": "BOSS@example.com"}, "email"),
        ({"email": ""}, "email"),
        ({"role": "USER"}, "role"),
        ({"active": False}, "active"),
        ({"active": "0"}, "active"),
    ):
        r = robot.put(url, json=change)
        assert (r.status_code, r.get_json()) == (403, {**PROTECTED, "field": field}), change
    assert robot.put(url, json={"password": "Hijacked-123"}).get_json()["error"] == "agent_no_password"
    for r in (robot.delete(url), robot.post(url + "/unlock"), robot.post(url + "/invite")):
        assert (r.status_code, r.get_json()) == (403, PROTECTED)
    assert admin.get(url).get_json() == boss
    # what is not its identity nor its rights stays open, with the same values sent back
    r = robot.put(url, json={**boss, "name": "Big boss"})
    assert r.status_code == 200 and r.get_json()["name"] == "Big boss"


def test_a_switched_off_administrator_is_protected_too(robot, admin, boss):
    url = f"/api/users/{boss['id']}"
    assert admin.put(url, json={"active": False}).status_code == 200
    for change in ({"active": True}, {"email": "thief@example.com"}, {"role": "USER"}):
        assert robot.put(url, json=change).status_code == 403, change
    # a person still manages the administrators
    assert admin.put(url, json={"active": True, "email": "new@example.com"}).status_code == 200


def test_a_platform_operator_is_protected_from_a_key(robot, admin):
    u = admin.post("/api/users", json={"username": "op", "name": "O", "role": "USER", "password": PW}).get_json()
    with database.session_scope() as s:
        s.execute(update(User).where(User.id == u["id"]).values(platform_role="operator"))
    assert robot.put(f"/api/users/{u['id']}", json={"email": "thief@example.com"}).status_code == 403


def test_a_key_does_not_change_where_a_platform_operator_works(robot, admin):
    u = admin.post("/api/users", json={"username": "op", "name": "O", "role": "USER", "password": PW}).get_json()
    with database.session_scope() as s:
        s.execute(update(User).where(User.id == u["id"]).values(platform_role="operator"))
    url, company = f"/api/users/{u['id']}", admin.get("/api/auth/me").get_json()["company"]["id"]
    limited = {"allCompanies": False, "companies": [{"companyId": company, "branchIds": []}]}
    r = robot.put(url, json=limited)
    assert (r.status_code, r.get_json()) == (403, {**PROTECTED, "field": "companies"})
    assert robot.put(url, json=admin.get(url).get_json()).status_code == 200  # the same values sent back
    assert admin.put(url, json=limited).status_code == 200
    assert robot.put(url, json=admin.get(url).get_json()).status_code == 200
    assert robot.put(url, json={"allCompanies": True}).status_code == 403


def make_operator(user_id):
    with database.session_scope() as s:
        s.execute(update(User).where(User.id == user_id).values(platform_role="operator"))


def test_a_key_anonymizes_no_administrator(robot, admin, boss):
    url, privacy = f"/api/users/{boss['id']}", f"/api/privacy/user/{boss['id']}/anonymize"
    assert (robot.post(privacy).status_code, robot.post(privacy).get_json()) == (403, PROTECTED)  # active
    assert admin.put(url, json={"active": False}).status_code == 200
    before = admin.get(url).get_json()
    for ref in (boss["id"], f"%20{boss['id']}", f"0{boss['id']}", f"+{boss['id']}"):  # other ways to write it
        r = robot.post(f"/api/privacy/user/{ref}/anonymize")
        assert (r.status_code, r.get_json()) == (403, PROTECTED), ref
    assert robot.post("/api/privacy/former/boss/anonymize").status_code == 404
    assert admin.get(url).get_json() == before
    assert admin.post(privacy).status_code == 200  # a person still does


def test_a_key_anonymizes_a_user_but_not_a_platform_operator(robot, admin):
    ids = []
    for name in ("plain", "op"):
        body = {"username": name, "name": name, "role": "USER", "password": PW}
        ids.append(admin.post("/api/users", json=body).get_json()["id"])
        assert admin.put(f"/api/users/{ids[-1]}", json={"active": False}).status_code == 200
    make_operator(ids[1])
    r = robot.post(f"/api/privacy/user/{ids[1]}/anonymize")
    assert (r.status_code, r.get_json()) == (403, PROTECTED)
    assert robot.post(f"/api/privacy/user/{ids[0]}/anonymize").status_code == 200


def test_a_key_applies_no_retention_to_an_administrator(robot, admin, boss):
    """All or nothing: the user listed before the administrator is not anonymized either."""
    plain = admin.post("/api/users", json={"username": "a1", "name": "A", "role": "USER", "password": PW}).get_json()
    for uid in (plain["id"], boss["id"]):
        assert admin.put(f"/api/users/{uid}", json={"active": False}).status_code == 200
    with database.session_scope() as s:
        s.execute(text("UPDATE users SET created_at = '2000-01-01', last_login = NULL WHERE NOT active"))
        s.execute(text("UPDATE audit_log SET at = '2000-01-01' WHERE lower(username) IN ('a1', 'boss')"))
    listed = [p["ref"] for p in admin.get("/api/privacy/retention").get_json()["items"] if p["kind"] == "user"]
    assert listed == [str(plain["id"]), str(boss["id"])]
    r = robot.post("/api/privacy/retention/apply")
    assert (r.status_code, r.get_json()) == (403, PROTECTED)
    names = {u["username"] for u in admin.get("/api/users?size=500").get_json()["items"]}
    assert {"a1", "boss"} <= names
    make_operator(boss["id"])
    assert robot.post("/api/privacy/retention/apply").status_code == 403
    assert admin.post("/api/privacy/retention/apply").status_code == 200


def test_no_role_a_key_edits_gives_the_administration(robot, admin):
    """The rights of an administrator are the built-in role's only: a key cannot edit it, nor make another one."""
    assert robot.put("/api/roles/ADMIN", json={"cDescFR": "x"}).status_code == 409
    assert robot.delete("/api/roles/ADMIN").status_code == 409
    body = {"cCode": "SNEAKY", "cDescFR": "x", "cCopyFrom": "ADMIN", "is_admin": True, "isAdmin": True, "lAdmin": True}
    made = robot.post("/api/roles", json=body)
    if made.status_code == 201:
        robot.put("/api/roles/SNEAKY", json={"is_admin": True, "isAdmin": True, "lAdmin": True})
    with database.session_scope() as s:
        assert s.execute(text("SELECT code FROM roles WHERE is_admin")).scalars().all() == ["ADMIN"]
    r = robot.post("/api/roles", json={"cCode": "R2", "cDescFR": "x", "permissions": ["admin.users:view"]})
    assert r.status_code != 201 or "admin.users:view" not in r.get_json()["permissions"]
    assert {"auth.users_collection", "auth.users_item", "auth.roles_item"} <= permissions.ADMIN_ENDPOINTS


def test_a_key_makes_no_key(robot):
    for method, url in (("post", "/api/admin/agent-keys"), ("post", "/api/v1/admin/agent-keys")):
        r = getattr(robot, method)(url, json={"name": "child"})
        assert (r.status_code, r.get_json()) == (403, {"error": "forbidden"})


def test_a_key_invites_no_administrator_online(app, online, owner):
    c, out = owner
    give_seats(out["company"]["id"])
    robot = agent(app, make_key(c, "inviter")["key"])
    body = {"username": "paul", "name": "Paul", "email": "paul@erabliere.example", "role": "ADMIN"}
    assert robot.post("/api/users", json=body).get_json() == {**PROTECTED, "field": "role"}
    paul = c.post("/api/users", json=body).get_json()  # invited by the owner, not accepted yet
    FakeSMTP.sent = []
    assert robot.post(f"/api/users/{paul['id']}/invite").get_json() == PROTECTED
    assert robot.put(f"/api/users/{paul['id']}", json={"email": "thief@example.com"}).status_code == 403
    assert robot.put(f"/api/users/{out['user']['id']}", json={"email": "thief@example.com"}).status_code == 403
    assert FakeSMTP.sent == []


# ---------------------------------------------------------------- 3. a company's own mail server
def dns(monkeypatch, *answers):
    """The resolver answers these address lists in turn (the last one again and again); returns the names asked."""
    asked, left = [], list(answers)

    def resolve(host, port):
        asked.append(host)
        return left.pop(0) if len(left) > 1 else left[0]

    monkeypatch.setattr(netguard, "resolve", resolve)
    return asked


def mail_url(admin):
    return f"/api/companies/{admin.get('/api/companies').get_json()[0]['id']}/mail"


OWN = {"useOwn": True, "smtpHost": "smtp.client.example", "fromAddress": "ventes@client.example"}


def test_a_private_mail_server_is_not_saved(admin, monkeypatch):
    url = mail_url(admin)
    answers = []
    for address in ("127.0.0.1", "10.0.0.5", "169.254.169.254", "::1", "::ffff:10.0.0.5", "0.0.0.0"):
        dns(monkeypatch, [address])
        answers.append(admin.put(url, json=OWN))
    dns(monkeypatch, ["93.184.215.14", "192.168.1.4"])  # one good address does not hide a private one
    answers.append(admin.put(url, json=OWN))

    def unknown(host, port):
        raise OSError("no such name")

    monkeypatch.setattr(netguard, "resolve", unknown)
    answers.append(admin.put(url, json=OWN))
    # the same answer for all: it tells nothing of the server's network
    assert {(r.status_code, r.get_data()) for r in answers} == {(422, answers[0].get_data())}
    assert answers[0].get_json() == {"error": "mail_server_refused", "field": "smtpHost"}
    dns(monkeypatch, ["93.184.215.14"])
    for port in (22, 80, 5432, 6379):
        r = admin.put(url, json={**OWN, "smtpPort": port})
        assert r.status_code == 422 and r.get_json()["field"] == "smtpPort", port
    assert admin.get(url).get_json()["useOwn"] is False
    for port in (25, 465, 587, 2525):
        assert admin.put(url, json={**OWN, "smtpPort": port}).status_code == 200


def test_settings_saved_before_are_refused_at_the_test_and_at_the_sending(app, admin, monkeypatch, tmp_path):
    monkeypatch.delenv("ERP_MAIL_FILE_DIR", raising=False)
    url = mail_url(admin)
    cid = int(url.split("/")[3])
    with database.session_scope() as s:
        s.add(
            CompanyMailSettings(
                company_id=cid, use_own=True, smtp_host="db", smtp_port=587, from_address="a@client.example"
            )
        )
    dns(monkeypatch, ["172.18.0.2"])
    opened = []
    monkeypatch.setattr("socket.create_connection", lambda *a, **k: opened.append(a))
    r = admin.post(url + "/test", json={"to": "a@example.com"})
    assert (r.status_code, r.get_json()) == (422, {"error": "mail_server_refused", "field": "smtpHost"})
    service = container_of(app).get("mail")
    with database.unit_of_work():
        out = service.prepare("invoice", "client@example.com", "mail_test", company_id=cid)
    assert out.transport.guarded and service.deliver(out) is False
    assert opened == []


def test_the_failure_of_a_company_server_says_nothing_to_the_company(admin, monkeypatch, caplog):
    monkeypatch.delenv("ERP_MAIL_FILE_DIR", raising=False)
    dns(monkeypatch, ["93.184.215.14"])

    def refused(address, timeout=None, *a):
        raise ConnectionRefusedError("port closed on 93.184.215.14")

    url = mail_url(admin)
    assert admin.put(url, json=OWN).status_code == 200
    monkeypatch.setattr(netguard.socket, "create_connection", refused)
    r = admin.post(url + "/test", json={"to": "a@example.com"})
    assert (r.status_code, r.get_json()) == (400, {"error": "mail_failed"})
    assert "port closed" in caplog.text


def test_a_second_dns_answer_changes_nothing(monkeypatch):
    """DNS rebinding: public when checked, private right after. The connection goes to the address checked."""
    asked = dns(monkeypatch, ["93.184.215.14"], ["127.0.0.1"])
    opened = []

    def connect(address, timeout=None, *a):
        opened.append((address, timeout))
        raise OSError("stop here")

    monkeypatch.setattr(netguard.socket, "create_connection", connect)
    transport = mail.SmtpTransport("smtp.client.example", 587, "starttls", guarded=True)
    with pytest.raises(mail.MailFailed):
        transport.send(mail.EmailMessage())
    assert asked == ["smtp.client.example"]
    assert opened == [(("93.184.215.14", 587), mail.COMPANY_TIMEOUT)]


def test_the_owner_of_a_server_allows_an_internal_mail_server(admin, monkeypatch):
    monkeypatch.setenv("ERP_MAIL_ALLOW_PRIVATE", "1")
    body = {**OWN, "smtpHost": "mail.lan", "smtpPort": 1025}
    assert admin.put(mail_url(admin), json=body).status_code == 200
    # a company cannot give itself that right
    monkeypatch.delenv("ERP_MAIL_ALLOW_PRIVATE")
    settings.set_setting("ERP_MAIL_ALLOW_PRIVATE", "1")
    dns(monkeypatch, ["10.0.0.5"])
    r = admin.put(mail_url(admin), json={**body, "smtpHost": "mail2.lan", "ERP_MAIL_ALLOW_PRIVATE": "1"})
    assert r.status_code == 422


# ---------------------------------------------------------------- 4. the security headers
def policy(r):
    items = (p.strip().split(" ") for p in r.headers["Content-Security-Policy"].split(";"))
    return {name: values for name, *values in items}


def hash_of(code):
    return "'sha256-" + base64.b64encode(hashlib.sha256(code.replace("\r\n", "\n").encode()).digest()).decode() + "'"


def test_every_kind_of_answer_has_the_headers(app, admin, anon):
    answers = [
        anon.get("/"),
        anon.get("/signup"),
        anon.get("/legal/terms"),
        anon.get("/assets/js/main.js"),
        anon.get("/assets/brand/favicon.svg"),
        anon.get("/api/products"),  # 401
        admin.get("/api/company"),
        admin.get("/api/nothing"),  # 404
        admin.delete("/api/company"),  # 405
        admin.post("/api/users", data="{", content_type="application/json"),  # 400
        anon.get("/cgi-bin/nothing"),
        anon.get("/q/not-a-token"),
        anon.options("/api/v1/public/crm/web-leads"),
    ]
    for r in answers:
        where = (r.request.path, r.status_code)
        assert r.headers["X-Content-Type-Options"] == "nosniff", where
        assert r.headers["X-Frame-Options"] == "DENY", where
        assert r.headers["Referrer-Policy"] in ("same-origin", "no-referrer"), where
        assert policy(r)["frame-ancestors"] == ["'none'"], where
        assert "Strict-Transport-Security" not in r.headers, where


def test_the_pages_run_under_their_policy(anon):
    """Each inline script of a page has its hash in the policy, no other inline script runs, and nothing of the page
    comes from elsewhere."""
    for path in ("/", "/signup", "/invite", "/reset-password", "/legal/privacy", "/assets/signup.html"):
        r = anon.get(path)
        html, csp = r.get_data(as_text=True), policy(r)
        inline = re.findall(r"<script>(.*?)</script>", html, re.S)
        assert inline and {hash_of(code) for code in inline} <= set(csp["script-src"]), path
        assert "'unsafe-inline'" not in csp["script-src"] and "'unsafe-eval'" not in csp["script-src"]
        assert len(re.findall(r"<script\b", html)) == len(inline) + len(re.findall(r"<script [^>]*src=\"assets/", html))
        assert not re.search(r"\son\w+=\"", html), path
        assert csp["object-src"] == ["'none'"] and csp["base-uri"] == ["'self'"]
    captcha = "https://challenges.cloudflare.com"
    assert captcha in policy(anon.get("/signup"))["script-src"]
    assert captcha not in anon.get("/").headers["Content-Security-Policy"]


def test_hsts_only_over_https(app, admin, monkeypatch):
    assert (
        "max-age="
        in app.test_client().get("/", base_url="https://erp.example.test").headers["Strict-Transport-Security"]
    )
    # without a trusted proxy the header of a client is not believed
    r = app.test_client().get("/", headers={"X-Forwarded-Proto": "https"})
    assert "Strict-Transport-Security" not in r.headers


def test_the_proxy_says_the_scheme(monkeypatch):
    from powererp import factory

    seen = {}
    monkeypatch.setenv("ERP_TRUSTED_PROXIES", "1")
    monkeypatch.setattr(factory, "ProxyFix", lambda wsgi, **kw: seen.update(kw) or wsgi)
    monkeypatch.setattr(factory.settings, "init", lambda url: (_ for _ in ()).throw(RuntimeError("enough")))
    with pytest.raises(RuntimeError):
        factory.create_app()
    assert seen == {"x_for": 1, "x_proto": 1}


# ---------------------------------------------------------------- 5. the version of the company profile
def test_a_stale_company_profile_is_refused(admin):
    read = admin.get("/api/company").get_json()
    n = read["iVersion"]
    r = admin.put("/api/admin/company", json={"cName": "First", "iVersion": n})
    assert r.status_code == 200 and r.get_json()["iVersion"] == n + 1
    r = admin.put("/api/admin/company", json={"cName": "Second", "iVersion": n})
    assert (r.status_code, r.get_json()) == (
        409,
        {"error": "stale_version", "field": "iVersion", "detail": str(n + 1)},
    )
    r = admin.put("/api/admin/company", json={"cName": "Second"}, headers={"If-Match": f'"{n}"'})
    assert r.status_code == 409
    assert admin.get("/api/company").get_json()["cName"] == "First"
    # without a version: accepted, as before, and counted
    assert admin.put("/api/admin/company", json={"cName": "Third"}).get_json()["iVersion"] == n + 2
    logo = {"cLogo": "data:image/png;base64," + base64.b64encode(_png()).decode()}
    assert admin.put("/api/admin/company/logo", json=logo).get_json()["iVersion"] == n + 3
    assert admin.delete("/api/admin/company/logo").get_json()["iVersion"] == n + 4
    # refused changes do not count
    assert admin.put("/api/admin/company", json={"cName": ""}).status_code == 422
    assert admin.put("/api/admin/company", json={"cName": "x", "iVersion": "abc"}).status_code == 422
    assert admin.get("/api/company").get_json()["iVersion"] == n + 4


def _stale(r, version):
    assert r.status_code == 409, r.get_json()
    assert r.get_json() == {"error": "stale_version", "field": "iVersion", "detail": str(version)}


@pytest.mark.parametrize("path", ["companies", "branches"])
def test_a_stale_company_or_branch_is_refused(admin, path):
    rows = admin.get(f"/api/{path}").get_json()
    row = (rows["items"] if path == "branches" else rows)[0]
    url, n = f"/api/{path}/{row['id']}", row["iVersion"]
    r = admin.put(url, json={**row, "name": "First"})
    assert r.status_code == 200 and r.get_json()["iVersion"] == n + 1
    _stale(admin.put(url, json={**row, "name": "Second"}), n + 1)
    _stale(admin.put(url, json={"name": "Second"}, headers={"If-Match": f'"{n}"'}), n + 1)
    assert admin.get(url).get_json()["name"] == "First"
    # without a version: accepted, and counted; a refused change is not
    assert admin.put(url, json={"name": "Third"}).get_json()["iVersion"] == n + 2
    assert admin.put(url, json={"name": ""}).status_code == 422
    assert admin.put(url, json={"name": "x", "iVersion": "abc"}).status_code == 422
    r = admin.put(url, json={"name": "Fourth"}, headers={"If-Match": f'"{n + 2}"'})
    assert r.status_code == 200 and r.get_json()["iVersion"] == n + 3


def test_another_main_branch_changes_the_version_of_the_old_one(admin):
    old = next(b for b in admin.get("/api/branches").get_json()["items"] if b["isMain"])
    new = admin.post("/api/branches", json={"code": "QC", "name": "QC", "companyId": old["companyId"]}).get_json()
    assert admin.put(f"/api/branches/{new['id']}", json={"isMain": True}).status_code == 200
    _stale(admin.put(f"/api/branches/{old['id']}", json=old), old["iVersion"] + 1)


def test_stale_mail_settings_are_refused(admin):
    url = f"/api/companies/{admin.get('/api/companies').get_json()[0]['id']}/mail"
    read = admin.get(url).get_json()
    assert read["iVersion"] == 0  # never saved
    r = admin.put(url, json={"fromName": "First", "iVersion": 0})
    assert r.status_code == 200 and r.get_json()["iVersion"] == 1
    _stale(admin.put(url, json={"fromName": "Second", "iVersion": 0}), 1)
    _stale(admin.put(url, json={"fromName": "Second"}, headers={"If-Match": '"0"'}), 1)
    r = admin.put(url, json={"fromName": "Third"})
    assert (r.get_json()["fromName"], r.get_json()["iVersion"]) == ("Third", 2)


def test_the_company_profile_and_the_companies_form_see_each_other(admin):
    [co] = admin.get("/api/companies").get_json()
    profile = admin.get("/api/company").get_json()
    r = admin.put("/api/admin/company", json={"cName": profile["cName"] + " 2", "iVersion": profile["iVersion"]})
    assert r.status_code == 200
    now = admin.get(f"/api/companies/{co['id']}").get_json()
    assert (now["name"] != co["name"]) == (now["iVersion"] == co["iVersion"] + 1)


def _png():
    import io

    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (4, 4), "red").save(out, "PNG")
    return out.getvalue()


# ---------------------------------------------------------------- 6. an id larger than any id
def test_an_id_too_large_is_not_found(admin):
    huge = 10**30
    for url in (f"/api/users/{huge}", f"/api/v1/users/{2**63}", f"/api/branches/{huge}", f"/api/companies/{huge}/mail"):
        r = admin.get(url)
        assert (r.status_code, r.get_json()) == (404, {"error": "not_found"}), url
    assert admin.delete(f"/api/users/{huge}").status_code == 404


def test_no_route_fails_on_an_id_over_the_integer_columns(app, admin):
    """Every route with a number in its path, INTEGER or BIGINT column: never a 500."""
    calls, bad = 0, []
    for rule in app.url_map.iter_rules():
        kinds = {a: rule._converters.get(a) for a in rule.arguments}
        numbers = [a for a, k in kinds.items() if isinstance(k, IntegerConverter)]
        for method in sorted((rule.methods or set()) & {"GET", "PUT", "POST", "DELETE"}) if numbers else ():
            for value in (2**31, 2**63 - 1, 2**63):
                args = {a: value if a in numbers else sorted(getattr(k, "items", ["x"]))[0] for a, k in kinds.items()}
                url = rule.build({**(rule.defaults or {}), **args})[1]
                r = admin.open(url, method=method, json={} if method in ("PUT", "POST") else None)
                calls += 1
                if r.status_code >= 500:
                    bad.append((method, url, r.status_code))
    assert calls > 100 and bad == []
    assert admin.get(f"/api/invoices/{2**31}").get_json() == {"error": "not_found"}


def test_an_overflow_with_a_normal_id_stays_a_server_error(app):
    class Overflow(Exception):
        sqlstate = "22003"

    error = DBAPIError("SELECT", {}, Overflow())
    for number, status in ((2**31 - 1, 500), (2**31, 404)):
        with app.test_request_context(f"/api/users/{number}"):
            assert app.make_response(app.handle_user_exception(error)).status_code == status
