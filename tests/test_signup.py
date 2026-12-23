"""The sign-up of the online service and the onboarding of a new company (docs/decisions/0038 §4, 0040 §4 and §10):
the request and its link, the verification in one transaction and its idempotency (QA-25), the throttles, the captcha,
the closed sign-up of a single-client server, an invitation into the new company (no new subscription), the wizard's
resume and the plan recommendation."""

import re

import pytest
from conftest import give_seats
from sqlalchemy import func, select, update

from powererp import database, settings
from powererp.container import container_of
from powererp.core import mail
from powererp.models import (
    Account,
    AccountSubscription,
    Branch,
    Company,
    PlanVersion,
    PolicyAcceptance,
    SignupRequest,
    SubscriptionEvent,
    User,
    UserCompany,
)

PW = "Sirop-d-erable-2027"
EMAIL = "marie@erabliere.example"
ACCEPTED = [{"policy": "terms", "version": 1}, {"policy": "privacy", "version": 1}]
CLEAN = {
    "contentFr": "<h1>Conditions</h1><p>Texte en vigueur.</p>",
    "contentEn": "<h1>Terms</h1><p>Text in effect.</p>",
}


class FakeSMTP:
    """smtplib.SMTP of these tests: keeps the messages instead of sending them."""

    sent: list = []

    def __init__(self, host, port, timeout=None):
        self.host = host

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self, context=None):
        pass

    def login(self, user, password):
        pass

    def send_message(self, msg):
        FakeSMTP.sent.append(msg)


def publish_policies(admin):
    """Version 1 of the terms and the privacy policy, in effect (the administrator made operator for it, then back)."""
    with database.session_scope() as s:
        s.execute(update(User).where(User.username == "admin").values(platform_role="operator"))
    for policy in ("terms", "privacy"):
        base = f"/api/platform/policies/{policy}/versions/1"
        assert admin.put(base, json=CLEAN).status_code == 200
        r = admin.post(f"{base}/publish", json={})
        assert r.status_code == 200, r.get_json()
    with database.session_scope() as s:
        s.execute(update(User).where(User.username == "admin").values(platform_role=""))


def go_online(app, admin, monkeypatch):
    """The online service: ERP_TENANCY=saas, a platform SMTP sender (fake), links to https://erp.example.test, the
    policies published, no captcha. Returns the app (tests/test_account.py uses it too)."""
    FakeSMTP.sent = []
    monkeypatch.setattr("smtplib.SMTP", FakeSMTP)
    monkeypatch.delenv("ERP_MAIL_FILE_DIR", raising=False)
    monkeypatch.delenv("ERP_TURNSTILE_SECRET", raising=False)
    monkeypatch.delenv("ERP_SIGNUP", raising=False)
    monkeypatch.setenv("ERP_PUBLIC_URL", "https://erp.example.test")
    publish_policies(admin)
    monkeypatch.setenv("ERP_TENANCY", "saas")
    settings.set_setting(
        mail.PLATFORM_KEY,
        mail.PlatformMail(
            provider="smtp", host="smtp.example.test", port=587, from_address="no-reply@x.test"
        ).to_json(),
    )
    return app


@pytest.fixture
def online(app, admin, monkeypatch):
    return go_online(app, admin, monkeypatch)


def body(**over):
    return {
        "companyName": "Érablière Nord inc.",
        "province": "QC",
        "name": "Marie Tremblay",
        "email": EMAIL,
        "password": PW,
        "lang": "fr",
        "locale": "fr",
        "accepted": ACCEPTED,
        "marketingConsent": False,
        **over,
    }


def text_of(msg):
    return msg.get_body(("plain",)).get_content()


def token_in(msg):
    found = re.search(r"#verify=([A-Za-z0-9_-]+)", text_of(msg))
    assert found, text_of(msg)
    return found.group(1)


def sign_up(app, **over):
    """A sign-up and its verification: (the signed-in client, the answer of the verification)."""
    c = app.test_client()
    r = c.post("/api/signup", json=body(**over))
    assert r.status_code == 202, r.get_json()
    token = token_in(FakeSMTP.sent[-1])
    r = c.post("/api/signup/verify", json={"token": token})
    assert r.status_code == 201, r.get_json()
    return c, r.get_json(), token


def rows_of(table, company_id):
    t = database.Base.metadata.tables[table]
    with database.session_scope() as s:
        return [dict(r._mapping) for r in s.execute(select(t).where(t.c.company_id == company_id))]


def counts(account_id=None):
    with database.session_scope() as s:
        out = {
            "accounts": s.scalar(select(func.count()).select_from(Account)),
            "companies": s.scalar(select(func.count()).select_from(Company)),
            "branches": s.scalar(select(func.count()).select_from(Branch)),
            "users": s.scalar(select(func.count()).select_from(User)),
            "subscriptions": s.scalar(select(func.count()).select_from(AccountSubscription)),
            "events": s.scalar(select(func.count()).select_from(SubscriptionEvent)),
            "acceptances": s.scalar(select(func.count()).select_from(PolicyAcceptance)),
        }
        if account_id is not None:
            out["account_subscriptions"] = s.scalar(
                select(func.count())
                .select_from(AccountSubscription)
                .where(AccountSubscription.account_id == account_id)
            )
        return out


# ---------------------------------------------------------------- open configuration, closed sign-up
def test_the_public_config_says_whether_the_signup_is_open(app, anon, monkeypatch):
    assert anon.get("/api/public/config").get_json() == {
        "signup": False,
        "signupReady": False,
        "turnstileSiteKey": "",
        "langs": ["fr", "en"],
        "login": "username",
    }
    monkeypatch.setenv("ERP_TENANCY", "saas")
    cfg = anon.get("/api/public/config").get_json()
    assert cfg["signup"] is True and cfg["login"] == "email"
    assert cfg["signupReady"] is False  # no policy in effect yet: the operator publishes them first
    monkeypatch.setenv("ERP_SIGNUP", "0")
    assert anon.get("/api/public/config").get_json()["signup"] is False


def test_the_signup_is_ready_once_the_policies_are_published(online, anon):
    cfg = anon.get("/api/public/config").get_json()
    assert cfg["signup"] is True and cfg["signupReady"] is True


def test_a_single_client_server_has_no_signup(anon):
    for path, payload in (("/api/signup", body()), ("/api/signup/resend", {"email": EMAIL})):
        r = anon.post(path, json=payload)
        assert r.status_code == 403 and r.get_json() == {"error": "signup_closed"}
    r = anon.post("/api/signup/verify", json={"token": "x"})
    assert r.status_code == 403 and r.get_json() == {"error": "signup_closed"}


def test_the_public_pages_are_served_without_a_session(anon):
    for path in ("/signup", "/signup/verify", "/verify", "/invite", "/reset-password", "/legal/terms", "/signup.html"):
        r = anon.get(path)
        assert r.status_code == 200 and r.mimetype == "text/html", path
        assert b"js/signup.js" in r.data


def test_signup_closed_by_erp_signup_0(online, anon, monkeypatch):
    monkeypatch.setenv("ERP_SIGNUP", "0")
    assert anon.post("/api/signup", json=body()).get_json() == {"error": "signup_closed"}


# ---------------------------------------------------------------- the request
def test_the_request_is_checked_and_writes_nothing_but_the_request(online, anon):
    before = counts()
    cases = [
        ({"companyName": ""}, {"error": "required", "field": "companyName"}),
        ({"email": "nope"}, {"error": "invalid_value", "field": "email"}),
        ({"province": "XX"}, {"error": "invalid_choice", "field": "province"}),
        ({"password": "short"}, {"error": "password_short", "field": "password", "detail": "10"}),
        ({"lang": "de"}, {"error": "invalid_choice", "field": "lang"}),
        ({"marketingConsent": "yes"}, {"error": "invalid_value", "field": "marketingConsent"}),
    ]
    for over, expected in cases:
        r = anon.post("/api/signup", json=body(**over))
        assert r.status_code == 422 and r.get_json() == expected, over
    r = anon.post("/api/signup", json=body(accepted=[{"policy": "terms", "version": 1}]))
    assert r.status_code == 422 and r.get_json() == {
        "error": "policy_acceptance_required",
        "field": "accepted",
        "detail": [{"policy": "privacy", "version": 1}],
    }
    assert FakeSMTP.sent == []
    r = anon.post("/api/signup", json=body())
    assert r.status_code == 202 and r.get_json() == {"status": "verification_sent"}
    assert counts() == before  # no account before the e-mail is verified
    with database.session_scope() as s:
        req = s.scalar(select(SignupRequest).where(SignupRequest.email == EMAIL))
        assert req.used_at is None and req.password_hash.startswith(("scrypt:", "pbkdf2:"))
        assert (
            sorted(req.policies, key=str) == sorted(ACCEPTED, key=str)
            and req.locale == "fr"
            and req.payload["companyName"] == "Érablière Nord inc."
        )
    (msg,) = FakeSMTP.sent
    assert msg["To"] == EMAIL and "https://erp.example.test/signup.html#verify=" in text_of(msg)


def test_no_signup_before_the_policies_are_published(app, anon, monkeypatch):
    FakeSMTP.sent = []
    monkeypatch.setattr("smtplib.SMTP", FakeSMTP)
    monkeypatch.setenv("ERP_TENANCY", "saas")
    r = anon.post("/api/signup", json=body())
    assert r.status_code == 503 and r.get_json() == {"error": "policies_not_published"}


def test_no_signup_without_a_mail_sender(online, anon, monkeypatch):
    monkeypatch.delenv("ERP_PUBLIC_URL")
    r = anon.post("/api/signup", json=body())
    assert r.status_code == 503 and r.get_json()["error"] == "mail_not_configured"
    with database.session_scope() as s:
        assert s.scalar(select(func.count()).select_from(SignupRequest)) == 0


def test_a_known_email_gets_you_already_have_an_account(online, anon):
    with database.session_scope() as s:
        s.execute(update(User).where(User.username == "admin").values(email=EMAIL, email_verified_at=func.now()))
    r = anon.post("/api/signup", json=body())
    assert r.status_code == 202  # the same answer: whether an e-mail has an account is never told
    (msg,) = FakeSMTP.sent
    assert "#verify=" not in text_of(msg) and "https://erp.example.test/" in text_of(msg)
    with database.session_scope() as s:
        assert s.scalar(select(func.count()).select_from(SignupRequest)) == 0


def test_three_links_an_hour_per_email_then_silence(online, anon, monkeypatch):
    monkeypatch.setenv("ERP_SIGNUP_IP_ATTEMPTS", "50")
    for _ in range(4):
        assert anon.post("/api/signup", json=body()).status_code == 202
    assert len(FakeSMTP.sent) == 3
    assert anon.post("/api/signup/resend", json={"email": EMAIL}).status_code == 202
    assert len(FakeSMTP.sent) == 3


def test_the_requests_of_one_address_are_throttled(online, anon, monkeypatch):
    monkeypatch.setenv("ERP_SIGNUP_IP_ATTEMPTS", "2")
    for i in range(2):
        assert anon.post("/api/signup", json=body(email=f"x{i}@example.test")).status_code == 202
    r = anon.post("/api/signup", json=body(email="x9@example.test"))
    assert r.status_code == 429 and r.get_json() == {"error": "too_many_attempts"}


def test_the_captcha_is_checked_when_configured(online, anon, monkeypatch):
    captcha = container_of(online).get("captcha")
    calls = []

    def post(url, data, timeout):
        calls.append(data)
        return {"success": data["response"] == "good"}

    monkeypatch.setattr(captcha, "post", post)
    monkeypatch.setattr(captcha, "site_key", lambda: "site-key-1")
    monkeypatch.setenv("ERP_TURNSTILE_SECRET", "secret-1")
    assert anon.get("/api/public/config").get_json()["turnstileSiteKey"] == "site-key-1"
    r = anon.post("/api/signup", json=body())
    assert r.status_code == 422 and r.get_json() == {"error": "captcha_failed", "field": "captcha"}
    r = anon.post("/api/signup", json=body(captcha="bad"))
    assert r.status_code == 422 and r.get_json()["error"] == "captcha_failed"
    assert anon.post("/api/signup", json=body(captcha="good")).status_code == 202
    assert [c["response"] for c in calls] == ["bad", "good"] and calls[0]["secret"] == "secret-1"


def test_resend_sends_a_new_link_of_the_same_request(online, anon):
    assert anon.post("/api/signup", json=body()).status_code == 202
    assert anon.post("/api/signup/resend", json={"email": EMAIL}).status_code == 202
    first, second = (token_in(m) for m in FakeSMTP.sent)
    assert first != second
    assert anon.post("/api/signup/resend", json={"email": "nobody@example.test"}).status_code == 202
    assert len(FakeSMTP.sent) == 2  # an unknown e-mail: the same answer, nothing sent
    r = anon.post("/api/signup/verify", json={"token": second})
    assert r.status_code == 201
    r = online.test_client().post("/api/signup/verify", json={"token": first})
    assert r.status_code == 422 and r.get_json() == {"error": "invalid_token", "field": "token"}  # spent with it


# ---------------------------------------------------------------- the verification (QA-25)
def test_the_verification_creates_everything_in_one_transaction(online):
    before = counts()
    c, out, _token = sign_up(online, marketingConsent=True)
    after = counts()
    for key, more in (("accounts", 1), ("companies", 1), ("branches", 1), ("users", 1), ("subscriptions", 1)):
        assert after[key] == before[key] + more, key
    assert after["acceptances"] == before["acceptances"] + 2
    assert out["company"]["code"] == "ERABLIEREN" and out["company"]["name"] == "Érablière Nord inc."
    assert out["branch"]["name"] == "Siège social" and out["onboarding"] == {"step": "company"}
    assert out["user"]["email"] == EMAIL and out["user"]["name"] == "Marie Tremblay"
    with database.session_scope() as s:
        a = s.get(Account, out["account"]["id"])
        co = s.get(Company, out["company"]["id"])
        u = s.get(User, out["user"]["id"])
        sub = s.scalar(select(AccountSubscription).where(AccountSubscription.company_id == co.id))
        member = s.scalar(select(UserCompany).where(UserCompany.user_id == u.id))
        events = s.scalars(select(SubscriptionEvent.event).where(SubscriptionEvent.subscription_id == sub.id)).all()
        assert a.status == "active" and a.lang == "fr"
        assert (co.province, co.timezone, co.currency, co.country, co.lang) == (
            "QC",
            "America/Toronto",
            "CAD",
            "CA",
            "fr",
        )
        assert u.email_verified_at is not None and u.all_companies and u.marketing_consent_at is not None
        # pinned to the published FREE version of the registry seed (the integration of wave 5)
        published = s.scalar(
            select(PlanVersion.id).where(PlanVersion.plan_id == sub.plan_id, PlanVersion.status == "published")
        )
        assert published is not None
        assert (sub.kind, sub.source, sub.status, sub.plan_code, sub.plan_version_id) == (
            "tier",
            "free",
            "active",
            "FREE",
            published,
        )
        assert list(events) == ["free_started"]
        assert (member.kind, member.seat_state) == ("internal", "active")
        sources = s.scalars(select(PolicyAcceptance.source).where(PolicyAcceptance.user_id == u.id)).all()
        assert sorted(sources) == ["signup", "signup"]
    me = c.get("/api/auth/me").get_json()  # signed in, in its new company
    assert me["username"] == out["user"]["username"] and me["company"]["id"] == out["company"]["id"]
    assert me["onboarding"] == "company"
    # the starter data of the company: units, currencies, tax codes without registration numbers, its profile
    cid = out["company"]["id"]
    taxes = rows_of("tax_codes", cid)
    assert taxes and all(not t["registration_no"] for t in taxes)
    assert rows_of("uoms", cid) and rows_of("currencies", cid) and rows_of("payment_terms", cid)
    assert [p["name"] for p in rows_of("company_profile", cid)] == ["Érablière Nord inc."]


def test_verifying_again_answers_the_same_rows_and_creates_nothing(online):
    """QA-25: a refresh of the link, a retry, a second browser: the same account, nothing new, no second session."""
    _c, out, token = sign_up(online)
    before = counts()
    for _ in range(2):
        other = online.test_client()
        r = other.post("/api/signup/verify", json={"token": token})
        assert r.status_code == 200 and r.get_json() == out
        assert other.get("/api/auth/me").status_code == 401  # only the first verification signs in
    assert counts() == before
    r = online.test_client().post("/api/signup/verify", json={"token": "not-a-token"})
    assert r.status_code == 422 and r.get_json() == {"error": "invalid_token", "field": "token"}


def test_an_expired_link_is_refused(online, anon, clock):
    assert anon.post("/api/signup", json=body()).status_code == 202
    token = token_in(FakeSMTP.sent[-1])
    clock.advance(hours=25)
    r = anon.post("/api/signup/verify", json={"token": token})
    assert r.status_code == 422 and r.get_json() == {"error": "invalid_token", "field": "token"}


def test_two_requests_of_one_email_make_one_account(online, anon, monkeypatch):
    monkeypatch.setenv("ERP_SIGNUP_IP_ATTEMPTS", "50")
    assert anon.post("/api/signup", json=body()).status_code == 202
    assert anon.post("/api/signup", json=body(companyName="Autre")).status_code == 202
    first, second = (token_in(m) for m in FakeSMTP.sent)
    assert anon.post("/api/signup/verify", json={"token": second}).status_code == 201
    r = online.test_client().post("/api/signup/verify", json={"token": first})
    assert r.status_code == 422  # the other links of the e-mail are spent


# ---------------------------------------------------------------- an invitation into the new company
def test_an_invitation_joins_the_company_without_a_new_subscription(online, monkeypatch):
    monkeypatch.setitem(container_of(online)._items, "limits", lambda account, key: None)
    owner, out, _token = sign_up(online)
    account_id = out["account"]["id"]
    give_seats(out["company"]["id"], 2)  # Free has one seat: the owner's
    before = counts(account_id)
    r = owner.post(
        "/api/users",
        json={
            "username": "luc",
            "name": "Luc",
            "role": "USER",
            "email": "luc@erabliere.example",
            "allCompanies": False,
            "companies": [{"companyId": out["company"]["id"], "branchIds": []}],
        },
    )
    assert r.status_code == 201, r.get_json()
    found = re.search(r"#invite=([A-Za-z0-9_-]+)", text_of(FakeSMTP.sent[-1]))
    c = online.test_client()
    r = c.post("/api/auth/invite/accept", json={"token": found.group(1), "password": PW, "accepted": ACCEPTED})
    assert r.status_code == 204, r.get_json()
    me = c.get("/api/auth/me").get_json()
    assert me["company"]["id"] == out["company"]["id"] and me["onboarding"] is None  # not an administrator
    after = counts(account_id)
    assert after["account_subscriptions"] == before["account_subscriptions"] == 1
    assert after["subscriptions"] == before["subscriptions"] and after["accounts"] == before["accounts"]


# ---------------------------------------------------------------- the onboarding
def test_the_wizard_resumes_at_the_last_step(online):
    c, out, _token = sign_up(online)
    state = c.get("/api/account/onboarding").get_json()
    assert state["step"] == "company" and state["done"] is False and state["recommendation"] is None
    assert state["company"]["province"] == "QC" and state["company"]["timezone"] == "America/Toronto"
    r = c.put("/api/account/onboarding/needs", json={"needs": ["quotes"], "industry": "food", "staffRange": "1"})
    assert r.status_code == 409 and r.get_json() == {"error": "step_not_reached", "field": "step", "detail": "company"}
    r = c.put("/api/account/onboarding/nope", json={})
    assert r.status_code == 404
    r = c.put("/api/account/onboarding/company", json={"name": "Érablière Nord", "province": "ON", "timezone": "Mars"})
    assert r.status_code == 422 and r.get_json() == {"error": "invalid_choice", "field": "timezone"}
    company = {"name": "Érablière Nord", "province": "ON", "timezone": "America/Toronto", "lang": "en"}
    r = c.put("/api/account/onboarding/company", json=company)
    assert r.status_code == 200 and r.get_json()["step"] == "needs"
    # a new sign-in (another day, another browser) resumes at the same step
    again = online.test_client()
    assert again.post("/api/auth/login", json={"username": EMAIL, "password": PW}).status_code == 200
    assert again.get("/api/auth/me").get_json()["onboarding"] == "needs"
    state = again.get("/api/account/onboarding").get_json()
    assert state["step"] == "needs" and state["company"]["name"] == "Érablière Nord"
    assert state["company"]["lang"] == "en" and state["company"]["province"] == "ON"
    r = again.put("/api/account/onboarding/needs", json={"needs": ["teleport"], "industry": "food", "staffRange": "1"})
    assert r.status_code == 422 and r.get_json() == {"error": "invalid_choice", "field": "needs"}
    needs = {"needs": ["quotes", "inventory"], "industry": "food", "staffRange": "6-10", "firstObjective": "inventory"}
    state = again.put("/api/account/onboarding/needs", json=needs).get_json()
    assert state["step"] == "plan" and state["recommendation"]["plan"] == "BUSINESS"
    assert state["company"]["needs"] == ["quotes", "inventory"] and state["company"]["firstObjective"] == "inventory"
    # going back to a step reached does not move the wizard back
    assert again.put("/api/account/onboarding/company", json=company).get_json()["step"] == "plan"
    before = counts(out["account"]["id"])
    assert again.put("/api/account/onboarding/plan", json={"choice": "subscribe"}).get_json()["step"] == "first_session"
    assert counts(out["account"]["id"]) == before  # the recommendation and the choice never buy anything
    state = again.put("/api/account/onboarding/first_session", json={"choice": "clean"}).get_json()
    assert state["step"] == "maestro" and state["firstSession"] == "clean"
    r = again.put("/api/account/onboarding/first_session", json={"choice": "demo"})
    assert r.status_code == 409 and r.get_json() == {"error": "already_chosen", "field": "choice", "detail": "clean"}
    state = again.put("/api/account/onboarding/maestro", json={}).get_json()
    assert state["step"] == "done" and state["done"] is True
    assert again.get("/api/auth/me").get_json()["onboarding"] is None
    with database.session_scope() as s:
        co = s.get(Company, out["company"]["id"])
        assert (co.name, co.province, co.industry, co.staff_range, co.first_session) == (
            "Érablière Nord",
            "ON",
            "food",
            "6-10",
            "clean",
        )


def test_the_demo_first_session_loads_the_demo_in_the_new_company(online):
    c, out, _token = sign_up(online)
    for step, payload in (
        ("company", {"name": "Démo inc.", "province": "QC", "timezone": "America/Toronto"}),
        ("needs", {"needs": ["inventory"], "industry": "retail", "staffRange": "2-5"}),
        ("plan", {"choice": "free"}),
    ):
        assert c.put(f"/api/account/onboarding/{step}", json=payload).status_code == 200
    cid = out["company"]["id"]
    assert rows_of("products", cid) == []
    state = c.put("/api/account/onboarding/first_session", json={"choice": "demo"}).get_json()
    assert state["firstSession"] == "demo"
    assert rows_of("products", cid) and rows_of("customers", cid)
    with database.session_scope() as s:
        assert s.get(Account, out["account"]["id"]).is_demo is True


def test_the_trial_chosen_in_the_wizard_starts_the_business_trial(online, admin):
    from test_trial import _business_plan

    _business_plan()
    c, out, _token = sign_up(online)
    for step, payload in (
        ("company", {"name": "Essai inc.", "province": "QC", "timezone": "America/Toronto"}),
        ("needs", {"needs": ["quotes"], "industry": "retail", "staffRange": "2-5"}),
    ):
        assert c.put(f"/api/account/onboarding/{step}", json=payload).status_code == 200
    assert c.get("/api/account/trial").get_json()["trialAvailable"] is True
    r = c.put("/api/account/onboarding/plan", json={"choice": "trial"})
    assert r.status_code == 200 and r.get_json()["step"] == "first_session", r.get_json()
    trial = c.get("/api/account/trial").get_json()
    assert trial["kind"] == "trial" and trial["trial"]["status"] == "trialing" and trial["trialAvailable"] is False
    assert c.get("/api/account/capabilities").get_json()["subscription"]["kind"] == "trial"
    # the step saved again (back in the wizard): the trial runs already, the step is saved, one trial only
    assert c.put("/api/account/onboarding/plan", json={"choice": "trial"}).status_code == 200
    subs = [r for r in rows_of("account_subscriptions", out["company"]["id"]) if r["kind"] == "trial"]
    assert len(subs) == 1
    # the operator sees the trial of the client (Platform > Accounts), and its own account as the platform's
    with database.session_scope() as s:
        s.execute(update(User).where(User.username == "admin").values(platform_role="operator"))
    detail = admin.get(f"/api/platform/accounts/{out['account']['id']}")
    assert detail.status_code == 200, detail.get_json()  # no policy gate for the operator
    tiers = detail.get_json()["tiers"]
    assert detail.get_json()["platform"] is False and [t["kind"] for t in tiers] == ["trial"]
    assert tiers[0]["planCode"] == "BUSINESS" and tiers[0]["endsAt"] and tiers[0]["companyId"] == out["company"]["id"]
    listed = {a["id"]: a for a in admin.get("/api/platform/accounts?size=100").get_json()["items"]}
    assert listed[out["account"]["id"]]["tiers"][0]["kind"] == "trial"
    assert any(a["platform"] for a in listed.values())  # the operator's own account


def test_the_verification_mail_has_no_double_period_after_the_company_name(online, anon):
    assert anon.post("/api/signup", json=body(companyName="Érablière Nord inc.")).status_code == 202
    mail_text = text_of(FakeSMTP.sent[-1])
    assert "Érablière Nord inc." in mail_text and "inc.." not in mail_text


def test_the_existing_companies_never_see_the_wizard(app, admin, monkeypatch):
    assert admin.get("/api/auth/me").get_json().get("onboarding") is None  # single mode: no key at all
    monkeypatch.setenv("ERP_TENANCY", "saas")
    assert admin.get("/api/auth/me").get_json()["onboarding"] is None  # created "done"
    assert admin.get("/api/account/onboarding").get_json()["done"] is True


def test_an_existing_company_can_never_save_a_step(app, admin, monkeypatch):
    """A company made before the sign-up is "done": the demo first session would replace its data, the company step
    would change its settings around the master screens. Single mode: the route is not there (404)."""
    r = admin.put("/api/account/onboarding/first_session", json={"choice": "demo"})
    assert r.status_code == 404
    monkeypatch.setenv("ERP_TENANCY", "saas")
    with database.session_scope() as s:
        cid = s.scalar(select(Company.id).where(Company.account_id == 1).order_by(Company.id))
        before = s.get(Company, cid)
        settings_before = (before.name, before.timezone, before.currency, before.first_session)
    products = rows_of("products", cid)
    r = admin.put("/api/account/onboarding/first_session", json={"choice": "demo"})
    assert r.status_code == 409 and r.get_json() == {"error": "invalid_status", "detail": "done"}
    company = {"name": "Renamed", "province": "BC", "timezone": "America/Vancouver", "currency": "USD"}
    r = admin.put("/api/account/onboarding/company", json=company)
    assert r.status_code == 409 and r.get_json() == {"error": "invalid_status", "detail": "done"}
    assert rows_of("products", cid) == products
    with database.session_scope() as s:
        after = s.get(Company, cid)
        assert (after.name, after.timezone, after.currency, after.first_session) == settings_before
        assert s.get(Account, 1).is_demo is False


def test_an_agent_key_cannot_save_the_onboarding(online):
    from conftest import API_KEY

    c, _out, _token = sign_up(online)
    r = online.test_client().put(
        "/api/account/onboarding/first_session", json={"choice": "demo"}, headers={"X-API-Key": API_KEY}
    )
    assert r.status_code in (401, 403)
