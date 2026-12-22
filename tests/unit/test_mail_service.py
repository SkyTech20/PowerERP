"""Unit tests of powererp/core/mail.py that need no database: templates, the platform sender form, the daily cap on a
memory log, the SES request (SigV4), the after-commit queue of a request."""

import io
import json
import urllib.error
from datetime import UTC, datetime
from email.message import EmailMessage

import pytest
from flask import Flask, abort

from powererp.core import mail
from powererp.core.errors import AppError

NOW = datetime(2026, 12, 22, 15, 30, tzinfo=UTC)


class MemoryLog:
    def __init__(self):
        self.rows = []

    def add(self, row):
        self.rows.append(row)

    def count_platform(self, company_id, since):
        return sum(
            1
            for r in self.rows
            if r["company_id"] == company_id
            and r["sender"] == "platform"
            and r["status"] == "sent"
            and r["at"] >= since
        )

    def purge(self, before):
        kept = [r for r in self.rows if r["at"] >= before]
        gone = len(self.rows) - len(kept)
        self.rows = kept
        return gone


class Sink:
    def __init__(self):
        self.sent = []

    def send(self, msg):
        self.sent.append(msg)


def make_service(settings=None, companies=None, monkeypatch=None, log=None):
    values = {
        mail.PLATFORM_KEY: mail.PlatformMail(
            provider="smtp", host="h.test", port=25, from_address="no-reply@x.test"
        ).to_json(),
        **(settings or {}),
    }
    svc = mail.MailService(
        lambda key, default=None: values.get(key, default),
        log or MemoryLog(),
        companies=lambda cid: (companies or {}).get(cid),
        now=lambda: NOW,
    )
    return svc


@pytest.fixture(autouse=True)
def _no_folder(monkeypatch):
    monkeypatch.delenv("ERP_MAIL_FILE_DIR", raising=False)
    monkeypatch.delenv("ERP_TENANCY", raising=False)


# ---------------------------------------------------------------- templates
def test_every_template_exists_in_french_and_english():
    names = mail.template_names()
    assert names["fr"] == names["en"] and {"invite", "reset", "signup_verify", "mail_test"} <= names["fr"]
    for lang in ("fr", "en"):
        for name in names[lang]:
            subject, body = mail.render(name, lang, {})
            assert subject and body.strip() and "\n" not in subject, (lang, name)


def test_render_fills_the_values_and_falls_back_to_french():
    subject, body = mail.render("reset", "en", {"name": "Rita", "hours": 24, "link": "https://x.test/#reset=abc"})
    assert subject == "Reset your PowerERP password"
    assert "Hello Rita," in body and "https://x.test/#reset=abc" in body and "24 hours" in body
    assert mail.render("reset", "de", {})[0] == "Réinitialisation de votre mot de passe PowerERP"


# ---------------------------------------------------------------- the platform sender form
def test_the_platform_form_rules(monkeypatch):
    empty = mail.PlatformMail()
    ok = {"provider": "smtp", "host": "smtp.example.test", "port": 587, "fromAddress": "a@x.test"}
    assert mail.platform_from_payload(ok, empty).configured
    for change, code, field in (
        ({"provider": "pigeon"}, "invalid_choice", "mail.provider"),
        ({"host": ""}, "required", "mail.host"),
        ({"host": "bad host/x"}, "invalid_value", "mail.host"),
        ({"port": "x"}, "invalid_value", "mail.port"),
        ({"port": 70000}, "invalid_value", "mail.port"),
        ({"port": ""}, "required", "mail.port"),
        ({"security": "none"}, "invalid_choice", "mail.security"),
        ({"fromAddress": ""}, "required", "mail.fromAddress"),
        ({"fromAddress": "nope"}, "invalid_value", "mail.fromAddress"),
        ({"provider": "ses", "region": "ca-central-1"}, "required", "mail.accessKeyId"),
        ({"provider": "ses", "region": "x.evil.example/", "accessKeyId": "AKIA"}, "invalid_value", "mail.region"),
    ):
        with pytest.raises(AppError) as e:
            mail.platform_from_payload({**ok, **change}, empty)
        assert (e.value.code, e.value.field) == (code, field), change
    with pytest.raises(AppError) as e:  # SES needs its secret
        mail.platform_from_payload({**ok, "provider": "ses", "accessKeyId": "AKIA"}, empty)
    assert (e.value.code, e.value.field) == ("required", "mail.secretAccessKey")
    off = mail.platform_from_payload({"provider": ""}, empty)
    assert not off.configured and off.view()["provider"] == ""
    assert "secret" not in json.dumps(off.view()).lower().replace("hassecret", "")


def test_cap_values(monkeypatch):
    get = {mail.CAP_KEY: "x"}.get
    assert mail.platform_view(lambda k, d=None: get(k, d))["mailDailyCap"] == mail.DEFAULT_CAP
    for bad in ("x", -1, True):
        with pytest.raises(AppError) as e:
            mail.save_platform(lambda k, d=None: d, lambda k, v: None, None, cap=bad)
        assert (e.value.code, e.value.field) == ("invalid_value", "mailDailyCap")


# ---------------------------------------------------------------- the cap on a memory log
def test_the_daily_cap_counts_the_sent_business_mails_of_the_utc_day():
    company = mail.CompanyMail(5, "Érablière Nord inc.", from_address="info@erabliere.example")
    log = MemoryLog()
    svc = make_service({mail.CAP_KEY: "2"}, {5: company}, log=log)
    sink = Sink()
    for _ in range(2):
        out = svc.prepare("invoice", "c@example.com", "mail_test", "fr", company_id=5)
        svc.deliver(mail.Outgoing(**{**out.__dict__, "transport": sink}))
    log.rows.append({**log.rows[0], "status": "failed"})  # a failed mail does not count
    with pytest.raises(AppError) as e:
        svc.prepare("invoice", "c@example.com", "mail_test", company_id=5)
    assert (e.value.code, e.value.status, e.value.detail) == ("mail_cap_reached", 429, "2")
    assert svc.prepare("reset", "c@example.com", "reset", company_id=5).sender == "platform"  # account mail
    assert all("c@example.com" not in json.dumps(r, default=str) for r in log.rows)
    assert len(sink.sent) == 2


def test_recipients_are_checked():
    svc = make_service()
    for bad in ("", "nope", ["a@x.test", "b"], []):
        with pytest.raises(AppError) as e:
            svc.prepare("platform_test", bad, "mail_test")
        assert (e.value.code, e.value.field) == ("invalid_value", "to")
    out = svc.prepare("platform_test", ["a@x.test", "b@x.test"], "mail_test")
    assert out.recipients == 2 and out.message["To"] == "a@x.test, b@x.test"


# ---------------------------------------------------------------- SES (API v2, SigV4)
def test_the_ses_request_is_signed():
    ses = mail.SesTransport("ca-central-1", "AKIDEXAMPLE", "wJalrXUtnFEMI/K7MDENG", now=lambda: NOW)
    msg = EmailMessage()
    msg["To"], msg["From"], msg["Subject"] = "a@x.test", "b@x.test", "Hi"
    msg.set_content("x")
    req = ses.request(msg)
    assert req.full_url == "https://email.ca-central-1.amazonaws.com/v2/email/outbound-emails"
    auth = req.get_header("Authorization")
    assert auth.startswith("AWS4-HMAC-SHA256 Credential=AKIDEXAMPLE/20261222/ca-central-1/ses/aws4_request, ")
    assert "SignedHeaders=content-type;host;x-amz-date, Signature=" in auth
    assert req.get_header("X-amz-date") == "20261222T153000Z"
    assert "wJalrXUtnFEMI" not in auth and "wJalrXUtnFEMI" not in req.data.decode()
    again = mail.sigv4_headers("POST", "h", "/p", b"{}", "ca-central-1", "ses", "K", "S", NOW)
    other = mail.sigv4_headers("POST", "h", "/p", b"{ }", "ca-central-1", "ses", "K", "S", NOW)
    assert again["Authorization"] != other["Authorization"]  # the body is signed
    with pytest.raises(mail.MailFailed):
        mail.SesTransport("x.evil.example/", "K", "S").request(msg)  # the host is built from the region


def test_ses_answers_are_mapped(monkeypatch):
    ses = mail.SesTransport("ca-central-1", "K", "S", now=lambda: NOW)
    msg = EmailMessage()
    msg.set_content("x")
    calls = []

    class Ok:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b"{}"

    def ok(req, timeout):
        calls.append(req)
        return Ok()

    monkeypatch.setattr("urllib.request.urlopen", ok)
    ses.send(msg)
    assert len(calls) == 1

    def refused(req, timeout):
        body = io.BytesIO(b'{"message": "Email address is not verified."}')
        raise urllib.error.HTTPError(req.full_url, 400, "Bad Request", {}, body)

    monkeypatch.setattr("urllib.request.urlopen", refused)
    with pytest.raises(mail.MailFailed) as e:
        ses.send(msg)
    assert (e.value.code, e.value.detail) == ("ses_400", "Email address is not verified.")


# ---------------------------------------------------------------- after the commit of the request
def test_mails_of_a_request_go_after_it_and_only_when_it_succeeds():
    svc = make_service()
    sink = Sink()
    app = Flask("mailtest")
    mail.init_app(app, svc)

    def queue():
        out = svc.prepare("platform_test", "a@x.test", "mail_test")
        svc.send(mail.Outgoing(**{**out.__dict__, "transport": sink}))
        assert sink.sent == []  # not yet: after the response

    @app.route("/ok")
    def ok():
        queue()
        return "ok"

    @app.route("/fails")
    def fails():
        queue()
        abort(409)

    c = app.test_client()
    assert c.get("/fails").status_code == 409 and sink.sent == []
    assert c.get("/ok").status_code == 200 and len(sink.sent) == 1
    svc.send(mail.Outgoing(**{**svc.prepare("platform_test", "a@x.test", "mail_test").__dict__, "transport": sink}))
    assert len(sink.sent) == 2  # outside a request: at once


# ---------------------------------------------------------------- the operator's notice, the company test
def test_a_plan_request_mails_each_operator_in_its_language():
    svc = make_service()
    svc.operators = lambda: [("ops@x.test", "fr"), ("night@x.test", "en"), ("not-an-address", "fr")]
    svc.accounts = lambda account_id: "Érablière Nord"
    queued = []
    svc.defer = queued.append
    details = {"accountId": 12, "planCode": "PROD", "amount": "99.00", "currency": "CAD", "by": "marie"}
    details["interval"] = {"unit": "month", "count": 1}
    assert svc.notify_operator("requested", details) == 2
    fr, en = (q.message for q in queued)
    assert fr["To"] == "ops@x.test" and fr["Subject"] == "Demande de forfait : Érablière Nord (PROD)"
    assert "99.00 CAD / 1 mois" in fr.get_content() and "Demandé par : marie" in fr.get_content()
    assert en["Subject"] == "Plan request: Érablière Nord (PROD)" and "99.00 CAD / 1 month(s)" in en.get_content()
    assert {q.kind for q in queued} == {"plan_requested"} and {q.account_id for q in queued} == {12}
    assert svc.notify_operator("other", details) == 0


def test_the_operators_notice_never_fails_the_request():
    svc = make_service({mail.PLATFORM_KEY: ""})  # no platform sender
    svc.operators = lambda: [("ops@x.test", "fr")]
    svc.accounts = lambda account_id: "A"
    assert svc.notify_operator("requested", {"accountId": 1, "planCode": "P"}) == 0
    svc = make_service()
    svc.operators = lambda: []
    assert svc.notify_operator("requested", {"accountId": 1, "planCode": "P"}) == 0


def test_a_company_test_goes_through_its_own_server_only(monkeypatch):
    own = mail.CompanyMail(5, "Nord", use_own=True, host="smtp.nord.test", from_address="info@nord.test")
    platform_only = mail.CompanyMail(6, "Sud", from_address="info@sud.test")
    svc = make_service(companies={5: own, 6: platform_only})
    sent = []
    monkeypatch.setattr(mail.SmtpTransport, "send", lambda self, msg: sent.append((self.host, self.port, msg)))
    assert svc.send_test("a@x.test", "en", company_id=5) == {"ok": True}
    [(host, port, msg)] = sent
    assert (host, port, msg["From"].addresses[0].addr_spec) == ("smtp.nord.test", 587, "info@nord.test")
    for cid in (6, 7):  # no own server, or no such company: never the platform sender
        with pytest.raises(AppError) as e:
            svc.send_test("a@x.test", company_id=cid)
        assert (e.value.code, e.value.status) == ("mail_not_configured", 503)
    assert len(sent) == 1


def test_the_platform_sender_reads_the_field_names_of_the_platform_settings():
    """core/platform_settings.py writes secret_access_key_enc: the sender reads that name (and the first draft's)."""
    stored = {"provider": "ses", "region": "ca-central-1", "access_key_id": "AKIA", "from_address": "a@x.test"}
    assert mail.PlatformMail.from_json({**stored, "secret_access_key_enc": "tok", "port": None}).configured
    assert mail.PlatformMail.from_json({**stored, "secret_enc": "tok"}).secret_access_key_enc == "tok"
    assert not mail.PlatformMail.from_json(stored).configured
    from powererp.core import platform_settings

    written = set(platform_settings.MAIL_FIELDS) | set(platform_settings.MAIL_SECRETS.values())
    assert written == set(mail.PlatformMail.__dataclass_fields__)
