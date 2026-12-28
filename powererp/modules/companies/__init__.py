"""Administration > Companies, Branches and Mail (docs/decisions/0038 section 7; module `master`).

  GET  /api/companies                          the companies of the account
  POST /api/companies                          a new company (with its main branch, of its code) -> 201
  GET|PUT /api/companies/<id>                  one company of the account
  GET  /api/branches?companyId=&active=&q=&page=&size=   {total, page, size, items}
  POST /api/branches                           -> 201
  GET|PUT|DELETE /api/branches/<id>            DELETE -> 204
  GET|PUT /api/companies/<id>/mail             the company's own mail server (never a password)
  POST /api/companies/<id>/mail/test {to}      {"ok": true} or 400 mail_failed

The account administrator's screens (static/js/resources/admin.js, screens/companies.js, screens/mail.js). Registered
as "companies", "branches" (also the doc_prefix of the document numbers) and "mail_settings".
"""

from __future__ import annotations

from flask import Blueprint, Flask, jsonify, request

from powererp import config
from powererp.container import Container
from powererp.core import capabilities, entitlements, secretbox, tenant
from powererp.core.http import if_match, json_payload, versioned
from powererp.core.security import current_username
from powererp.core.values import text

from .repository import CompanyRepository
from .service import BranchService, Cipher, CompanyService, LimitReached, MailSettingsService, Row

__all__ = [
    "BranchService",
    "CompanyRepository",
    "CompanyService",
    "LimitReached",
    "MailSettingsService",
    "register",
]


def _lang() -> str | None:
    """The language of the test mail: ?lang=, else the signed-in user's (French when none: core/mail.py)."""
    from powererp.modules.auth import current_user

    asked = text(request.args.get("lang")).lower()
    if asked in ("en", "fr"):
        return asked
    user = current_user()
    return str(user.get("lang")) if user is not None and user.get("lang") else None


def _blueprint(companies: CompanyService, branches: BranchService, mail: MailSettingsService) -> Blueprint:
    bp = Blueprint("companies", __name__)

    @bp.route("/api/companies", methods=["GET", "POST"])
    def companies_collection():
        if request.method == "GET":
            return jsonify(companies.list())
        return versioned(companies.create(json_payload()), 201)

    @bp.route("/api/companies/<int:company_id>", methods=["GET", "PUT"])
    def companies_item(company_id):
        if request.method == "GET":
            return versioned(companies.get(company_id))
        return versioned(companies.update(company_id, json_payload(), if_match()))

    @bp.route("/api/branches", methods=["GET", "POST"])
    def branches_collection():
        if request.method == "GET":
            return jsonify(branches.list(request.args))
        return versioned(branches.create(json_payload()), 201)

    @bp.route("/api/branches/<int:branch_id>", methods=["GET", "PUT", "DELETE"])
    def branches_item(branch_id):
        if request.method == "GET":
            return versioned(branches.get(branch_id))
        if request.method == "DELETE":
            branches.delete(branch_id)
            return "", 204
        return versioned(branches.update(branch_id, json_payload(), if_match()))

    @bp.route("/api/companies/<int:company_id>/mail", methods=["GET", "PUT"])
    def company_mail(company_id):
        if request.method == "GET":
            return versioned(mail.get(company_id))
        return versioned(mail.save(company_id, json_payload(), current_username(), if_match()))

    @bp.route("/api/companies/<int:company_id>/mail/test", methods=["POST"])
    def company_mail_test(company_id):
        return jsonify(mail.test(company_id, json_payload(), _lang()))

    return bp


class _SecretboxCipher:
    """The stored passwords through powererp/core/secretbox.py (Fernet, ERP_SECRETS_KEY)."""

    def encrypt(self, value: str) -> str:
        return secretbox.encrypt(value)

    def decrypt(self, value: str) -> str:
        return secretbox.read(value)


def _cipher() -> Cipher | None:
    """The cipher of the stored passwords; None without ERP_SECRETS_KEY: a password is then refused (503)."""
    return _SecretboxCipher() if secretbox.available() else None


def register(app: Flask, c: Container) -> None:
    """After the references registry (a module may register a "branch" checker), before Purchasing (the numbers)."""
    repo = CompanyRepository()
    limit = entitlements.limit_or_none
    references = c.get("references")

    def added(account_id: int, company_id: int) -> None:
        """A company created or reactivated (SaaS, decision 0040 §4): its Free tier when it has none (the trial
        module, "trials"), then the seats of the users of every company, who count there at once (409
        limit_reached/seats). In the company's own tenant (row-level security)."""
        if not config.is_saas():
            return
        with tenant.use(company_id):
            if "trials" in c:
                c.get("trials").start_free(account_id, company_id)
            capabilities.forget()  # the company's tier may have just started
            capabilities.check_limit(company_id, "seats", adding=0)

    companies = c.register("companies", CompanyService(repo, tenant.account_id, limit, tenant.forget, added))
    branches = c.register(
        "branches",
        BranchService(
            repo,
            tenant.account_id,
            limit,
            tenant.forget,
            tenant.company_id,
            tenant.branch_id,
            in_use=lambda bid: references.is_used("branch", str(bid)),
        ),
    )

    def send_test(company_id: int, to: str, lang: str | None) -> Row:
        """The test through the company's own server: the mail service (core/mail.py, registered by auth)."""
        return dict(c.get("mail").send_test(to, lang, company_id=company_id, account_id=tenant.account_id()))

    mail = c.register("mail_settings", MailSettingsService(repo, tenant.account_id, tenant.use, _cipher, send_test))
    app.register_blueprint(_blueprint(companies, branches, mail))
