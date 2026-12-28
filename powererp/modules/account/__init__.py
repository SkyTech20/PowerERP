"""The account area (docs/decisions/0038 §5, 0040 §8 and §10): the onboarding of a new company, the export of a
company's data and the closing of the account. Open with no plan and while the account is suspended
(permissions.ACCOUNT_ENDPOINTS); no branch needed.

  GET  /api/account/onboarding               the step, the answers, the plan recommendation        (administrator)
  PUT  /api/account/onboarding/<step>        the answers of a step: company, needs, plan, first_session, maestro
                                             (plan {"choice": "trial"}: the owner's Business trial starts at once)
  GET  /api/account/exports                  the exports of the account                            (every user)
  POST /api/account/exports                  {companyId?} -> 202 {id, status: queued}               (administrator)
  GET  /api/account/exports/<id>/file        the zip, once ready (7 days)                          (administrator)
  POST /api/account/close                    {confirm: "<account name>", password} -> 202 {status, purgeOn}  (the
                                             account's owner, a session; docs/decisions/0051)
  POST /api/v1/account/close/cancel          -> {status}: the owner keeps the account, until the purge

Jobs: "account.exports" (every minute: builds the queued exports, removes the expired files) and "account.purge"
(daily: the closing and inactive accounts, the notices). GET /api/auth/me gets "onboarding": the step of the current
company while its wizard is not done, for an administrator in the online service (null otherwise): the screens open
#/onboarding then. It also gets "demoData": whether the current company holds the demo dataset, for the "Demo ERP"
banner (a single-client server: always, as before; the online service: the company whose first session was the demo,
not a customer's own data nor the platform operator's company).
"""

from __future__ import annotations

import logging
from typing import Any

from flask import Blueprint, Flask, jsonify, request, send_file

from powererp import config, database
from powererp.container import Container
from powererp.core import tenant
from powererp.core.http import json_payload
from powererp.core.security import current_username

from .onboarding import OnboardingService
from .recommend import recommend
from .repository import AccountRepository
from .service import ClosureService, ExportService

__all__ = ["AccountRepository", "ClosureService", "ExportService", "OnboardingService", "recommend", "register"]

logger = logging.getLogger(__name__)
EXPORT_EVERY = 60  # seconds
PURGE_EVERY = 24 * 3600


def _user() -> dict[str, Any] | None:
    from powererp.modules.auth import current_user

    return current_user()


def _blueprint(onboarding: OnboardingService, exports: ExportService, closure: ClosureService) -> Blueprint:
    bp = Blueprint("account", __name__)

    @bp.route("/api/account/onboarding")
    def onboarding_state():
        return jsonify(onboarding.state())

    @bp.route("/api/account/onboarding/<step>", methods=["PUT"])
    def onboarding_save(step: str):
        return jsonify(onboarding.save(step, json_payload()))

    @bp.route("/api/account/exports")
    def exports_list():
        return jsonify(exports.list(tenant.account_id()))

    @bp.route("/api/account/exports", methods=["POST"])
    def export_create():
        body = exports.create(tenant.account_id(), tenant.company_id(), json_payload(), current_username())
        return jsonify(body), 202

    @bp.route("/api/account/exports/<int:export_id>/file")
    def export_file(export_id: int):
        path = exports.file(tenant.account_id(), export_id, current_username())
        return send_file(
            path, mimetype="application/zip", as_attachment=True, download_name=f"powererp-{export_id}.zip"
        )

    @bp.route("/api/account/close", methods=["POST"])
    def close():
        return jsonify(closure.close(tenant.account_id(), json_payload(), _user())), 202

    @bp.route("/api/v1/account/close/cancel", methods=["POST"])
    def close_cancel():
        return jsonify(closure.cancel(tenant.account_id(), _user()))

    return bp


def register(app: Flask, c: Container) -> None:
    """After auth (mail, audit, me_parts), system (lifecycle) and signup (its public page)."""
    from powererp.modules.audit import client_ip
    from powererp.modules.auth import public_page

    trail = c.get("audit")
    repo = c.register("account_repository", AccountRepository())

    def security(event: str, username: str, account_id: int | None = None, **details: Any) -> None:
        """A security event: with the request's method, path and address inside a request, "job" outside."""
        try:
            method, path, ip = request.method, request.path, client_ip()
        except RuntimeError:
            method, path, ip = "", "job", ""
        trail.record("security", event, username, method=method, path=path, ip=ip, details=details,
                     account_id=account_id)  # fmt: skip

    def load_demo() -> None:
        """The demo data into the current company, which keeps its own identity; 409 demo_needs_empty_company when
        it already holds business data (decision 0044)."""
        c.get("lifecycle").seed_company()

    def start_trial() -> None:
        """The plan step's "trial": the same service as POST /api/account/trial (the owner only)."""
        from powererp.core import capabilities
        from powererp.modules.auth import current_user

        user = current_user()
        c.get("trials").start(tenant.account_id(), tenant.company_id(), int(user["id"]) if user else None)
        capabilities.forget()  # the company's tier changed in this request

    onboarding = c.register(
        "onboarding",
        OnboardingService(repo, tenant.company_id, load_demo, tenant.forget, config.is_saas, start_trial),
    )
    exports = c.register("account_exports", ExportService(repo, security, database.unit_of_work))
    closure = c.register(
        "account_closure",
        ClosureService(
            repo,
            c.get("mail"),
            public_page,
            security,
            database.unit_of_work,
            owner=lambda account_id: c.get("owners").owner_of(account_id),
            check_password=c.get("auth").confirm_password,
        ),
    )

    def me_onboarding(user: dict[str, Any]) -> dict[str, Any]:
        """GET /api/auth/me: {"onboarding": the step} while the current company's wizard is open (SaaS, admin)."""
        if not config.is_saas():
            return {}
        if not user.get("is_admin"):
            return {"onboarding": None}
        t = tenant.peek()
        row = repo.company(t.company_id) if t is not None else None
        return {"onboarding": OnboardingService.pending_step(row)}

    def me_demo(user: dict[str, Any]) -> dict[str, Any]:
        """GET /api/auth/me: {"demoData": bool}, the "Demo ERP" banner of the screens (decision 0040 §16, wave 6)."""
        if not config.is_saas():
            return {"demoData": True}
        t = tenant.peek()
        row = repo.company(t.company_id) if t is not None else None
        return {"demoData": bool(row is not None and row.get("first_session") == "demo")}

    c.get("me_parts").append(me_onboarding)
    c.get("me_parts").append(me_demo)
    app.register_blueprint(_blueprint(onboarding, exports, closure))
    if not app.config.get("ROUTES_ONLY"):
        jobs = c.get("jobs")
        jobs.add("account.exports", exports.run_queued, every=EXPORT_EVERY)
        jobs.add("account.purge", closure.run_purge, every=PURGE_EVERY)
