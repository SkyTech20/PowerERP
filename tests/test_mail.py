"""Outgoing e-mail on the database (docs/decisions/0038 section 3, task T5): the platform sender from the settings, a
company's own server, the daily cap counted in mail_log, the secrets encrypted with ERP_SECRETS_KEY, nothing
configured -> 503 mail_not_configured, the development folder (ERP_MAIL_FILE_DIR, never in SaaS)."""

from datetime import UTC, datetime, timedelta
from email import message_from_bytes
from email.policy import default as email_policy

import pytest
from sqlalchemy import select, text

from powererp import database, settings
from powererp.container import container_of
from powererp.core import mail
from powererp.core.errors import AppError
from powererp.models import Company, CompanyMailSettings, MailLog, Setting

SECRETS_KEY = "test-secrets-key-0123456789abcdefghijklmnop"


class FakeSMTP:
    sent: list = []
    fail: Exception | None = None

    def __init__(self, host, port, timeout=None):
        self.host = host

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self, context=None):
        pass

    def login(self, user, password):
        self.password = password

    def send_message(self, msg):
        if FakeSMTP.fail is not None:
            raise FakeSMTP.fail
        FakeSMTP.sent.append((self.host, msg))


@pytest.fixture
def smtp(monkeypatch):
    FakeSMTP.sent, FakeSMTP.fail = [], None
    monkeypatch.setattr("smtplib.SMTP", FakeSMTP)
    return FakeSMTP


@pytest.fixture
def service(app):
    return container_of(app).get("mail")


def company_id():
    with database.session_scope() as s:
        return int(s.scalar(select(Company.id).where(Company.code == "MAIN").order_by(Company.id)))


def platform(**kw):
    conf = {"provider": "smtp", "host": "smtp.example.test", "port": 587, "from_address": "no-reply@x.test", **kw}
    settings.set_setting(mail.PLATFORM_KEY, mail.PlatformMail(**conf).to_json())


def log_rows():
    with database.session_scope() as s:
        return [dict(r) for r in s.execute(text("SELECT * FROM mail_log ORDER BY id")).mappings()]


def test_nothing_configured_answers_503(service, monkeypatch):
    monkeypatch.delenv("ERP_MAIL_FILE_DIR", raising=False)
    with pytest.raises(AppError) as e:
        service.prepare("platform_test", "a@example.com", "mail_test")
    assert (e.value.code, e.value.status) == ("mail_not_configured", 503)
    assert log_rows() == []


def test_the_development_folder(service, tmp_path, monkeypatch):
    monkeypatch.delenv("ERP_ENV", raising=False)
    monkeypatch.setenv("ERP_MAIL_FILE_DIR", str(tmp_path))
    assert service.send_test("dev@example.com", "en") == {"ok": True}
    [eml] = list(tmp_path.glob("*.eml"))
    msg = message_from_bytes(eml.read_bytes(), policy=email_policy)
    assert msg["To"] == "dev@example.com" and msg["Subject"] == "PowerERP test e-mail"
    [row] = log_rows()
    assert (row["kind"], row["sender"], row["status"], row["recipients"]) == ("platform_test", "platform", "sent", 1)
    monkeypatch.setenv("ERP_TENANCY", "saas")  # never in the online service
    with pytest.raises(AppError) as e:
        service.send_test("dev@example.com")
    assert e.value.code == "mail_not_configured"


def test_single_mode_uses_the_folder_whatever_erp_env(service, tmp_path, monkeypatch):
    monkeypatch.setenv("ERP_TENANCY", "single")
    monkeypatch.setenv("ERP_MAIL_FILE_DIR", str(tmp_path))
    for env in ("", "production", "development"):
        monkeypatch.setenv("ERP_ENV", env)
        assert mail.file_dir() == tmp_path and service.platform_ready()


def test_saas_in_development_writes_every_mail_to_the_folder(service, tmp_path, monkeypatch):
    """A demo without SMTP (ERP_TENANCY=saas + ERP_ENV=development): no platform sender in the settings, yet the
    mails are prepared (no 503) and written to the folder, account mails and a company's business mails alike."""
    monkeypatch.setenv("ERP_TENANCY", "saas")
    monkeypatch.setenv("ERP_ENV", " Development ")
    monkeypatch.setenv("ERP_MAIL_FILE_DIR", str(tmp_path))
    assert mail.file_dir() == tmp_path and service.platform_ready()
    service.deliver(service.prepare("signup_verify", "new@example.com", "mail_test", "en"))
    service.deliver(service.prepare("company_notice", "c@example.com", "mail_test", "fr", company_id=company_id()))
    emls = sorted(tmp_path.glob("*.eml"))
    assert len(emls) == 2
    to = {message_from_bytes(e.read_bytes(), policy=email_policy)["To"] for e in emls}
    assert to == {"new@example.com", "c@example.com"}
    assert [r["status"] for r in log_rows()] == ["sent", "sent"]


@pytest.mark.parametrize("env", [None, "", "production", "dev"])
def test_saas_without_development_ignores_the_folder(service, tmp_path, monkeypatch, env):
    monkeypatch.setenv("ERP_TENANCY", "saas")
    monkeypatch.setenv("ERP_MAIL_FILE_DIR", str(tmp_path))
    if env is None:
        monkeypatch.delenv("ERP_ENV", raising=False)
    else:
        monkeypatch.setenv("ERP_ENV", env)
    assert mail.file_dir() is None and not service.platform_ready()
    with pytest.raises(AppError) as e:
        service.prepare("signup_verify", "new@example.com", "mail_test")
    assert (e.value.code, e.value.status) == ("mail_not_configured", 503)
    assert list(tmp_path.iterdir()) == []


def test_the_start_up_warning_in_saas(tmp_path, monkeypatch, caplog):
    class App:
        def after_request(self, fn):
            return fn

    monkeypatch.setenv("ERP_TENANCY", "saas")
    monkeypatch.setenv("ERP_MAIL_FILE_DIR", str(tmp_path))
    monkeypatch.delenv("ERP_ENV", raising=False)
    with caplog.at_level("WARNING", logger=mail.logger.name):
        mail.init_app(App(), mail.MailService(lambda key, default=None: default))
    assert "ignored" in caplog.text and "NO MAIL IS SENT" not in caplog.text
    caplog.clear()
    monkeypatch.setenv("ERP_ENV", "development")
    with caplog.at_level("WARNING", logger=mail.logger.name):
        mail.init_app(App(), mail.MailService(lambda key, default=None: default))
    assert "NO MAIL IS SENT" in caplog.text and "never use this in production" in caplog.text


def test_the_platform_smtp_sender(service, smtp, monkeypatch):
    monkeypatch.delenv("ERP_MAIL_FILE_DIR", raising=False)
    platform(from_name="PowerERP Québec")
    service.send_test("ops@example.com", "fr")
    [(host, msg)] = smtp.sent
    assert host == "smtp.example.test" and msg["From"].addresses[0].addr_spec == "no-reply@x.test"
    assert msg["Subject"] == "Courriel d'essai de PowerERP" and "Reply-To" not in msg


def test_a_business_mail_names_the_company_and_is_capped(service, smtp, monkeypatch):
    monkeypatch.delenv("ERP_MAIL_FILE_DIR", raising=False)
    platform()
    cid = company_id()
    with database.session_scope() as s:
        s.add(CompanyMailSettings(company_id=cid, use_own=False, from_address="ventes@client.example"))
    settings.set_setting(mail.CAP_KEY, "2")
    out = service.prepare("invoice", "client@example.com", "mail_test", "fr", company_id=cid, account_id=1)
    assert out.sender == "platform"
    company = service.companies(cid).name
    assert out.message["From"].addresses[0].display_name == f"{company} via PowerERP"
    assert out.message["Reply-To"] == "ventes@client.example"
    service.deliver(out)
    service.deliver(service.prepare("invoice", "client@example.com", "mail_test", company_id=cid))
    with database.session_scope() as s:  # yesterday's mails do not count
        s.add(
            MailLog(
                company_id=cid,
                at=datetime.now(UTC) - timedelta(days=1),
                kind="invoice",
                sender="platform",
                recipients=1,
                status="sent",
            )
        )
    with pytest.raises(AppError) as e:
        service.prepare("invoice", "client@example.com", "mail_test", company_id=cid)
    assert (e.value.code, e.value.status, e.value.detail) == ("mail_cap_reached", 429, "2")
    # the account mails are never capped
    assert service.prepare("invite", "new@example.com", "invite", company_id=cid).sender == "platform"


def test_a_company_with_its_own_server_is_not_capped(service, smtp, monkeypatch):
    monkeypatch.setenv("ERP_MAIL_ALLOW_PRIVATE", "1")  # a stub server, its name does not resolve (0051)
    monkeypatch.delenv("ERP_MAIL_FILE_DIR", raising=False)
    monkeypatch.setenv("ERP_SECRETS_KEY", SECRETS_KEY)
    cid = company_id()
    with database.session_scope() as s:
        s.add(
            CompanyMailSettings(
                company_id=cid,
                use_own=True,
                smtp_host="mail.client.example",
                smtp_port=587,
                smtp_username="ventes",
                smtp_password_enc=mail.encrypt_secret("client-pw"),
                from_address="ventes@client.example",
                from_name="Ventes Client",
            )
        )
    settings.set_setting(mail.CAP_KEY, "0")
    out = service.prepare("invoice", "client@example.com", "mail_test", company_id=cid)
    assert out.sender == "company" and out.transport.password == "client-pw"
    assert service.deliver(out)
    [(host, msg)] = smtp.sent
    assert host == "mail.client.example" and str(msg["From"]) == "Ventes Client <ventes@client.example>"
    assert log_rows()[-1]["sender"] == "company"


def test_a_failure_is_logged_without_the_password(service, smtp, monkeypatch):
    import smtplib

    monkeypatch.delenv("ERP_MAIL_FILE_DIR", raising=False)
    monkeypatch.setenv("ERP_SECRETS_KEY", SECRETS_KEY)
    platform(username="u", password_enc=mail.encrypt_secret("pw-123"))
    smtp.fail = smtplib.SMTPRecipientsRefused({"x@example.com": (550, b"no such user")})
    with pytest.raises(AppError) as e:
        service.send_test("x@example.com")
    assert e.value.code == "mail_failed" and "pw-123" not in str(e.value.detail)
    row = log_rows()[-1]
    assert (row["status"], row["error"]) == ("failed", "smtp_error")


def test_platform_secrets_are_encrypted_and_never_returned(app, monkeypatch):
    """Platform > Settings writes the sender through the one path (billing PlatformSettingsService); core/mail.py
    sends with what it wrote. Without ERP_SECRETS_KEY: 503 secrets_unavailable (field: the secret), nothing written."""
    service = container_of(app).get("platform_settings")
    monkeypatch.delenv("ERP_SECRETS_KEY", raising=False)
    body = {
        "provider": "smtp",
        "host": "smtp.example.test",
        "port": 587,
        "security": "starttls",
        "password": "s3cret-pw",
        "fromAddress": "no-reply@x.test",
    }
    before = settings.get_setting(mail.PLATFORM_KEY)
    with pytest.raises(AppError) as e:
        service.save({"mail": body})
    assert (e.value.code, e.value.field, e.value.status) == ("secrets_unavailable", "mail.password", 503)
    assert settings.get_setting(mail.PLATFORM_KEY) == before
    monkeypatch.setenv("ERP_SECRETS_KEY", SECRETS_KEY)
    view, changed = service.save({"mail": body, "mailDailyCap": 500})
    assert view["mail"]["hasPassword"] is True and "password" not in view["mail"] and view["mailDailyCap"] == 500
    assert "mail.hasPassword" in changed and "s3cret-pw" not in str(changed)
    with database.session_scope() as s:
        stored = s.get(Setting, mail.PLATFORM_KEY).value
    assert "s3cret-pw" not in stored
    assert mail.PlatformMail.from_json(stored).transport().password == "s3cret-pw"
    view, changed = service.save({"mail": {"fromName": "Plateforme"}})  # a secret not sent is kept
    assert view["mail"]["hasPassword"] is True and view["mail"]["fromName"] == "Plateforme"
    assert changed == ["mail.fromName"]
    view, _changed = service.save({"mail": {"password": ""}})  # "" clears it
    assert view["mail"]["hasPassword"] is False
    monkeypatch.setenv("ERP_SECRETS_KEY", "another-key-entirely-0123456789")  # the key changed: unreadable
    assert mail.decrypt_secret(mail.encrypt_secret("x")) == "x"
    monkeypatch.setenv("ERP_SECRETS_KEY", SECRETS_KEY)
    token = mail.encrypt_secret("x")
    monkeypatch.setenv("ERP_SECRETS_KEY", "another-key-entirely-0123456789")
    assert mail.decrypt_secret(token) == ""


def test_the_mail_log_keeps_no_address(app):
    columns = set(MailLog.__table__.c.keys())
    assert columns == {"id", "account_id", "company_id", "at", "kind", "sender", "recipients", "status", "error"}


def test_the_log_is_purged_after_90_days(service):
    with database.session_scope() as s:
        s.add(MailLog(at=datetime.now(UTC) - timedelta(days=91), kind="x", sender="platform", status="sent"))
        s.add(MailLog(at=datetime.now(UTC) - timedelta(days=89), kind="y", sender="platform", status="sent"))
    assert service.purge_log() == 1
    assert [r["kind"] for r in log_rows()] == ["y"]


# ---------------------------------------------------------------- the operator's routes and the mail service (0038 §7)
FERNET_KEY = "x8Hl2c3oQq0w6bJYQyZb0ZK3mS0oF8hJw4hZ8r5n9mA="  # a Fernet key as is (another value is derived: SHA-256)


@pytest.fixture
def operator(admin):
    from test_plans import make_operator

    make_operator()
    return admin


def smtp_settings(**over):
    return {
        "provider": "smtp",
        "host": "smtp.example.test",
        "port": 587,
        "security": "starttls",
        "username": "erp",
        "fromAddress": "no-reply@x.test",
        **over,
    }


def test_the_operators_smtp_sender_is_the_one_the_mails_use(operator, service, smtp, monkeypatch):
    """What /api/platform/settings saves is what core/mail sends with: the host, the sender and the password."""
    monkeypatch.delenv("ERP_MAIL_FILE_DIR", raising=False)
    monkeypatch.setenv("ERP_SECRETS_KEY", FERNET_KEY)
    r = operator.put("/api/platform/settings", json={"mail": smtp_settings(password="pw-of-the-relay")})
    assert r.status_code == 200, r.get_json()
    assert "pw-of-the-relay" not in r.get_data(as_text=True)
    assert service.platform_ready()
    assert service.platform().transport().password == "pw-of-the-relay"
    service.send_test("ops@example.com", "en")
    [(host, msg)] = smtp.sent
    assert host == "smtp.example.test" and msg["From"].addresses[0].addr_spec == "no-reply@x.test"


def test_the_operators_ses_sender_is_the_one_the_mails_use(operator, service, monkeypatch):
    monkeypatch.delenv("ERP_MAIL_FILE_DIR", raising=False)
    monkeypatch.setenv("ERP_SECRETS_KEY", FERNET_KEY)
    ses = {
        "provider": "ses",
        "region": "ca-central-1",
        "accessKeyId": "AKIAEXAMPLE",
        "secretAccessKey": "ses-secret",
        "fromAddress": "no-reply@x.test",
    }
    r = operator.put("/api/platform/settings", json={"mail": ses})
    assert r.status_code == 200 and r.get_json()["mail"]["hasSecret"] is True
    assert service.platform_ready()
    transport = service.platform().transport()
    assert (transport.region, transport.access_key_id, transport.secret_access_key) == (
        "ca-central-1",
        "AKIAEXAMPLE",
        "ses-secret",
    )


def test_the_platform_mail_test_route_sends_through_the_platform_sender(operator, smtp, monkeypatch):
    monkeypatch.delenv("ERP_MAIL_FILE_DIR", raising=False)
    monkeypatch.setenv("ERP_SECRETS_KEY", FERNET_KEY)
    assert operator.put("/api/platform/settings", json={"mail": smtp_settings()}).status_code == 200
    r = operator.post("/api/platform/settings/mail-test", json={"to": "ops@example.com"})
    assert (r.status_code, r.get_json()) == (200, {"ok": True})
    [(host, msg)] = smtp.sent
    assert host == "smtp.example.test" and msg["To"] == "ops@example.com"
    assert log_rows()[-1]["kind"] == "platform_test"
    smtp.fail = __import__("smtplib").SMTPRecipientsRefused({"ops@example.com": (550, b"no such user")})
    r = operator.post("/api/platform/settings/mail-test", json={"to": "ops@example.com"})
    assert (r.status_code, r.get_json()["error"]) == (400, "mail_failed")
    r = operator.post("/api/platform/settings/mail-test", json={"to": "nobody"})
    assert (r.status_code, r.get_json()) == (422, {"error": "invalid_value", "field": "to"})


def test_the_platform_mail_test_route_without_a_sender(operator, monkeypatch):
    monkeypatch.delenv("ERP_MAIL_FILE_DIR", raising=False)
    r = operator.post("/api/platform/settings/mail-test", json={})
    assert (r.status_code, r.get_json()) == (422, {"error": "required", "field": "to"})
    r = operator.post("/api/platform/settings/mail-test", json={"to": "ops@example.com"})
    assert (r.status_code, r.get_json()["error"]) == (503, "mail_not_configured")
    assert log_rows() == []


def test_a_plan_request_mails_the_operator(operator, smtp, monkeypatch):
    from test_plans import new_plan

    monkeypatch.delenv("ERP_MAIL_FILE_DIR", raising=False)
    platform()
    with database.session_scope() as s:
        s.execute(text("UPDATE users SET email = 'ops@example.com', email_verified_at = now() WHERE username='admin'"))
    plan = new_plan(operator, code="PROD", modules=("master", "inv", "prod"))
    r = operator.post("/api/account/plan/request", json={"planCode": "PROD", "priceId": plan["prices"][0]["id"]})
    assert r.status_code == 202, r.get_json()
    assert [msg["To"] for _host, msg in smtp.sent] == ["ops@example.com"]
    [(_host, msg)] = smtp.sent
    assert msg["Subject"].startswith("Plan request: ") and "(PROD)" in msg["Subject"]  # the admin's language: en
    body = msg.get_body(("plain",)).get_content()
    assert "Asked by: admin" in body and plan["prices"][0]["amount"] in body
    assert log_rows()[-1]["kind"] == "plan_requested"


def test_a_plan_request_without_a_sender_is_still_accepted(operator, monkeypatch):
    from test_plans import new_plan

    monkeypatch.delenv("ERP_MAIL_FILE_DIR", raising=False)
    with database.session_scope() as s:
        s.execute(text("UPDATE users SET email = 'ops@example.com' WHERE username='admin'"))
    plan = new_plan(operator, code="PROD", modules=("master", "inv", "prod"))
    r = operator.post("/api/account/plan/request", json={"planCode": "PROD", "priceId": plan["prices"][0]["id"]})
    assert r.status_code == 202, r.get_json()  # the operator sees it in Platform > Accounts
    assert log_rows() == []


def test_secrets_written_by_the_first_mail_helper_stay_readable(monkeypatch):
    """core/secretbox.py derives the same Fernet key from a non-Fernet ERP_SECRETS_KEY as the helper of core/mail.py
    it replaced (SHA-256), so the stored passwords are still read."""
    import base64
    import hashlib

    from cryptography.fernet import Fernet

    from powererp.core import secretbox

    monkeypatch.setenv("ERP_SECRETS_KEY", SECRETS_KEY)
    old = Fernet(base64.urlsafe_b64encode(hashlib.sha256(SECRETS_KEY.encode()).digest())).encrypt(b"pw").decode()
    assert secretbox.decrypt(old) == "pw" and mail.decrypt_secret(old) == "pw"
    monkeypatch.setenv("ERP_SECRETS_KEY", FERNET_KEY)
    assert secretbox.decrypt(Fernet(FERNET_KEY.encode()).encrypt(b"pw").decode()) == "pw"
    assert secretbox.read(old) == ""  # another key: unreadable, never an exception for a sender
    monkeypatch.delenv("ERP_SECRETS_KEY")
    assert not secretbox.available() and mail.decrypt_secret(old) == ""
