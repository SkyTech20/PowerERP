"""The platform settings (docs/decisions/0038 section 3): edited by the operator in Platform > Settings (GET|PUT
/api/platform/settings, powererp/modules/billing), kept in the global `settings` table. Env only for the secrets
(ERP_TURNSTILE_SECRET, ERP_SECRETS_KEY).

Readers for the other parts of the ERP (no Flask, no rule):
    readonly_days()        days a module stays readable after its plan ended (365)
    purge_days()           days without a write subscription before an account is purged (365; the 0038 rule)
    inactive_purge_days()  days without any member login before an account is purged (365; 0040 section 8)
    inactive_purge_notice_days()   the notices before that purge, days ahead ([30, 7])
    billing_grace_days()   days a past_due subscription keeps write access after its period (7)
    policy_notice_days()   notice before a new version of a legal policy takes effect (30)
    turnstile_site_key()   the Turnstile site key of the public pages ("" = no captcha)
    mail_daily_cap()       business mails a day per company through the platform sender (2,000)
    inactive_purge_days()  days without any member login before an account is purged (365, decision 0040 §8)
    inactive_purge_notice_days()  the days before that purge the owner is mailed ([30, 7])
    mail_stored()          the platform sender as stored (secrets encrypted); core/mail.py PlatformMail sends with it

Stored as text: the numbers and the site key one key each ("platform.<name>"); the sender as one JSON document
("platform.mail") whose secrets are encrypted (core/secretbox.py), never returned by the API.
"""

from __future__ import annotations

import json
from typing import Any

from powererp import settings

PREFIX = "platform."
# setting -> default (the numbers of the screen)
NUMBERS: dict[str, int] = {
    "readonly_days": 365,
    "purge_days": 365,
    "billing_grace_days": 7,
    "policy_notice_days": 30,
    "mail_daily_cap": 2000,
    "inactive_purge_days": 365,  # decision 0040 §8: no member login for this long -> the account is purged
}
NOTICE_KEY = PREFIX + "inactive_purge_notice_days"  # a JSON list of days ahead, e.g. [30, 7]
NOTICE_DEFAULT = (30, 7)
MAIL_KEY = PREFIX + "mail"
SITE_KEY = PREFIX + "turnstile_site_key"
MAIL_PROVIDERS = ("ses", "smtp")
MAIL_SECURITY = ("starttls", "ssl")
# the platform sender: field -> default (secrets apart: secret_access_key_enc, password_enc)
MAIL_FIELDS: dict[str, Any] = {
    "provider": "",
    "region": "ca-central-1",
    "access_key_id": "",
    "host": "",
    "port": None,
    "security": "",
    "username": "",
    "from_address": "",
    "from_name": "PowerERP",
}
MAIL_SECRETS = {"secret_access_key": "secret_access_key_enc", "password": "password_enc"}


def number(name: str) -> int:
    """A number of the platform settings (its default when not set or not a number)."""
    raw = settings.get_setting(PREFIX + name)
    try:
        return int(raw) if raw not in (None, "") else NUMBERS[name]
    except (TypeError, ValueError):
        return NUMBERS[name]


def readonly_days() -> int:
    return number("readonly_days")


def purge_days() -> int:
    return number("purge_days")


def billing_grace_days() -> int:
    return number("billing_grace_days")


def policy_notice_days() -> int:
    return number("policy_notice_days")


def mail_daily_cap() -> int:
    return number("mail_daily_cap")


def inactive_purge_days() -> int:
    return number("inactive_purge_days")


def inactive_purge_notice_days() -> list[int]:
    """The days ahead of the inactivity purge the owner gets a notice (largest first, each 1..3650)."""
    raw = settings.get_setting(NOTICE_KEY)
    if not raw:
        return list(NOTICE_DEFAULT)
    try:
        return sorted({int(d) for d in json.loads(raw) if 1 <= int(d) <= 3650}, reverse=True)
    except (TypeError, ValueError):
        return list(NOTICE_DEFAULT)


def save_notice_days(days: list[int]) -> None:
    settings.set_setting(NOTICE_KEY, json.dumps(sorted(set(days), reverse=True)))


def turnstile_site_key() -> str:
    return str(settings.get_setting(SITE_KEY) or "")


def mail_stored() -> dict[str, Any]:
    """The stored platform sender: MAIL_FIELDS plus the encrypted secrets (never sent to a client as is)."""
    raw = settings.get_setting(MAIL_KEY)
    try:
        stored = json.loads(raw) if raw else {}
    except ValueError:
        stored = {}
    out: dict[str, Any] = {k: stored.get(k, v) for k, v in MAIL_FIELDS.items()}
    for enc in MAIL_SECRETS.values():
        out[enc] = str(stored.get(enc) or "")
    return out


def save_number(name: str, value: int) -> None:
    settings.set_setting(PREFIX + name, str(int(value)))


def save_site_key(value: str) -> None:
    settings.set_setting(SITE_KEY, value)


def save_mail(stored: dict[str, Any]) -> None:
    """Write the platform sender (MAIL_FIELDS and the encrypted secrets, as mail_stored() gives them)."""
    keep = {k: stored.get(k, v) for k, v in MAIL_FIELDS.items()}
    keep.update({enc: stored.get(enc, "") for enc in MAIL_SECRETS.values()})
    settings.set_setting(MAIL_KEY, json.dumps(keep, sort_keys=True))
