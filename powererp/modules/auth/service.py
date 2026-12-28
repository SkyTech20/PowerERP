"""Users and login: UserService (Administration > Users) and AuthService (login, second signature, own password and
language, sessions, password reset, invitations, marketing consent). docs/decisions/0014: throttling, lockout,
enumeration and session revocation; docs/decisions/0038: accounts and sub-users.

Password check (login and second signature, one private method AuthService._verify):
- an unknown, inactive, deleted or locked user (or a user of a closed account) is checked against a dummy hash (the
  same time as a real check), and answers like a wrong password (401 bad_login, 422 bad_signature): the answer does
  not tell whether the user exists;
- a wrong password adds 1 to failed_logins in one UPDATE (two requests at once both count); at ERP_LOCKOUT_ATTEMPTS
  the account is locked for ERP_LOCKOUT_MINUTES. Only the right password of a locked account learns that it is
  locked (423 locked, minutes left in detail);
- the address of the caller is throttled: after ERP_LOGIN_IP_ATTEMPTS failed logins / signatures from one address
  within ERP_LOGIN_IP_MINUTES (counted in the audit log, so every process sees them), it answers 429
  too_many_attempts without checking the password.
Login name (0038 section 3): the verified e-mail (unique across accounts) or, in single tenancy only, the user name (a
user name is unique only inside an account). A second signature names a user of the signer's own account.
Sessions: users.session_version is kept in the login cookie; a password change, a logout or a deactivation adds 1,
which ends every session of the user (current_user() compares them).

Users belong to an account (0038 section 1). all_companies: every company and branch of the account (always for the
administrator role); else a sub-user, limited to its `companies` [{companyId, branchIds}] (branchIds [] = every branch
of that company, stored as user_companies.all_branches). A user is never hard-deleted once it has accepted a policy
(policy_acceptances are evidence): it is marked deleted_at. In SaaS a new user is invited (no password: it chooses one
through the e-mailed link, which verifies its e-mail). Tokens (invite 7 days, reset 24 h): 32 random bytes, only their
SHA-256 kept, single use.

Hooks given by other modules (all optional; container names in powererp/modules/auth/__init__.py):
- limits(account_id, key) -> int | None: the limit of the account (T6 entitlements; None = unlimited);
- legal: missing(accepted) -> [{policy, version}] and record(user_id, account_id, accepted, locale, source, ip,
  user_agent) (T12, the policies to accept at the invitation);
- captcha: check(token, ip) (T7, Turnstile on the password-reset request).
"""

from __future__ import annotations

import hashlib
import logging
import os
import secrets
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

from sqlalchemy import case, delete, func, select, update
from sqlalchemy.orm import Session
from werkzeug.security import check_password_hash, generate_password_hash

from powererp import config, database, settings
from powererp.core import capabilities, clock, tenant
from powererp.core.errors import AppError, NotFound
from powererp.core.mail import MailService, not_configured, valid_email
from powererp.core.security import reserved_username
from powererp.core.values import text
from powererp.models import (
    Account,
    Branch,
    Company,
    PolicyAcceptance,
    Role,
    RolePermission,
    User,
    UserBranch,
    UserCompany,
    UserToken,
)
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
# it is no password (an anonymized user gets "!" + random, privacy; an invited user until it accepts).
NO_PASSWORD = "!"
INVITE_DAYS = 7
RESET_HOURS = 24
RESETS_PER_HOUR = 3  # reset links of one user within an hour (more: answered 202, nothing sent)
TOKEN_BYTES = 32
CLOSED = "closed"  # a closed account: its users cannot sign in (401 bad_login, docs/decisions/0014)


def usable_hash(password_hash: str | None) -> bool:
    """A password hash someone can sign in with: not empty, not NO_PASSWORD (or "!" + anything)."""
    return bool(password_hash) and not str(password_hash).startswith(NO_PASSWORD)


FAILURE_EVENTS = ("login_failed", "signature_failed", "password_failed")  # what the throttle counts
ROOT = Path(__file__).resolve().parents[3]
Row = dict[str, Any]
Limits = Callable[[int, str], "int | None"]
logger = logging.getLogger(__name__)


class AuthError(AppError):
    """Login and user errors (same JSON as every other error)."""


class DetailError(AppError):
    """An error whose `detail` is an object or a list (decision 0033): limit_reached {"limit", "used"},
    policy_acceptance_required [{"policy", "version"}]."""

    def __init__(self, code: str, field: str | None = None, status: int | None = None, info: Any = None):
        super().__init__(code, field, status)
        self.info = info

    def to_dict(self) -> dict:
        body = super().to_dict()
        if self.info is not None:
            body["detail"] = self.info
        return body


def limit_reached(key: str, limit: int, used: int) -> DetailError:
    """409 {"error": "limit_reached", "field": <key>, "detail": {"limit", "used"}} (0038 section 5)."""
    return DetailError("limit_reached", key, 409, {"limit": limit, "used": used})


class Legal(Protocol):
    def missing(self, accepted: Any) -> list[Row]: ...
    def record(
        self, user_id: int, account_id: int, accepted: Any, locale: str, source: str, ip: str, user_agent: str
    ) -> None: ...


class Captcha(Protocol):
    def check(self, token: str | None, ip: str) -> None: ...


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _now() -> datetime:
    return clock.utcnow().replace(microsecond=0)


def token_hash(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def new_token() -> tuple[str, str]:
    """(the token for the link, its SHA-256 to keep)."""
    raw = secrets.token_urlsafe(TOKEN_BYTES)
    return raw, token_hash(raw)


def as_row(u: User | None) -> Row | None:
    """A users row as a dict (what the rest of the ERP reads), password hash included."""
    if u is None:
        return None
    return {
        "id": u.id,
        "account_id": u.account_id,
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
        "all_companies": bool(u.all_companies),
        "default_branch_id": u.default_branch_id,
        "email_verified_at": _iso(u.email_verified_at),
        "platform_role": u.platform_role or "",
        "marketing_consent_at": _iso(u.marketing_consent_at),
        "deleted_at": _iso(u.deleted_at),
    }


def public(row: Row) -> Row:
    """A user as returned by the API (never the password hash)."""
    out = {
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
        "allCompanies": bool(row.get("all_companies", True)),
        "emailVerified": bool(row.get("email_verified_at")),
        "marketingConsent": bool(row.get("marketing_consent_at")),
    }
    if "companies" in row:
        out["companies"] = row["companies"]
    return out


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


def parse_companies(value: Any) -> list[tuple[int, list[int]]]:
    """The `companies` of a user payload: [{companyId, branchIds}] -> [(company id, [branch ids])]; branchIds [] (or
    missing) = every branch. 400 invalid_body/companies for another shape, invalid_value/companies for a company
    listed twice."""
    if not isinstance(value, list):
        raise AuthError("invalid_body", "companies")
    out: list[tuple[int, list[int]]] = []
    seen: set[int] = set()
    for item in value:
        if not isinstance(item, dict):
            raise AuthError("invalid_body", "companies")
        cid, branches = item.get("companyId"), item.get("branchIds") or []
        if not isinstance(cid, int) or isinstance(cid, bool) or not isinstance(branches, list):
            raise AuthError("invalid_body", "companies")
        if any(not isinstance(b, int) or isinstance(b, bool) for b in branches):
            raise AuthError("invalid_body", "companies")
        if cid in seen:
            raise AuthError("invalid_value", "companies")
        seen.add(cid)
        out.append((cid, sorted(set(branches))))
    return out


class UserRepository:
    """The users table. In a request it works in the request's transaction (database.current()); get() without a
    session (the logged-in user of current_user()) and the login read in a transaction of their own."""

    @staticmethod
    def _with_access(s: Session, row: Row) -> Row:
        role = s.get(Role, row["role_id"])
        # an inactive role gives no access (the administrator role cannot be deactivated)
        row["is_admin"] = bool(role and role.active and role.is_admin)
        # which sales / CRM records the user sees (powererp/core/record_scope.py); an administrator sees them all
        row["record_scope"] = "all" if row["is_admin"] or role is None else role.record_scope
        row["permissions"] = (
            set(s.scalars(select(RolePermission.permission).where(RolePermission.role_id == role.id)))
            if role is not None and role.active
            else set()
        )
        row["account_status"] = s.scalar(select(Account.status).where(Account.id == row["account_id"])) or ""
        return row

    def get(self, user_id: int, s: Session | None = None) -> Row | None:
        """The user with the access of their role: is_admin and permissions (a set), and its account's status."""
        if s is not None:
            row = as_row(s.get(User, user_id))
            return None if row is None else self._with_access(s, row)
        with database.session_scope() as own:
            row = as_row(own.get(User, user_id))
            return None if row is None else self._with_access(own, row)

    def by_username(self, s: Session, username: str, account_id: int | None = None) -> User | None:
        """The user of the account with this user name (any case); without an account, the first one (single
        tenancy). Deleted users are never found."""
        q = select(User).where(func.lower(User.username) == username.lower(), User.deleted_at.is_(None))
        if account_id is not None:
            q = q.where(User.account_id == account_id)
        return s.scalar(q.order_by(User.account_id, User.id).limit(1))

    @staticmethod
    def by_verified_email(s: Session, email: str) -> User | None:
        """The user whose verified e-mail this is (unique across accounts), deleted users never."""
        return s.scalar(
            select(User).where(
                func.lower(User.email) == email.lower(),
                User.email_verified_at.is_not(None),
                User.deleted_at.is_(None),
            )
        )

    def by_login(self, s: Session, login: str) -> User | None:
        """The user of a login name: the verified e-mail; in single tenancy also the user name."""
        if "@" in login:
            found = self.by_verified_email(s, login)
            if found is not None or config.is_saas():
                return found
        if config.is_saas():
            return None  # a user name is unique only inside an account
        return self.by_username(s, login)

    def by_reset_email(self, s: Session, email: str) -> User | None:
        """The user a password-reset link goes to: the verified e-mail; in single tenancy also the only active user
        with this (not verified) e-mail."""
        found = self.by_verified_email(s, email)
        if found is not None or config.is_saas():
            return found
        rows = list(
            s.scalars(
                select(User)
                .where(func.lower(User.email) == email.lower(), User.deleted_at.is_(None), User.active.is_(True))
                .limit(2)
            )
        )
        return rows[0] if len(rows) == 1 else None

    @staticmethod
    def email_taken(s: Session, email: str, except_id: int | None = None) -> bool:
        """Another user (not deleted) has this e-mail verified."""
        q = select(User.id).where(
            func.lower(User.email) == email.lower(), User.email_verified_at.is_not(None), User.deleted_at.is_(None)
        )
        if except_id is not None:
            q = q.where(User.id != except_id)
        return s.scalar(q.limit(1)) is not None

    def all(self, s: Session, account_id: int) -> list[Row]:
        admins = set(s.scalars(select(Role.id).where(Role.account_id == account_id, Role.is_admin, Role.active)))
        q = select(User).where(User.account_id == account_id, User.deleted_at.is_(None)).order_by(User.username)
        rows = [r for u in s.scalars(q) if (r := as_row(u)) is not None]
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
    def count_admins(s: Session, account_id: int, exclude_id: int | None = None) -> int:
        """The active administrators of the account who can sign in: an administrator without a password (created by
        an Agent Key, docs/decisions/0034; or invited, not yet accepted) does not count, so the last one who can sign
        in is never removed for it."""
        return int(
            s.scalar(
                select(func.count())
                .select_from(User)
                .join(Role, Role.id == User.role_id)
                .where(
                    User.account_id == account_id,
                    User.deleted_at.is_(None),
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
    def lock_account(s: Session, account_id: int) -> None:
        """SELECT ... FROM accounts FOR UPDATE: two creations at once cannot both pass a limit (0038 section 5)."""
        s.execute(select(Account.id).where(Account.id == account_id).with_for_update())

    @staticmethod
    def lock_user(s: Session, user_id: int) -> None:
        """The user row, locked until the end of the transaction and read again (not a copy read before the lock)."""
        s.scalar(select(User).where(User.id == user_id).with_for_update().execution_options(populate_existing=True))

    @staticmethod
    def count_users(s: Session, account_id: int) -> int:
        """The active users of the account (max_users)."""
        return int(
            s.scalar(
                select(func.count())
                .select_from(User)
                .where(User.account_id == account_id, User.active.is_(True), User.deleted_at.is_(None))
            )
            or 0
        )

    @staticmethod
    def access(s: Session, user_ids: list[int]) -> dict[int, list[Row]]:
        """The companies of sub-users: {user id: [{companyId, branchIds}]} (branchIds [] = every branch)."""
        if not user_ids:
            return {}
        out: dict[int, list[Row]] = {}
        branches: dict[tuple[int, int], list[int]] = {}
        for b in s.execute(
            select(UserBranch.user_id, UserBranch.company_id, UserBranch.branch_id)
            .where(UserBranch.user_id.in_(user_ids))
            .order_by(UserBranch.branch_id)
        ):
            branches.setdefault((b.user_id, b.company_id), []).append(int(b.branch_id))
        for c in s.execute(
            select(UserCompany.user_id, UserCompany.company_id, UserCompany.all_branches)
            .where(UserCompany.user_id.in_(user_ids))
            .order_by(UserCompany.company_id)
        ):
            ids = [] if c.all_branches else branches.get((c.user_id, c.company_id), [])
            out.setdefault(int(c.user_id), []).append({"companyId": int(c.company_id), "branchIds": ids})
        return out

    @staticmethod
    def check_companies(s: Session, account_id: int, companies: list[tuple[int, list[int]]]) -> None:
        """Every company is the account's and every branch belongs to the company it is listed under: else 422
        unknown_ref/companies (another account's company, another company's branch)."""
        ids = [cid for cid, _ in companies]
        found = set(s.scalars(select(Company.id).where(Company.account_id == account_id, Company.id.in_(ids))))
        if found != set(ids):
            raise AuthError("unknown_ref", "companies")
        wanted = {b: cid for cid, bs in companies for b in bs}
        if wanted:
            owners = {
                int(r.id): int(r.company_id)
                for r in s.execute(select(Branch.id, Branch.company_id).where(Branch.id.in_(list(wanted))))
            }
            if any(owners.get(b) != cid for b, cid in wanted.items()):
                raise AuthError("unknown_ref", "companies")

    @staticmethod
    def set_access(s: Session, user: User, companies: list[tuple[int, list[int]]]) -> None:
        """Replaces the companies / branches of a user (none when it works in every company). A seat suspended in a
        company the user keeps stays suspended (decision 0040 §4: only the owner's choice or a payment gives it back).
        """
        suspended = {
            int(r.company_id): r.suspended_reason
            for r in s.execute(
                select(UserCompany.company_id, UserCompany.suspended_reason).where(
                    UserCompany.user_id == user.id, UserCompany.seat_state == "suspended"
                )
            )
            if user.deleted_at is None  # a deleted user keeps no row
        }
        s.execute(delete(UserCompany).where(UserCompany.user_id == user.id))  # its user_branches go (CASCADE)
        s.flush()
        kept = [(cid, not branches) for cid, branches in companies]
        if user.all_companies:  # every company: a row only where the seat is suspended
            kept = [(cid, True) for cid in suspended]
        for cid, every_branch in kept:
            state = "suspended" if cid in suspended else "active"
            s.add(
                UserCompany(
                    account_id=user.account_id,
                    user_id=user.id,
                    company_id=cid,
                    all_branches=every_branch,
                    seat_state=state,
                    suspended_reason=suspended.get(cid, ""),
                )
            )
        s.flush()
        for cid, branches in companies:
            s.add_all(UserBranch(user_id=user.id, company_id=cid, branch_id=b) for b in branches)
        s.flush()

    @staticmethod
    def has_evidence(s: Session, user_id: int) -> bool:
        """The user accepted a policy: kept forever (policy_acceptances restrict the delete)."""
        return s.scalar(select(PolicyAcceptance.id).where(PolicyAcceptance.user_id == user_id).limit(1)) is not None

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
    def seat_companies(
        s: Session,
        account_id: int,
        user_id: int | None,
        all_companies: bool,
        companies: list[tuple[int, list[int]]] | None = None,
    ) -> set[int]:
        """The companies where the user holds an active seat (decision 0040 §4, capabilities.count_seats): with
        all_companies every active company of the account, else its internal rows; a suspended seat never. `companies`
        given: the companies of that list instead of the stored rows (the access about to be saved); a suspended
        seat stays suspended (set_access keeps it)."""
        rows = (
            s.execute(
                select(UserCompany.company_id, UserCompany.kind, UserCompany.seat_state).where(
                    UserCompany.user_id == user_id
                )
            ).all()
            if user_id is not None
            else []
        )
        suspended = {int(r.company_id) for r in rows if r.seat_state == "suspended"}
        if all_companies:
            every = s.scalars(select(Company.id).where(Company.account_id == account_id, Company.active.is_(True)))
            return {int(c) for c in every} - suspended
        if companies is not None:
            return {int(cid) for cid, _ in companies} - suspended
        return {int(r.company_id) for r in rows if r.kind == "internal" and r.seat_state == "active"}

    @staticmethod
    def seat_suspended(s: Session, user_id: int, account_id: int, all_companies: bool) -> bool:
        """Every seat of the user is suspended (decision 0040 §4): over the plan's seats after a trial or a downgrade.
        A user with no company row (a sub-user without access, the users of every company) is not."""
        rows = s.execute(
            select(UserCompany.company_id, UserCompany.seat_state).where(
                UserCompany.user_id == user_id, UserCompany.account_id == account_id
            )
        ).all()
        suspended = {int(r.company_id) for r in rows if r.seat_state == "suspended"}
        if not suspended:
            return False
        if all_companies:
            active = set(
                s.scalars(select(Company.id).where(Company.account_id == account_id, Company.active.is_(True)))
            )
            return bool(active) and active <= suspended
        return all(r.seat_state == "suspended" for r in rows)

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

    # ---------------------------------------------------------------- tokens (invite, reset)
    @staticmethod
    def add_token(s: Session, user_id: int, purpose: str, digest: str, expires_at: datetime) -> None:
        s.add(UserToken(user_id=user_id, purpose=purpose, token_hash=digest, expires_at=expires_at))
        s.flush()

    @staticmethod
    def take_token(s: Session, digest: str, purpose: str, now: datetime) -> UserToken | None:
        """The unused, unexpired token with this hash and purpose, locked (it is used once)."""
        return s.scalar(
            select(UserToken)
            .where(
                UserToken.token_hash == digest,
                UserToken.purpose == purpose,
                UserToken.used_at.is_(None),
                UserToken.expires_at > now,
            )
            .with_for_update()
        )

    @staticmethod
    def count_tokens(s: Session, user_id: int, purpose: str, since: datetime) -> int:
        return int(
            s.scalar(
                select(func.count())
                .select_from(UserToken)
                .where(UserToken.user_id == user_id, UserToken.purpose == purpose, UserToken.created_at >= since)
            )
            or 0
        )

    @staticmethod
    def use_tokens(s: Session, user_id: int, purpose: str, now: datetime) -> None:
        """Every open token of this purpose of the user is spent (a reset ends the other reset links)."""
        s.execute(
            update(UserToken)
            .where(UserToken.user_id == user_id, UserToken.purpose == purpose, UserToken.used_at.is_(None))
            .values(used_at=now)
            .execution_options(synchronize_session=False)
        )

    # ---------------------------------------------------------------- names (the switcher of `me`)
    @staticmethod
    def names(s: Session, company_ids: list[int], branch_ids: list[int]) -> tuple[dict[int, Row], dict[int, Row]]:
        companies = {
            int(r.id): {"id": int(r.id), "code": r.code, "name": r.name}
            for r in s.execute(select(Company.id, Company.code, Company.name).where(Company.id.in_(company_ids)))
        }
        branches = {
            int(r.id): {"id": int(r.id), "code": r.code, "name": r.name}
            for r in s.execute(select(Branch.id, Branch.code, Branch.name).where(Branch.id.in_(branch_ids)))
        }
        return companies, branches

    @staticmethod
    def account(s: Session, account_id: int) -> Row | None:
        a = s.get(Account, account_id)
        return None if a is None else {"id": int(a.id), "name": a.name, "status": a.status}

    @staticmethod
    def account_status(account_id: int) -> str:
        """The status of an account (its own short transaction: the guard reads it before the request's work)."""
        with database.session_scope() as s:
            return str(s.scalar(select(Account.status).where(Account.id == account_id)) or "")


class UserService:
    """Administration > Users, in the transaction of the request (database.current())."""

    def __init__(
        self,
        repo: UserRepository,
        limits: Limits | None = None,
        mailer: MailService | None = None,
        links: Callable[[], str] | None = None,
        username: Callable[[], str] | None = None,
        owner: Callable[[int], int | None] | None = None,
    ):
        """limits(account_id, key): the account's limit (None = unlimited); mailer: the invitations (SaaS);
        links(): the public address of the ERP for the links of the mails; username(): who acts (the inviter);
        owner(account_id): the owner of the account (SaaS, decision 0040 §16 wave 6; None: nobody is protected)."""
        self.repo = repo
        self.limits = limits or (lambda account_id, key: None)
        self.mailer = mailer
        self.links = links
        self.username = username or (lambda: "")
        self.owner = owner or (lambda account_id: None)

    def _is_owner(self, user: Row) -> bool:
        """Is this user the owner of its account? The owner cannot be deactivated, demoted or deleted (409
        owner_protected): the owner hands the account over first (POST /api/account/owner)."""
        return int(user["id"]) == self.owner(int(user["account_id"]))

    def _lock_for_owner(self, s: Session, user: Row) -> None:
        """SaaS: the account row locked (SELECT ... FOR UPDATE) before the owner is checked, so an owner transfer
        (POST /api/account/owner locks the same row) runs before or after this change, never in between."""
        if config.is_saas():
            self.repo.lock_account(s, int(user["account_id"]))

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

    def _access(self, s: Session, p: Row, existing: Row | None, admin_role: bool) -> list[tuple[int, list[int]]] | None:
        """Where the user works, from allCompanies / companies (0038 section 1): None = every company of the account;
        else the companies of a sub-user (checked against the account). A field left out keeps what the user had (a
        new user: every company, as before sub-users). The administrator role always works everywhere."""
        if admin_role:
            return None
        sent_all = "allCompanies" in p
        sent_list = "companies" in p
        if not sent_all and not sent_list:
            if existing is None or existing.get("all_companies", True):
                return None
            return [(c["companyId"], c["branchIds"]) for c in existing.get("companies", [])]
        every = p.get("allCompanies") in (True, 1, "1", "true", "on") if sent_all else False
        if every:
            return None
        companies = parse_companies(p.get("companies")) if sent_list else []
        if not companies:
            raise AuthError("required", "companies")
        self.repo.check_companies(s, tenant.account_id(), companies)
        return companies

    @staticmethod
    def _access_changed(companies: list[tuple[int, list[int]]] | None, existing: Row) -> bool:
        """The access about to be saved (None: every company) is not the one the user has."""
        if companies is None or existing["all_companies"]:
            return (companies is None) != bool(existing["all_companies"])
        had = {c["companyId"]: set(c["branchIds"]) for c in existing["companies"]}
        return {cid: set(branches) for cid, branches in companies} != had

    def _check_users_limit(self, s: Session) -> None:
        account = tenant.account_id()
        limit = self.limits(account, "max_users")
        if limit is None or limit < 0:
            return
        self.repo.lock_account(s, account)
        used = self.repo.count_users(s, account)
        if used >= limit:
            raise limit_reached("max_users", limit, used)

    @staticmethod
    def _check_seats(companies: set[int], adding: int = 1) -> None:
        """The plan's seats of each company (decision 0040 §4): 409 limit_reached/seats (detail {limit, used}) when
        `adding` more would go over limit.seats. Each company is counted in its own tenant (row-level security).
        Nothing in single-tenant mode (capabilities.check_limit)."""
        if not config.is_saas():
            return
        for cid in sorted(companies):
            with tenant.use(cid):
                capabilities.check_limit(cid, "seats", adding=adding)

    def _check_new_seats(
        self,
        s: Session,
        user_id: int | None,
        was_active: bool,
        was_all: bool,
        active: bool,
        companies: list[tuple[int, list[int]]] | None,
    ) -> None:
        """A creation, an invitation, a re-activation or new companies: a seat is checked in every company where the
        user will hold one and does not hold one now."""
        if not active or not config.is_saas():
            return
        account = tenant.account_id()
        before = self.repo.seat_companies(s, account, user_id, was_all) if was_active and user_id else set()
        after = self.repo.seat_companies(s, account, user_id, companies is None, companies)
        self._check_seats(after - before)

    def list(self) -> list[Row]:
        s = self._s()
        rows = self.repo.all(s, tenant.account_id())
        access = self.repo.access(s, [r["id"] for r in rows if not r["all_companies"]])
        for r in rows:
            r["companies"] = access.get(r["id"], [])
        return [public(r) for r in rows]

    def get(self, user_id: int) -> Row:
        """A user of the tenant's account (another account's, or a deleted one: 404), with its companies."""
        s = self._s()
        row = self.repo.get(user_id, s)
        if row is None or row["account_id"] != tenant.account_id() or row["deleted_at"]:
            raise AuthError("not_found", status=404)
        row["companies"] = [] if row["all_companies"] else self.repo.access(s, [user_id]).get(user_id, [])
        return row

    @staticmethod
    def _no_password_by_agent(p: Row, by_agent: bool) -> None:
        """An Agent Key never sets a password (docs/decisions/0034): a leaked key must not leave a login behind that
        survives its revocation. Any "password" field from a key: 403 agent_no_password."""
        if by_agent and "password" in p:
            raise AuthError("agent_no_password", "password", status=403)

    def _protected(self, s: Session, user: Row) -> bool:
        """An administrator (its role is one, whatever its state) or a platform operator: a person manages it."""
        return bool(user["platform_role"]) or self.repo.is_admin_role(s, user["role_id"])

    def _for_agent(self, user_id: int) -> Row:
        """An Agent Key acts on this user: read on its locked row, never an administrator (docs/decisions/0051: a
        leaked key must not take over the login that revokes it): 403 agent_admin_protected."""
        s = self._s()
        existing = self.get(user_id)
        self._lock_for_owner(s, existing)  # the account, then the user: the order of every change
        self.repo.lock_user(s, user_id)
        existing = self.get(user_id)
        if self._protected(s, existing):
            raise AuthError("agent_admin_protected", status=403)
        return existing

    def create(self, p: Row, by_agent: bool = False) -> Row:
        """A new user. By an Agent Key: never an administrator (403 agent_admin_protected/role), and without a
        password (NO_PASSWORD) until a human administrator sets one. In
        SaaS: invited (no `password`: 422 invalid_value/password; an e-mail is required), it chooses its password
        through the link of the invitation (7 days)."""
        self._no_password_by_agent(p, by_agent)
        saas = config.is_saas()
        row = self.from_payload(p)
        password = p.get("password") or ""
        if saas:
            if "password" in p:
                raise AuthError("invalid_value", "password")
            if not row["email"]:
                raise AuthError("required", "email")
        elif not by_agent:
            if not password:
                raise AuthError("required", "password")
            check_password(password, username=row["username"])
        if row["email"] and not valid_email(row["email"]):
            raise AuthError("invalid_value", "email")
        s = self._s()
        self._role(s, row)
        if by_agent and self.repo.is_admin_role(s, row["role_id"]):
            raise AuthError("agent_admin_protected", "role", 403)
        account = tenant.account_id()
        if self.repo.by_username(s, row["username"], account) is not None:
            raise AuthError("duplicate", "username", 409)
        if saas and self.repo.email_taken(s, row["email"]):
            raise AuthError("duplicate", "email", 409)
        companies = self._access(s, p, None, self.repo.is_admin_role(s, row["role_id"]))
        if row["active"]:
            self._check_users_limit(s)
        self._check_new_seats(s, None, False, False, bool(row["active"]), companies)  # 409 limit_reached/seats
        invite = self._invitation(row) if saas else None  # 503 mail_not_configured before anything is written
        u = User(
            **row,
            account_id=account,
            all_companies=companies is None,
            password_hash=NO_PASSWORD if (by_agent or saas) else generate_password_hash(password),
        )
        s.add(u)
        s.flush()
        if companies is not None:
            self.repo.set_access(s, u, companies)
        if invite is not None:
            digest, out = invite
            self.repo.add_token(s, u.id, "invite", digest, _now() + timedelta(days=INVITE_DAYS))
            assert self.mailer is not None
            self.mailer.send(out)
        return public(self.get(u.id))

    def _invitation(self, row: Row) -> tuple[str, Any]:
        """(token hash, the mail) of an invitation, checked before the user is written: 503 mail_not_configured when
        no sender or no public address is configured."""
        if self.mailer is None or self.links is None:
            raise not_configured()
        raw, digest = new_token()
        s = self._s()
        account = self.repo.account(s, tenant.account_id()) or {"name": ""}
        me = self.repo.by_username(s, self.username(), tenant.account_id()) if self.username() else None
        inviter = (me.name if me is not None and me.name else "") or self.username()  # "Alice Tester", not "ui-a"
        out = self.mailer.prepare(
            "invite",
            row["email"],
            "invite",
            row["lang"],
            {
                "name": row["name"],
                "inviter": inviter,
                "account": account["name"],
                "days": INVITE_DAYS,
                "link": f"{self.links()}#invite={raw}",
            },
            account_id=tenant.account_id(),
        )
        return digest, out

    def update(self, user_id: int, p: Row, by_agent: bool = False, me_id: int | None = None) -> Row:
        """Saves a user. A new password or a deactivation ends the user's sessions. An Agent Key sends no password. A
        deactivation or a new e-mail spends the user's open invite and reset links. In SaaS a new e-mail (the login) must
        not be verified by another user (409 duplicate/email) and is verified again through an invitation link sent to
        it (503 mail_not_configured before anything is written). me_id: who acts (None: an Agent Key); only the owner
        changes the owner's e-mail or password (409 owner_protected/email, /password). An Agent Key never makes an
        administrator, nor changes the e-mail, the role or the active state of one, nor where a platform operator works
        (403 agent_admin_protected)."""
        self._no_password_by_agent(p, by_agent)
        existing = self.get(user_id)
        self._lock_for_owner(self._s(), existing)
        if by_agent:  # on the locked row: a promotion at the same time ran first
            self.repo.lock_user(self._s(), user_id)
            existing = self.get(user_id)
        row = self.from_payload(p, existing)
        password = p.get("password") or ""
        if password:
            check_password(password, username=existing["username"])
        if row["email"] != existing["email"] and row["email"] and not valid_email(row["email"]):
            raise AuthError("invalid_value", "email")
        email_changed = row["email"].lower() != (existing["email"] or "").lower()
        saas_email = config.is_saas() and email_changed
        if saas_email and not row["email"]:
            raise AuthError("required", "email")  # in SaaS the e-mail is the login
        s = self._s()
        self._role(s, row)
        if by_agent:
            if row["role_id"] != existing["role_id"] and self.repo.is_admin_role(s, row["role_id"]):
                raise AuthError("agent_admin_protected", "role", 403)
            if self._protected(s, existing):
                for key, column in (("email", "email"), ("role", "role_id"), ("active", "active")):
                    if row[column] != existing[column]:
                        raise AuthError("agent_admin_protected", key, 403)
        if saas_email and self.repo.email_taken(s, row["email"], except_id=user_id):
            raise AuthError("duplicate", "email", 409)
        # the last administrator who can sign in stays one (an administrator without a password does not count)
        last_admin = existing["is_admin"] and existing["active"] and existing["has_password"]
        stays_admin = self.repo.is_admin_role(s, row["role_id"]) and row["active"]
        if last_admin and not stays_admin and not self.repo.count_admins(s, existing["account_id"], user_id):
            raise AuthError("last_admin", "role", 409)
        is_owner = self._is_owner(existing)
        if not stays_admin and is_owner:
            raise AuthError("owner_protected", "role" if row["active"] else "active", 409)
        if is_owner and me_id != user_id and (email_changed or password):
            # the owner's login and password are the owner's own (its "forgot password" link stays open to it)
            raise AuthError("owner_protected", "email" if email_changed else "password", 409)
        companies = self._access(s, p, existing, self.repo.is_admin_role(s, row["role_id"]))
        if by_agent and existing["platform_role"] and self._access_changed(companies, existing):
            raise AuthError("agent_admin_protected", "companies", 403)
        if row["active"] and not existing["active"]:
            self._check_users_limit(s)  # reactivating counts as a new user
        # a re-activation or a company added takes a seat there (409 limit_reached/seats); `companies` is the access
        # saved below (None: every company)
        self._check_new_seats(
            s, user_id, bool(existing["active"]), bool(existing["all_companies"]), bool(row["active"]), companies
        )
        # SaaS, a new address: verified again through an invitation-style link (503 before anything is written)
        invite = self._invitation(row) if saas_email else None
        u = s.get(User, user_id)
        assert u is not None
        for k in ("name", "email", "role_id", "lang", "active"):
            setattr(u, k, row[k])
        if email_changed:
            u.email_verified_at = None  # a new address is verified again (invitation, reset)
        if password:
            u.password_hash = generate_password_hash(password)
        u.all_companies = companies is None
        s.flush()
        if companies is not None or not existing["all_companies"]:
            self.repo.set_access(s, u, companies or [])
        switched_off = existing["active"] and not row["active"]
        if email_changed or switched_off:
            # the open links were for the old address or for a user who may no longer sign in
            now = _now()
            self.repo.use_tokens(s, user_id, "invite", now)
            self.repo.use_tokens(s, user_id, "reset", now)
        if invite is not None:
            digest, out = invite
            self.repo.add_token(s, user_id, "invite", digest, _now() + timedelta(days=INVITE_DAYS))
            assert self.mailer is not None
            self.mailer.send(out)
        s.expire(u, ["role"])  # the role code is read from role_id
        if password or switched_off:
            self.repo.end_sessions(s, user_id)
            s.expire(u)
        return public(self.get(user_id))

    def resend_invite(self, user_id: int, by_agent: bool = False) -> Row:
        """POST /api/users/<id>/invite: the invitation sent again to a user whose e-mail is not verified yet (the old
        link lost or expired). The open invitation links are spent and a new one (INVITE_DAYS) is mailed after the
        commit. 404 another account's (or a deleted) user; 422 required/email (no address); 409 inactive (switched
        off: it could not accept); 409 already_verified (it signs in: a forgotten password is a reset); single
        tenancy: 409 password_set for a user who already has a usable password (it signs in with its user name: the
        administrator sets a new password in the form; only a user without one, e.g. made by an Agent Key, is
        invited); 503 mail_not_configured before anything is written. Returns the user (the route audits
        invite_sent). By an Agent Key: 403 agent_admin_protected for an administrator."""
        existing = self._for_agent(user_id) if by_agent else self.get(user_id)
        if not existing["email"]:
            raise AuthError("required", "email")
        if not existing["active"]:
            raise AuthError("inactive", status=409)
        if existing["email_verified_at"]:
            raise AuthError("already_verified", "email", 409)
        if not config.is_saas() and existing["has_password"]:
            raise AuthError("password_set", status=409)
        digest, out = self._invitation(existing)  # 503 mail_not_configured before any write
        s = self._s()
        now = _now()
        self.repo.use_tokens(s, user_id, "invite", now)
        self.repo.add_token(s, user_id, "invite", digest, now + timedelta(days=INVITE_DAYS))
        assert self.mailer is not None
        self.mailer.send(out)
        return public(existing)

    def unlock(self, user_id: int, by_agent: bool = False) -> Row:
        """Lets a locked user log in again at once (and forgets the failed logins). By an Agent Key: 403
        agent_admin_protected for an administrator (its lockout is what stops the guessing of its password)."""
        self._for_agent(user_id) if by_agent else self.get(user_id)
        u = self._s().get(User, user_id)
        assert u is not None
        u.failed_logins, u.locked_until = 0, None
        return public(self.get(user_id))

    def delete(self, user_id: int, me_id: int | None, by_agent: bool = False) -> None:
        """Deletes a user. One that accepted a policy is kept as evidence (0038 section 4b): marked deleted (it can no
        longer sign in, its user name and e-mail are free again), never removed. By an Agent Key: 403
        agent_admin_protected for an administrator."""
        existing = self._for_agent(user_id) if by_agent else self.get(user_id)
        if user_id == me_id:
            raise AuthError("self_delete", status=409)
        s = self._s()
        self._lock_for_owner(s, existing)
        if (
            existing["is_admin"]
            and existing["active"]
            and existing["has_password"]
            and not self.repo.count_admins(s, existing["account_id"], user_id)
        ):
            raise AuthError("last_admin", status=409)
        if self._is_owner(existing):
            raise AuthError("owner_protected", status=409)
        u = s.get(User, user_id)
        assert u is not None
        if not self.repo.has_evidence(s, user_id):
            s.delete(u)
            return
        u.deleted_at, u.active, u.default_branch_id = _now(), False, None
        u.password_hash = NO_PASSWORD + secrets.token_hex(8)
        self.repo.set_access(s, u, [])
        s.execute(delete(UserToken).where(UserToken.user_id == user_id))
        s.flush()
        self.repo.end_sessions(s, user_id)


class AuthService:
    def __init__(
        self,
        repo: UserRepository,
        audit: Callable[..., None] | None = None,
        failures: Callable[[str, datetime], int] | None = None,
        client_ip: Callable[[], str] | None = None,
        mailer: MailService | None = None,
        links: Callable[[], str] | None = None,
        optional: Callable[[str], Any] | None = None,
    ):
        """audit(event, username, account_id=None, **details): keeps a security event (the audit trail); account_id:
        the user's account when the event has no caller yet (a login, a reset, an invitation accepted), so the event
        is the account's (the person's file, export and anonymization, docs/decisions/0038 §3).
        failures(ip, since): the failed logins / signatures from that address since then (the throttle).
        client_ip(): the caller's address ("" when unknown: no throttle).
        mailer / links(): the password-reset mails and the public address of their links.
        optional(name): a service of another module when it is registered, else None (legal, captcha)."""
        self.repo = repo
        self.audit = audit or (lambda *a, **k: None)
        self.failures = failures or (lambda ip, since: 0)
        self.client_ip = client_ip or (lambda: "")
        self.mailer = mailer
        self.links = links
        self.optional = optional or (lambda name: None)
        # checked when the user is unknown, inactive or locked: the same time as a real password check
        self._dummy_hash = generate_password_hash(secrets.token_hex(16))

    # ---------------------------------------------------------------- password check
    def _throttled(self) -> bool:
        attempts, minutes = throttle()
        ip = self.client_ip()
        if not attempts or not ip:
            return False
        return self.failures(ip, _now() - timedelta(minutes=minutes)) >= attempts

    def _find(self, s: Session, name: str, account_id: int | None) -> User | None:
        """The user a password is checked for: in an account (second signature, own password) by user name, else by
        login name. A user of a closed account is not found."""
        u = self.repo.by_username(s, name, account_id) if account_id is not None else self.repo.by_login(s, name)
        if u is None:
            return None
        if s.scalar(select(Account.status).where(Account.id == u.account_id)) == CLOSED:
            return None
        return u

    def _verify(self, username: str, password: str, login: bool, account_id: int | None = None) -> tuple[str, Row]:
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
            u = self._find(s, username, account_id)
            if u is not None:
                # the event is the user's (its name, its account: the person's file, export and anonymization find it)
                info.update(username=u.username, account_id=u.account_id)
            if u is None or not u.active:
                check_password_hash(self._dummy_hash, password)
                return ("unknown_user" if u is None else "inactive"), info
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
            if login and config.is_saas() and self.repo.seat_suspended(s, u.id, u.account_id, u.all_companies):
                return "seat_suspended", info  # decision 0040 §4: the data stays, the person cannot sign in
            if login:
                u.last_login = now
            role = s.get(Role, u.role_id)
            info.update(id=u.id, role=u.role, is_admin=bool(role and role.active and role.is_admin))
            return "ok", info

    def login(self, username: str, password: str) -> int:
        """The user id after checking the password; records the login time. `username` is the login name (the
        verified e-mail, or the user name in single tenancy). 401 bad_login for an unknown, inactive user or a wrong
        password (also the one that locks the account, and while it is locked); 423 locked (minutes left in detail)
        only for the right password of a locked account; 429 too_many_attempts when the caller's address made too
        many failed attempts (see the top of the file)."""
        outcome, info = self._verify(username, password, login=True)
        name, acc = info["username"], info.get("account_id")
        if outcome == "ok":
            self.audit("login_ok", name, account_id=acc)
            return int(info["id"])
        if outcome == "throttled":
            self.audit("login_failed", name, account_id=acc, reason="throttled")
            raise AuthError("too_many_attempts", status=429)
        if outcome == "locked":
            self.audit("login_locked", name, account_id=acc, minutes=info["minutes"])
            raise AuthError("locked", status=423, detail=str(info["minutes"]))
        if outcome == "seat_suspended":
            self.audit("login_failed", name, account_id=acc, reason="seat_suspended")
            raise AuthError("seat_suspended", status=403)
        if outcome == "now_locked":
            self.audit("login_failed", name, account_id=acc, reason="bad_password")
            self.audit("locked", name, account_id=acc, minutes=info["minutes"], attempts=info["attempts"])
        else:
            reason = "locked" if outcome == "locked_bad" else outcome
            self.audit(
                "login_failed",
                name,
                account_id=acc,
                reason=reason,
                **({"attempt": info["attempt"]} if "attempt" in info else {}),
            )
        raise AuthError("bad_login", status=401)

    def signer(self, username: str, password: str) -> Row:
        """A second signature (shop floor records): another user of the same account, checked with their own
        password (failures counted and locked like a login). Returns {username, role, is_admin}; 422 bad_signature
        (field cSecondPassword) when the user is unknown, inactive, locked or the password is wrong (not 401: the
        operator stays logged in); 429 too_many_attempts when the address made too many failed attempts."""
        if not text(username):
            raise AuthError("required", "cSecondUser")
        if not password:
            raise AuthError("required", "cSecondPassword")
        outcome, info = self._verify(username, password, login=False, account_id=tenant.account_id())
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
        """The user of a session (with the access of their role), or None when the user is gone, deleted, inactive,
        of a closed account, or the session was ended (its number is not the user's session_version any more)."""
        row = self.repo.get(user_id)
        if row is None or not row["active"] or row["deleted_at"] or int(row["session_version"]) != int(version or 0):
            return None
        if row.get("account_status") == CLOSED:
            return None
        return row

    def end_sessions(self, user: Row) -> int:
        """Ends every session of the user (logout), in the request's transaction. Returns the new number."""
        return self.repo.end_sessions(database.current(), int(user["id"]))

    def confirm_password(self, user: Row, password: str, field: str = "password") -> None:
        """The signed-in user types their own password again before a change that matters (a new password, the closing
        of the account). `field`: the field of the refusals: 422 bad_password, 423 locked, 429 too_many_attempts."""
        outcome, info = self._verify(user["username"], password or "", login=False, account_id=user["account_id"])
        if outcome == "ok":
            return
        self.audit("password_failed", user["username"], reason=outcome)
        if outcome == "now_locked":
            self.audit("locked", user["username"], minutes=info["minutes"], attempts=info["attempts"])
        if outcome == "throttled":
            raise AuthError("too_many_attempts", field, status=429)
        if outcome in ("locked", "locked_bad"):
            raise AuthError("locked", field, status=423, detail=str(info["minutes"]))
        raise AuthError("bad_password", field)

    def change_password(self, user: Row, current: str, new: str) -> int:
        """The user changes their own password; every other session of the user ends. Returns the new session
        number (the route keeps it in the cookie of this session once the change is saved).
        The current password is checked like a login (_verify): a wrong one counts toward the lockout and the throttle
        of the address, so a stolen session cannot guess it without limit; 429 too_many_attempts when throttled,
        423 locked while the account is locked."""
        check_password(new, username=user["username"])
        self.confirm_password(user, current, "current")
        s = database.current()
        u = s.get(User, user["id"])
        assert u is not None
        u.password_hash = generate_password_hash(new)
        s.flush()
        version = self.repo.end_sessions(s, int(user["id"]))
        self.audit("password_changed", user["username"])
        return version

    def set_lang(self, user: Row, lang: str) -> None:
        """Keep the language the user picked: en or fr (anything else: 422 invalid_choice/lang)."""
        if lang not in LANGS:
            raise AuthError("invalid_choice", "lang")
        u = database.current().get(User, user["id"])
        if u is not None:
            u.lang = lang

    def set_marketing_consent(self, user: Row, consent: Any) -> None:
        """CASL (0038 section 4b): the user's consent to marketing e-mails, true or false (null = none). 422
        invalid_value/consent for anything but a boolean."""
        if not isinstance(consent, bool):
            raise AuthError("invalid_value", "consent")
        u = database.current().get(User, user["id"])
        if u is not None:
            u.marketing_consent_at = _now() if consent else None
        self.audit("marketing_consent", user["username"], consent=consent)

    def remember_branch(self, user: Row, branch_id: int | None) -> None:
        """POST /api/auth/context with remember: the branch the user starts in next time."""
        u = database.current().get(User, user["id"])
        if u is not None:
            u.default_branch_id = branch_id

    # ---------------------------------------------------------------- password reset and invitations
    def _captcha(self, token: Any) -> None:
        captcha = self.optional("captcha")
        if captcha is not None:
            captcha.check(text(token) or None, self.client_ip())

    def request_reset(self, email: str, captcha: Any = None) -> None:
        """POST /api/auth/password-reset: a link (24 h, single use) to the user of this e-mail, after the commit. The
        same answer whether the e-mail is known or not; at most RESETS_PER_HOUR links an hour per user. 422
        required/email, invalid_value/email, captcha_failed; 503 mail_not_configured (before anything is written)."""
        email = text(email).strip()
        if not email:
            raise AuthError("required", "email")
        if not valid_email(email):
            raise AuthError("invalid_value", "email")
        self._captcha(captcha)
        if self.mailer is None or self.links is None or not self.mailer.platform_ready():
            raise not_configured()
        base = self.links()
        s = database.current()
        u = self.repo.by_reset_email(s, email)
        if u is None or not u.active:
            self.audit("password_reset_asked", "", known=False)
            return
        if s.scalar(select(Account.status).where(Account.id == u.account_id)) == CLOSED:
            return
        now = _now()
        if self.repo.count_tokens(s, u.id, "reset", now - timedelta(hours=1)) >= RESETS_PER_HOUR:
            self.audit("password_reset_asked", u.username, account_id=u.account_id, known=True, sent=False)
            return
        raw, digest = new_token()
        out = self.mailer.prepare(
            "reset",
            u.email,
            "reset",
            u.lang,
            {"name": u.name, "hours": RESET_HOURS, "link": f"{base}#reset={raw}"},
            account_id=u.account_id,
        )
        self.repo.add_token(s, u.id, "reset", digest, now + timedelta(hours=RESET_HOURS))
        self.mailer.send(out)
        self.audit("password_reset_asked", u.username, account_id=u.account_id, known=True, sent=True)

    def _token_user(self, s: Session, token: Any, purpose: str) -> tuple[UserToken, User]:
        """The token (locked) and its user: 422 invalid_token for an unknown, used or expired token or a user that
        cannot sign in any more (one answer for all)."""
        raw = text(token)
        tok = self.repo.take_token(s, token_hash(raw), purpose, _now()) if raw else None
        u = s.get(User, tok.user_id) if tok is not None else None
        if tok is None or u is None or u.deleted_at is not None or not u.active:
            raise AuthError("invalid_token", "token")
        if s.scalar(select(Account.status).where(Account.id == u.account_id)) == CLOSED:
            raise AuthError("invalid_token", "token")
        return tok, u

    def confirm_reset(self, token: Any, password: str) -> None:
        """POST /api/auth/password-reset/confirm: the new password; every session of the user ends, the lock and the
        other reset links go. 422 invalid_token, password_short, password_weak."""
        s = database.current()
        tok, u = self._token_user(s, token, "reset")
        check_password(password or "", username=u.username)
        now = _now()
        u.password_hash = generate_password_hash(password)
        u.failed_logins, u.locked_until = 0, None
        self.repo.use_tokens(s, u.id, "reset", now)
        tok.used_at = now
        s.flush()
        self.repo.end_sessions(s, u.id)
        self.audit("password_reset", u.username, account_id=u.account_id)

    def accept_invite(
        self,
        token: Any,
        password: str,
        accepted: Any = None,
        locale: str = "",
        marketing: Any = False,
        user_agent: str = "",
    ) -> tuple[int, int]:
        """POST /api/auth/invite/accept: the invited user chooses its password, which verifies its e-mail; the
        policies are accepted (SaaS, through the legal module) and the CASL box kept. Returns (user id, session
        number) to sign in. 422 invalid_token, password_short, password_weak, policy_acceptance_required/accepted
        (detail: the missing versions); 409 duplicate/email (another account verified this e-mail meanwhile)."""
        s = database.current()
        tok, u = self._token_user(s, token, "invite")
        check_password(password or "", username=u.username)
        legal = self.optional("legal") if config.is_saas() else None
        if legal is not None:
            missing = legal.missing(accepted)
            if missing:
                raise DetailError("policy_acceptance_required", "accepted", 422, missing)
        if self.repo.email_taken(s, u.email, except_id=u.id):
            raise AuthError("duplicate", "email", 409)
        if u.active:  # the seat is counted since the invitation: over the plan now (a smaller plan), 409 limit_reached
            UserService._check_seats(self.repo.seat_companies(s, u.account_id, u.id, u.all_companies), adding=0)
        now = _now()
        u.password_hash = generate_password_hash(password)
        u.email_verified_at = now  # active stays what the administrator set (a deactivated invitee: invalid_token)
        if locale in LANGS:
            u.lang = locale
        if marketing is True:
            u.marketing_consent_at = now
        self.repo.use_tokens(s, u.id, "invite", now)
        tok.used_at = now
        s.flush()
        if legal is not None:
            legal.record(u.id, u.account_id, accepted, locale or u.lang, "invite", self.client_ip(), user_agent)
        version = self.repo.end_sessions(s, u.id)
        self.audit("invite_accepted", u.username, account_id=u.account_id)
        return int(u.id), version

    # ---------------------------------------------------------------- start-up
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
        create_app calls it under database.startup_lock(), so two processes starting together create one.

        ERP_TENANCY=saas: there is no tenant at start-up, and people sign in with a verified e-mail only. The
        administrator is created in the platform's own account (the first one, as `flask platform-operator`) with
        the e-mail ERP_ADMIN_EMAIL, verified, and the platform operator role; only while that account has no user.
        Without ERP_ADMIN_EMAIL nothing is created (a warning says how to create the operator)."""
        saas = config.is_saas()
        email = os.environ.get("ERP_ADMIN_EMAIL", "").strip()
        with database.session_scope() as s:
            if saas:
                account = s.scalar(select(Account.id).order_by(Account.id).limit(1))
                if account is None:
                    raise RuntimeError("PowerERP: no account in the database (migration 0001 creates the first one)")
                if s.scalar(select(func.count()).select_from(User).where(User.account_id == account)):
                    return
                if not email:
                    logger.warning(
                        "PowerERP: ERP_TENANCY=saas and no platform administrator: set ERP_ADMIN_EMAIL (and "
                        "ERP_ADMIN_PASSWORD) and restart, or run `flask platform-operator <e-mail> --create`"
                    )
                    return
                if not valid_email(email):
                    raise RuntimeError(f"PowerERP: ERP_ADMIN_EMAIL is not an e-mail address: {email!r}")
            else:
                if s.scalar(select(func.count()).select_from(User)):
                    return
                account = tenant.account_id()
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
                    account_id=account,
                    username=username,
                    name="Administrator",
                    email=email if saas else "",
                    email_verified_at=_now() if saas else None,
                    platform_role="operator" if saas else "",
                    role_id=s.scalar(select(Role.id).where(Role.account_id == account, Role.code == ADMIN_ROLE)),
                    all_companies=True,
                    lang="en",
                    active=True,
                    password_hash=generate_password_hash(password),
                )
            )
            s.flush()
            where = cls._write_password(username, password) if generated else None  # fails: nothing is created
        who = f"{username} <{email}>, platform operator" if saas else username
        if where is None:
            logger.warning("PowerERP: created administrator '%s' (password from ERP_ADMIN_PASSWORD)", who)
        else:
            logger.warning(
                "PowerERP: created administrator '%s' with a generated password, written to %s: read it, sign in, "
                "change the password (My account) and delete the file",
                who,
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


# ---------------------------------------------------------------- the platform operator (flask platform-operator)


def make_operator(email: str, create: Row | None = None, revoke: bool = False) -> Row:
    """Gives (or takes back, revoke) the platform operator role to the user with this e-mail (0038 section 3: never
    through the API). create {name, password, username?}: creates that user in the platform's own account (the first
    account) as an administrator, its e-mail verified, when nobody has the e-mail. Returns {username, account_id,
    platform_role, created}. ValueError with the reason when it cannot."""
    email = text(email).strip()
    if not valid_email(email):
        raise ValueError(f"not an e-mail address: {email!r}")
    repo = UserRepository()
    with database.session_scope() as s:
        u = repo.by_verified_email(s, email)
        if u is None:
            matches = list(
                s.scalars(
                    select(User).where(func.lower(User.email) == email.lower(), User.deleted_at.is_(None)).limit(2)
                )
            )
            if len(matches) > 1:
                raise ValueError(f"several users have the e-mail {email}: verify one first")
            u = matches[0] if matches else None
        created = False
        if u is None:
            if revoke:
                raise ValueError(f"no user has the e-mail {email}")
            if not create:
                raise ValueError(f"no user has the e-mail {email}: use --create")
            account = s.scalar(select(Account.id).order_by(Account.id).limit(1))
            if account is None:
                raise ValueError("no account in the database")
            username = text(create.get("username")) or email.split("@", 1)[0]
            if reserved_username(username) or repo.by_username(s, username, account) is not None:
                raise ValueError(f"the user name {username!r} is taken in account {account}: give --username")
            check_password(create.get("password") or "", username=username)
            role_id = s.scalar(select(Role.id).where(Role.account_id == account, Role.code == ADMIN_ROLE))
            if role_id is None:
                raise ValueError(f"account {account} has no {ADMIN_ROLE} role")
            u = User(
                account_id=account,
                username=username,
                name=text(create.get("name")) or username,
                email=email,
                role_id=role_id,
                all_companies=True,
                lang="fr",
                active=True,
                password_hash=generate_password_hash(create["password"]),
            )
            s.add(u)
            created = True
        if u.email_verified_at is None and not repo.email_taken(s, email, except_id=u.id):
            u.email_verified_at = _now()  # the operator signs in with its e-mail
        u.platform_role = "" if revoke else "operator"
        s.flush()
        return {
            "username": u.username,
            "account_id": u.account_id,
            "platform_role": u.platform_role,
            "created": created,
        }


__all__ = [
    "AuthError",
    "AuthService",
    "DetailError",
    "NotFound",
    "UserRepository",
    "UserService",
    "check_password",
    "limit_reached",
    "lockout",
    "make_operator",
    "new_token",
    "parse_companies",
    "public",
    "throttle",
    "token_hash",
]
