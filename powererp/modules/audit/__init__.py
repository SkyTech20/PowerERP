"""Administration > Audit log: the audit trail of the ERP (see service.py).

GET /api/audit?from=&to=&user=&kind=&event=&screen=&q=&page=&size=   the events, newest first (administrator)
GET /api/audit/export?... (+ lang)                                    the same as a spreadsheet (.xlsx)
GET /api/audit/filters                                                the user names and events found in the log
Every call that changes data is kept by an after_request hook (registered before the commit of the request, so it
runs after it: a change is kept only once it is saved). The reads of sensitive data (a backup downloaded, the log
exported, a person's file viewed or exported) are kept by their routes (record_access).

Per account (docs/decisions/0038): every event keeps the account and company of who did it (caller_context: the
session's user or the Agent Key, the tenant of the request or of the job); a login is recorded before its session
exists, so in single tenancy its account is the one of the login name (the auth module's user repository). The three
routes read the caller's account only (caller_account).

The caller's address is request.remote_addr. Behind a reverse proxy (nginx, Docker), ERP_TRUSTED_PROXIES=<number of
proxies> makes the factory apply ProxyFix, which takes the client's address from X-Forwarded-For; without it the
header is ignored (a client could write any address there). docs/decisions/0014.
"""

from __future__ import annotations

import io

from flask import Blueprint, Flask, g, has_request_context, jsonify, request, send_file

from powererp import config, database
from powererp.container import Container
from powererp.core import tenant
from powererp.core.security import current_username
from powererp.core.values import text

from .service import AuditService, record_of, screen_action

__all__ = ["AuditService", "caller_account", "caller_context", "client_ip", "record_access", "register"]

WRITES = ("POST", "PUT", "PATCH", "DELETE")


def client_ip() -> str:
    """The caller's address (request.remote_addr: set from X-Forwarded-For by ProxyFix only for the trusted proxies
    of ERP_TRUSTED_PROXIES, see powererp/factory.py)."""
    return text(request.remote_addr)


def _identity_account() -> int | None:
    """The account of the request's caller: its Agent Key or its logged-in user (as the guard checked them)."""
    who = g.get("_erp_agent") or g.get("_erp_user")
    account = who.get("account_id") if who else None
    return int(account) if account is not None else None


def caller_context() -> tuple[int | None, int | None]:
    """(account, company) of the work being done, for an audit event: the caller's account, and the company of the
    request's tenant when it is of that account; outside a request the tenant of the job (tenant.use). A request
    without a caller in single tenancy never takes the default company (a login is recorded before its session
    exists: the default would be the wrong account), only a tenant the request already chose."""
    if not has_request_context():
        t = tenant.peek()
        return (t.account_id, t.company_id) if t is not None else (None, None)
    account = _identity_account()
    t = None
    if account is not None or g.get("_erp_tenant") is not None or config.is_saas():
        t = tenant.peek()  # never raises; None when the caller has no usable company / branch
    if t is None:
        return account, None
    if account is None:
        return t.account_id, t.company_id
    return account, (t.company_id if t.account_id == account else None)


def caller_account() -> int | None:
    """The account whose audit log the caller reads: its own (a session or an Agent Key); the ERP_API_KEY of a
    single-tenant deployment reads the deployment's account."""
    account = _identity_account()
    if account is None and not config.is_saas():
        account = tenant.current().account_id
    return account


def record_access(audit: AuditService, event: str, screen: str, record: str = "", **details) -> None:
    """Keep a read of sensitive data (backup_downloaded, audit_exported, privacy_viewed, privacy_exported): who, from
    where, which record (own transaction: kept even when the answer fails afterwards)."""
    audit.record(
        "security",
        event,
        current_username(),
        screen=screen,
        method=request.method,
        path=request.path,
        record=record,
        status=200,
        ip=client_ip(),
        details=details,
    )


def _hook(audit: AuditService):
    def keep(response):
        path = request.path
        if not path.startswith("/api/") and not path.startswith("/cgi-bin/"):
            return response
        args = dict(request.view_args or {})
        if response.status_code == 403 and request.endpoint != "auth.login":
            audit.record(
                "security",
                "access_denied",
                current_username(),
                method=request.method,
                path=path,
                status=403,
                ip=client_ip(),
            )
            return response
        if request.method not in WRITES or response.status_code >= 400:
            return response
        what = screen_action(request.endpoint, request.method, args)
        if what is None:
            return response
        answer = response.get_json(silent=True) if response.is_json else None
        details = {"sent": request.get_json(silent=True)} if request.is_json else {}
        if (request.endpoint or "").startswith("records.") and isinstance(answer, dict) and answer.get("cResModel"):
            # the record of an activity: once deleted, only this tells whose texts were sent (0045 C9)
            details["about"] = {"cResModel": answer["cResModel"], "iResId": answer.get("iResId")}
        audit.record(
            "change",
            what[1],
            current_username(),
            screen=what[0],
            method=request.method,
            path=path,
            record=record_of(args, answer),
            status=response.status_code,
            ip=client_ip(),
            details=details,
        )
        return response

    return keep


def register(app: Flask, c: Container) -> AuditService:
    def login_account(name: str) -> int | None:
        users = c.get("user_repository") if "user_repository" in c else None
        if users is None:
            return None
        with database.session_scope() as s:
            u = users.by_login(s, name)
            return int(u.account_id) if u is not None else None

    audit = c.register("audit", AuditService(caller_context, login_account))
    app.after_request(_hook(audit))
    bp = Blueprint("audit", __name__)

    @bp.route("/api/audit")
    def audit_list():
        return jsonify(audit.page(request.args, caller_account()))

    @bp.route("/api/audit/filters")
    def audit_filters():
        return jsonify(audit.filters(caller_account()))

    @bp.route("/api/audit/export")
    def audit_export():
        data = audit.export(request.args, caller_account(), text(request.args.get("lang")) or "en")
        filters = {k: v for k, v in request.args.items() if k in ("from", "to", "user", "kind", "event", "screen", "q")}
        record_access(audit, "audit_exported", "admin.audit", filters=filters)
        return send_file(
            io.BytesIO(data),
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            as_attachment=True,
            download_name="audit-log.xlsx",
        )

    app.register_blueprint(bp)
    return audit
