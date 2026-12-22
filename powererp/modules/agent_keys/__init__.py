"""Administration > API keys: the Agent Keys (docs/decisions/0034).

  GET  /api/admin/agent-keys?q=&status=&page=&size=      the keys, newest first (never a hash, never a key)
  POST /api/admin/agent-keys {name, expiresAt?, scope?, companyId?, branchId?}   a new key: the answer holds the
                                                          key, once ("key"); scope admin (default) or services
  POST /api/admin/agent-keys/<id>/revoke                  revokes it (for good)
  GET  /api/admin/agent-keys/<id>/activity?from=&to=&method=&status=&path=&page=&size=   the calls made with it

These four routes are for a logged-in administrator only (permissions.SESSION_ADMIN_ENDPOINTS): an Agent Key and
the API key get 403 there. Creating and revoking are kept in the audit log (agent_key_created / agent_key_revoked).

A request with "Authorization: Bearer <key>" is admitted by the guard of powererp/modules/auth (AgentKeyService.admit)
and acts as the administrator "agent:<name>". The hook below keeps every such request in agent_key_activity, after
the commit of the request (its final status, 4xx and 5xx included); a failure to keep it is logged, never raised.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime

from flask import Blueprint, Flask, Response, g, jsonify, request

from powererp import config
from powererp.container import Container
from powererp.core import tenant
from powererp.core.http import json_payload
from powererp.core.security import current_username
from powererp.modules.audit import client_ip
from powererp.modules.audit.service import record_of
from powererp.modules.auth.service import throttle

from .repository import AgentKeyRepository
from .service import FAILED_EVENT, KEY_PREFIX, Admission, AgentKeyService, rate_limit, redact_query

__all__ = ["KEY_PREFIX", "Admission", "AgentKeyRepository", "AgentKeyService", "rate_limit", "redact_query", "register"]

logger = logging.getLogger(__name__)
WRITES = ("POST", "PUT", "PATCH", "DELETE")


def _blueprint(keys: AgentKeyService) -> Blueprint:
    bp = Blueprint("agent_keys", __name__)

    @bp.route("/api/admin/agent-keys", methods=["GET", "POST"])
    def agent_keys_collection():
        if request.method == "GET":
            return jsonify(keys.list(request.args))
        return jsonify(keys.create(json_payload(), current_username())), 201

    @bp.route("/api/admin/agent-keys/<int:key_id>/revoke", methods=["POST"])
    def agent_key_revoke(key_id):
        return jsonify(keys.revoke(key_id, current_username()))

    @bp.route("/api/admin/agent-keys/<int:key_id>/activity")
    def agent_key_activity(key_id):
        return jsonify(keys.activity(key_id, request.args))

    return bp


def _activity_hooks(app: Flask, keys: AgentKeyService) -> None:
    def keep(status: int) -> None:
        agent = g.get("_erp_agent")
        if not agent or g.get("_erp_agent_logged"):
            return
        g._erp_agent_logged = True
        started = g.get("_erp_agent_t0") or time.perf_counter()
        try:
            args = dict(request.view_args or {})
            answer = g.pop("_erp_agent_answer", None)
            keys.record(
                agent,
                {
                    "method": request.method,
                    "path": request.path,
                    "query": request.query_string.decode("latin-1"),
                    "status": status,
                    "ip": client_ip(),
                    "duration_ms": int((time.perf_counter() - started) * 1000),
                    "record": record_of(args, answer),
                },
            )
        except Exception:
            logger.exception("Agent key activity of %s %s not recorded", request.method, request.path)

    def after(response: Response) -> Response:
        if g.get("_erp_agent") and not g.get("_erp_agent_logged"):
            # the record a change answered (cheap: only for a successful write answered with JSON)
            if request.method in WRITES and response.status_code < 400 and response.is_json:
                g._erp_agent_answer = response.get_json(silent=True)
            keep(response.status_code)
        return response

    def teardown(exc: BaseException | None) -> None:
        # an exception that escaped the handlers (PROPAGATE_EXCEPTIONS): no after_request, still kept as 500
        if g.get("_erp_agent") and not g.get("_erp_agent_logged"):
            keep(500)

    app.after_request(after)
    app.teardown_request(teardown)


def register(app: Flask, c: Container) -> AgentKeyService:
    """Before powererp.database.init_app: the activity hook runs after the commit of the request."""
    trail = c.get("audit")

    def audit(event: str, record: str, details: dict) -> None:
        trail.record(
            "security",
            event,
            current_username(),
            screen="admin.agentKeys",
            method=request.method,
            path=request.path,
            record=record,
            status=200,
            ip=client_ip(),
            details=details,
            own_transaction=False,  # kept with the key it describes
        )

    def failures(ip: str, since: datetime) -> int:
        return trail.count_since((FAILED_EVENT,), ip, since)

    def failed(ip: str, reason: str) -> None:
        trail.record(
            "security",
            FAILED_EVENT,
            "agent",  # the key is unknown: no name (never any part of what was sent)
            method=request.method,
            path=request.path,
            status=401,
            ip=ip,
            details={"reason": reason},
        )

    def limit() -> int | None:
        """max_agent_keys of the request's account (the container's "limits", SaaS only; None = unlimited)."""
        if not config.is_saas() or "limits" not in c:
            return None
        result: int | None = c.get("limits")(tenant.account_id(), "max_agent_keys")
        return result

    keys = c.register(
        "agent_keys", AgentKeyService(AgentKeyRepository(), audit, failures, failed, throttle, limit=limit)
    )
    try:
        if not app.config.get("ROUTES_ONLY"):  # factory.routes_app: no database
            keys.purge()  # the cheap schedule of the retention: at each start, and at each read of an activity
    except Exception:
        logger.exception("PowerERP: purge of the Agent Key activity failed")
    _activity_hooks(app, keys)
    app.register_blueprint(_blueprint(keys))
    return keys
