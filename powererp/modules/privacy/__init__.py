"""Administration > Personal data (Quebec Law 25, item 9 of the SCOR / ISO plan; administrator only, see service.py).

GET  /api/privacy/policy                      the person in charge, where the data is hosted, the retention rule
PUT  /api/privacy/policy                      save them
GET  /api/privacy/search?q=                   the persons whose name, user name, e-mail or phone contains q
GET  /api/privacy/<kind>/<ref>                a person's file: what is kept, the documents, the audit events
GET  /api/privacy/<kind>/<ref>/export?format=json|xlsx&lang=   the file to give the person
POST /api/privacy/<kind>/<ref>/anonymize      anonymize the person (cannot be undone)
     kinds: user, former, contact, shipto, warehouse, lead (ref = the lead's number, in the current company: leads.py)
GET  /api/privacy/retention                   the persons kept longer than the retention rule
POST /api/privacy/retention/apply             anonymize them
An Agent Key never anonymizes an administrator nor a platform operator (403 agent_admin_protected, docs/decisions/0051).
Opening or exporting a person's file is kept in the audit log (privacy_viewed / privacy_exported); an anonymization
is kept in the transaction of the request (the event is saved with the anonymization, or not at all).
"""

from __future__ import annotations

import io

from flask import Blueprint, Flask, jsonify, request, send_file

from powererp import settings
from powererp.container import Container
from powererp.core.errors import NotFound
from powererp.core.security import current_username
from powererp.core.values import text
from powererp.modules.audit import client_ip, record_access
from powererp.modules.auth import current_agent

from .service import PrivacyService

__all__ = ["PrivacyService", "register"]


def register(app: Flask, c: Container) -> PrivacyService:
    privacy = c.register("privacy", PrivacyService(settings.get_setting, settings.set_setting))
    bp = Blueprint("privacy", __name__)

    @bp.route("/api/privacy/policy", methods=["GET", "PUT"])
    def privacy_policy():
        if request.method == "PUT":
            return jsonify(privacy.save_policy(request.get_json(silent=True)))
        return jsonify(privacy.policy())

    @bp.route("/api/privacy/search")
    def privacy_search():
        return jsonify(privacy.search(text(request.args.get("q"))))

    @bp.route("/api/privacy/retention")
    def privacy_retention():
        return jsonify(privacy.due())

    @bp.route("/api/privacy/retention/<action>", methods=["POST"])
    def privacy_retention_apply(action):
        if action != "apply":
            raise NotFound()
        return jsonify(privacy.apply_retention(current_username(), by_agent=current_agent() is not None))

    @bp.route("/api/privacy/<kind>/<ref>/export")
    def privacy_export(kind, ref):
        fmt = text(request.args.get("format")) or "json"
        body, mimetype, name = privacy.export(kind, ref, fmt, text(request.args.get("lang")) or "en")
        record_access(c.get("audit"), "privacy_exported", "admin.privacy", ref, kind=kind, format=fmt)
        # send_file writes the name as RFC 5987 (filename*=UTF-8''...) when it is not plain ASCII
        return send_file(io.BytesIO(body), mimetype=mimetype, as_attachment=True, download_name=name)

    @bp.route("/api/privacy/<kind>/<ref>/<action>", methods=["POST"])
    def privacy_action(kind, ref, action):
        if action != "anonymize":
            raise NotFound()
        done = privacy.anonymize(kind, ref, current_username(), by_agent=current_agent() is not None)
        ref = done["name"] if kind == "former" else done["ref"]  # the path named the person: kept with the new name
        c.get("audit").record(
            "change",
            "anonymize",
            current_username(),
            screen="admin.privacy",
            method="POST",
            path=f"/api/privacy/{kind}/{ref}/anonymize",
            record=f"{kind}/{ref}",
            status=200,
            ip=client_ip(),
            details={"changed": done["changed"]},
            own_transaction=False,  # saved with the anonymization, or not at all
        )
        return jsonify(done)

    @bp.route("/api/privacy/<kind>/<ref>")
    def privacy_file(kind, ref):
        found = privacy.file(kind, ref)
        record_access(c.get("audit"), "privacy_viewed", "admin.privacy", ref, kind=kind)
        return jsonify(found)

    app.register_blueprint(bp)
    return privacy
