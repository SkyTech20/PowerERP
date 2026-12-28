"""Companies API and mail settings (docs/decisions/0038 section 7): the companies of the account, the limit
max_companies of the plans (SaaS only), the company's own mail server (passwords never returned)."""

from decimal import Decimal

import pytest
from sqlalchemy import select

from powererp import database
from powererp.container import container_of
from powererp.core.errors import AppError
from powererp.models import AccountSubscription, Branch, Company, CompanyMailSettings, MailLog, Plan, PlanPrice

NEW = {
    "code": "HOLD",
    "name": "Gestion Nord inc.",
    "legalName": "Gestion Nord inc.",
    "bn": "123 456 789",
    "gstNumber": "123456789 RT 0001",
    "qstNumber": "1234567890TQ0001",
    "neq": "1234567890",
    "province": "QC",
    "currency": "CAD",
    "timezone": "America/Toronto",
    "active": True,
}


PLANS = iter(range(1, 10_000))


def subscribe(limits, modules=("master",)):
    """An active subscription of the account with these plan limits and modules (the plans are the operator's: by
    hand here)."""
    with database.session_scope() as s:
        plan = Plan(code=f"T4-{next(PLANS)}", name_en="Plan", name_fr="Forfait")
        s.add(plan)
        s.flush()
        price = PlanPrice(plan_id=plan.id, interval_unit="month", amount=Decimal("10"))
        s.add(price)
        s.flush()
        s.add(
            AccountSubscription(
                account_id=s.execute(select(Company.account_id).order_by(Company.id).limit(1)).scalar_one(),
                plan_id=plan.id,
                plan_price_id=price.id,
                plan_code=plan.code,
                plan_name_en="Plan",
                plan_name_fr="Forfait",
                modules=list(modules),
                limits=limits,
                interval_unit="month",
                interval_count=1,
                amount=Decimal("10"),
            )
        )


@pytest.fixture
def saas(monkeypatch):
    """SaaS mode with a base plan that opens `master` (the module gate, decision 0038 §5) and sets no limit."""
    subscribe({})
    monkeypatch.setenv("ERP_TENANCY", "saas")


def test_the_list_gives_the_companies_of_the_account(admin):
    r = admin.get("/api/companies")
    assert r.status_code == 200
    [main] = r.get_json()
    assert set(main) == {"id", "iVersion", *NEW}
    assert main["active"] is True and main["currency"] == "CAD"
    assert admin.get(f"/api/companies/{main['id']}").get_json() == main


def test_a_new_company_comes_with_its_main_branch(admin):
    r = admin.post("/api/companies", json=NEW)
    assert r.status_code == 201, r.get_json()
    co = r.get_json()
    # the legal numbers are kept without their spaces
    assert (co["code"], co["bn"], co["gstNumber"], co["timezone"]) == (
        "HOLD",
        "123456789",
        "123456789RT0001",
        NEW["timezone"],
    )
    branches = admin.get(f"/api/branches?companyId={co['id']}").get_json()
    assert branches["total"] == 1
    [b] = branches["items"]
    assert (b["code"], b["isMain"], b["active"], b["companyId"]) == ("HOLD", True, True, co["id"])
    assert len(admin.get("/api/companies").get_json()) == 2


@pytest.mark.parametrize(
    "change, error",
    [
        ({"code": ""}, ("required", "code")),
        ({"code": "a b"}, ("invalid_value", "code")),
        ({"name": ""}, ("required", "name")),
        ({"bn": "12345"}, ("invalid_value", "bn")),
        ({"gstNumber": "123456789TQ0001"}, ("invalid_value", "gstNumber")),
        ({"qstNumber": "123456789RT0001"}, ("invalid_value", "qstNumber")),
        ({"neq": "12"}, ("invalid_value", "neq")),
        ({"province": "XX"}, ("invalid_choice", "province")),
        ({"currency": "USD"}, ("invalid_choice", "currency")),
        ({"timezone": "Europe/Paris"}, ("invalid_choice", "timezone")),
    ],
)
def test_a_company_is_checked(admin, change, error):
    r = admin.post("/api/companies", json={**NEW, **change})
    assert r.status_code == 422 and (r.get_json()["error"], r.get_json()["field"]) == error


def test_the_code_is_unique_in_the_account_ignoring_case(admin):
    main = admin.get("/api/companies").get_json()[0]
    r = admin.post("/api/companies", json={**NEW, "code": main["code"].lower()})
    assert r.status_code == 409 and r.get_json() == {"error": "duplicate", "field": "code"}
    other = admin.post("/api/companies", json=NEW).get_json()
    r = admin.put(f"/api/companies/{other['id']}", json={"code": main["code"]})
    assert r.status_code == 409 and r.get_json()["field"] == "code"


def test_an_edit_keeps_what_is_not_sent(admin):
    co = admin.post("/api/companies", json=NEW).get_json()
    r = admin.put(f"/api/companies/{co['id']}", json={"name": "Gestion Sud inc.", "timezone": ""})
    assert r.status_code == 200, r.get_json()
    assert r.get_json() == {**co, "name": "Gestion Sud inc.", "timezone": None, "iVersion": co["iVersion"] + 1}


def test_the_last_active_company_stays_active(admin):
    [main] = admin.get("/api/companies").get_json()
    r = admin.put(f"/api/companies/{main['id']}", json={"active": False})
    assert r.status_code == 409
    assert r.get_json() == {"error": "in_use", "field": "active", "detail": "last_company"}
    assert admin.get("/api/companies").status_code == 200  # nobody locked out
    # with a second active company, one of them may be turned off (and the other then stays on)
    other = admin.post("/api/companies", json=NEW).get_json()
    assert admin.put(f"/api/companies/{other['id']}", json={"active": False}).status_code == 200
    assert admin.put(f"/api/companies/{main['id']}", json={"active": False}).status_code == 409
    assert admin.put(f"/api/companies/{other['id']}", json={"active": True}).status_code == 200
    assert admin.put(f"/api/companies/{main['id']}", json={"active": False}).status_code == 200


def test_an_unknown_company_is_not_found(admin):
    assert admin.get("/api/companies/999999").status_code == 404
    assert admin.put("/api/companies/999999", json={"name": "x"}).status_code == 404
    assert admin.get("/api/companies/999999/mail").status_code == 404


def test_single_tenancy_has_no_limit(admin):
    for code in ("A1", "A2", "A3"):
        assert admin.post("/api/companies", json={**NEW, "code": code}).status_code == 201


def test_saas_refuses_a_company_over_the_plans_limit(admin, saas):
    r = admin.post("/api/companies", json=NEW)
    assert r.status_code == 409
    assert r.get_json() == {"error": "limit_reached", "field": "max_companies", "detail": {"limit": 1, "used": 1}}
    # an inactive company does not count; reactivating it is creating it
    off = admin.post("/api/companies", json={**NEW, "active": False})
    assert off.status_code == 201, off.get_json()
    r = admin.put(f"/api/companies/{off.get_json()['id']}", json={"active": True})
    assert r.status_code == 409 and r.get_json()["field"] == "max_companies"
    # a plan with 2 companies: a second one goes through
    subscribe({"max_companies": 2})
    assert admin.put(f"/api/companies/{off.get_json()['id']}", json={"active": True}).status_code == 200
    assert admin.post("/api/companies", json={**NEW, "code": "THIRD"}).status_code == 409


def test_saas_limits_add_up_and_minus_one_is_unlimited(admin, saas):
    subscribe({"max_companies": 1})
    subscribe({"max_companies": 1})
    assert admin.post("/api/companies", json=NEW).status_code == 201
    assert admin.post("/api/companies", json={**NEW, "code": "C3"}).status_code == 409
    subscribe({"max_companies": -1})
    assert admin.post("/api/companies", json={**NEW, "code": "C3"}).status_code == 201


# ------------------------------------------------------------------ mail settings


class FakeCipher:
    def encrypt(self, value):
        return "enc:" + value[::-1]

    def decrypt(self, value):
        return value[4:][::-1]


@pytest.fixture
def mail(app, monkeypatch):
    """The mail settings service, with a stand-in of the cipher of powererp/core/secretbox.py (ERP_SECRETS_KEY)."""
    service = container_of(app).get("mail_settings")
    monkeypatch.setattr(service, "cipher", lambda: FakeCipher())
    return service


def _main(admin):
    return next(c["id"] for c in admin.get("/api/companies").get_json() if c["code"] == "MAIN")


def _stored(cid):
    with database.session_scope() as s:
        return s.execute(select(CompanyMailSettings).where(CompanyMailSettings.company_id == cid)).scalar_one()


def test_the_mail_settings_start_empty(admin):
    r = admin.get(f"/api/companies/{_main(admin)}/mail")
    assert r.status_code == 200
    assert r.get_json() == {
        "useOwn": False,
        "smtpHost": "",
        "smtpPort": None,
        "smtpSecurity": "starttls",
        "smtpUsername": "",
        "fromAddress": "",
        "fromName": "",
        "imapHost": "",
        "imapPort": None,
        "imapSecurity": "ssl",
        "imapUsername": "",
        "hasSmtpPassword": False,
        "hasImapPassword": False,
        "iVersion": 0,
    }


def test_the_passwords_are_kept_encrypted_and_never_returned(admin, mail, monkeypatch):
    monkeypatch.setenv("ERP_MAIL_ALLOW_PRIVATE", "1")  # a stub server, its name does not resolve (0051)
    cid = _main(admin)
    body = {
        "useOwn": True,
        "smtpHost": "smtp.example.com",
        "smtpPort": "587",
        "smtpSecurity": "starttls",
        "smtpUsername": "factures@example.com",
        "smtpPassword": "s3cret-pw",
        "fromAddress": "factures@example.com",
        "fromName": "Nord",
    }
    r = admin.put(f"/api/companies/{cid}/mail", json=body)
    assert r.status_code == 200, r.get_json()
    out = r.get_json()
    assert out["hasSmtpPassword"] is True and out["hasImapPassword"] is False and out["smtpPort"] == 587
    assert "s3cret-pw" not in r.get_data(as_text=True) and "smtpPassword" not in out
    row = _stored(cid)
    assert row.smtp_password_enc == "enc:" + "s3cret-pw"[::-1] and row.updated_by == "admin"
    # not sent: kept; "": cleared
    assert admin.put(f"/api/companies/{cid}/mail", json={"fromName": "Nord inc."}).get_json()["hasSmtpPassword"]
    assert _stored(cid).smtp_password_enc == "enc:" + "s3cret-pw"[::-1]
    r = admin.put(f"/api/companies/{cid}/mail", json={"smtpPassword": ""})
    assert r.get_json()["hasSmtpPassword"] is False and r.get_json()["fromName"] == "Nord inc."


def test_a_password_without_a_secrets_key_is_refused(admin, app, monkeypatch):
    monkeypatch.setattr(container_of(app).get("mail_settings"), "cipher", lambda: None)
    r = admin.put(f"/api/companies/{_main(admin)}/mail", json={"smtpPassword": "x"})
    assert r.status_code == 503 and r.get_json() == {"error": "secrets_unavailable", "field": "smtpPassword"}


@pytest.mark.parametrize(
    "body, error",
    [
        ({"useOwn": True, "smtpHost": ""}, ("required", "smtpHost")),
        ({"smtpPort": "70000"}, ("invalid_value", "smtpPort")),
        ({"imapPort": "abc"}, ("invalid_value", "imapPort")),
        ({"smtpSecurity": "tls"}, ("invalid_choice", "smtpSecurity")),
        ({"imapSecurity": "none"}, ("invalid_choice", "imapSecurity")),
        ({"fromAddress": "not-an-address"}, ("invalid_value", "fromAddress")),
    ],
)
def test_the_mail_settings_are_checked(admin, body, error):
    r = admin.put(f"/api/companies/{_main(admin)}/mail", json=body)
    assert r.status_code == 422 and (r.get_json()["error"], r.get_json()["field"]) == error


def test_the_test_mail_goes_through_the_company_server(admin, mail, monkeypatch):
    monkeypatch.setenv("ERP_MAIL_ALLOW_PRIVATE", "1")  # a stub server, its name does not resolve (0051)
    cid = _main(admin)
    assert admin.post(f"/api/companies/{cid}/mail/test", json={"to": "a@example.com"}).status_code == 503
    body = {"useOwn": True, "smtpHost": "smtp.example.com", "smtpUsername": "u", "smtpPassword": "pw-123"}
    assert admin.put(f"/api/companies/{cid}/mail", json=body).status_code == 200
    r = admin.post(f"/api/companies/{cid}/mail/test", json={"to": "a@example.com"})
    assert (r.status_code, r.get_json()) == (422, {"error": "required", "field": "fromAddress"})
    assert admin.put(f"/api/companies/{cid}/mail", json={"fromAddress": "ventes@client.example"}).status_code == 200
    sent = []
    monkeypatch.setattr(mail, "send_test", lambda company_id, to, lang: sent.append((company_id, to)) or {"ok": True})
    r = admin.post(f"/api/companies/{cid}/mail/test", json={"to": "a@example.com"})
    assert r.status_code == 200 and r.get_json() == {"ok": True}
    assert sent == [(cid, "a@example.com")]

    def refuse(company_id, to, lang):
        raise AppError("mail_failed", detail="535 5.7.8 Authentication failed")

    monkeypatch.setattr(mail, "send_test", refuse)
    r = admin.post(f"/api/companies/{cid}/mail/test", json={"to": "a@example.com"})
    assert r.status_code == 400 and r.get_json() == {
        "error": "mail_failed",
        "detail": "535 5.7.8 Authentication failed",
    }
    r = admin.post(f"/api/companies/{cid}/mail/test", json={"to": "nobody"})
    assert r.status_code == 422 and r.get_json()["field"] == "to"


def test_the_mail_settings_are_per_company(admin, mail):
    other = admin.post("/api/companies", json=NEW).get_json()["id"]
    main = _main(admin)
    assert admin.put(f"/api/companies/{other}/mail", json={"fromName": "Holding"}).status_code == 200
    assert admin.get(f"/api/companies/{main}/mail").get_json()["fromName"] == ""
    assert admin.get(f"/api/companies/{other}/mail").get_json()["fromName"] == "Holding"
    with database.session_scope() as s:  # the main branch of the new company exists
        assert s.execute(select(Branch.id).where(Branch.company_id == other, Branch.is_main)).scalar() is not None


class FakeSMTP:
    sent: list = []

    def __init__(self, host, port, timeout=None):
        self.host, self.port, self.password = host, port, None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self, context=None):
        pass

    def login(self, user, password):
        self.password = password

    def send_message(self, msg):
        FakeSMTP.sent.append((self.host, self.port, self.password, msg))


def test_the_company_test_mail_is_sent_by_the_mail_service(admin, monkeypatch):
    """The real path: the password encrypted by core/secretbox.py, sent by core/mail.py through the company's server,
    logged in mail_log as a company mail (never through the platform sender)."""
    from cryptography.fernet import Fernet

    monkeypatch.setenv("ERP_MAIL_ALLOW_PRIVATE", "1")  # a stub server, its name does not resolve (0051)
    monkeypatch.setenv("ERP_SECRETS_KEY", Fernet.generate_key().decode())
    monkeypatch.delenv("ERP_MAIL_FILE_DIR", raising=False)
    FakeSMTP.sent = []
    monkeypatch.setattr("smtplib.SMTP", FakeSMTP)
    cid = _main(admin)
    body = {
        "useOwn": True,
        "smtpHost": "smtp.client.example",
        "smtpUsername": "ventes",
        "smtpPassword": "pw-of-the-client",
        "fromAddress": "ventes@client.example",
        "fromName": "Ventes Client",
    }
    assert admin.put(f"/api/companies/{cid}/mail", json=body).status_code == 200
    assert "pw-of-the-client" not in _stored(cid).smtp_password_enc
    r = admin.post(f"/api/companies/{cid}/mail/test?lang=fr", json={"to": "a@example.com"})
    assert (r.status_code, r.get_json()) == (200, {"ok": True})
    [(host, port, password, msg)] = FakeSMTP.sent
    assert (host, port, password) == ("smtp.client.example", 587, "pw-of-the-client")
    assert str(msg["From"]) == "Ventes Client <ventes@client.example>" and msg["To"] == "a@example.com"
    assert msg["Subject"] == "Courriel d'essai de PowerERP"
    with database.session_scope() as s:
        kind, sender = s.execute(select(MailLog.kind, MailLog.sender).order_by(MailLog.id.desc())).first()
    assert (kind, sender) == ("company_test", "company")
