"""Legal policies module (docs/decisions/0038 section 4b and 7): the terms of service and the privacy policy.

Open (permissions.OPEN_PATHS):
  GET  /api/legal/terms | /api/legal/privacy   ?locale=fr|en&version=N   the current (or a published) version
The signed-in person (PERSON_ENDPOINTS: a session, never a key):
  GET  /api/legal/pending                      [{policy, version, effectiveAt}] to accept ([] = none)
  POST /api/legal/accept                       {policy, version, locale} -> 204 (409 not_current)
Platform operator (PLATFORM_ENDPOINTS):
  GET  /api/platform/policies                                          current / scheduled / draft / history
  POST /api/platform/policies/<policy>/versions                        a new draft {contentFr, contentEn}
  GET|PUT|DELETE /api/platform/policies/<policy>/versions/<version>    a version (PUT / DELETE: a draft only)
  POST /api/platform/policies/<policy>/versions/<version>/preview      {locale, effectiveAt?} -> {html, placeholders}
  POST /api/platform/policies/<policy>/versions/<version>/publish      {effectiveAt?, confirmPlaceholders?}

The gate: the auth guard calls the container's "legal" pending(user_id) on every request of a person (sessions; keys
have no person) but its own blueprint and this one: 403 policy_acceptance_required. Nothing published = no gate (the
single-client mode included). The auth module also calls missing() / record() for an invitation; the sign-up
(decision 0038 §4) uses missing(), record(), current() and published().

At start-up the draft texts of powererp/seed/legal/<policy>.<locale>.html are loaded as version 1, draft, of each
policy that has no version yet. Nothing is published by the code: a lawyer reviews the texts, the operator fills the
placeholders and publishes.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from flask import Blueprint, Flask, jsonify, request

from powererp import config, database
from powererp.container import Container
from powererp.core import platform_settings
from powererp.core.errors import AppError
from powererp.core.http import json_payload
from powererp.core.security import current_username
from powererp.core.values import DEFAULT_TIMEZONE

from .repository import LegalRepository
from .service import LOCALES, REQUIRED, LegalHooks, LegalService, PolicyError

__all__ = ["LegalRepository", "LegalService", "PolicyError", "register", "seed_texts"]

logger = logging.getLogger(__name__)
SEED_DIR = Path(__file__).resolve().parents[2] / "seed" / "legal"
POLICY = "<any(terms, privacy):policy>"


def platform_zone() -> ZoneInfo:
    """The time zone of the effective days: ERP_TIMEZONE (America/Toronto by default); policies are platform-wide."""
    try:
        return ZoneInfo(os.environ.get("ERP_TIMEZONE") or DEFAULT_TIMEZONE)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo(DEFAULT_TIMEZONE)


def public_url() -> str:
    """ERP_PUBLIC_URL when it is an http(s) address ("" otherwise): the links of the notice mails."""
    base = os.environ.get("ERP_PUBLIC_URL", "").strip()
    return base if base.startswith(("http://", "https://")) else ""


def seed_texts(folder: Path = SEED_DIR) -> dict[tuple[str, str], str]:
    """(policy, locale) -> the draft text of powererp/seed/legal/<policy>.<locale>.html ("" when missing)."""
    out = {}
    for policy in REQUIRED:
        for loc in LOCALES:
            path = folder / f"{policy}.{loc}.html"
            out[(policy, loc)] = path.read_text(encoding="utf-8") if path.exists() else ""
    return out


def _person() -> dict:
    """The signed-in user of the request (the guard let only a session through: PERSON_ENDPOINTS)."""
    from powererp.modules.auth import current_user

    user = current_user()
    if user is None:
        raise AppError("unauthorized", status=401)
    return user


def _blueprint(legal: LegalService) -> Blueprint:
    from powererp.modules.audit import client_ip

    bp = Blueprint("legal", __name__)

    # ------------------------------------------------------------ open: the texts
    @bp.route("/api/legal/terms", defaults={"policy": "terms"})
    @bp.route("/api/legal/privacy", defaults={"policy": "privacy"})
    def public_policy(policy: str):
        return jsonify(legal.public(policy, request.args.get("locale"), request.args.get("version")))

    # ------------------------------------------------------------ the signed-in person
    @bp.route("/api/legal/pending")
    def pending():
        user = _person()
        if user.get("platform_role") == "operator":
            return jsonify([])  # the operator is never asked to accept the client terms (the auth gate skips them)
        return jsonify(legal.pending(int(user["id"])))

    @bp.route("/api/legal/accept", methods=["POST"])
    def accept():
        user = _person()
        legal.accept(
            int(user["id"]),
            int(user["account_id"]),
            json_payload(),
            client_ip(),
            request.headers.get("User-Agent", "")[:500],
        )
        return "", 204

    # ------------------------------------------------------------ the platform operator
    @bp.route("/api/platform/policies")
    def platform_policies():
        return jsonify(legal.policies())

    @bp.route(f"/api/platform/policies/{POLICY}/versions", methods=["POST"])
    def platform_versions(policy: str):
        return jsonify(legal.create(policy, json_payload(), current_username())), 201

    @bp.route(f"/api/platform/policies/{POLICY}/versions/<int:version>", methods=["GET", "PUT", "DELETE"])
    def platform_version(policy: str, version: int):
        if request.method == "GET":
            return jsonify(legal.get(policy, version))
        if request.method == "DELETE":
            legal.delete(policy, version)
            return "", 204
        return jsonify(legal.update(policy, version, json_payload()))

    @bp.route(f"/api/platform/policies/{POLICY}/versions/<int:version>/preview", methods=["POST"])
    def platform_preview(policy: str, version: int):
        return jsonify(legal.preview(policy, version, json_payload()))

    @bp.route(f"/api/platform/policies/{POLICY}/versions/<int:version>/publish", methods=["POST"])
    def platform_publish(policy: str, version: int):
        body = request.get_json(silent=True)
        return jsonify(legal.publish(policy, version, body if isinstance(body, dict) else {}, current_username()))

    return bp


def register(app: Flask, c: Container) -> None:
    hooks = LegalHooks(
        notice_days=platform_settings.policy_notice_days,
        zone=platform_zone,
        saas=config.is_saas,
        public_url=public_url,
        mailer=c.get("mail") if "mail" in c else None,
    )
    legal = c.register("legal", LegalService(LegalRepository(), hooks))
    app.register_blueprint(_blueprint(legal))
    if app.config.get("ROUTES_ONLY"):
        return
    with database.unit_of_work():
        loaded = legal.seed(seed_texts())
    if loaded:
        logger.info("PowerERP: draft legal texts loaded as version 1 (not published): %s", ", ".join(loaded))
