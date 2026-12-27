"""The routes of the CRM automation (wave W2, task C; feature crm.advanced through permissions.ENDPOINT_FEATURES):
assignment, scoring and web-to-lead. Services: assign.py, scoring.py, capture.py.

Setup (screen crm.setup, tabs Assignment / Scoring / Web form):
GET / PUT /api/v1/crm/settings/assignment     {lEnabled, cDefaultTeam, lNotify, rules: [{cKind, cValue, cTeam, cUser}]}
POST      /api/v1/crm/assign {team, after?}   "Assign now": the open unassigned leads -> {assigned, left, failed, iNext}
GET / PUT /api/v1/crm/settings/scoring        {rules: [{cKind, cValue | dMin | iDays | cField, iPoints}], suggested}
POST      /api/v1/crm/scoring/recompute       every open lead scored again -> {updated, scored}
GET / PUT /api/v1/crm/settings/web-form       {lEnabled, cTeam, cConsentFR, cConsentEN, iRatePerHour} + cToken,
                                              cEndpoint, snippetFR / snippetEN, refused {count, dLast}, lCaptcha,
                                              warnings [{error, field, detail}]
POST      /api/v1/crm/settings/web-form/token a new token (the old snippet stops working)
Pipeline (crm.pipeline:edit):
POST      /api/v1/crm/leads/<no>/assign {cSalesperson, cTeam?}   manual reassignment (logged, assignee notified)
Open (permissions.OPEN_PATHS):
POST      /api/v1/public/crm/web-leads        the public form (capture.py)
"""

from __future__ import annotations

import logging
import os
from typing import Any

from flask import Blueprint, Response, current_app, jsonify, request

from powererp.container import Container
from powererp.core import capabilities, outbox, tenant
from powererp.core.captcha import Turnstile
from powererp.core.errors import AppError
from powererp.core.http import json_payload, versioned
from powererp.core.idempotency import idempotent
from powererp.core.record_scope import current_record_scope
from powererp.core.security import current_username
from powererp.core.values import MAX_ID, int_in, text

from .assign import AssignmentService
from .automation_repository import AutomationRepository
from .capture import REFUSED_EVENT, WebFormService
from .scoring import ScoringService
from .service import LeadService, TeamService, UtmService

logger = logging.getLogger(__name__)

FEATURE = "crm.advanced"
PUBLIC_PATH = "/api/v1/public/crm/web-leads"
CORS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "POST, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type, Idempotency-Key",
    "Access-Control-Max-Age": "600",
}


def _allowed(company_id: int, action: str = "create") -> bool:
    return capabilities.allows(company_id, FEATURE, action)


def _endpoint() -> str:
    base = os.environ.get("ERP_PUBLIC_URL", "").strip().rstrip("/") or request.host_url.rstrip("/")
    return base + PUBLIC_PATH


def _form() -> dict[str, Any]:
    """The body of the public form: JSON, or a form post (multipart / urlencoded)."""
    if request.is_json:
        return json_payload()
    return {k: v for k, v in request.form.items()}


def register_automation(
    bp: Blueprint, c: Container, leads: LeadService, teams: TeamService, sources: UtmService
) -> None:
    from powererp.modules.audit import client_ip

    from ..records import user_exists as _user_exists

    repo = AutomationRepository()
    user_exists = _user_exists(c)
    scoring = c.register(
        "crm_scoring",
        ScoringService(
            repo,
            lambda: _allowed(tenant.company_id(), "edit"),
            leads.repo.open_batch,
            current_username,
        ),
    )
    leads.scorer = scoring.score
    assignment = c.register(
        "crm_assignment",
        AssignmentService(
            repo,
            leads,
            teams,
            c.get("records"),
            c.get("activities"),
            user_exists,
            lambda: _allowed(tenant.company_id(), "edit"),
            current_username,
        ),
    )
    leads.after_create.append(assignment.on_created)

    def captcha() -> Any:
        if "captcha" in c:
            return c.get("captcha")
        from powererp.core import platform_settings

        return Turnstile(platform_settings.turnstile_site_key)

    usage = c.get("usage") if "usage" in c else None
    web = c.register(
        "crm_web_form",
        WebFormService(
            repo,
            leads,
            teams,
            sources,
            _allowed,
            (lambda company_id, n: usage.check_limit(company_id, "contacts", n)) if usage is not None else None,
            captcha,
            lambda kind, payload: outbox.publish(kind, payload),
            current_username,
            lambda: str(current_app.secret_key or ""),  # ERP_SECRET_KEY or the stored key (auth.secret_key)
        ),
    )
    if "outbox_handlers" in c:  # not on the scratch app of the demo scenarios (factory.demo_snapshot)
        c.get("outbox_handlers").register(REFUSED_EVENT, _refused_handler(c, repo))

    # ------------------------------------------------------------ setup
    @bp.route("/api/v1/crm/settings/assignment", methods=["GET", "PUT"])
    def assignment_settings():
        if request.method == "GET":
            return jsonify(assignment.settings())
        return jsonify(assignment.save(json_payload()))

    @bp.route("/api/v1/crm/assign", methods=["POST"])
    @idempotent
    def assign_run():
        body = json_payload()
        after = int_in("0" if body.get("after") in (None, "") else body["after"], "after", MAX_ID)
        if after < 0:
            raise AppError("invalid_value", "after")
        return jsonify(assignment.run(text(body.get("team")), after))

    @bp.route("/api/v1/crm/leads/<int:no>/assign", methods=["POST"])
    @idempotent
    def lead_assign(no):
        scope = current_record_scope(teams.teams_of)
        return versioned(
            assignment.override(no, json_payload(), lambda lead: scope.allows(lead["cSalesperson"], lead["cTeam"]))
        )

    @bp.route("/api/v1/crm/settings/scoring", methods=["GET", "PUT"])
    def scoring_settings():
        if request.method == "GET":
            return jsonify(scoring.config())
        return jsonify(scoring.save(json_payload()))

    @bp.route("/api/v1/crm/scoring/recompute", methods=["POST"])
    def scoring_recompute():
        return jsonify(scoring.recompute())

    @bp.route("/api/v1/crm/settings/web-form", methods=["GET", "PUT"])
    def web_form_settings():
        if request.method == "GET":
            return jsonify(web.config(_endpoint()))
        return jsonify(web.save(json_payload(), _endpoint()))

    @bp.route("/api/v1/crm/settings/web-form/token", methods=["POST"])
    def web_form_token():
        return jsonify(web.rotate(_endpoint()))

    # ------------------------------------------------------------ the public form
    @bp.route(PUBLIC_PATH, methods=["POST", "OPTIONS"], provide_automatic_options=False)
    def web_lead_submit():
        if request.method == "OPTIONS":
            return Response(status=204)
        body = _form()
        key = text(request.headers.get("Idempotency-Key")) or text(body.get("idempotencyKey"))
        answer, status = web.submit(body, client_ip(), key)
        return jsonify(answer), status

    @bp.after_request
    def _cors(response: Response) -> Response:
        if request.path == PUBLIC_PATH:
            response.headers.update(CORS)
        return response


def _refused_handler(c: Container, repo: AutomationRepository) -> Any:
    """The handler of "crm.web_lead_refused": the company's administrators are mailed (in their language) that the
    web form refused a lead because the plan's contacts are full. No sender: logged (the setup screen shows the
    refusals anyway)."""

    def handle(event: Any) -> None:
        if "mail" not in c:
            return
        mailer = c.get("mail")
        base = os.environ.get("ERP_PUBLIC_URL", "").strip().rstrip("/")
        for admin in repo.admin_contacts():
            lang = admin["lang"] if admin["lang"] in ("en", "fr") else "fr"
            values = {
                "link": f"{base}/#/account/plan?feature=limit.contacts" if base else "",
                "limit": event.payload.get("limit", "contacts"),
                "used": event.payload.get("used", ""),
            }
            try:
                out = mailer.prepare(
                    "crm_web_refused",
                    admin["email"],
                    "crm_web_refused",
                    lang,
                    values,
                    company_id=event.company_id,
                )
            except AppError as e:
                logger.warning("PowerERP: web form notice of company %s not mailed (%s)", event.company_id, e.code)
                if e.code == "mail_not_configured":
                    return
                continue
            mailer.send(out)

    return handle
