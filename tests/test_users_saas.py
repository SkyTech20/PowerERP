"""Users of an account (docs/decisions/0038, task T5): sub-users limited to companies / branches, the company / branch
context, login by verified e-mail, password reset and invitation links, marketing consent, the SaaS rules of the
guard (ERP_API_KEY refused, suspended / closed account, legal gate, platform routes), Agent Key scope and limits, the
operator CLI. ERP_TENANCY=single is the default: the SaaS tests switch it per test."""

import re
from email import message_from_bytes
from email.policy import default as email_policy

import pytest
from conftest import ADMIN_PASSWORD, give_seats
from sqlalchemy import func, select, text, update

from powererp import database, settings
from powererp.container import container_of
from powererp.core import mail
from powererp.models import (
    Account,
    Branch,
    Company,
    PolicyAcceptance,
    PolicyVersion,
    Role,
    RolePermission,
    User,
    UserToken,
)
from powererp.modules.auth.roles import create_account_roles

PW = "Secret-123x"
NEW_PW = "Nouveau-mot-2027"


# ---------------------------------------------------------------- helpers
def main_company():
    with database.session_scope() as s:
        cid = s.scalar(select(Company.id).where(Company.code == "MAIN").order_by(Company.id))
        bid = s.scalar(select(Branch.id).where(Branch.company_id == cid, Branch.is_main.is_(True)))
        return int(cid), int(bid)


def add_branch(company_id, code, active=True):
    with database.session_scope() as s:
        b = Branch(company_id=company_id, code=code, name=f"Branch {code}", active=active)
        s.add(b)
        s.flush()
        return int(b.id)


def add_company(code, account_id=1):
    """A company of the account with its main branch: (company id, main branch id)."""
    with database.session_scope() as s:
        c = Company(account_id=account_id, code=code, name=f"Company {code}")
        s.add(c)
        s.flush()
        b = Branch(company_id=c.id, code="MAIN", name=f"Main {code}", is_main=True)
        s.add(b)
        s.flush()
        return int(c.id), int(b.id)


def other_account(name="Other inc."):
    """A second account with its company, main branch, ADMIN role and a user 'zed' (password PW, verified e-mail)."""
    from werkzeug.security import generate_password_hash

    with database.session_scope() as s:
        a = Account(name=name)
        s.add(a)
        s.flush()
        c = Company(account_id=a.id, code="MAIN", name=f"{name} company")
        s.add(c)
        s.flush()
        s.add(Branch(company_id=c.id, code="MAIN", name="Main", is_main=True))
        roles = create_account_roles(s, a.id, user_permissions=("gl.accounts:view", "nope:view"))
        u = User(
            account_id=a.id,
            username="zed",
            name="Zed Other",
            email="zed@other.example",
            role_id=roles["ADMIN"],
            all_companies=True,
            password_hash=generate_password_hash(PW),
            email_verified_at=text("now()"),
        )
        s.add(u)
        s.flush()
        return int(a.id), int(c.id), int(u.id)


def verify_admin_email(email="admin@example.com"):
    with database.session_scope() as s:
        s.execute(update(User).where(User.username == "admin").values(email=email, email_verified_at=text("now()")))


def new_user(admin, name, **body):
    r = admin.post("/api/users", json={"username": name, "name": name.title(), "role": "USER", "password": PW, **body})
    assert r.status_code == 201, r.get_json()
    return r.get_json()


def sign_in(app, login, password=PW):
    c = app.test_client()
    r = c.post("/api/auth/login", json={"username": login, "password": password})
    assert r.status_code == 200, r.get_json()
    return c


def mails(folder):
    return [message_from_bytes(p.read_bytes(), policy=email_policy) for p in sorted(folder.glob("*.eml"))]


def token_of(msg, kind):
    found = re.search(rf"#{kind}=([A-Za-z0-9_-]+)", msg.get_body(("plain",)).get_content())
    assert found, msg.get_body(("plain",)).get_content()
    return found.group(1)


@pytest.fixture
def maildir(tmp_path, monkeypatch):
    """Development mail: one .eml per mail in a folder, links to https://erp.example.test."""
    folder = tmp_path / "mail"
    monkeypatch.setenv("ERP_MAIL_FILE_DIR", str(folder))
    monkeypatch.setenv("ERP_PUBLIC_URL", "https://erp.example.test/")
    return folder


class FakeSMTP:
    """smtplib.SMTP of the tests: keeps (host, message) instead of sending."""

    sent: list = []

    def __init__(self, host, port, timeout=None):
        self.host, self.port = host, port

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self, context=None):
        pass

    def login(self, user, password):
        pass

    def send_message(self, msg):
        FakeSMTP.sent.append((self.host, msg))


@pytest.fixture
def saas(app, admin, monkeypatch):
    """ERP_TENANCY=saas with a platform SMTP sender (fake), links to https://erp.example.test, the administrator's
    e-mail verified. `admin` signed in before the switch keeps its session."""
    FakeSMTP.sent = []
    monkeypatch.setattr("smtplib.SMTP", FakeSMTP)
    monkeypatch.setenv("ERP_TENANCY", "saas")
    monkeypatch.setenv("ERP_PUBLIC_URL", "https://erp.example.test")
    monkeypatch.delenv("ERP_MAIL_FILE_DIR", raising=False)
    settings.set_setting(
        mail.PLATFORM_KEY,
        mail.PlatformMail(
            provider="smtp", host="smtp.example.test", port=587, from_address="no-reply@x.test"
        ).to_json(),
    )
    verify_admin_email()
    give_seats(main_company()[0])  # these tests are about users and invitations, not seats (Free has one)
    return admin


# ---------------------------------------------------------------- sub-users
def test_a_sub_user_needs_companies_of_its_account(admin):
    cid, bid = main_company()
    base = {"username": "sub1", "name": "Sub", "role": "USER", "password": PW, "allCompanies": False}
    r = admin.post("/api/users", json=base)
    assert r.status_code == 422 and r.get_json() == {"error": "required", "field": "companies"}
    r = admin.post("/api/users", json={**base, "companies": [{"companyId": 999999, "branchIds": []}]})
    assert r.get_json() == {"error": "unknown_ref", "field": "companies"}
    _, other_main = add_company("A2")
    r = admin.post("/api/users", json={**base, "companies": [{"companyId": cid, "branchIds": [other_main]}]})
    assert r.get_json() == {"error": "unknown_ref", "field": "companies"}  # a branch of another company
    _, other_company, _ = other_account()
    r = admin.post("/api/users", json={**base, "companies": [{"companyId": other_company, "branchIds": []}]})
    assert r.get_json() == {"error": "unknown_ref", "field": "companies"}  # a company of another account
    r = admin.post("/api/users", json={**base, "companies": "x"})
    assert r.get_json() == {"error": "invalid_body", "field": "companies"}
    u = new_user(admin, "sub1", allCompanies=False, companies=[{"companyId": cid, "branchIds": [bid]}])
    assert u["allCompanies"] is False and u["companies"] == [{"companyId": cid, "branchIds": [bid]}]
    assert admin.get(f"/api/users/{u['id']}").get_json()["companies"] == u["companies"]
    listed = {x["username"]: x for x in admin.get("/api/users?size=500").get_json()["items"]}
    assert listed["sub1"]["companies"] == u["companies"] and listed["admin"]["allCompanies"] is True


def test_the_administrator_role_always_works_everywhere(admin):
    cid, bid = main_company()
    u = new_user(admin, "boss", role="ADMIN", allCompanies=False, companies=[{"companyId": cid, "branchIds": [bid]}])
    assert u["allCompanies"] is True and u["companies"] == []


def test_a_sub_user_sees_and_reaches_only_its_companies_and_branches(app, admin):
    cid, main_branch = main_company()
    x = add_branch(cid, "X")
    a2, a2_main = add_company("A2")
    new_user(admin, "subx", allCompanies=False, companies=[{"companyId": cid, "branchIds": [x]}])
    c = sign_in(app, "subx")
    me = c.get("/api/auth/me").get_json()
    assert me["allCompanies"] is False and me["tenancy"] == "single"
    assert me["company"]["id"] == cid and me["branch"] == {"id": x, "code": "X", "name": "Branch X"}
    assert [co["id"] for co in me["companies"]] == [cid]
    assert [b["id"] for b in me["companies"][0]["branches"]] == [x]  # never the main branch it may not use
    for headers in ({"X-Company": str(a2)}, {"X-Branch": str(main_branch)}, {"X-Branch": str(a2_main)}):
        r = c.get("/api/auth/me", headers=headers)
        assert r.status_code == 403 and r.get_json() == {"error": "context_forbidden"}, headers
    r = c.post("/api/auth/context", json={"companyId": a2})
    assert r.status_code == 403 and r.get_json() == {"error": "context_forbidden"}
    # the administrator works in every company and branch of the account
    me = admin.get("/api/auth/me", headers={"X-Company": str(a2)}).get_json()
    assert me["company"]["id"] == a2 and me["branch"]["id"] == a2_main
    assert {co["id"] for co in me["companies"]} >= {cid, a2}


def test_switching_the_context_and_remembering_the_branch(app, admin):
    cid, _ = main_company()
    a2, a2_main = add_company("A2")
    off = add_branch(a2, "OFF", active=False)
    r = admin.post("/api/auth/context", json={"companyId": a2, "remember": True})
    assert r.status_code == 200 and r.get_json()["company"]["id"] == a2 and r.get_json()["branch"]["id"] == a2_main
    r = admin.post("/api/auth/context", json={"companyId": a2, "branchId": off})
    assert r.status_code == 409 and r.get_json() == {"error": "inactive", "field": "branchId"}
    assert admin.post("/api/auth/context", json={}).get_json() == {"error": "required", "field": "companyId"}
    assert admin.post("/api/auth/context", json={"companyId": "x"}).get_json()["error"] == "invalid_value"
    # remembered: a new sign-in starts in A2
    me = sign_in(app, "admin", ADMIN_PASSWORD).get("/api/auth/me").get_json()
    assert me["company"]["id"] == a2 and me["branch"]["id"] == a2_main
    assert admin.post("/api/auth/context", json={"companyId": cid, "remember": True}).status_code == 200


def test_another_accounts_users_are_not_found(app, admin):
    _, _, zed = other_account()
    assert admin.get(f"/api/users/{zed}").status_code == 404
    assert admin.put(f"/api/users/{zed}", json={"name": "x"}).status_code == 404
    assert "zed" not in {u["username"] for u in admin.get("/api/users?size=500").get_json()["items"]}
    assert admin.get("/api/privacy/search?q=zed").get_json()["items"] == []  # personal data: the account's only
    # a user name is unique only inside an account
    new_user(admin, "zed")


def test_a_new_account_gets_its_own_built_in_roles(app, admin):
    account, _, _ = other_account()
    with database.session_scope() as s:
        roles = {r.code: r for r in s.scalars(select(Role).where(Role.account_id == account))}
        assert set(roles) == {"ADMIN", "USER"} and roles["ADMIN"].is_admin and not roles["USER"].is_admin
        perms = set(s.scalars(select(RolePermission.permission).where(RolePermission.role_id == roles["USER"].id)))
    assert perms == {"gl.accounts:view"}  # only known permissions
    # the roles of account 1 are unchanged and the other account's are not listed
    assert [r["cCode"] for r in admin.get("/api/roles").get_json()["items"]].count("ADMIN") == 1
    sign_in(app, "zed@other.example")  # its administrator signs in with its verified e-mail


# ---------------------------------------------------------------- login by e-mail, marketing consent
def test_login_with_the_verified_email(app, anon):
    verify_admin_email("Boss@Example.com")
    c = sign_in(app, "boss@example.com", ADMIN_PASSWORD)
    assert c.get("/api/auth/me").get_json()["emailVerified"] is True
    with database.session_scope() as s:
        s.execute(update(User).where(User.username == "admin").values(email_verified_at=None))
    r = anon.post("/api/auth/login", json={"username": "boss@example.com", "password": ADMIN_PASSWORD})
    assert r.status_code == 401 and r.get_json() == {"error": "bad_login"}  # not verified: not a login


def test_marketing_consent(admin):
    assert admin.get("/api/auth/me").get_json()["marketingConsent"] is False
    r = admin.put("/api/auth/marketing-consent", json={"consent": True})
    assert r.status_code == 204
    assert admin.get("/api/auth/me").get_json()["marketingConsent"] is True
    assert admin.put("/api/auth/marketing-consent", json={"consent": "yes"}).get_json() == {
        "error": "invalid_value",
        "field": "consent",
    }
    assert admin.put("/api/auth/marketing-consent", json={"consent": False}).status_code == 204
    assert admin.get("/api/auth/me").get_json()["marketingConsent"] is False


# ---------------------------------------------------------------- password reset
def test_password_reset_by_email(app, admin, anon, maildir):
    u = new_user(admin, "rita", email="rita@example.com")
    r = anon.post("/api/auth/password-reset", json={"email": "Rita@example.com"})
    assert r.status_code == 202 and r.get_json() == {"status": "reset_sent"}
    sent = mails(maildir)
    assert len(sent) == 1 and sent[0]["To"] == "rita@example.com"
    body = sent[0].get_body(("plain",)).get_content()
    assert "https://erp.example.test/signup.html#reset=" in body
    token = token_of(sent[0], "reset")
    with database.session_scope() as s:  # only the hash is kept
        assert token not in str(s.execute(text("SELECT token_hash FROM user_tokens")).scalars().all())
        log = s.execute(text("SELECT * FROM mail_log ORDER BY id DESC LIMIT 1")).mappings().one()
    assert (log["kind"], log["sender"], log["status"], log["recipients"]) == ("reset", "platform", "sent", 1)
    assert "rita" not in str(dict(log))  # never an address
    old = sign_in(app, "rita")
    r = anon.post("/api/auth/password-reset/confirm", json={"token": token, "password": "short"})
    assert r.get_json() == {"error": "password_short", "field": "password", "detail": "10"}
    assert anon.post("/api/auth/password-reset/confirm", json={"token": token, "password": NEW_PW}).status_code == 204
    assert old.get("/api/auth/me").status_code == 401  # every session ended
    sign_in(app, "rita", NEW_PW)
    r = anon.post("/api/auth/password-reset/confirm", json={"token": token, "password": NEW_PW})
    assert r.status_code == 422 and r.get_json() == {"error": "invalid_token", "field": "token"}  # single use
    assert admin.get(f"/api/users/{u['id']}").get_json()["hasPassword"] is True


def test_password_reset_answers_the_same_for_an_unknown_email(anon, maildir):
    r = anon.post("/api/auth/password-reset", json={"email": "nobody@example.com"})
    assert r.status_code == 202 and mails(maildir) == []
    assert anon.post("/api/auth/password-reset", json={}).get_json() == {"error": "required", "field": "email"}
    assert anon.post("/api/auth/password-reset", json={"email": "x"}).get_json() == {
        "error": "invalid_value",
        "field": "email",
    }
    r = anon.post("/api/auth/password-reset/confirm", json={"token": "nope", "password": NEW_PW})
    assert r.get_json() == {"error": "invalid_token", "field": "token"}


def test_password_reset_links_are_limited_per_hour(admin, anon, maildir):
    new_user(admin, "rita", email="rita@example.com")
    for _ in range(5):
        assert anon.post("/api/auth/password-reset", json={"email": "rita@example.com"}).status_code == 202
    assert len(mails(maildir)) == 3


def test_password_reset_without_a_sender_writes_nothing(admin, anon, monkeypatch, tmp_path):
    new_user(admin, "rita", email="rita@example.com")
    monkeypatch.delenv("ERP_MAIL_FILE_DIR", raising=False)
    monkeypatch.setenv("ERP_PUBLIC_URL", "https://erp.example.test")
    r = anon.post("/api/auth/password-reset", json={"email": "rita@example.com"})
    assert r.status_code == 503 and r.get_json() == {"error": "mail_not_configured"}
    monkeypatch.setenv("ERP_MAIL_FILE_DIR", str(tmp_path))
    monkeypatch.delenv("ERP_PUBLIC_URL")  # never the Host header of the request
    r = anon.post("/api/auth/password-reset", json={"email": "rita@example.com"}, headers={"Host": "evil.example"})
    assert r.status_code == 503 and r.get_json() == {"error": "mail_not_configured", "detail": "ERP_PUBLIC_URL"}
    with database.session_scope() as s:
        assert s.scalar(select(UserToken.id).limit(1)) is None


# ---------------------------------------------------------------- the online service (ERP_TENANCY=saas)
def test_saas_refuses_the_api_key_and_the_user_name_login(app, saas, client, anon):
    assert client.get("/api/suppliers").status_code == 401  # ERP_API_KEY: single tenancy only
    r = anon.post("/api/auth/login", json={"username": "admin", "password": ADMIN_PASSWORD})
    assert r.status_code == 401  # a user name is unique only inside an account
    me = sign_in(app, "admin@example.com", ADMIN_PASSWORD).get("/api/auth/me").get_json()
    assert me["tenancy"] == "saas" and me["account"]["status"] == "active" and me["platform"] is False


def test_saas_users_are_invited(app, saas, anon):
    admin = saas
    r = admin.post("/api/users", json={"username": "ivy", "name": "Ivy", "role": "USER", "password": PW})
    assert r.get_json() == {"error": "invalid_value", "field": "password"}
    r = admin.post("/api/users", json={"username": "ivy", "name": "Ivy", "role": "USER"})
    assert r.get_json() == {"error": "required", "field": "email"}
    r = admin.post("/api/users", json={"username": "ivy", "name": "Ivy", "role": "USER", "email": "admin@example.com"})
    assert r.status_code == 409 and r.get_json() == {"error": "duplicate", "field": "email"}
    r = admin.post("/api/users", json={"username": "ivy", "name": "Ivy", "role": "USER", "email": "ivy@example.com"})
    assert r.status_code == 201, r.get_json()
    u = r.get_json()
    assert u["hasPassword"] is False and u["emailVerified"] is False
    assert len(FakeSMTP.sent) == 1
    host, msg = FakeSMTP.sent[0]
    assert host == "smtp.example.test" and msg["To"] == "ivy@example.com"
    token = token_of(msg, "invite")
    c = app.test_client()
    r = c.post(
        "/api/auth/invite/accept", json={"token": token, "password": NEW_PW, "locale": "fr", "marketingConsent": True}
    )
    assert r.status_code == 204
    me = c.get("/api/auth/me").get_json()  # signed in
    assert me["username"] == "ivy" and me["emailVerified"] is True and me["marketingConsent"] is True
    assert me["lang"] == "fr"
    assert c.post("/api/auth/invite/accept", json={"token": token, "password": NEW_PW}).get_json() == {
        "error": "invalid_token",
        "field": "token",
    }
    sign_in(app, "ivy@example.com", NEW_PW)


def test_saas_invitation_without_a_sender_writes_nothing(saas):
    settings.set_setting(mail.PLATFORM_KEY, "")
    r = saas.post("/api/users", json={"username": "ivy", "name": "Ivy", "role": "USER", "email": "ivy@example.com"})
    assert r.status_code == 503 and r.get_json() == {"error": "mail_not_configured"}
    assert "ivy" not in {u["username"] for u in saas.get("/api/users?size=500").get_json()["items"]}


def test_saas_invitation_checks_the_policies_with_the_legal_module(app, saas, monkeypatch):
    accepted = []

    class Legal:
        def missing(self, sent):
            return [] if sent == [{"policy": "terms", "version": 2}] else [{"policy": "terms", "version": 2}]

        def record(self, user_id, account_id, sent, locale, source, ip, user_agent):
            accepted.append((user_id, account_id, sent, locale, source))

        def pending(self, user_id):
            return []

    monkeypatch.setitem(container_of(app)._items, "legal", Legal())
    u = saas.post("/api/users", json={"username": "ivy", "name": "Ivy", "role": "USER", "email": "ivy@example.com"})
    token = token_of(FakeSMTP.sent[0][1], "invite")
    c = app.test_client()
    r = c.post("/api/auth/invite/accept", json={"token": token, "password": NEW_PW})
    assert r.status_code == 422 and r.get_json() == {
        "error": "policy_acceptance_required",
        "field": "accepted",
        "detail": [{"policy": "terms", "version": 2}],
    }
    good = {"token": token, "password": NEW_PW, "accepted": [{"policy": "terms", "version": 2}], "locale": "en"}
    assert c.post("/api/auth/invite/accept", json=good).status_code == 204
    assert accepted == [(u.get_json()["id"], 1, [{"policy": "terms", "version": 2}], "en", "invite")]


def test_a_deactivated_invitee_cannot_accept_the_invitation(app, saas, monkeypatch):
    invited = saas.post(
        "/api/users", json={"username": "ivy", "name": "Ivy", "role": "USER", "email": "ivy@example.com"}
    )
    uid = invited.get_json()["id"]
    token = token_of(FakeSMTP.sent[0][1], "invite")
    assert saas.put(f"/api/users/{uid}", json={"active": False}).status_code == 200
    c = app.test_client()
    r = c.post("/api/auth/invite/accept", json={"token": token, "password": NEW_PW})
    assert r.status_code == 422 and r.get_json() == {"error": "invalid_token", "field": "token"}
    assert c.get("/api/auth/me").status_code == 401
    # switching the user on again does not bring back the spent link, nor does it get past max_users
    monkeypatch.setitem(container_of(app)._items, "limits", lambda account, key: 1 if key == "max_users" else None)
    r = saas.put(f"/api/users/{uid}", json={"active": True})
    assert r.status_code == 409 and r.get_json()["error"] == "limit_reached"
    monkeypatch.setitem(container_of(app)._items, "limits", lambda account, key: None)
    assert saas.put(f"/api/users/{uid}", json={"active": True}).status_code == 200
    assert c.post("/api/auth/invite/accept", json={"token": token, "password": NEW_PW}).status_code == 422
    assert saas.get(f"/api/users/{uid}").get_json()["emailVerified"] is False


def test_an_inactive_new_user_cannot_accept_its_invitation(app, saas):
    body = {"username": "ivy", "name": "Ivy", "role": "USER", "email": "ivy@example.com", "active": False}
    assert saas.post("/api/users", json=body).status_code == 201
    token = token_of(FakeSMTP.sent[0][1], "invite")
    r = app.test_client().post("/api/auth/invite/accept", json={"token": token, "password": NEW_PW})
    assert r.get_json() == {"error": "invalid_token", "field": "token"}


def test_saas_a_new_email_is_verified_again_through_a_new_link(app, saas):
    invited = saas.post(
        "/api/users", json={"username": "ivy", "name": "Ivy", "role": "USER", "email": "ivy@example.com"}
    )
    uid = invited.get_json()["id"]
    old_token = token_of(FakeSMTP.sent[0][1], "invite")
    c = app.test_client()
    assert c.post("/api/auth/invite/accept", json={"token": old_token, "password": NEW_PW}).status_code == 204
    sign_in(app, "ivy@example.com", NEW_PW)
    # another user's verified address: refused, nothing sent
    r = saas.put(f"/api/users/{uid}", json={"email": "admin@example.com"})
    assert r.status_code == 409 and r.get_json() == {"error": "duplicate", "field": "email"}
    assert saas.put(f"/api/users/{uid}", json={"email": ""}).get_json() == {"error": "required", "field": "email"}
    assert len(FakeSMTP.sent) == 1
    # a new address: no longer verified, a new link goes to it and only it brings the user back
    r = saas.put(f"/api/users/{uid}", json={"email": "ivy.new@example.com"})
    assert r.status_code == 200 and r.get_json()["emailVerified"] is False
    assert len(FakeSMTP.sent) == 2 and FakeSMTP.sent[1][1]["To"] == "ivy.new@example.com"
    new_token = token_of(FakeSMTP.sent[1][1], "invite")
    r = app.test_client().post("/api/auth/login", json={"username": "ivy.new@example.com", "password": NEW_PW})
    assert r.status_code == 401
    r = app.test_client().post("/api/auth/invite/accept", json={"token": new_token, "password": PW})
    assert r.status_code == 204
    sign_in(app, "ivy.new@example.com", PW)


def test_saas_an_email_change_spends_the_links_of_the_old_address(app, saas):
    invited = saas.post(
        "/api/users", json={"username": "ivy", "name": "Ivy", "role": "USER", "email": "ivy@example.com"}
    )
    uid = invited.get_json()["id"]
    old_token = token_of(FakeSMTP.sent[0][1], "invite")
    assert saas.put(f"/api/users/{uid}", json={"email": "ivy.new@example.com"}).status_code == 200
    r = app.test_client().post("/api/auth/invite/accept", json={"token": old_token, "password": NEW_PW})
    assert r.get_json() == {"error": "invalid_token", "field": "token"}
    with database.session_scope() as s:
        assert s.get(User, uid).email_verified_at is None


def test_saas_an_email_change_without_a_sender_writes_nothing(app, saas):
    invited = saas.post(
        "/api/users", json={"username": "ivy", "name": "Ivy", "role": "USER", "email": "ivy@example.com"}
    )
    uid = invited.get_json()["id"]
    settings.set_setting(mail.PLATFORM_KEY, "")
    r = saas.put(f"/api/users/{uid}", json={"email": "ivy.new@example.com"})
    assert r.status_code == 503 and r.get_json() == {"error": "mail_not_configured"}
    assert saas.get(f"/api/users/{uid}").get_json()["email"] == "ivy@example.com"


def test_saas_an_invitation_is_sent_again(app, saas):
    """POST /api/users/<id>/invite: a new 7-day link, the old one spent, after the commit (decision 0038 section 7)."""
    invited = saas.post(
        "/api/users", json={"username": "ivy", "name": "Ivy", "role": "USER", "email": "ivy@example.com"}
    )
    uid = invited.get_json()["id"]
    old_token = token_of(FakeSMTP.sent[0][1], "invite")
    r = saas.post(f"/api/users/{uid}/invite", json={})
    assert (r.status_code, r.get_json()) == (202, {"status": "invitation_sent"})
    assert len(FakeSMTP.sent) == 2
    host, msg = FakeSMTP.sent[1]
    assert host == "smtp.example.test" and msg["To"] == "ivy@example.com"
    new_token = token_of(msg, "invite")
    assert new_token != old_token
    with database.session_scope() as s:
        tokens = s.execute(
            select(UserToken.used_at, UserToken.expires_at, UserToken.created_at).where(
                UserToken.user_id == uid, UserToken.purpose == "invite"
            )
        ).all()
    assert len(tokens) == 2 and sum(t.used_at is None for t in tokens) == 1
    fresh = next(t for t in tokens if t.used_at is None)
    assert 6.9 < (fresh.expires_at - fresh.created_at).total_seconds() / 86400 <= 7.01
    c = app.test_client()
    r = c.post("/api/auth/invite/accept", json={"token": old_token, "password": NEW_PW})
    assert r.get_json() == {"error": "invalid_token", "field": "token"}
    assert c.post("/api/auth/invite/accept", json={"token": new_token, "password": NEW_PW}).status_code == 204
    # verified now: it signs in (a forgotten password is a reset)
    r = saas.post(f"/api/users/{uid}/invite", json={})
    assert (r.status_code, r.get_json()) == (409, {"error": "already_verified", "field": "email"})
    assert len(FakeSMTP.sent) == 2


def test_an_invitation_is_not_sent_again_to_whom_cannot_accept_it(app, saas):
    invited = saas.post(
        "/api/users", json={"username": "ivy", "name": "Ivy", "role": "USER", "email": "ivy@example.com"}
    ).get_json()
    _other, _company, zed = other_account()
    assert saas.post(f"/api/users/{zed}/invite", json={}).status_code == 404  # another account's user
    assert saas.post("/api/users/999999/invite", json={}).status_code == 404
    assert saas.put(f"/api/users/{invited['id']}", json={"active": False}).status_code == 200
    r = saas.post(f"/api/users/{invited['id']}/invite", json={})
    assert (r.status_code, r.get_json()["error"]) == (409, "inactive")
    assert saas.put(f"/api/users/{invited['id']}", json={"active": True}).status_code == 200
    settings.set_setting(mail.PLATFORM_KEY, "")
    with database.session_scope() as s:
        before = s.scalar(select(func.count()).select_from(UserToken).where(UserToken.user_id == invited["id"]))
    r = saas.post(f"/api/users/{invited['id']}/invite", json={})
    assert (r.status_code, r.get_json()) == (503, {"error": "mail_not_configured"})
    with database.session_scope() as s:  # nothing written: the open link still works
        assert s.scalar(select(func.count()).select_from(UserToken).where(UserToken.user_id == invited["id"])) == before
    assert len(FakeSMTP.sent) == 1


def test_an_invitation_without_an_email_is_refused(admin, maildir):
    u = new_user(admin, "nomail")
    r = admin.post(f"/api/users/{u['id']}/invite", json={})
    assert (r.status_code, r.get_json()) == (422, {"error": "required", "field": "email"})


def test_single_tenancy_invites_only_a_user_without_a_password(admin, maildir):
    """Single tenancy: a user with a usable password signs in with its user name, the invitation is not sent (409
    password_set, nothing written); a user without one (e.g. made by an Agent Key) is invited, and the resend is kept
    in the audit log (invite_sent)."""
    from powererp.modules.auth.service import NO_PASSWORD

    v = new_user(admin, "withmail", email="withmail@example.com")
    r = admin.post(f"/api/users/{v['id']}/invite", json={})
    assert (r.status_code, r.get_json()) == (409, {"error": "password_set"})
    assert mails(maildir) == []
    with database.session_scope() as s:
        assert not s.scalar(select(func.count()).select_from(UserToken).where(UserToken.user_id == v["id"]))
        s.execute(update(User).where(User.id == v["id"]).values(password_hash=NO_PASSWORD))
    assert admin.get(f"/api/users/{v['id']}").get_json()["hasPassword"] is False
    assert admin.post(f"/api/users/{v['id']}/invite", json={}).status_code == 202
    [msg] = mails(maildir)
    assert msg["To"] == "withmail@example.com" and token_of(msg, "invite")
    log = admin.get("/api/audit?event=invite_sent").get_json()["items"]
    assert [(e["username"], e["kind"], e["details"].get("by")) for e in log] == [("withmail", "security", "admin")]
    # its own security event, not a change row of the same call
    assert not [e for e in admin.get("/api/audit?kind=change").get_json()["items"] if e["path"].endswith("/invite")]


def test_saas_login_events_are_the_accounts_and_anonymized_with_the_user(app, saas):
    """SaaS: the login events of a user (recorded before its session exists) keep the user's account, so the person's
    file has them and the anonymization renames them: no audit row keeps the old user name."""
    from powererp.models import AuditEvent

    r = saas.post(
        "/api/users", json={"username": "ivy", "name": "Ivy Leaf", "role": "USER", "email": "ivy@example.com"}
    )
    uid = r.get_json()["id"]
    c = app.test_client()
    token = token_of(FakeSMTP.sent[0][1], "invite")
    assert c.post("/api/auth/invite/accept", json={"token": token, "password": NEW_PW}).status_code == 204
    sign_in(app, "ivy@example.com", NEW_PW)
    bad = app.test_client().post("/api/auth/login", json={"username": "ivy@example.com", "password": "wrong-pw-1"})
    assert bad.status_code == 401
    account = int(saas.get("/api/auth/me").get_json()["account"]["id"])
    with database.session_scope() as s:
        rows = s.execute(
            select(AuditEvent.event, AuditEvent.account_id).where(
                AuditEvent.username == "ivy", AuditEvent.kind == "security"
            )
        ).all()
    events = {e for e, _a in rows}
    assert {"invite_accepted", "login_ok", "login_failed"} <= events
    assert {a for _e, a in rows} == {account}
    file = saas.get(f"/api/privacy/user/{uid}").get_json()
    assert {"login_ok", "login_failed"} <= {e["event"] for e in file["recentEvents"]}
    assert saas.put(f"/api/users/{uid}", json={"active": False}).status_code == 200
    r = saas.post(f"/api/privacy/user/{uid}/anonymize")
    assert r.status_code == 200, r.get_json()
    with database.session_scope() as s:
        left = s.scalar(select(func.count()).select_from(AuditEvent).where(func.lower(AuditEvent.username) == "ivy"))
        renamed = s.scalars(select(AuditEvent.event).where(AuditEvent.username == f"anon-{uid}")).all()
    assert left == 0
    assert {"login_ok", "login_failed"} <= set(renamed)


def test_saas_legal_gate(app, saas, monkeypatch):
    class Legal:
        def pending(self, user_id):
            return [{"policy": "terms", "version": 3}]

    monkeypatch.setitem(container_of(app)._items, "legal", Legal())
    r = saas.get("/api/suppliers")
    assert r.status_code == 403
    assert r.get_json() == {"error": "policy_acceptance_required", "detail": [{"policy": "terms", "version": 3}]}
    assert saas.get("/api/auth/me").status_code == 200  # the account routes still answer


def test_saas_users_limit(app, saas, monkeypatch):
    monkeypatch.setitem(container_of(app)._items, "limits", lambda account, key: 1 if key == "max_users" else None)
    r = saas.post("/api/users", json={"username": "ivy", "name": "Ivy", "role": "USER", "email": "ivy@example.com"})
    assert r.status_code == 409
    assert r.get_json() == {"error": "limit_reached", "field": "max_users", "detail": {"limit": 1, "used": 1}}
    assert FakeSMTP.sent == []


def test_saas_suspended_and_closed_accounts(app, saas, anon):
    from test_companies import subscribe

    subscribe({}, modules=("master", "ap", "pur", "inv"))  # the module gate (0038 §5): the account had these
    with database.session_scope() as s:
        s.execute(update(Account).where(Account.id == 1).values(status="suspended"))
    assert saas.get("/api/suppliers").status_code == 200  # reads go on
    r = saas.post("/api/gl-accounts", json={"cCode": "8899", "cDesc": "x"})
    assert r.status_code == 403 and r.get_json() == {"error": "account_suspended"}
    assert saas.post("/api/auth/lang", json={"lang": "fr"}).status_code == 200  # the account routes answer
    with database.session_scope() as s:
        s.execute(update(Account).where(Account.id == 1).values(status="closed"))
    assert saas.get("/api/suppliers").status_code == 401  # the session ends
    r = anon.post("/api/auth/login", json={"username": "admin@example.com", "password": ADMIN_PASSWORD})
    assert r.status_code == 401 and r.get_json() == {"error": "bad_login"}


def test_single_tenancy_ignores_the_account_status(admin):
    with database.session_scope() as s:
        s.execute(update(Account).where(Account.id == 1).values(status="suspended"))
    assert admin.post("/api/gl-accounts", json={"cCode": "8898", "cDesc": "x"}).status_code == 201


def test_platform_routes_are_for_the_operator_only(app, admin, client):
    assert admin.get("/api/platform/plans").status_code == 403  # an account administrator
    assert client.get("/api/platform/plans").status_code == 403  # the API key
    with database.session_scope() as s:
        s.execute(update(User).where(User.username == "admin").values(platform_role="operator"))
    c = sign_in(app, "admin", ADMIN_PASSWORD)
    assert c.get("/api/auth/me").get_json()["platform"] is True
    assert c.get("/api/platform/plans").status_code == 200  # past the guard


# ---------------------------------------------------------------- deleting a user who accepted a policy
def test_a_user_who_accepted_a_policy_is_marked_deleted(admin):
    u = new_user(admin, "evi")
    with database.session_scope() as s:
        s.add(PolicyVersion(policy="terms", version=90, locale="fr", content="<p>x</p>", status="published"))
        s.flush()
        s.add(PolicyAcceptance(user_id=u["id"], account_id=1, policy="terms", version=90, locale="fr", source="app"))
    assert admin.delete(f"/api/users/{u['id']}").status_code == 200
    assert admin.get(f"/api/users/{u['id']}").status_code == 404
    with database.session_scope() as s:
        row = s.get(User, u["id"])
        assert row is not None and row.deleted_at is not None and row.active is False
    new_user(admin, "evi")  # the user name is free again


# ---------------------------------------------------------------- Agent Keys of an account
def test_agent_key_scope_and_place(app, admin):
    from test_agent_keys import agent

    cid, _ = main_company()
    r = admin.post("/api/admin/agent-keys", json={"name": "skyai", "scope": "root"})
    assert r.get_json() == {"error": "invalid_choice", "field": "scope"}
    r = admin.post("/api/admin/agent-keys", json={"name": "skyai", "companyId": 999999})
    assert r.get_json() == {"error": "unknown_ref", "field": "companyId"}
    a2, a2_main = add_company("A2")
    r = admin.post("/api/admin/agent-keys", json={"name": "skyai", "companyId": cid, "branchId": a2_main})
    assert r.get_json() == {"error": "unknown_ref", "field": "branchId"}
    k = admin.post("/api/admin/agent-keys", json={"name": "skyai", "scope": "services"}).get_json()
    assert (k["scope"], k["companyId"], k["branchId"]) == ("services", cid, None)
    c = agent(app, k["key"])
    assert c.get("/api/suppliers").status_code == 200
    assert c.get("/api/users").status_code == 403  # the rules of ERP_API_KEY: no administrator route
    k2 = admin.post("/api/admin/agent-keys", json={"name": "robot", "companyId": a2}).get_json()
    assert k2["scope"] == "admin" and k2["companyId"] == a2
    assert agent(app, k2["key"]).get("/api/users").status_code == 200


def test_agent_keys_limit(app, saas, monkeypatch):
    monkeypatch.setitem(container_of(app)._items, "limits", lambda account, key: 1 if key == "max_agent_keys" else None)
    assert saas.post("/api/admin/agent-keys", json={"name": "one"}).status_code == 201
    r = saas.post("/api/admin/agent-keys", json={"name": "two"})
    assert r.status_code == 409
    assert r.get_json() == {"error": "limit_reached", "field": "max_agent_keys", "detail": {"limit": 1, "used": 1}}


# ---------------------------------------------------------------- the operator CLI
def test_platform_operator_cli(app):
    runner = app.test_cli_runner()
    verify_admin_email()
    r = runner.invoke(args=["platform-operator", "admin@example.com"])
    assert r.exit_code == 0 and "admin of account 1 is now a platform operator" in r.output
    r = runner.invoke(args=["platform-operator", "ops@example.com"])
    assert r.exit_code != 0 and "--create" in r.output
    r = runner.invoke(
        args=["platform-operator", "ops@example.com", "--create", "--name", "Ops"], input=f"{NEW_PW}\n{NEW_PW}\n"
    )
    assert r.exit_code == 0 and "ops (created)" in r.output, r.output
    with database.session_scope() as s:
        ops = s.scalar(select(User).where(User.username == "ops"))
        assert ops.platform_role == "operator" and ops.email_verified_at is not None and ops.all_companies
    r = runner.invoke(args=["platform-operator", "ops@example.com", "--revoke"])
    assert r.exit_code == 0 and "is no longer" in r.output
    assert runner.invoke(args=["platform-operator", "not-an-email"]).exit_code != 0
