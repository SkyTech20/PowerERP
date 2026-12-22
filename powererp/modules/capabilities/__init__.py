"""What the company's plan opens (docs/decisions/0040 §7 and §14): the route the menu and the screens read, the
`capabilities` part of GET /api/auth/me, and the registry seed at start-up (task T3, powererp/seed/registry.py).

  GET /api/account/capabilities[?lang=en|fr]    any logged-in user (or key) of the company: subscription, features,
                                                upgrade, limits, usage, screens, plans

The decisions themselves are in powererp/core/capabilities.py.
"""

from __future__ import annotations

import logging
from typing import Any

from flask import Blueprint, Flask, g, jsonify, request

from powererp import config, database
from powererp.container import Container
from powererp.core import capabilities, entitlements, tenant
from powererp.core.values import text
from powererp.seed import registry

logger = logging.getLogger(__name__)


def _lang(user: dict[str, Any] | None) -> str:
    asked = text(request.args.get("lang")).lower()
    if asked in ("en", "fr"):
        return asked
    return "en" if user is not None and user.get("lang") == "en" else "fr"


def _single_body(company_id: int | None) -> dict[str, Any]:
    """Single-tenant mode: no plan is read; every released feature is open (nothing changes for the screens)."""
    reg = capabilities.current_registry()
    features = {k: capabilities.WRITE if reg.usable(k) else capabilities.UNAVAILABLE for k in reg.access_keys()}
    return {
        "company": {"id": company_id, "name": capabilities.company_name(company_id)},
        "subscription": None,
        "features": features,
        "upgrade": {},
        "limits": {},
        "usage": {},
        "screens": {},
        "plans": {},
    }


def caller_body(user: dict[str, Any] | None, lang: str) -> dict[str, Any] | None:
    """The capabilities of the request's company for its caller (None: no company known)."""
    t = tenant.peek()
    if t is None:
        return None
    if not config.is_saas():
        return _single_body(t.company_id)
    if user is not None:
        account = int(entitlements.user_attr(user, "account_id"))
        perms, admin = user.get("permissions") or (), bool(user.get("is_admin"))
    else:
        account, perms, admin = t.account_id, (), True  # a key acts as an administrator of its account
    return capabilities.body(t.company_id, account, lang, perms, admin)


def _me_part(user: dict[str, Any]) -> dict[str, Any]:
    """`capabilities` in GET /api/auth/me (SaaS only: a single-tenant server sends nothing, the menu is as before)."""
    if not config.is_saas():
        return {}
    found = caller_body(user, _lang(user))
    return {"capabilities": found} if found is not None else {}


def _blueprint() -> Blueprint:
    bp = Blueprint("capabilities", __name__)

    @bp.route("/api/account/capabilities")
    def account_capabilities():
        user = g.get("_erp_user")
        found = caller_body(user, _lang(user))
        if found is None:
            return jsonify({"error": "no_branch"}), 403
        return jsonify(found)

    return bp


def register(app: Flask, c: Container) -> None:
    app.register_blueprint(_blueprint())
    c.get("me_parts").append(_me_part)
    if app.config.get("ROUTES_ONLY"):
        return
    with database.unit_of_work() as s:  # as the owner (create_app's start-up lock)
        counts = registry.seed(s)
    if any(counts.values()):
        logger.info("PowerERP: plan registry seeded: %s", ", ".join(f"{k} {v}" for k, v in counts.items() if v))
