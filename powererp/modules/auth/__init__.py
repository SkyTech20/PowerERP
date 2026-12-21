"""Login, users and access control.

Who needs what (docs/decisions/0005):
  /  and  /assets/*            open (the page shows the login screen itself)
  /api/health, /api/auth/*     open
  /api/*                       a logged-in user (session cookie), with the permission of the route for the user's
                               role (powererp/core/permissions.py: own account, lookups and dashboard for everyone;
                               users, backups, settings and demo data for the administrator role; every other
                               route the "<screen>:<action>" it needs); or the API key, for every route except
                               the administrator ones (ADMIN_ENDPOINTS: 403)
  PowerERP web services        the X-API-Key header with ERP_API_KEY; without ERP_API_KEY they answer 401,
  (/cgi-bin/..., used by SkyAI) unless ERP_POWERWARE_OPEN=1 (local development only: open to anyone); or an Agent Key

Agent Keys (docs/decisions/0034): "Authorization: Bearer perp_ak_..." (a key created in Administration > API keys)
makes the request act as the administrator "agent:<name>" (current_is_admin() and current_can() are True): every
route a logged-in administrator may call, and /cgi-bin/, except the routes that manage the keys, save the backup
settings or download a backup file (SESSION_ADMIN_ENDPOINTS: 403). An unknown, revoked or expired key: 401 invalid_key; too many failures from one
address: 429 too_many_attempts; over ERP_AGENT_RATE_LIMIT a minute: 429 rate_limited with Retry-After. No CSRF check
(no cookie). A valid X-API-Key is checked first and keeps its own rules.

CSRF: a POST / PUT / PATCH / DELETE authenticated by the session cookie needs the header
X-Requested-With: PowerERP (static/js/core.js api() sends it), or an Origin / Referer of this host; else 403 "csrf".
Calls with the API key and the PowerERP web services (/cgi-bin/) do not use the cookie and are not checked.

ERP_API_KEY lets SkyAI and scripts call the ERP without a session (in SkyAI: APIs > Authentication "API Key",
header X-API-Key). Inside the routes the API key is not an administrator (current_is_admin() is False), see
docs/decisions/0014. The first start creates the administrator ERP_ADMIN_USER (default "admin") with
ERP_ADMIN_PASSWORD; without it a random password is generated and written to instance/initial-admin-password.txt
(ERP_ADMIN_PASSWORD_FILE), never to the log.

Sessions (docs/decisions/0014): the cookie keeps the user id and the user's session_version ("sv"); a logout, a
password change or a deactivation adds 1 to it, which ends every session of the user. Login and second signature:
see service.py (lockout, throttle of the address, same answer for an unknown user).
"""

from __future__ import annotations

import hmac
import logging
import os
import time
from datetime import timedelta
from urllib.parse import urlsplit

from flask import Blueprint, Flask, current_app, g, has_request_context, jsonify, request, session
from flask.globals import request_ctx

from powererp.container import Container, container_of
from powererp.core import permissions
from powererp.core.http import json_payload
from powererp.core.pagination import page_when_asked
from powererp.core.security import current_username
from powererp.core.values import text

from .roles import RoleService
from .service import FAILURE_EVENTS, AuthError, AuthService, UserRepository, UserService, public

__all__ = [
    "AuthError",
    "AuthService",
    "RoleService",
    "UserRepository",
    "UserService",
    "current_agent",
    "current_user",
    "register",
    "role_lookup",
]

PW_PREFIX = "/cgi-bin/"
OPEN_PATHS = permissions.OPEN_PATHS  # answered before any authentication (powererp/core/permissions.py)
WRITES = frozenset({"POST", "PUT", "PATCH", "DELETE"})
CSRF_HEADER = "X-Requested-With"
CSRF_VALUE = "PowerERP"

logger = logging.getLogger(__name__)


def current_user() -> dict | None:
    """The logged-in user (a dict, with the password hash), or None. Clears the session of a user who is gone,
    inactive, or whose sessions were ended (logout elsewhere, password changed: session_version). Read once per
    request. RuntimeError outside a request."""
    uid = session.get("uid")
    if not uid:
        return None
    if "_erp_user" in g:
        return g._erp_user
    row = container_of(current_app).get("auth").session_user(int(uid), int(session.get("sv") or 0))
    if row is None:
        session.clear()
    g._erp_user = row
    return row


def _start_session(uid: int, version: int) -> None:
    session.clear()
    session.permanent = True
    session["uid"], session["sv"] = uid, version
    g.pop("_erp_user", None)


def _current_user_id() -> int | None:
    """The id of the logged-in user of this request (None without one, e.g. an Agent Key)."""
    user = current_user()
    return int(user["id"]) if user else None


def _keep_session_after_commit(uid: int, version: int) -> None:
    """This session goes on with a new session number (own password changed), once the change is saved:
    _apply_new_session runs after the commit of the request. If the commit fails the cookie keeps the old number,
    which the database still has."""
    g._erp_next_session = (uid, version)


def _apply_new_session(response):
    pending = g.pop("_erp_next_session", None)
    if pending is not None and response.status_code < 400:
        _start_session(*pending)
    return response


def api_key_ok() -> bool:
    key = os.environ.get("ERP_API_KEY", "")
    sent = request.headers.get("X-API-Key", "")
    return bool(key) and hmac.compare_digest(sent.encode(), key.encode())


def bearer_token() -> str | None:
    """The token of "Authorization: Bearer <token>", else None."""
    value = request.headers.get("Authorization", "")
    if value[:7].lower() != "bearer ":
        return None
    return value[7:].strip()


def current_agent() -> dict | None:
    """The Agent Key of this request ({"id", "name", "prefix"}) once the guard admitted it, else None."""
    if not has_request_context():
        return None
    return g.get("_erp_agent")


def _agent_guard(token: str):
    """A request with an Agent Key: 401 / 429 when refused; else it acts as the administrator "agent:<name>"."""
    from powererp.modules.audit import client_ip

    g._erp_agent_t0 = time.perf_counter()
    # the key is the caller, never a session cookie sent along: the request gets a null session (read as empty, never
    # saved; a write raises), so no route can read the cookie's user id or change the cookie
    request_ctx.session = current_app.session_interface.make_null_session(current_app)
    g._erp_user = None
    decision = container_of(current_app).get("agent_keys").admit(token, client_ip())
    if decision.agent is not None:
        g._erp_agent = decision.agent
    if decision.error:
        response = jsonify({"error": decision.error})
        response.status_code = decision.status
        if decision.retry_after:
            response.headers["Retry-After"] = str(decision.retry_after)
        return response
    if request.endpoint in permissions.PERSON_ENDPOINTS:
        return jsonify({"error": "unauthorized"}), 401  # a person's own account: a key has no person
    if request.endpoint in permissions.SESSION_ADMIN_ENDPOINTS:
        return jsonify({"error": "forbidden"}), 403  # a logged-in administrator only (keys, backup folder and files)
    return None


def powerware_open() -> bool:
    """ERP_POWERWARE_OPEN=1 without ERP_API_KEY: the PowerERP web services (/cgi-bin/) answer anyone (local development)."""
    return os.environ.get("ERP_POWERWARE_OPEN", "").strip() == "1" and not os.environ.get("ERP_API_KEY")


def same_origin() -> bool:
    """The X-Requested-With header of the screens, or an Origin / Referer of this scheme and host."""
    if request.headers.get(CSRF_HEADER, "") == CSRF_VALUE:
        return True
    source = request.headers.get("Origin") or request.headers.get("Referer") or ""
    if not source or source == "null":
        return False
    parts = urlsplit(source)
    return parts.scheme.lower() == request.scheme.lower() and parts.netloc.lower() == request.host.lower()


def guard():
    """Access control of every request (see the table at the top)."""
    path = request.path
    if request.method == "OPTIONS" or path in OPEN_PATHS or path.startswith("/assets/"):
        return None
    if path.startswith(PW_PREFIX):
        # SkyAI calls these without a session, with the API key; closed when no key is set (unless opted out)
        if api_key_ok() or powerware_open():
            return None
        token = bearer_token()
        if token is not None:
            return _agent_guard(token)
        return jsonify({"error": "unauthorized"}), 401
    if api_key_ok():
        if request.endpoint in permissions.PERSON_ENDPOINTS:
            return jsonify({"error": "unauthorized"}), 401  # a person's own account: the API key has no person
        if request.endpoint in permissions.ADMIN_ENDPOINTS:
            return jsonify({"error": "forbidden"}), 403  # users, roles, backups, demo data: a logged-in admin
        return None
    token = bearer_token()
    if token is not None:
        return _agent_guard(token)
    user = current_user()
    if user is None:
        return jsonify({"error": "unauthorized"}), 401
    if request.method in WRITES and not same_origin():
        return jsonify({"error": "csrf"}), 403
    if not permissions.allowed(
        request.endpoint, request.method, request.view_args or {}, user["permissions"], user["is_admin"]
    ):
        return jsonify({"error": "forbidden"}), 403
    return None


def _paged_users(rows):
    """Users list: search q, f_<field> filters, sort (username by default, ignoring case), pages."""
    q = text(request.args.get("q")).lower()
    if q:
        rows = [r for r in rows if any(q in text(r[f]).lower() for f in ("username", "name", "email"))]
    for key, val in request.args.items():
        if key.startswith("f_") and val != "":
            rows = [r for r in rows if text(r.get(key[2:])).lower() == val.lower()]
    sort = request.args.get("sort") or "username"
    rows.sort(key=lambda r: text(r.get(sort)).lower(), reverse=request.args.get("dir") == "desc")
    try:
        size = max(1, min(int(request.args.get("size", 25)), 500))
        page = max(1, int(request.args.get("page", 1)))
    except ValueError:
        size, page = 25, 1
    start = (page - 1) * size
    return {"total": len(rows), "page": page, "size": size, "items": rows[start : start + size]}


def _me(user: dict) -> dict:
    """The logged-in user with the permissions of their role: what the menu and the screens show (the server
    checks every call again)."""
    perms = permissions.all_permissions() if user["is_admin"] else permissions.clean(user["permissions"])
    return {**public(user), "permissions": perms}


def _blueprint(auth: AuthService, users: UserService, roles: RoleService) -> Blueprint:
    bp = Blueprint("auth", __name__)

    @bp.route("/api/health")
    def health():
        return jsonify({"ok": True})

    @bp.route("/api/auth/login", methods=["POST"])
    def login():
        p = json_payload()
        uid = auth.login(text(p.get("username")), p.get("password") or "")
        me = users.get(uid)
        _start_session(uid, int(me["session_version"]))
        return jsonify(_me(me))

    @bp.route("/api/auth/logout", methods=["POST"])
    def logout():
        """Signs out: ends every session of the user (this browser and the others), see docs/decisions/0014."""
        user = current_user()
        if user is not None:
            auth.end_sessions(user)
            auth.audit("logout", user["username"])
        session.clear()
        g.pop("_erp_user", None)
        return jsonify({"ok": True})

    @bp.route("/api/auth/me")
    def me():
        user = current_user()
        if user is None:
            return jsonify({"error": "unauthorized"}), 401
        return jsonify(_me(user))

    @bp.route("/api/auth/password", methods=["POST"])
    def change_password():
        """The logged-in user changes their own password."""
        user = current_user()
        if user is None:
            raise AuthError("unauthorized", status=401)
        p = json_payload()
        version = auth.change_password(user, p.get("current") or "", p.get("password") or "")
        _keep_session_after_commit(int(user["id"]), version)  # this session goes on; the others end
        return jsonify({"ok": True})

    @bp.route("/api/auth/lang", methods=["POST"])
    def set_lang():
        """Remember the language the logged-in user picked."""
        user = current_user()
        if user is None:
            raise AuthError("unauthorized", status=401)
        auth.set_lang(user, text(json_payload().get("lang")))
        return jsonify({"ok": True})

    @bp.route("/api/users", methods=["GET", "POST"])
    def users_collection():
        if request.method == "GET":
            return jsonify(_paged_users(users.list()))
        return jsonify(users.create(json_payload(), by_agent=current_agent() is not None)), 201

    @bp.route("/api/users/<int:user_id>", methods=["GET", "PUT", "DELETE"])
    def users_item(user_id):
        existing = users.get(user_id)
        if request.method == "GET":
            return jsonify(public(existing))
        if request.method == "DELETE":
            users.delete(user_id, _current_user_id())
            return jsonify({"ok": True})
        row = users.update(user_id, json_payload(), by_agent=current_agent() is not None)
        if user_id == _current_user_id():  # own password changed here: this session goes on
            _keep_session_after_commit(user_id, int(users.get(user_id)["session_version"]))
        return jsonify(row)

    @bp.route("/api/users/<int:user_id>/unlock", methods=["POST"])
    def user_unlock(user_id):
        row = users.unlock(user_id)
        auth.audit("unlocked", row["username"], by=current_username())
        return jsonify(row)

    @bp.route("/api/permissions")
    def permission_catalog():
        """The screens and actions a role can be given (Administration > Roles)."""
        return jsonify(roles.catalog())

    @bp.route("/api/roles", methods=["GET", "POST"])
    def roles_collection():
        if request.method == "GET":
            # every role unless page / size are asked (the Roles screen shows them all)
            return jsonify(page_when_asked(roles.rows(), request.args))
        return jsonify(roles.create(json_payload())), 201

    @bp.route("/api/roles/<code>", methods=["GET", "PUT", "DELETE"])
    def roles_item(code):
        if request.method == "GET":
            return jsonify(roles.get(code))
        if request.method == "DELETE":
            roles.delete(code)
            return jsonify({"ok": True})
        return jsonify(roles.update(code, json_payload()))

    @bp.route("/api/roles/<code>/history")
    def role_history(code):
        roles.get(code)  # 404 when unknown
        return jsonify(roles.history(code))

    return bp


def role_lookup(roles: RoleService):
    """Active roles for the Role field of the users: code + description in the language of the screen."""

    def fn():
        en = request.args.get("lang") == "en"
        return [
            {"code": r["cCode"], "label": (r["cDescEN"] if en and r["cDescEN"] else r["cDescFR"])}
            for r in roles.rows()
            if r["lActive"]
        ], 200

    return fn


def register(app: Flask, c: Container) -> None:
    from powererp.modules.audit import client_ip

    trail = c.get("audit")

    def security(event: str, username: str, **details) -> None:
        trail.record(
            "security", event, username, method=request.method, path=request.path, ip=client_ip(), details=details
        )

    def failures(ip: str, since) -> int:
        return trail.count_since(FAILURE_EVENTS, ip, since)

    repo = c.register("user_repository", UserRepository())
    auth = c.register("auth", AuthService(repo, security, failures, client_ip))
    users = c.register("users", UserService(repo))
    roles = c.register("roles", RoleService(current_username))
    routes_only = app.config.get("ROUTES_ONLY")  # factory.routes_app: the routes only, no database
    app.config.update(
        SECRET_KEY="routes-only" if routes_only else auth.secret_key(),
        # Own cookie name: SkyAI is served from the same host.
        SESSION_COOKIE_NAME="powererp_session",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("ERP_COOKIE_SECURE") == "1",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
    )
    if not routes_only:
        auth.ensure_admin()
    if powerware_open():
        logger.warning("PowerERP: ERP_POWERWARE_OPEN=1, no ERP_API_KEY: /cgi-bin/ is open to anyone")
    app.before_request(guard)
    # registered before the commit hook of powererp.database.init_app, so it runs after the commit
    app.after_request(_apply_new_session)
    app.register_blueprint(_blueprint(auth, users, roles))
