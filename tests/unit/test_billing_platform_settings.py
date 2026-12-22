"""Unit tests of Platform > Settings (powererp/modules/billing PlatformSettingsService), the one path that checks and
writes the platform settings and the platform mail sender (docs/decisions/0038 section 3), on a memory `settings`
table: the form rules of the sender, the numbers (mail cap), the secrets encrypted (503 secrets_unavailable without
ERP_SECRETS_KEY), and what core/mail.py reads back to send."""

import json
from types import SimpleNamespace

import pytest

from powererp.core import mail, platform_settings
from powererp.core.errors import AppError
from powererp.modules.billing.service import PlatformSettingsService

OK = {"provider": "smtp", "host": "smtp.example.test", "port": 587, "security": "starttls", "fromAddress": "a@x.test"}


@pytest.fixture
def table(monkeypatch):
    """The `settings` table in memory, as platform_settings reads and writes it."""
    values: dict[str, str] = {}
    fake = SimpleNamespace(
        get_setting=lambda key, default=None, own_transaction=False: values.get(key, default),
        set_setting=lambda key, value, own_transaction=False: values.__setitem__(key, value),
    )
    monkeypatch.setattr(platform_settings, "settings", fake)
    return values


@pytest.fixture
def service(table):
    return PlatformSettingsService(lambda: False)


def test_the_platform_sender_form_rules(service, table):
    view, _changed = service.save({"mail": OK})
    assert mail.PlatformMail.from_json(table[mail.PLATFORM_KEY]).configured
    assert view["mail"]["host"] == "smtp.example.test"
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
        ({"provider": "ses", "region": "ca-central-1", "accessKeyId": ""}, "required", "mail.accessKeyId"),
        ({"provider": "ses", "region": "x.evil.example/", "accessKeyId": "AKIA"}, "invalid_value", "mail.region"),
        ({"mail": "x"}, "invalid_value", "mail"),
    ):
        body = "x" if "mail" in change else {**OK, **change}
        with pytest.raises(AppError) as e:
            service.save({"mail": body})
        assert (e.value.code, e.value.field) == (code, field), change
    with pytest.raises(AppError) as e:  # SES needs its secret
        service.save({"mail": {**OK, "provider": "ses", "accessKeyId": "AKIA"}})
    assert (e.value.code, e.value.field) == ("required", "mail.secretAccessKey")
    view, _changed = service.save({"mail": {"provider": ""}})  # no sender: the mails answer 503 mail_not_configured
    assert not mail.PlatformMail.from_json(table[mail.PLATFORM_KEY]).configured and view["mail"]["provider"] == ""
    assert "secret" not in json.dumps(view["mail"]).lower().replace("hassecret", "")


def test_the_cap_values(service, table):
    table[mail.CAP_KEY] = "x"  # unreadable: the default
    assert service.get()["mailDailyCap"] == mail.DEFAULT_CAP == platform_settings.mail_daily_cap()
    for bad in ("x", -1, True):
        with pytest.raises(AppError) as e:
            service.save({"mailDailyCap": bad})
        assert (e.value.code, e.value.field) == ("invalid_value", "mailDailyCap")
    view, changed = service.save({"mailDailyCap": 500})
    assert view["mailDailyCap"] == 500 and changed == ["mailDailyCap"] and table[mail.CAP_KEY] == "500"


def test_a_secret_without_the_key_is_refused_and_nothing_is_written(service, table, monkeypatch):
    monkeypatch.delenv("ERP_SECRETS_KEY", raising=False)
    for key, field in (("password", "mail.password"), ("secretAccessKey", "mail.secretAccessKey")):
        with pytest.raises(AppError) as e:
            service.save({"mail": {**OK, key: "s3cret"}})
        assert (e.value.code, e.value.field, e.value.status) == ("secrets_unavailable", field, 503)
    assert mail.PLATFORM_KEY not in table
    service.save({"mail": {**OK, "password": ""}})  # clearing needs no key
    assert json.loads(table[mail.PLATFORM_KEY])["password_enc"] == ""
