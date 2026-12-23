"""The sign-up of the online service (docs/decisions/0038 sections 4 and 7, 0040 sections 4 and 10).

Open (permissions.OPEN_PATHS: no session, no key):
  GET  /api/public/config      {signup, turnstileSiteKey, langs}
  POST /api/signup             {companyName, province, name, email, password, lang, accepted, locale, marketingConsent,
                               captcha?} -> 202 {"status": "verification_sent"}
  POST /api/signup/resend      {email, captcha?} -> 202 {"status": "verification_sent"}
  POST /api/signup/verify      {token} -> 201 {account, company, branch, user, onboarding} and signed in; a repeated
                               verification of the same link -> 200 with the same rows (QA-25)
  GET  /signup, /signup/verify, /verify, /invite, /reset-password, /legal/terms, /legal/privacy, /signup.html
                               the public pages (static/signup.html; js/signup.js reads the address)

The mailed link is <ERP_PUBLIC_URL>/signup.html#verify=<token> (as the invitation and reset links of the auth module:
the fragment is never sent to a server). Registers the container's "captcha" (core/captcha.py Turnstile), which the
password-reset request of the auth module uses too, and "signup".
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from flask import Blueprint, Flask, jsonify, request, send_from_directory

from powererp.container import Container
from powererp.core import platform_settings
from powererp.core.captcha import Turnstile
from powererp.core.http import json_payload
from powererp.modules.auth import public_page, sign_in_after_commit

from .repository import SignupRepository
from .service import SignupService

__all__ = ["PAGES", "SignupRepository", "SignupService", "register"]

logger = logging.getLogger(__name__)
STATIC_DIR = Path(__file__).resolve().parents[3] / "static"
# the public pages: static/signup.html, which reads its address (permissions.OPEN_PATHS lists them)
PAGES = (
    "/signup",
    "/signup/verify",
    "/verify",
    "/invite",
    "/reset-password",
    "/legal/terms",
    "/legal/privacy",
    "/signup.html",
)
# the tax codes of a new company: the Canadian codes of the demo seed without its registration numbers and accounts
TAX_BLANKS = {"cRegistrationNo": "", "cGLCollected": "", "cGLRecoverable": ""}
# the tables a new company gets from starter() below: the onboarding still sees the company as empty (decision 0044)
STARTER_KEYS = ("inv_tax_codes", "inv_tax_groups", "company_profile")
# what stays the company's own when the onboarding loads the demo data into it (decision 0044, UI test B-10): the
# header of its documents and its tax registration numbers, never the demo company's
IDENTITY = {
    "company_profile": (
        "cName", "cLegalName", "cAddress1", "cAddress2", "cCity", "cProvince", "cZipCode", "cCountry", "cPhone",
        "cEmail", "cWebsite", "cNEQ", "cLogo", "cCurrency", "cInvoiceNoteFR", "cInvoiceNoteEN",
    ),
    "inv_tax_codes": ("cRegistrationNo",),
}  # fmt: skip


def _client() -> tuple[str, str]:
    from powererp.modules.audit import client_ip

    return client_ip(), request.headers.get("User-Agent", "")[:500]


def _blueprint(signup: SignupService) -> Blueprint:
    bp = Blueprint("signup", __name__)

    def page():
        return send_from_directory(STATIC_DIR, "signup.html")

    for path in PAGES:
        bp.add_url_rule(path, "page", page)

    @bp.route("/api/public/config")
    def public_config():
        return jsonify(signup.public_config())

    @bp.route("/api/signup", methods=["POST"], endpoint="signup")
    def signup_request():
        ip, ua = _client()
        signup.request(json_payload(), ip, ua)
        return jsonify({"status": "verification_sent"}), 202

    @bp.route("/api/signup/resend", methods=["POST"])
    def resend():
        ip, _ua = _client()
        signup.resend(json_payload(), ip)
        return jsonify({"status": "verification_sent"}), 202

    @bp.route("/api/signup/verify", methods=["POST"])
    def verify():
        """The account is created and its owner signed in (after the commit); a repeat answers the same rows, 200,
        and signs nobody in (the browser that verified first already is)."""
        body, created = signup.verify(json_payload().get("token"))
        version, active = body.pop("_session_version"), body.pop("_active")
        if created and active:
            sign_in_after_commit(int(body["user"]["id"]), int(version))
        return jsonify(body), 201 if created else 200

    return bp


def register(app: Flask, c: Container) -> None:
    """After auth (mail, audit), billing and legal (the sign-up reads the policies when it runs)."""
    from powererp.modules.audit import client_ip

    trail = c.get("audit")
    lifecycle = c.get("lifecycle")
    lifecycle.starter(*STARTER_KEYS)
    for key, fields in IDENTITY.items():
        if key in lifecycle.keys():  # company_profile: registered by Sales
            lifecycle.keep_on_demo(key, fields)
    c.register("captcha", Turnstile(platform_settings.turnstile_site_key))

    def optional(name: str) -> Any:
        return c.get(name) if name in c else None

    def security(event: str, username: str, account_id: int | None = None, **details: Any) -> None:
        trail.record(
            "security",
            event,
            username,
            method=request.method,
            path=request.path,
            ip=client_ip(),
            details=details,
            account_id=account_id,
        )

    def starter(company: dict) -> None:
        """The starter data of a new company (inside tenant.use(company)): the standard reference rows (units of
        measure, currencies, payment terms, activity types), the Canadian tax codes and groups (GST, QST, HST), and
        the company profile (the header of the documents)."""
        lifecycle = c.get("lifecycle")
        codes = [{**row, **TAX_BLANKS} for row in lifecycle.seed_rows("inv_tax_codes")]
        lifecycle.load_standard({"inv_tax_codes": codes, "inv_tax_groups": lifecycle.seed_rows("inv_tax_groups")})
        if "company_profile" in c:
            c.get("company_profile").save(
                {
                    "cName": company["name"],
                    "cProvince": company["province"],
                    "cCountry": "CA",
                    "cCurrency": "CAD",
                    "cEmail": company["email"],
                }
            )

    service = c.register(
        "signup",
        SignupService(
            SignupRepository(),
            c.get("mail"),
            public_page,
            optional,
            security,
            trail.count_since,
            starter,
        ),
    )
    app.register_blueprint(_blueprint(service))
    if not app.config.get("ROUTES_ONLY"):
        try:
            service.purge()  # requests older than 7 days (decision 0038 §4)
        except Exception:
            logger.exception("PowerERP: purge of the sign-up requests failed")
        c.get("jobs").add("signup.purge", service.purge, every=24 * 3600)
