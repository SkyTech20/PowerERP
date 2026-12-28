"""Billing module (docs/decisions/0038 section 5 and 7): plans and prices, subscriptions, My plan, the platform
settings, and the expiry job.

Account (any user reads, the account administrator writes):
  GET  /api/account/plan                        subscriptions, modules, read-only, limits, plans offered
  POST /api/account/plan/request                {planCode, priceId} -> 202 (event "requested")
Platform operator (PLATFORM_ENDPOINTS: a session of a platform_role "operator" user):
  GET  /api/platform/modules | /api/platform/limits      the catalogs (core/modules.py)
  GET|POST /api/platform/plans, GET|PUT|DELETE /api/platform/plans/<id>
  GET  /api/platform/accounts, GET /api/platform/accounts/<id>
  POST /api/platform/accounts/<id>/subscriptions          activate a plan (manual, until Stripe)
  POST /api/platform/accounts/<id>/suspend|resume
  POST /api/platform/accounts/<id>/cancel-closing         a closing account goes on (docs/decisions/0051)
  POST /api/platform/subscriptions/<id>/suspend|resume|renew|cancel
  GET|PUT /api/platform/settings, POST /api/platform/settings/mail-test

The expiry job runs at start-up and every hour (SaaS mode, the worker that holds the scheduler: BACKUP_SCHEDULER).
"""

from __future__ import annotations

import logging
import os
import threading
from typing import Any

from flask import Blueprint, Flask, jsonify, request

from powererp import config, database
from powererp.container import Container
from powererp.core import entitlements, tenant
from powererp.core.errors import AppError
from powererp.core.http import json_payload
from powererp.core.security import current_username
from powererp.core.values import text

from .repository import BillingRepository
from .service import (
    LIMIT_CATALOG,
    MODULE_CATALOG,
    AccountService,
    PlanService,
    PlatformSettingsService,
    SubscriptionService,
)

__all__ = ["AccountService", "BillingRepository", "PlanService", "PlatformSettingsService", "SubscriptionService"]

logger = logging.getLogger(__name__)
EXPIRY_EVERY = 3600.0  # seconds


def _account_id() -> int:
    """The account of the caller: the logged-in user's (also with no branch left), else the request's tenant."""
    from powererp.modules.auth import current_user

    user = current_user()
    if user is not None:
        return int(entitlements.user_attr(user, "account_id"))
    return tenant.account_id()


def _lang() -> str:
    from powererp.modules.auth import current_user

    asked = text(request.args.get("lang")).lower()
    if asked in ("en", "fr"):
        return asked
    user = current_user()
    return "en" if user is not None and user.get("lang") == "en" else "fr"


def _int_arg(name: str, default: int) -> int:
    try:
        return int(request.args.get(name, default))
    except ValueError:
        return default


def _blueprint(c: Container) -> Blueprint:
    plans: PlanService = c.get("plans")
    subs: SubscriptionService = c.get("subscriptions")
    accounts: AccountService = c.get("billing_accounts")
    platform: PlatformSettingsService = c.get("platform_settings")
    bp = Blueprint("billing", __name__)

    # ------------------------------------------------------------ the account
    @bp.route("/api/account/plan")
    def account_plan():
        return jsonify(subs.account_plan(_account_id(), _lang()))

    @bp.route("/api/account/plan/request", methods=["POST"])
    def account_plan_request():
        return jsonify(subs.request(_account_id(), json_payload())), 202

    # ------------------------------------------------------------ the operator: catalogs and plans
    @bp.route("/api/platform/modules")
    def platform_modules():
        return jsonify(MODULE_CATALOG)

    @bp.route("/api/platform/limits")
    def platform_limits():
        return jsonify(LIMIT_CATALOG)

    @bp.route("/api/platform/plans", methods=["GET", "POST"])
    def platform_plans():
        if request.method == "GET":
            return jsonify(plans.all())
        return jsonify(plans.create(json_payload())), 201

    @bp.route("/api/platform/plans/<int:plan_id>", methods=["GET", "PUT", "DELETE"])
    def platform_plan(plan_id: int):
        if request.method == "GET":
            return jsonify(plans.get(plan_id))
        if request.method == "DELETE":
            plans.delete(plan_id)
            return "", 204
        return jsonify(plans.update(plan_id, json_payload()))

    # ------------------------------------------------------------ the operator: accounts and subscriptions
    @bp.route("/api/platform/accounts")
    def platform_accounts():
        return jsonify(
            accounts.search(
                text(request.args.get("q")),
                text(request.args.get("status")),
                _int_arg("page", 1),
                _int_arg("size", 25),
            )
        )

    @bp.route("/api/platform/accounts/<int:account_id>")
    def platform_account(account_id: int):
        return jsonify(accounts.get(account_id))

    @bp.route("/api/platform/accounts/<int:account_id>/subscriptions", methods=["POST"])
    def platform_account_subscribe(account_id: int):
        return jsonify(subs.subscribe(account_id, json_payload())), 201

    @bp.route("/api/platform/accounts/<int:account_id>/<any(suspend, resume):action>", methods=["POST"])
    def platform_account_action(account_id: int, action: str):
        return jsonify(accounts.act(account_id, action))

    # under /api/platform/ like its neighbours: the guard of the operator's routes is on that path
    @bp.route("/api/platform/accounts/<int:account_id>/cancel-closing", methods=["POST"])
    def platform_account_cancel_closing(account_id: int):
        c.get("account_closure").cancel_by_operator(account_id, current_username())
        return jsonify(accounts.get(account_id))

    @bp.route("/api/platform/subscriptions/<int:sub_id>/<any(suspend, resume, renew, cancel):action>", methods=["POST"])
    def platform_subscription_action(sub_id: int, action: str):
        return jsonify(subs.act(sub_id, action, json_payload()))

    # ------------------------------------------------------------ the operator: settings
    @bp.route("/api/platform/settings", methods=["GET", "PUT"])
    def platform_settings():
        if request.method == "GET":
            return jsonify(platform.get())
        body, changed = platform.save(json_payload())
        if changed:
            c.get("audit").record(
                "change",
                "platform_settings",
                current_username(),
                method=request.method,
                path=request.path,
                details={"changed": changed},
                own_transaction=False,
            )
        return jsonify(body)

    @bp.route("/api/platform/settings/mail-test", methods=["POST"])
    def platform_mail_test():
        to = text(json_payload().get("to"))
        if not to:
            raise AppError("required", "to")
        # the platform sender (powererp/core/mail.py), sent now: 503 mail_not_configured, 400 mail_failed (detail:
        # the server's answer)
        return jsonify(c.get("mail").send_test(to, _lang()))

    return bp


# ---------------------------------------------------------------- the expiry job


def run_expiry(c: Container) -> int:
    """One run of the expiry job, in a transaction of its own (a platform job: every account)."""
    with database.unit_of_work():
        count = int(c.get("subscriptions").expire_due())
    if count:
        logger.info("PowerERP: %d subscription(s) expired", count)
    return count


def _loop(c: Container, stop: threading.Event, every: float) -> None:
    while not stop.wait(every):
        try:
            run_expiry(c)
        except Exception:  # never let the thread die
            logger.exception("PowerERP: the subscription expiry job failed")


def start_expiry_job(c: Container, every: float = EXPIRY_EVERY) -> threading.Event | None:
    """Run the expiry job now and then every `every` seconds in a daemon thread (SaaS mode only; BACKUP_SCHEDULER=0
    turns it off: tests, the gunicorn workers that do not hold the scheduler lock)."""
    if not config.is_saas() or os.environ.get("BACKUP_SCHEDULER", "1") == "0":
        return None
    try:
        run_expiry(c)
    except Exception:
        logger.exception("PowerERP: the subscription expiry job failed")
    stop = threading.Event()
    threading.Thread(target=_loop, args=(c, stop, every), name="powererp-expiry", daemon=True).start()
    return stop


def _me_plan(user: dict[str, Any]) -> dict[str, Any]:
    """The plan part of GET /api/auth/me ({} in single-tenant mode)."""
    if not config.is_saas():
        return {}
    return entitlements.me_fields(int(entitlements.user_attr(user, "account_id")), _lang())


def register(app: Flask, c: Container) -> None:
    repo = c.register("billing_repository", BillingRepository())
    plans = c.register("plans", PlanService(repo))

    def notify(event: str, details: dict[str, Any]) -> None:
        """A request of a plan: the e-mail to the platform operators (core/mail.py, sent after the commit)."""
        c.get("mail").notify_operator(event, {**details, "by": current_username()})

    subs = c.register("subscriptions", SubscriptionService(repo, plans, current_username, notify))
    c.register("billing_accounts", AccountService(repo, subs, current_username))
    c.register("platform_settings", PlatformSettingsService(lambda: bool(os.environ.get("ERP_TURNSTILE_SECRET"))))
    c.register(
        "limits", entitlements.limit_or_none
    )  # auth (max_users) and agent_keys (max_agent_keys): the plans' limits
    c.get("me_parts").append(_me_plan)  # GET /api/auth/me: modules, readOnly, locked, limits (SaaS only)
    app.register_blueprint(_blueprint(c))
    if not app.config.get("ROUTES_ONLY"):
        start_expiry_job(c)
