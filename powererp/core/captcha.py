"""Cloudflare Turnstile, the captcha of the public pages (docs/decisions/0038 section 4): the sign-up, its resend and
the password-reset request.

The page shows the widget when the operator set a site key (Platform > Settings, `turnstile_site_key`, given to the
page by GET /api/public/config); the server checks the token with ERP_TURNSTILE_SECRET (Cloudflare `siteverify`, 5 s
timeout). Skipped when either is missing (development, tests). Answers:
  422 captcha_failed        no token, or Cloudflare refused it
  503 captcha_unavailable   Cloudflare did not answer (fail closed: nothing is written)

    captcha = Turnstile(platform_settings.turnstile_site_key)
    captcha.check(token, ip)      # raises AppError, or returns when the token is good (or no captcha is set)

No Flask: the HTTP call is given (post), so the unit tests answer for Cloudflare.
"""

from __future__ import annotations

import json
import logging
import os
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from typing import Any

from .errors import AppError

logger = logging.getLogger(__name__)

VERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
TIMEOUT = 5  # seconds
SECRET_ENV = "ERP_TURNSTILE_SECRET"

Post = Callable[[str, dict[str, str], float], Any]  # (url, form fields, timeout) -> the JSON answer (a dict)


def secret() -> str:
    """ERP_TURNSTILE_SECRET ("" when not set)."""
    return os.environ.get(SECRET_ENV, "").strip()


def _post(url: str, fields: dict[str, str], timeout: float) -> Any:
    data = urllib.parse.urlencode(fields).encode()
    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("Content-Type", "application/x-www-form-urlencoded")
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (a fixed https URL)
        return json.loads(resp.read().decode("utf-8") or "{}")


class Turnstile:
    """The check of a Turnstile token. site_key(): the site key of the platform settings ("" = no captcha);
    secret_of(): the secret (ERP_TURNSTILE_SECRET); post: the HTTP call (tests)."""

    def __init__(
        self,
        site_key: Callable[[], str],
        secret_of: Callable[[], str] = secret,
        post: Post = _post,
        url: str = VERIFY_URL,
    ) -> None:
        self.site_key = site_key
        self.secret_of = secret_of
        self.post = post
        self.url = url

    def configured(self) -> bool:
        """Both the site key and the secret are set: the pages show the widget and the server checks it."""
        return bool(self.site_key()) and bool(self.secret_of())

    def check(self, token: str | None, ip: str = "") -> None:
        """Returns when the token is good or no captcha is configured; 422 captcha_failed / 503 captcha_unavailable."""
        if not self.configured():
            return
        if not token:
            raise AppError("captcha_failed", "captcha")
        fields = {"secret": self.secret_of(), "response": str(token)[:2048]}
        if ip:
            fields["remoteip"] = ip
        try:
            answer = self.post(self.url, fields, TIMEOUT)
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
            logger.warning("PowerERP captcha: Turnstile did not answer (%s)", type(e).__name__)
            raise AppError("captcha_unavailable", status=503) from None
        if not isinstance(answer, dict) or answer.get("success") is not True:
            raise AppError("captcha_failed", "captcha")


__all__ = ["SECRET_ENV", "TIMEOUT", "VERIFY_URL", "Turnstile", "secret"]
