"""Login, users and access control.

Who needs what (docs/decisions/0005, 0038):
  /  and  /assets/*            open (the page shows the login screen itself)
  permissions.OPEN_PATHS       open: health, login, logout, me, and the password reset / invitation links
  /api/*                       a logged-in user (session cookie), with the permission of the route for the user's
                               role (powererp/core/permissions.py: own account, lookups and dashboard for everyone;
                               users, backups, settings and demo data for the administrator role; every other
                               route the "<screen>:<action>" it needs); or the API key (single tenancy only), for
                               every route except the administrator ones (ADMIN_ENDPOINTS: 403)
  /api/platform/*              the platform operator only (users.platform_role = operator), with its session: an
                               account administrator and every key get 403
  PowerERP web services        the X-API-Key header with ERP_API_KEY; without ERP_API_KEY they answer 401,
  (/cgi-bin/..., used by SkyAI) unless ERP_POWERWARE_OPEN=1 (local development only: open to anyone); or an Agent Key

ERP_TENANCY=saas (0038 section 6): ERP_API_KEY and ERP_POWERWARE_OPEN are refused (401; a warning at start-up when
set): SkyAI uses an Agent Key with scope "services" there.

Agent Keys (docs/decisions/0034, 0038): "Authorization: Bearer perp_ak_..." (a key created in Administration > API
keys). scope "admin" (the default) makes the request act as the administrator "agent:<name>" (current_is_admin() and
current_can() are True): every route a logged-in administrator may call, and /cgi-bin/, except the routes that manage
the keys, save the backup settings or download a backup file (SESSION_ADMIN_ENDPOINTS: 403). scope "services" has the
rules of ERP_API_KEY (0005): every route but the administrator ones (ADMIN_ENDPOINTS: 403), never an administrator.
A key works in its account: its company and branch by default, another one of the account with X-Company / X-Branch.
An unknown, revoked or expired key: 401 invalid_key; too many failures from one address: 429 too_many_attempts; over
ERP_AGENT_RATE_LIMIT a minute: 429 rate_limited with Retry-After. No CSRF check (no cookie). A valid X-API-Key is
checked first and keeps its own rules.

The tenant (0038 section 2): once the caller is known the guard resolves the company / branch of the request
(tenant.resolve_request: the X-Company / X-Branch headers checked against what the caller may use, 403
context_forbidden / no_branch); the account routes (this blueprint, permissions.ACCOUNT_ENDPOINTS) answer without a
branch. In SaaS it also checks the caller's account (closed: 401; suspended or closing: every write but the account
routes 403 account_suspended). For a person, in both modes, the legal gate (the container's "legal" service: 403
policy_acceptance_required with the versions to accept, except this blueprint and /api/legal/*; nothing published:
no gate, so a single-client server is gated only once its operator publishes a policy).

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

Mail links (invitations, password reset): ERP_PUBLIC_URL (e.g. https://erp.example.ca), never the Host header of the
request (a forged Host would send the token elsewhere); without it they answer 503 mail_not_configured (detail
ERP_PUBLIC_URL). The links open <ERP_PUBLIC_URL>/signup.html#invite=<token> and #reset=<token> (the fragment is never
sent to a server nor written in an access log).

Hooks of other modules, read from the container when registered:
  "limits"    callable (account_id, key) -> int | None  the limit of an account (SaaS only; None = unlimited)
  "legal"     missing(accepted), record(...), pending(user_id) -> [{policy, version}]   (decision 0038 section 4b)
  "captcha"   check(token, ip)                          Turnstile on the password-reset request
  "me_parts"  a list this module registers: functions (user) -> dict merged into GET /api/auth/me (entitlements)
"""

from __future__ import annotations

import hmac
import logging
import os
import time
from collections.abc import Callable
from datetime import timedelta
from typing import Any
from urllib.parse import urlsplit

import click
from flask import Blueprint, Flask, current_app, g, has_request_context, jsonify, request, session
from flask.globals import request_ctx

from powererp import config, database, settings
from powererp.container import Container, container_of
from powererp.core import entitlements, permissions, tenant
from powererp.core import mail as mail_core
from powererp.core.errors import AppError
from powererp.core.http import json_payload
from powererp.core.pagination import page_when_asked
from powererp.core.security import current_username
from powererp.core.values import text

from .roles import RoleService
from .roles import presets as role_presets_list
from .service import (
    CLOSED,
    FAILURE_EVENTS,
    AuthError,
    AuthService,
    DetailError,
    UserRepository,
    UserService,
    make_operator,
    public,
)

__all__ = [
    "AuthError",
    "AuthService",
    "RoleService",
    "UserRepository",
    "UserService",
    "current_agent",
    "current_user",
    "public_page",
    "register",
    "role_lookup",
    "sign_in_after_commit",
]

PW_PREFIX = "/cgi-bin/"
PLATFORM_PREFIX = "/api/platform/"
OPEN_PATHS = permissions.OPEN_PATHS  # answered before any authentication (powererp/core/permissions.py)
WRITES = frozenset({"POST", "PUT", "PATCH", "DELETE"})
CSRF_HEADER = "X-Requested-With"
CSRF_VALUE = "PowerERP"
SERVICES = "services"  # the scope of an Agent Key with the rules of ERP_API_KEY
OPERATOR = "operator"
SUSPENDED = ("suspended", "closing")
LINK_PAGE = "/signup.html"  # the public page of the links (sign-up, invitation, password reset)

logger = logging.getLogger(__name__)


def current_user() -> dict | None:
    """The logged-in user (a dict, with the password hash), or None. Clears the session of a user who is gone,
    inactive, deleted, of a closed account, or whose sessions were ended (logout elsewhere, password changed:
    session_version). Read once per request. RuntimeError outside a request."""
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


def sign_in_after_commit(uid: int, version: int) -> None:
    """Sign this user in once the request is committed (the sign-up's verification, docs/decisions/0038 §4)."""
    _keep_session_after_commit(uid, version)


def _apply_new_session(response):
    pending = g.pop("_erp_next_session", None)
    if pending is not None and response.status_code < 400:
        _start_session(*pending)
    return response


def api_key_ok() -> bool:
    """A valid X-API-Key (ERP_API_KEY). Never in SaaS mode: one key for every account would cross them (0038)."""
    key = os.environ.get("ERP_API_KEY", "")
    if not key or config.is_saas():
        return False
    sent = request.headers.get("X-API-Key", "")
    return hmac.compare_digest(sent.encode(), key.encode())


def bearer_token() -> str | None:
    """The token of "Authorization: Bearer <token>", else None."""
    value = request.headers.get("Authorization", "")
    if value[:7].lower() != "bearer ":
        return None
    return value[7:].strip()


def current_agent() -> dict | None:
    """The Agent Key of this request ({"id", "name", "prefix", "scope", "account_id"}) once the guard admitted it,
    else None."""
    if not has_request_context():
        return None
    return g.get("_erp_agent")


def _agent_guard(token: str):
    """A request with an Agent Key: 401 / 429 when refused; else it acts as "agent:<name>" (an administrator with
    scope admin, a service caller with scope services)."""
    from powererp.modules.audit import client_ip

    g._erp_agent_t0 = time.perf_counter()
    # the key is the caller, never a session cookie sent along: the request gets a null session (read as empty, never
    # saved; a write raises), so no route can read the cookie's user id or change the cookie
    request_ctx.session = current_app.session_interface.make_null_session(current_app)
    g._erp_user = None
    decision = container_of(current_app).get("agent_keys").admit(token, client_ip())
    if decision.agent is not None:
        g._erp_agent = {**decision.agent, "scope": decision.scope, "account_id": decision.account_id}
    if decision.error:
        response = jsonify({"error": decision.error})
        response.status_code = decision.status
        if decision.retry_after:
            response.headers["Retry-After"] = str(decision.retry_after)
        return response
    if request.endpoint in permissions.PERSON_ENDPOINTS:
        return jsonify({"error": "unauthorized"}), 401  # a person's own account: a key has no person
    if request.endpoint in permissions.SESSION_ADMIN_ENDPOINTS or request.path.startswith(PLATFORM_PREFIX):
        return jsonify({"error": "forbidden"}), 403  # a logged-in administrator / operator only
    if decision.scope == SERVICES and request.endpoint in permissions.ADMIN_ENDPOINTS:
        return jsonify({"error": "forbidden"}), 403  # the rules of ERP_API_KEY (0005)
    return None


def powerware_open() -> bool:
    """ERP_POWERWARE_OPEN=1 without ERP_API_KEY: the PowerERP web services (/cgi-bin/) answer anyone (local
    development; never in SaaS mode)."""
    return (
        os.environ.get("ERP_POWERWARE_OPEN", "").strip() == "1"
        and not os.environ.get("ERP_API_KEY")
        and not config.is_saas()
    )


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
    if request.method == "OPTIONS" or permissions.is_open_path(path) or path.startswith("/assets/"):
        return None
    if path.startswith(PW_PREFIX):
        # SkyAI calls these without a session, with the API key; closed when no key is set (unless opted out)
        if api_key_ok() or powerware_open():
            return None
        token = bearer_token()
        if token is not None:
            return _agent_guard(token) or _context()
        return jsonify({"error": "unauthorized"}), 401
    if api_key_ok():
        if request.endpoint in permissions.PERSON_ENDPOINTS:
            return jsonify({"error": "unauthorized"}), 401  # a person's own account: the API key has no person
        if request.endpoint in permissions.ADMIN_ENDPOINTS or path.startswith(PLATFORM_PREFIX):
            return jsonify({"error": "forbidden"}), 403  # users, roles, backups, demo data: a logged-in admin
        return None
    token = bearer_token()
    if token is not None:
        return _agent_guard(token) or _context()
    user = current_user()
    if user is None:
        return jsonify({"error": "unauthorized"}), 401
    if request.method in WRITES and not same_origin():
        return jsonify({"error": "csrf"}), 403
    if path.startswith(PLATFORM_PREFIX):
        if user.get("platform_role") != OPERATOR:
            return jsonify({"error": "forbidden"}), 403  # the platform operator only, never an account admin
    elif not permissions.allowed(
        request.endpoint, request.method, request.view_args or {}, user["permissions"], user["is_admin"]
    ):
        return jsonify({"error": "forbidden"}), 403
    return _context()


def _account_route() -> bool:
    """The routes of one's own account: they answer without a branch and while the account is suspended."""
    return (
        request.blueprint == "auth"
        or request.path.startswith(PLATFORM_PREFIX)
        or (request.endpoint or "") in getattr(permissions, "ACCOUNT_ENDPOINTS", ())
    )


def _context():
    """After authentication (0038 section 2): the tenant of the request, then in SaaS the account's status and the
    legal gate. An AppError raised here is answered by the error handler (403 context_forbidden / no_branch...)."""
    account_route = _account_route()
    tenant.resolve_request(require_branch=not account_route)
    if not config.is_saas():
        _legal_gate()  # single mode too, once a policy is published (nothing published: no gate)
        entitlements.gate()  # single mode: only the operator's platform routes are gated
        return None
    user = g.get("_erp_user")
    agent = g.get("_erp_agent")
    if user:
        status = user.get("account_status") or ""
    else:
        status = container_of(current_app).get("user_repository").account_status(int(agent["account_id"]))
    if status == CLOSED:
        return jsonify({"error": "unauthorized"}), 401
    if status in SUSPENDED and request.method in WRITES and not account_route:
        return jsonify({"error": "account_suspended"}), 403
    _legal_gate()
    entitlements.gate()  # the plans of the account (decision 0038 §5): 403 module_locked / module_read_only
    return None


def _legal_gate() -> None:
    """The legal gate (decision 0038 §4b): a person (a session; a key has no person) whose accepted version of a
    required policy is older than the one in effect gets 403 policy_acceptance_required (detail: [{policy,
    version}]) on every route but /api/auth/* (sign-in, me, sign-out, context, password, invite...), /api/health
    and the legal blueprint. The rest of the auth blueprint (users, roles, permissions) is gated like any route.
    No version in effect: no gate. The platform operator is never gated (the policies are the clients' terms)."""
    user = g.get("_erp_user")
    if not user or request.blueprint == "legal" or _legal_open_path(request.path):
        return
    if user.get("platform_role") == OPERATOR:
        return  # the platform operator runs the service: the client terms are not theirs to accept
    legal = _optional("legal")
    pending = legal.pending(int(user["id"])) if legal is not None else []
    if pending:
        detail = [{"policy": p["policy"], "version": p["version"]} for p in pending]
        raise DetailError("policy_acceptance_required", status=403, info=detail)


def _legal_open_path(path: str) -> bool:
    """The paths a person who has not accepted the policies in effect can still reach (besides /api/legal/*)."""
    return path == "/api/health" or path.startswith(("/api/auth/", "/api/legal/"))


def _optional(name: str) -> Any:
    c = container_of(current_app)
    return c.get(name) if name in c else None


def public_page() -> str:
    """The public page the mailed links open: ERP_PUBLIC_URL + /signup.html. 503 mail_not_configured (detail
    ERP_PUBLIC_URL) when it is not set or not an http(s) address: never the Host header of the request."""
    base = os.environ.get("ERP_PUBLIC_URL", "").strip().rstrip("/")
    if not base or urlsplit(base).scheme not in ("http", "https") or not urlsplit(base).netloc:
        raise mail_core.not_configured(detail="ERP_PUBLIC_URL")
    return base + LINK_PAGE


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


def _where(user: dict) -> dict:
    """The account, the company / branch of the request and the companies / branches the user may use (the switcher):
    never one outside its list (0038 section 1). company / branch null when the user has no branch left."""
    t = tenant.resolve_request(require_branch=False)
    found = tenant.allowed()
    repo = container_of(current_app).get("user_repository")
    s = database.current()
    companies = list(found.companies) if found is not None else []
    company_names, branch_names = repo.names(
        s, [c.id for c in companies], [b.id for c in companies for b in c.branches]
    )
    account_id = found.account_id if found is not None else int(user["account_id"])
    return {
        "account": repo.account(s, account_id),
        "company": company_names.get(t.company_id) if t is not None else None,
        "branch": branch_names.get(t.branch_id) if t is not None and t.branch_id is not None else None,
        "companies": [
            {
                **company_names[c.id],
                "branches": [branch_names[b.id] for b in c.branches if b.active and b.id in branch_names],
            }
            for c in companies
            if c.id in company_names
        ],
        "allCompanies": bool(user.get("all_companies", True)),
        "platform": user.get("platform_role") == OPERATOR,
        "tenancy": config.tenancy(),
    }


def _me(user: dict) -> dict:
    """The logged-in user with the permissions of their role, where it works and what it may switch to: what the
    menu and the screens show (the server checks every call again). The parts other modules registered
    (container "me_parts": entitlements...) are merged in."""
    perms = permissions.all_permissions() if user["is_admin"] else permissions.clean(user["permissions"])
    body = {**public(user), "permissions": perms, **_where(user)}
    for part in container_of(current_app).get("me_parts"):
        body.update(part(user))
    return body


def _blueprint(auth: AuthService, users: UserService, roles: RoleService) -> Blueprint:
    bp = Blueprint("auth", __name__)

    @bp.route("/api/health")
    def health():
        return jsonify({"ok": True})

    @bp.route("/api/auth/login", methods=["POST"])
    def login():
        """`username`: the user name (single tenancy) or the verified e-mail."""
        p = json_payload()
        uid = auth.login(text(p.get("username")), p.get("password") or "")
        row = auth.repo.get(uid, database.current())
        if row is None:
            raise AuthError("bad_login", status=401)
        _start_session(uid, int(row["session_version"]))
        user = current_user()
        if user is None:  # e.g. the account closed between the check and now
            raise AuthError("bad_login", status=401)
        return jsonify(_me(user))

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

    @bp.route("/api/auth/context", methods=["POST"])
    def context():
        """The company / branch this tab works in (the switcher): the `me` body. remember: the user starts there next
        time. 403 context_forbidden outside what the user may use; 409 inactive/branchId."""
        user = current_user()
        if user is None:
            raise AuthError("unauthorized", status=401)
        p = json_payload()
        company_id, branch_id = p.get("companyId"), p.get("branchId")
        if not isinstance(company_id, int) or isinstance(company_id, bool):
            raise AuthError("required" if company_id in (None, "") else "invalid_value", "companyId")
        if branch_id is not None and (not isinstance(branch_id, int) or isinstance(branch_id, bool)):
            raise AuthError("invalid_value", "branchId")
        t = tenant.switch(company_id, branch_id)
        if p.get("remember") is True:
            auth.remember_branch(user, t.branch_id)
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

    @bp.route("/api/auth/marketing-consent", methods=["PUT"])
    def marketing_consent():
        """CASL: the logged-in user's consent to marketing e-mails {consent: true | false}."""
        user = current_user()
        if user is None:
            raise AuthError("unauthorized", status=401)
        auth.set_marketing_consent(user, json_payload().get("consent"))
        return "", 204

    @bp.route("/api/auth/password-reset", methods=["POST"])
    def password_reset():
        """Open: e-mails a reset link to the user of this e-mail (the same answer whether it is known or not)."""
        p = json_payload()
        auth.request_reset(text(p.get("email")), p.get("captcha"))
        return jsonify({"status": "reset_sent"}), 202

    @bp.route("/api/auth/password-reset/confirm", methods=["POST"])
    def password_reset_confirm():
        """Open: the new password of a reset link; every session of the user ends."""
        p = json_payload()
        auth.confirm_reset(p.get("token"), p.get("password") or "")
        return "", 204

    @bp.route("/api/auth/invite/accept", methods=["POST"])
    def invite_accept():
        """Open: the invited user chooses its password (and accepts the policies); then it is signed in."""
        p = json_payload()
        uid, version = auth.accept_invite(
            p.get("token"),
            p.get("password") or "",
            p.get("accepted"),
            text(p.get("locale")),
            p.get("marketingConsent"),
            request.headers.get("User-Agent", "")[:500],
        )
        _keep_session_after_commit(uid, version)  # signed in once the acceptance is saved
        return "", 204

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
            users.delete(user_id, _current_user_id(), by_agent=current_agent() is not None)
            return jsonify({"ok": True})
        row = users.update(user_id, json_payload(), by_agent=current_agent() is not None, me_id=_current_user_id())
        if user_id == _current_user_id():  # own password changed here: this session goes on
            _keep_session_after_commit(user_id, int(users.get(user_id)["session_version"]))
        return jsonify(row)

    @bp.route("/api/users/<int:user_id>/unlock", methods=["POST"])
    def user_unlock(user_id):
        row = users.unlock(user_id, by_agent=current_agent() is not None)
        auth.audit("unlocked", row["username"], by=current_username())
        return jsonify(row)

    @bp.route("/api/users/<int:user_id>/invite", methods=["POST"])
    def user_invite(user_id):
        row = users.resend_invite(user_id, by_agent=current_agent() is not None)
        auth.audit("invite_sent", row["username"], by=current_username())
        return jsonify({"status": "invitation_sent"}), 202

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

    @bp.route("/api/v1/roles/presets")
    def role_presets():
        """The role presets (sales rep, manager, finance, marketing, owner): POST /api/roles with cPreset."""
        return jsonify(role_presets_list())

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


def _cli(app: Flask) -> None:
    @app.cli.command("platform-operator")
    @click.argument("email")
    @click.option("--create", is_flag=True, help="Create the user in the platform's own account when nobody has it.")
    @click.option("--name", default="", help="Name of the user created.")
    @click.option("--username", default="", help="User name of the user created (default: the e-mail's local part).")
    @click.option("--revoke", is_flag=True, help="Take the operator role back.")
    def platform_operator(email: str, create: bool, name: str, username: str, revoke: bool) -> None:
        """Gives the platform operator role (Platform > ...) to the user with this e-mail (docs/decisions/0038)."""
        extra = None
        if create and not revoke:
            password = click.prompt("Password of the new user", hide_input=True, confirmation_prompt=True)
            extra = {"name": name, "username": username, "password": password}
        try:
            done = make_operator(email, extra, revoke=revoke)
        except (ValueError, AppError) as e:
            raise click.ClickException(str(e) if isinstance(e, ValueError) else f"{e.code} {e.field or ''}") from None
        verb = "is no longer" if revoke else "is now"
        made = " (created)" if done["created"] else ""
        click.echo(f"{done['username']}{made} of account {done['account_id']} {verb} a platform operator")


def register(app: Flask, c: Container) -> None:
    from powererp.modules.audit import client_ip

    trail = c.get("audit")

    def security(event: str, username: str, account_id: int | None = None, **details) -> None:
        trail.record(
            "security",
            event,
            username,
            method=request.method,
            path=request.path,
            ip=client_ip(),
            details=details,
            account_id=account_id,
        )

    def failures(ip: str, since) -> int:
        return trail.count_since(FAILURE_EVENTS, ip, since)

    def optional(name: str) -> Any:
        return c.get(name) if name in c else None

    def limits(account_id: int, key: str) -> int | None:
        fn: Callable[[int, str], int | None] | None = optional("limits")
        return fn(account_id, key) if fn is not None and config.is_saas() else None  # single tenancy: no limit

    mailer = c.register("mail", mail_core.MailService(settings.get_setting))
    c.register("me_parts", [])
    repo = c.register("user_repository", UserRepository())
    auth = c.register(
        "auth", AuthService(repo, security, failures, client_ip, mailer=mailer, links=public_page, optional=optional)
    )

    def owner_of(account_id: int) -> int | None:
        """The owner of the account (the trial module, registered later: "owners"); None on a single-client server."""
        return c.get("owners").owner_of(account_id) if "owners" in c else None

    users = c.register("users", UserService(repo, limits, mailer, public_page, current_username, owner_of))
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
        try:
            mailer.purge_log()  # mail_log is kept 90 days
        except Exception:
            logger.exception("PowerERP: purge of the mail log failed")
    if powerware_open():
        logger.warning("PowerERP: ERP_POWERWARE_OPEN=1, no ERP_API_KEY: /cgi-bin/ is open to anyone")
    if config.is_saas() and os.environ.get("ERP_API_KEY"):
        logger.warning("PowerERP: ERP_API_KEY is refused with ERP_TENANCY=saas: use an Agent Key (scope services)")
    app.before_request(guard)
    # registered before the commit hook of powererp.database.init_app, so they run after the commit
    app.after_request(_apply_new_session)
    mail_core.init_app(app, mailer)
    _cli(app)
    app.register_blueprint(_blueprint(auth, users, roles))
