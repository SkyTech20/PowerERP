"""Users and login: UserService (Administration > Users) and AuthService (login, second signature, own password and
language, sessions). docs/decisions/0014: throttling, lockout, enumeration and session revocation.

Password check (login and second signature, one private method AuthService._verify):
- an unknown, inactive or locked user is checked against a dummy hash (the same time as a real check), and answers
  like a wrong password (401 bad_login, 400 bad_signature): the answer does not tell whether the user exists;
- a wrong password adds 1 to failed_logins in one UPDATE (two requests at once both count); at ERP_LOCKOUT_ATTEMPTS
  the account is locked for ERP_LOCKOUT_MINUTES. Only the right password of a locked account learns that it is
  locked (423 locked, minutes left in detail);
- the address of the caller is throttled: after ERP_LOGIN_IP_ATTEMPTS failed logins / signatures from one address
  within ERP_LOGIN_IP_MINUTES (counted in the audit log, so every process sees them), it answers 429
  too_many_attempts without checking the password.
Sessions: users.session_version is kept in the login cookie; a password change, a logout or a deactivation adds 1,
which ends every session of the user (current_user() compares them).
"""

from __future__ import annotations

import logging
import os
import secrets
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import case, func, select, update
from sqlalchemy.orm import Session
from werkzeug.security import check_password_hash, generate_password_hash

from powererp import database, settings
from powererp.core import tenant
from powererp.core.errors import AppError, NotFound
from powererp.core.security import reserved_username
from powererp.core.values import text
from powererp.models import Role, RolePermission, User
from powererp.models.core import ADMIN_ROLE, USER_ROLE

LANGS = ("en", "fr")
MIN_PASSWORD = 10
# Lockout: after this many failed logins in a row the account is refused for this many minutes (the
# administrator can unlock it before: Administration > Users > Unlock). ERP_LOCKOUT_ATTEMPTS=0 turns it off.
LOCKOUT_ATTEMPTS = 5
LOCKOUT_MINUTES = 15
# Throttle of one address: this many failed logins / second signatures within this many minutes, then 429.
# ERP_LOGIN_IP_ATTEMPTS=0 turns it off.
THROTTLE_ATTEMPTS = 20
THROTTLE_MINUTES = 10
# The password hash of a user created by an Agent Key: matches no password (werkzeug refuses it), so the user cannot
# sign in until a human administrator sets a password on the screen (docs/decisions/0034). Any hash that starts with
# it is no password (an anonymized user gets "!" + random, privacy).
NO_PASSWORD = "!"


def usable_hash(password_hash: str | None) -> bool:
    """A password hash someone can sign in with: not empty, not NO_PASSWORD (or "!" + anything)."""
    return bool(password_hash) and not str(password_hash).startswith(NO_PASSWORD)


FAILURE_EVENTS = ("login_failed", "signature_failed", "password_failed")  # what the throttle counts
ROOT = Path(__file__).resolve().parents[3]
Row = dict[str, Any]
logger = logging.getLogger(__name__)


class AuthError(AppError):
    """Login and user errors (same JSON as every other error)."""


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def as_row(u: User | None) -> Row | None:
    """A users row as a dict (what the rest of the ERP reads), password hash included."""
    if u is None:
        return None
    return {
        "id": u.id,
        "username": u.username,
        "name": u.name,
        "email": u.email,
        "role": u.role,
        "role_id": u.role_id,
        "lang": u.lang,
        "active": u.active,
        "password_hash": u.password_hash,
        "has_password": usable_hash(u.password_hash),
        "created_at": _iso(u.created_at),
        "last_login": _iso(u.last_login),
        "failed_logins": u.failed_logins or 0,
        "locked_until": _iso(u.locked_until),
        "session_version": u.session_version or 0,
    }


def public(row: Row) -> Row:
    """A user as returned by the API (never the password hash)."""
    return {
        "id": row["id"],
        "username": row["username"],
        "name": row["name"],
        "email": row["email"],
        "role": row["role"],
        "isAdmin": bool(row.get("is_admin")),
        "lang": row["lang"],
        "active": bool(row["active"]),
        "created_at": row["created_at"],
        "last_login": row["last_login"],
        "failed_logins": row.get("failed_logins", 0),
        "locked_until": row.get("locked_until") if _locked(row.get("locked_until")) else None,
        "locked": _locked(row.get("locked_until")),
        "hasPassword": bool(row.get("has_password", True)),
    }


def _locked(until: str | None) -> bool:
    return bool(until) and datetime.fromisoformat(str(until)) > _now()


def _env_int(name: str, default: int) -> int:
    try:
        return max(0, int(os.environ.get(name, default)))
    except ValueError:
        return default


def lockout() -> tuple[int, int]:
    """(attempts, minutes) of the lockout: ERP_LOCKOUT_ATTEMPTS / ERP_LOCKOUT_MINUTES, else 5 and 15."""
    return _env_int("ERP_LOCKOUT_ATTEMPTS", LOCKOUT_ATTEMPTS), max(1, _env_int("ERP_LOCKOUT_MINUTES", LOCKOUT_MINUTES))


def throttle() -> tuple[int, int]:
    """(attempts, minutes) of the throttle of one address: ERP_LOGIN_IP_ATTEMPTS / ERP_LOGIN_IP_MINUTES, else 20, 10."""
    return (
        _env_int("ERP_LOGIN_IP_ATTEMPTS", THROTTLE_ATTEMPTS),
        max(1, _env_int("ERP_LOGIN_IP_MINUTES", THROTTLE_MINUTES)),
    )


def check_password(pw: str, field: str = "password", username: str = "") -> None:
    """The password policy: MIN_PASSWORD characters at least, not the user name, not one character repeated."""
    if len(pw) < MIN_PASSWORD:
        raise AuthError("password_short", field, detail=str(MIN_PASSWORD))
    if len(set(pw)) == 1 or (username and pw.strip().lower() == username.strip().lower()):
        raise AuthError("password_weak", field)


class UserRepository:
    """The users table. In a request it works in the request's transaction (database.current()); get() without a
    session (the logged-in user of current_user()) and the login read in a transaction of their own."""

    @staticmethod
    def _with_access(s: Session, row: Row) -> Row:
        role = s.get(Role, row["role_id"])
        # an inactive role gives no access (the administrator role cannot be deactivated)
        row["is_admin"] = bool(role and role.active and role.is_admin)
        row["permissions"] = (
            set(s.scalars(select(RolePermission.permission).where(RolePermission.role_id == role.id)))
            if role is not None and role.active
            else set()
        )
        return row

    def get(self, user_id: int, s: Session | None = None) -> Row | None:
        """The user with the access of their role: is_admin and permissions (a set)."""
        if s is not None:
            row = as_row(s.get(User, user_id))
            return None if row is None else self._with_access(s, row)
        with database.session_scope() as own:
            row = as_row(own.get(User, user_id))
            return None if row is None else self._with_access(own, row)

    def by_username(self, s: Session, username: str) -> User | None:
        return s.scalar(select(User).where(func.lower(User.username) == username.lower()))

    def all(self, s: Session) -> list[Row]:
        admins = set(s.scalars(select(Role.id).where(Role.is_admin, Role.active)))
        rows = [r for u in s.scalars(select(User).order_by(User.username)) if (r := as_row(u)) is not None]
        for r in rows:
            r["is_admin"] = r["role_id"] in admins
        return rows

    @staticmethod
    def active_role(s: Session, code: str) -> Role | None:
        """The active role of the account with this code, whatever its case ("user" finds USER); None when there is
        none."""
        return s.scalar(
            select(Role).where(
                Role.account_id == tenant.account_id(), func.upper(Role.code) == code.upper(), Role.active.is_(True)
            )
        )

    @staticmethod
    def is_admin_role(s: Session, role_id: int) -> bool:
        return bool(s.scalar(select(Role.is_admin).where(Role.id == role_id)))

    @staticmethod
    def count_admins(s: Session, exclude_id: int | None = None) -> int:
        """The active administrators who can sign in: an administrator without a password (created by an Agent Key,
        docs/decisions/0034) does not count, so the last one who can sign in is never removed for it."""
        return int(
            s.scalar(
                select(func.count())
                .select_from(User)
                .join(Role, Role.id == User.role_id)
                .where(
                    Role.is_admin,
                    Role.active,
                    User.active.is_(True),
                    User.id != (exclude_id or 0),
                    User.password_hash != "",
                    ~User.password_hash.startswith(NO_PASSWORD, autoescape=True),
                )
            )
            or 0
        )

    @staticmethod
    def end_sessions(s: Session, user_id: int) -> int:
        """Adds 1 to the session number of the user (every session open ends); returns the new number."""
        return int(
            s.execute(
                update(User)
                .where(User.id == user_id)
                .values(session_version=User.session_version + 1)
                .returning(User.session_version)
                .execution_options(synchronize_session=False)
            ).scalar_one()
        )

    @staticmethod
    def count_failure(s: Session, user_id: int, attempts: int, until: datetime) -> tuple[int, bool]:
        """One failed login more, in one UPDATE (two requests at once both count): at `attempts` the account is
        locked until `until` and the count starts again. Returns (failures in a row, locked now)."""
        more = User.failed_logins + 1
        values: dict[str, Any] = {"failed_logins": more}
        if attempts:
            values = {
                "failed_logins": case((more >= attempts, 0), else_=more),
                "locked_until": case((more >= attempts, until), else_=User.locked_until),
            }
        count, locked_until = s.execute(
            update(User)
            .where(User.id == user_id)
            .values(**values)
            .returning(User.failed_logins, User.locked_until)
            .execution_options(synchronize_session=False)
        ).one()
        now_locked = bool(attempts) and locked_until is not None and locked_until >= until
        return (attempts if now_locked else int(count)), now_locked


class UserService:
    """Administration > Users, in the transaction of the request (database.current())."""

    def __init__(self, repo: UserRepository):
        self.repo = repo

    @staticmethod
    def _s() -> Session:
        return database.current()

    @staticmethod
    def from_payload(p: Row, existing: Row | None = None) -> Row:
        """The fields of a user from the screen; a change (existing) keeps the fields the payload leaves out."""

        def pick(key: str, default: Any) -> Any:
            if key in p:
                return p[key]
            return default if existing is None else existing.get(key, default)

        row = {
            "username": text(p.get("username")) if existing is None else existing["username"],
            "name": text(pick("name", "")),
            "email": text(pick("email", "")),
            "role": text(pick("role", USER_ROLE)) or USER_ROLE,
            "lang": text(pick("lang", "en")) or "en",
            "active": pick("active", True) in (True, 1, "1", "true", "on"),
        }
        if not row["username"]:
            raise AuthError("required", "username")
        # the names the ERP writes itself (system, api, agent, agent:<name>): never a user (docs/decisions/0034).
        # A change keeps the stored name, so only a new name sent in the payload is checked there.
        sent = str(row["username"]) if existing is None else text(p.get("username"))
        if reserved_username(sent) and (existing is None or sent != existing["username"]):
            raise AuthError("invalid_value", "username")
        if not row["name"]:
            raise AuthError("required", "name")
        if row["lang"] not in LANGS:
            row["lang"] = "en"
        return row

    def _role(self, s: Session, row: Row) -> None:
        """Checks the role (an active role of the account) and replaces its code with its id (role_id)."""
        role = self.repo.active_role(s, row.pop("role"))
        if role is None:
            raise AuthError("invalid_body", "role")
        row["role_id"] = role.id

    def list(self) -> list[Row]:
        return [public(r) for r in self.repo.all(self._s())]

    def get(self, user_id: int) -> Row:
        row = self.repo.get(user_id, self._s())
        if row is None:
            raise AuthError("not_found", status=404)
        return row

    @staticmethod
    def _no_password_by_agent(p: Row, by_agent: bool) -> None:
        """An Agent Key never sets a password (docs/decisions/0034): a leaked key must not leave a login behind that
        survives its revocation. Any "password" field from a key: 403 agent_no_password."""
        if by_agent and "password" in p:
            raise AuthError("agent_no_password", "password", status=403)

    def create(self, p: Row, by_agent: bool = False) -> Row:
        """A new user. By an Agent Key: without a password (NO_PASSWORD) until a human administrator sets one."""
        self._no_password_by_agent(p, by_agent)
        row = self.from_payload(p)
        password = p.get("password") or ""
        if not by_agent:
            if not password:
                raise AuthError("required", "password")
            check_password(password, username=row["username"])
        s = self._s()
        self._role(s, row)
        if self.repo.by_username(s, row["username"]) is not None:
            raise AuthError("duplicate", "username", 409)
        # every company and branch of the account, as before sub-users (docs/decisions/0038; T5 adds the lists)
        u = User(
            **row,
            account_id=tenant.account_id(),
            all_companies=True,
            password_hash=NO_PASSWORD if by_agent else generate_password_hash(password),
        )
        s.add(u)
        s.flush()
        return public(self.get(u.id))

    def update(self, user_id: int, p: Row, by_agent: bool = False) -> Row:
        """Saves a user. A new password or a deactivation ends the user's sessions. An Agent Key sends no password."""
        self._no_password_by_agent(p, by_agent)
        existing = self.get(user_id)
        row = self.from_payload(p, existing)
        password = p.get("password") or ""
        if password:
            check_password(password, username=existing["username"])
        s = self._s()
        self._role(s, row)
        # the last administrator who can sign in stays one (an administrator without a password does not count)
        last_admin = existing["is_admin"] and existing["active"] and existing["has_password"]
        stays_admin = self.repo.is_admin_role(s, row["role_id"]) and row["active"]
        if last_admin and not stays_admin and not self.repo.count_admins(s, user_id):
            raise AuthError("last_admin", "role", 409)
        u = s.get(User, user_id)
        assert u is not None
        for k in ("name", "email", "role_id", "lang", "active"):
            setattr(u, k, row[k])
        if password:
            u.password_hash = generate_password_hash(password)
        s.flush()
        s.expire(u, ["role"])  # the role code is read from role_id
        if password or (existing["active"] and not row["active"]):
            self.repo.end_sessions(s, user_id)
            s.expire(u)
        return public(self.get(user_id))

    def unlock(self, user_id: int) -> Row:
        """Lets a locked user log in again at once (and forgets the failed logins)."""
        self.get(user_id)
        u = self._s().get(User, user_id)
        assert u is not None
        u.failed_logins, u.locked_until = 0, None
        return public(self.get(user_id))

    def delete(self, user_id: int, me_id: int | None) -> None:
        existing = self.get(user_id)
        if user_id == me_id:
            raise AuthError("self_delete", status=409)
        s = self._s()
        if (
            existing["is_admin"]
            and existing["active"]
            and existing["has_password"]
            and not self.repo.count_admins(s, user_id)
        ):
            raise AuthError("last_admin", status=409)
        s.delete(s.get(User, user_id))


class AuthService:
    def __init__(
        self,
        repo: UserRepository,
        audit: Callable[..., None] | None = None,
        failures: Callable[[str, datetime], int] | None = None,
        client_ip: Callable[[], str] | None = None,
    ):
        """audit(event, username, **details): keeps a security event (the audit trail).
        failures(ip, since): the failed logins / signatures from that address since then (the throttle).
        client_ip(): the caller's address ("" when unknown: no throttle)."""
        self.repo = repo
        self.audit = audit or (lambda *a, **k: None)
        self.failures = failures or (lambda ip, since: 0)
        self.client_ip = client_ip or (lambda: "")
        # checked when the user is unknown, inactive or locked: the same time as a real password check
        self._dummy_hash = generate_password_hash(secrets.token_hex(16))

    # ---------------------------------------------------------------- password check
    def _throttled(self) -> bool:
        attempts, minutes = throttle()
        ip = self.client_ip()
        if not attempts or not ip:
            return False
        return self.failures(ip, _now() - timedelta(minutes=minutes)) >= attempts

    def _verify(self, username: str, password: str, login: bool) -> tuple[str, Row]:
        """Checks a user's password, for a login or a second signature. Returns (outcome, info):
        ok (info: id, username, role, is_admin), throttled, unknown_user, inactive, bad_password (info: attempt),
        now_locked (info: minutes), locked (right password while locked; info: minutes), locked_bad.
        Own transaction: a failed attempt is counted even when the request fails afterwards."""
        info: Row = {"username": username}
        if self._throttled():
            return "throttled", info
        attempts, minutes = lockout()
        now = _now()
        with database.session_scope() as s:
            u = self.repo.by_username(s, username)
            if u is None or not u.active:
                check_password_hash(self._dummy_hash, password)
                return ("unknown_user" if u is None else "inactive"), info
            info["username"] = u.username
            if usable_hash(u.password_hash):
                good = check_password_hash(u.password_hash, password)
            else:  # no password (NO_PASSWORD): the same work as a real check, and never a match
                check_password_hash(self._dummy_hash, password)
                good = False
            if u.locked_until and u.locked_until > now:
                info["minutes"] = max(1, -(-int((u.locked_until - now).total_seconds()) // 60))
                return ("locked" if good else "locked_bad"), info
            if not good:
                count, now_locked = self.repo.count_failure(s, u.id, attempts, now + timedelta(minutes=minutes))
                if now_locked:
                    info.update(minutes=minutes, attempts=attempts)
                    return "now_locked", info
                info["attempt"] = count
                return "bad_password", info
            u.failed_logins, u.locked_until = 0, None
            if login:
                u.last_login = now
            role = s.get(Role, u.role_id)
            info.update(id=u.id, role=u.role, is_admin=bool(role and role.active and role.is_admin))
            return "ok", info

    def login(self, username: str, password: str) -> int:
        """The user id after checking the password; records the login time. 401 bad_login for an unknown,
        inactive user or a wrong password (also the one that locks the account, and while it is locked);
        423 locked (minutes left in detail) only for the right password of a locked account; 429
        too_many_attempts when the caller's address made too many failed attempts (see the top of the file)."""
        outcome, info = self._verify(username, password, login=True)
        name = info["username"]
        if outcome == "ok":
            self.audit("login_ok", name)
            return int(info["id"])
        if outcome == "throttled":
            self.audit("login_failed", name, reason="throttled")
            raise AuthError("too_many_attempts", status=429)
        if outcome == "locked":
            self.audit("login_locked", name, minutes=info["minutes"])
            raise AuthError("locked", status=423, detail=str(info["minutes"]))
        if outcome == "now_locked":
            self.audit("login_failed", name, reason="bad_password")
            self.audit("locked", name, minutes=info["minutes"], attempts=info["attempts"])
        else:
            reason = "locked" if outcome == "locked_bad" else outcome
            self.audit(
                "login_failed", name, reason=reason, **({"attempt": info["attempt"]} if "attempt" in info else {})
            )
        raise AuthError("bad_login", status=401)

    def signer(self, username: str, password: str) -> Row:
        """A second signature (shop floor records): the other user, checked with their own password (failures
        counted and locked like a login). Returns {username, role, is_admin}; 400 bad_signature (field
        cSecondPassword) when the user is unknown, inactive, locked or the password is wrong (not 401: the operator
        stays logged in); 429 too_many_attempts when the address made too many failed attempts."""
        if not text(username):
            raise AuthError("required", "cSecondUser")
        if not password:
            raise AuthError("required", "cSecondPassword")
        outcome, info = self._verify(username, password, login=False)
        name = info["username"]
        if outcome == "ok":
            self.audit("signature_ok", name)
            return {"username": name, "role": info["role"], "is_admin": info["is_admin"]}
        self.audit("signature_failed", name, reason=outcome)
        if outcome == "now_locked":
            self.audit("locked", name, minutes=info["minutes"], attempts=info["attempts"])
        if outcome == "throttled":
            raise AuthError("too_many_attempts", "cSecondPassword", status=429)
        raise AuthError("bad_signature", "cSecondPassword")

    # ---------------------------------------------------------------- sessions
    def session_user(self, user_id: int, version: int) -> Row | None:
        """The user of a session (with the access of their role), or None when the user is gone, inactive or the
        session was ended (its number is not the user's session_version any more)."""
        row = self.repo.get(user_id)
        if row is None or not row["active"] or int(row["session_version"]) != int(version or 0):
            return None
        return row

    def end_sessions(self, user: Row) -> int:
        """Ends every session of the user (logout), in the request's transaction. Returns the new number."""
        return self.repo.end_sessions(database.current(), int(user["id"]))

    def change_password(self, user: Row, current: str, new: str) -> int:
        """The user changes their own password; every other session of the user ends. Returns the new session
        number (the route keeps it in the cookie of this session once the change is saved).
        The current password is checked like a login (_verify): a wrong one counts toward the lockout and the throttle
        of the address, so a stolen session cannot guess it without limit; 429 too_many_attempts when throttled,
        423 locked while the account is locked."""
        check_password(new, username=user["username"])
        outcome, info = self._verify(user["username"], current or "", login=False)
        if outcome != "ok":
            self.audit("password_failed", user["username"], reason=outcome)
            if outcome == "now_locked":
                self.audit("locked", user["username"], minutes=info["minutes"], attempts=info["attempts"])
            if outcome == "throttled":
                raise AuthError("too_many_attempts", "current", status=429)
            if outcome in ("locked", "locked_bad"):
                raise AuthError("locked", "current", status=423, detail=str(info["minutes"]))
            raise AuthError("bad_password", "current")
        s = database.current()
        u = s.get(User, user["id"])
        assert u is not None
        u.password_hash = generate_password_hash(new)
        s.flush()
        version = self.repo.end_sessions(s, int(user["id"]))
        self.audit("password_changed", user["username"])
        return version

    def set_lang(self, user: Row, lang: str) -> None:
        """Keep the language the user picked: en or fr (anything else: 400 invalid_choice/lang)."""
        if lang not in LANGS:
            raise AuthError("invalid_choice", "lang")
        u = database.current().get(User, user["id"])
        if u is not None:
            u.lang = lang

    @staticmethod
    def secret_key() -> str:
        """ERP_SECRET_KEY, else a random key kept in the database (sessions survive a restart). Two processes
        starting together keep the same key: the first one written wins (INSERT ... ON CONFLICT DO NOTHING).
        In production set ERP_SECRET_KEY: a copy of the database (a backup) holds the stored key."""
        key = os.environ.get("ERP_SECRET_KEY") or settings.get_setting("secret_key")
        if not key:
            key = settings.setdefault_setting("secret_key", secrets.token_hex(32))
        return str(key)

    @staticmethod
    def admin_password_file() -> Path:
        """Where a generated first administrator password is written: ERP_ADMIN_PASSWORD_FILE, else
        instance/initial-admin-password.txt in the ERP folder (not served, not in git)."""
        return Path(os.environ.get("ERP_ADMIN_PASSWORD_FILE") or ROOT / "instance" / "initial-admin-password.txt")

    @classmethod
    def ensure_admin(cls) -> None:
        """The first start creates the administrator ERP_ADMIN_USER / ERP_ADMIN_PASSWORD. Without
        ERP_ADMIN_PASSWORD a random password is generated and written once to admin_password_file() (owner only),
        never to the log; if that file cannot be written the start fails (set ERP_ADMIN_PASSWORD).
        create_app calls it under database.startup_lock(), so two processes starting together create one."""
        with database.session_scope() as s:
            if s.scalar(select(func.count()).select_from(User)):
                return
            username = os.environ.get("ERP_ADMIN_USER", "admin").strip() or "admin"
            password = os.environ.get("ERP_ADMIN_PASSWORD", "")
            generated = not password
            if generated:
                password = secrets.token_urlsafe(12)
            elif len(password) < MIN_PASSWORD:
                logger.warning(
                    "PowerERP: ERP_ADMIN_PASSWORD has fewer than %d characters; change it after the first login",
                    MIN_PASSWORD,
                )
            s.add(
                User(
                    account_id=(account := tenant.account_id()),
                    username=username,
                    name="Administrator",
                    email="",
                    role_id=s.scalar(select(Role.id).where(Role.account_id == account, Role.code == ADMIN_ROLE)),
                    all_companies=True,
                    lang="en",
                    active=True,
                    password_hash=generate_password_hash(password),
                )
            )
            s.flush()
            where = cls._write_password(username, password) if generated else None  # fails: nothing is created
        if where is None:
            logger.warning("PowerERP: created administrator '%s' (password from ERP_ADMIN_PASSWORD)", username)
        else:
            logger.warning(
                "PowerERP: created administrator '%s' with a generated password, written to %s: read it, sign in, "
                "change the password (My account) and delete the file",
                username,
                where,
            )

    @classmethod
    def _write_password(cls, username: str, password: str) -> Path:
        path = cls.admin_password_file()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(f"PowerERP first administrator\nuser: {username}\npassword: {password}\n")
        except OSError as e:
            raise RuntimeError(
                f"PowerERP: cannot write the generated administrator password to {path} ({e}); "
                "set ERP_ADMIN_PASSWORD (or ERP_ADMIN_PASSWORD_FILE)"
            ) from e
        return path


__all__ = [
    "AuthError",
    "AuthService",
    "NotFound",
    "UserRepository",
    "UserService",
    "check_password",
    "lockout",
    "public",
    "throttle",
]
