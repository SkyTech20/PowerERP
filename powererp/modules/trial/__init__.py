"""The Business trial, the seats of a company and the inactivity purge clock (docs/decisions/0040 sections 4, 5, 8).

Account (the current company of the context; SaaS mode only, 404 on a single-client server):
  GET  /api/account/trial                 the tier, the trial (countdown, notice, runs), read / export mode, seats
  POST /api/account/trial  {}             the owner starts the Business trial -> 201 (409 trial_used / not_free)
  GET  /api/account/seats                 the seats of the company: limit, members, who is suspended
  PUT  /api/account/seats  {keepUserIds}  the owner chooses who keeps a seat (the others are suspended)
  Starting the trial and choosing the seats: the owner only (another administrator: 403 forbidden/owner).

Jobs (core/jobs.py, SaaS mode only; each trial / account in its own transaction):
  trial.lifecycle    hourly: the notices of days 7, 23 and 28, and the expiry back to Free
  account.inactivity daily: the purge clock (no member login for inactive_purge_days): accounts.purge_after; its
                     notices are mailed by "account.purge" (powererp/modules/account), the job that purges

Registered as "trials", "seats" (SeatService.restore: the company pays again) and "inactivity".
"""

from __future__ import annotations

import logging
import os
from typing import Any

from flask import Blueprint, Flask, jsonify, request

from powererp import config, database
from powererp.container import Container
from powererp.core import capabilities, entitlements, tenant
from powererp.core.http import json_payload
from powererp.core.security import current_is_admin, current_username
from powererp.core.values import text

from .repository import TrialRepository
from .service import InactivityService, Notifier, SeatService, TrialService

__all__ = ["InactivityService", "SeatService", "TrialRepository", "TrialService", "register"]

logger = logging.getLogger(__name__)
TRIAL_EVERY = 3600.0  # seconds: the notices and the expiry are checked every hour
INACTIVITY_EVERY = 86400.0  # once a day


def _caller() -> tuple[int, int | None]:
    """The account and the user of the request (the context's company is tenant.company_id())."""
    from powererp.modules.auth import current_user

    user = current_user()
    if user is not None:
        return int(entitlements.user_attr(user, "account_id")), int(user["id"])
    return tenant.account_id(), None


def _lang() -> str:
    from powererp.modules.auth import current_user

    asked = text(request.args.get("lang")).lower()
    if asked in ("en", "fr"):
        return asked
    user = current_user()
    return "en" if user is not None and user.get("lang") == "en" else "fr"


def _blueprint(trials: TrialService, seats: SeatService) -> Blueprint:
    bp = Blueprint("trial", __name__)

    @bp.route("/api/account/trial", methods=["GET"])
    def trial_status():
        account, _user = _caller()
        # the members of the seats (names, e-mails): the administrators only; the counts for every user
        return jsonify(trials.status(account, tenant.company_id(), _lang(), members=current_is_admin()))

    @bp.route("/api/account/trial", methods=["POST"])
    def trial_start():
        account, user = _caller()
        json_payload()  # {} (a body that is not a JSON object: 400 invalid_body)
        out = trials.start(account, tenant.company_id(), user)
        capabilities.forget()  # the company's tier changed in this request
        return jsonify(out), 201

    @bp.route("/api/account/seats", methods=["GET", "PUT"])
    def account_seats():
        account, user = _caller()
        if request.method == "GET":
            return jsonify(seats.view(account, tenant.company_id()))
        return jsonify(seats.choose(account, tenant.company_id(), json_payload(), user))

    return bp


# ---------------------------------------------------------------- the jobs


def run_trials(trials: TrialService) -> dict[str, int]:
    """One run of the trial job: every running trial in its own transaction, in its company. Nothing in single mode."""
    if not config.is_saas():
        return {}
    with database.unit_of_work():
        running = trials.due()
    done: dict[str, int] = {}
    for row in running:
        try:
            with database.unit_of_work(), tenant.use(int(row["company_id"])):
                outcome = trials.process(int(row["company_id"]))
        except Exception:  # one company never stops the others
            logger.exception("PowerERP: the trial of company %s failed", row["company_id"])
            continue
        if outcome:
            done[outcome] = done.get(outcome, 0) + 1
    return done


def run_inactivity(inactivity: InactivityService) -> int:
    """One run of the purge clock: every account in its own transaction. Nothing in single mode."""
    if not config.is_saas():
        return 0
    with database.unit_of_work():
        accounts = inactivity.due()
    sent = 0
    for account in accounts:
        try:
            with database.unit_of_work():
                sent += 1 if inactivity.process(account) is not None else 0
        except Exception:
            logger.exception("PowerERP: the purge clock of account %s failed", account["id"])
    return sent


def _who() -> str:
    """The user name in the events: the caller's, "system" in a job (no request)."""
    try:
        return current_username()
    except RuntimeError:
        return "system"


def _seat_limit(company_id: int) -> int | None:
    """The seat limit of the capability service (-1 = unlimited); None when the live tier does not set it."""
    caps = capabilities.of_company(company_id)
    if caps.tier is None or "limit.seats" not in caps.tier.values:
        return None
    value = caps.limit("seats")
    return -1 if value is None else value


def register(app: Flask, c: Container) -> None:
    repo = c.register("trial_repository", TrialRepository())
    notifier = Notifier(repo, c.get("mail"), lambda: os.environ.get("ERP_PUBLIC_URL", ""))
    seats = c.register("seats", SeatService(repo, config.is_saas, _seat_limit))
    trials = c.register("trials", TrialService(repo, seats, notifier, config.is_saas, _who))
    # the purge day only: the notices are mailed by "account.purge" (powererp/modules/account), which purges
    inactivity = c.register("inactivity", InactivityService(repo, notifier, notify=False))
    jobs: Any = c.get("jobs")
    jobs.add("trial.lifecycle", lambda: run_trials(trials), every=TRIAL_EVERY)
    jobs.add("account.inactivity", lambda: run_inactivity(inactivity), every=INACTIVITY_EVERY)
    app.register_blueprint(_blueprint(trials, seats))
