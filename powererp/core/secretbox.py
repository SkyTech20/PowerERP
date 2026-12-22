"""Secrets kept in the database (mail passwords, the platform's SES key), encrypted with ERP_SECRETS_KEY (Fernet,
docs/decisions/0038 section 3). The key is never in the database: losing it makes the stored secrets unreadable (they
are entered again). A secret is never returned by the API (only "has a secret") and never logged. The one Fernet
helper of the ERP: the platform settings, the mail sender and the companies' mail settings all use it.

ERP_SECRETS_KEY is a Fernet key (32 bytes, url-safe base64: `Fernet.generate_key()`); any other value is turned into
one with SHA-256, so a long random string works too (the same derivation the stored secrets were written with).

    token = secretbox.encrypt("p@ss")      # SecretsUnavailable without ERP_SECRETS_KEY or the cryptography package
    secretbox.decrypt(token)               # "p@ss"; SecretsUnavailable when it cannot be read with this key
    secretbox.read(token)                  # "p@ss", or "" (logged) when it cannot be read: the senders
"""

from __future__ import annotations

import base64
import hashlib
import logging
import os
from typing import Any

logger = logging.getLogger(__name__)


class SecretsUnavailable(RuntimeError):
    """ERP_SECRETS_KEY is not set, the cryptography package is missing, or a stored secret was written with another
    key."""


def _fernet() -> Any:
    key = os.environ.get("ERP_SECRETS_KEY", "").strip()
    if not key:
        raise SecretsUnavailable("ERP_SECRETS_KEY is not set")
    try:
        from cryptography.fernet import Fernet
    except ImportError as exc:  # pragma: no cover - depends on the installed packages
        raise SecretsUnavailable("the cryptography package is not installed") from exc
    try:
        return Fernet(key.encode())
    except (ValueError, TypeError):  # not a Fernet key: derived from it
        return Fernet(base64.urlsafe_b64encode(hashlib.sha256(key.encode()).digest()))


def available() -> bool:
    """True when a secret can be stored now."""
    try:
        _fernet()
    except SecretsUnavailable:
        return False
    return True


def encrypt(value: str) -> str:
    return str(_fernet().encrypt(value.encode()).decode())


def decrypt(token: str) -> str:
    fernet = _fernet()
    try:
        return str(fernet.decrypt(token.encode()).decode())
    except Exception as exc:  # InvalidToken: another key
        raise SecretsUnavailable("the secret was stored with another ERP_SECRETS_KEY") from exc


def read(token: str) -> str:
    """The secret in clear for a sender: "" when there is none or it cannot be read (key missing or changed: logged,
    never the value; the password is entered again)."""
    if not token:
        return ""
    try:
        return decrypt(token)
    except SecretsUnavailable as exc:
        logger.warning("PowerERP: a stored secret cannot be read (%s)", exc)
        return ""
