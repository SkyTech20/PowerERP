"""The tables of the account area (docs/decisions/0038 §5, 0040 §8 and §10): the onboarding answers on the company,
the account exports, the closing and the purge. In the request's transaction (database.current()) for the routes; the
jobs (export, purge) open their own, as the owner of the tables (core/jobs.py: database.as_owner()), and filter by the
account / company themselves."""

from __future__ import annotations

import secrets
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime
from typing import Any

from sqlalchemy import ColumnElement, Table, delete, func, or_, select, update
from sqlalchemy.orm import Session

from powererp import database
from powererp.database import Base
from powererp.models import (
    Account,
    AccountExport,
    AccountSubscription,
    AuditEvent,
    Company,
    Setting,
    SignupRequest,
    User,
    UserToken,
)
from powererp.models.core import ADMIN_ROLE, Role

Row = dict[str, Any]
# Kept by the purge (decision 0038 §5): the account and its companies' rows (names only), the users (anonymized) and
# their roles, the billing records (Quebec tax law keeps them 6 years) and the policy acceptances (legal evidence).
KEPT_TABLES = frozenset(
    {
        "accounts",
        "companies",
        "users",
        "roles",
        "role_permissions",
        "policy_acceptances",
        "account_subscriptions",
        "subscription_events",
        "subscription_items",
        "checkout_sessions",
        "purchases",
        "trial_history",
        "usage_buckets",
        "usage_events",
        "billing_events",
    }
)
# columns never exported (secrets, hashes) and the generated columns (<col>_ci, a copy)
SECRET_COLUMNS = frozenset({"password_hash", "token_hash", "key_hash", "secret_hash"})
NOT_EXPORTED = frozenset({"account_exports"})  # the exports themselves
LIVE = ("trialing", "active", "past_due", "unpaid")


def _cols(t: Table) -> list[Any]:
    return [c for c in t.c if c.computed is None and c.name not in SECRET_COLUMNS and not c.name.endswith("_enc")]


def company_tables() -> list[tuple[Table, Table | None]]:
    """(table, parent) of every table holding a company's rows, parents first: those with a company_id (parent None)
    and their child tables without one (parent: the table with a company_id their parent_id points to)."""
    out: list[tuple[Table, Table | None]] = []
    owners: set[str] = set()
    for t in Base.metadata.sorted_tables:
        if "company_id" in t.c and t.name != "companies":
            out.append((t, None))
            owners.add(t.name)
    for t in Base.metadata.sorted_tables:
        if "company_id" in t.c or "parent_id" not in t.c:
            continue
        parents = {fk.column.table for fk in t.c.parent_id.foreign_keys}
        if len(parents) == 1:
            parent = parents.pop()
            if isinstance(parent, Table) and parent.name in owners:
                out.append((t, parent))
    order = {t.name: i for i, t in enumerate(Base.metadata.sorted_tables)}
    return sorted(out, key=lambda tp: order[tp[0].name])


# the answers of the onboarding that Administration > Companies saves too
COMPANY_FORM = frozenset({"name", "province", "timezone", "currency"})


@contextmanager
def _work() -> Iterator[Session]:
    """The session of the work being done: the request's, or the job's unit of work (one per export / account)."""
    yield database.current()


class AccountRepository:
    @staticmethod
    def _s() -> Session:
        return database.current()

    # ---------------------------------------------------------------- onboarding
    def company(self, company_id: int, lock: bool = False) -> Row | None:
        q = select(Company).where(Company.id == company_id)
        c = self._s().scalar(q.with_for_update() if lock else q)
        if c is None:
            return None
        return {
            "id": int(c.id),
            "account_id": int(c.account_id),
            "name": c.name,
            "country": c.country,
            "province": c.province,
            "timezone": c.timezone,
            "currency": c.currency,
            "lang": c.lang,
            "industry": c.industry,
            "staff_range": c.staff_range,
            "needs": list(c.needs or []),
            "first_objective": c.first_objective,
            "onboarding_step": c.onboarding_step,
            "first_session": c.first_session,
        }

    def save_company(self, company_id: int, values: Row) -> None:
        if values:
            if not values.keys().isdisjoint(COMPANY_FORM):  # an open form of the company is then stale (0051)
                values = {**values, "version": Company.version + 1}
            self._s().execute(update(Company).where(Company.id == company_id).values(**values))

    def set_demo(self, account_id: int) -> None:
        self._s().execute(update(Account).where(Account.id == account_id).values(is_demo=True))

    # ---------------------------------------------------------------- accounts
    def account(self, account_id: int, lock: bool = False) -> Account | None:
        q = select(Account).where(Account.id == account_id)
        # locked: the row as it is now, not the copy this transaction read before the lock
        return self._s().scalar(q.with_for_update().execution_options(populate_existing=True) if lock else q)

    def has_operator(self, account_id: int) -> bool:
        """The platform's own account: one of its users is a platform operator."""
        q = select(User.id).where(User.account_id == account_id, User.platform_role == "operator").limit(1)
        return self._s().scalar(q) is not None

    def company_ids(self, account_id: int) -> list[int]:
        return [int(x) for x in self._s().scalars(select(Company.id).where(Company.account_id == account_id))]

    def admins(self, account_id: int) -> list[Row]:
        """The active administrators of the account with a verified e-mail: {email, lang, name} (the notices)."""
        rows = self._s().execute(
            select(User.email, User.lang, User.name)
            .join(Role, Role.id == User.role_id)
            .where(
                User.account_id == account_id,
                User.active.is_(True),
                User.deleted_at.is_(None),
                User.email_verified_at.is_not(None),
                or_(Role.is_admin.is_(True), Role.code == ADMIN_ROLE),
            )
            .order_by(User.id)
        )
        return [{"email": r.email, "lang": r.lang, "name": r.name} for r in rows]

    # ---------------------------------------------------------------- exports
    def queued_export(self, account_id: int) -> bool:
        return (
            self._s().scalar(
                select(AccountExport.id).where(AccountExport.account_id == account_id, AccountExport.status == "queued")
            )
            is not None
        )

    def add_export(self, account_id: int, company_id: int, by: str, now: datetime) -> int:
        e = AccountExport(account_id=account_id, company_id=company_id, requested_by=by[:80], created_at=now)
        s = self._s()
        s.add(e)
        s.flush()
        return int(e.id)

    def exports(self, account_id: int) -> list[Row]:
        rows = self._s().scalars(
            select(AccountExport).where(AccountExport.account_id == account_id).order_by(AccountExport.id.desc())
        )
        return [self._export_row(e) for e in rows]

    def export(self, account_id: int, export_id: int) -> Row | None:
        e = self._s().scalar(
            select(AccountExport).where(AccountExport.id == export_id, AccountExport.account_id == account_id)
        )
        return self._export_row(e) if e is not None else None

    @staticmethod
    def _export_row(e: AccountExport) -> Row:
        return {
            "id": int(e.id),
            "account_id": int(e.account_id),
            "company_id": int(e.company_id),
            "requested_by": e.requested_by,
            "status": e.status,
            "file_path": e.file_path,
            "size": int(e.size or 0),
            "created_at": e.created_at,
            "expires_at": e.expires_at,
        }

    @staticmethod
    def queued_exports() -> list[Row]:
        """Every queued export (the job, its own transaction)."""
        with _work() as s:
            rows = s.scalars(select(AccountExport).where(AccountExport.status == "queued").order_by(AccountExport.id))
            return [AccountRepository._export_row(e) for e in rows]

    @staticmethod
    def finish_export(export_id: int, values: Row) -> None:
        with _work() as s:
            s.execute(update(AccountExport).where(AccountExport.id == export_id).values(**values))

    @staticmethod
    def expired_files(now: datetime) -> list[Row]:
        with _work() as s:
            rows = s.scalars(
                select(AccountExport).where(
                    AccountExport.status == "ready", AccountExport.expires_at <= now, AccountExport.file_path != ""
                )
            )
            return [AccountRepository._export_row(e) for e in rows]

    @staticmethod
    def company_rows(company_id: int) -> Iterator[tuple[str, list[str], list[Row]]]:
        """(table, columns, rows) of every table of the company (company_tables()), its own transaction; the secrets
        and generated columns are left out."""
        with _work() as s:
            for t, parent in company_tables():
                if t.name in NOT_EXPORTED:
                    continue
                cols = _cols(t)
                q = select(*cols)
                if parent is None:
                    q = q.where(t.c.company_id == company_id)
                else:
                    q = q.where(t.c.parent_id.in_(select(parent.c.id).where(parent.c.company_id == company_id)))
                rows = [dict(r._mapping) for r in s.execute(q)]
                yield t.name, [c.name for c in cols], rows

    @staticmethod
    def account_rows(account_id: int, company_id: int) -> Row:
        """The account part of an export: the account, the company, the users (no password) and the account's privacy
        policy setting."""
        with _work() as s:
            a = s.get(Account, account_id)
            c = s.get(Company, company_id)
            users = [
                {"id": int(u.id), "username": u.username, "name": u.name, "email": u.email, "role": u.role,
                 "lang": u.lang, "active": bool(u.active), "createdAt": u.created_at, "lastLogin": u.last_login}
                for u in s.scalars(select(User).where(User.account_id == account_id, User.deleted_at.is_(None)))
            ]  # fmt: skip
            policy = s.scalar(select(Setting.value).where(Setting.key == f"privacy.policy.{account_id}"))
            return {
                "account": {"id": account_id, "name": a.name if a else "", "status": a.status if a else ""},
                "company": {"id": company_id, "code": c.code if c else "", "name": c.name if c else ""},
                "users": users,
                "privacyPolicy": policy,
            }

    # ---------------------------------------------------------------- closing and purge (jobs: own transactions)
    @staticmethod
    def close(account: Account, purge_on: date) -> None:
        """The account asked to be closed: closing, purged by the job on purge_on."""
        account.closing_from = account.status
        account.status = "closing"
        account.purge_after = purge_on

    @staticmethod
    def cancel_closing(account: Account) -> None:
        """The account goes on with the status it had: a suspended one stays suspended ("": an account closing since
        before the column, which was not kept: active)."""
        account.status = account.closing_from or "active"
        account.closing_from = ""
        account.purge_after = None

    @staticmethod
    def closing_due(today: date) -> list[int]:
        with _work() as s:
            return [
                int(x)
                for x in s.scalars(
                    select(Account.id)
                    .where(Account.status == "closing", Account.purge_after <= today)
                    .order_by(Account.id)
                )
            ]

    @staticmethod
    def inactivity(account_id: int | None = None) -> list[Row]:
        """The accounts (one: account_id) the inactivity purge watches: active or suspended, not the platform's (an operator's), without
        a paid live tier; with their last member login (or creation) and admins. Its own transaction."""
        with _work() as s:
            operators = select(User.account_id).where(User.platform_role == "operator")
            paid = select(AccountSubscription.account_id).where(
                AccountSubscription.kind.in_(("tier", "trial")),
                AccountSubscription.status.in_(LIVE),
                AccountSubscription.source.in_(("manual", "stripe")),  # paid: not free, not a trial
            )
            last = (
                select(func.max(User.last_login))
                .where(User.account_id == Account.id, User.deleted_at.is_(None))
                .scalar_subquery()
            )
            rows = s.execute(
                select(Account.id, Account.name, Account.created_at, last.label("last_login"))
                .where(
                    Account.status.in_(("active", "suspended")),
                    Account.id.not_in(operators),
                    Account.id.not_in(paid),
                    *([Account.id == account_id] if account_id is not None else []),
                )
                .order_by(Account.id)
            )
            return [{"id": int(r.id), "name": r.name, "last": r.last_login or r.created_at} for r in rows]

    @staticmethod
    def notice_sent(account_id: int, days: int, since: datetime) -> date | None:
        """The purge date a notice of this many days sent to the account since then announced (audit event
        purge_notice, details.deadline; the latest one), None when no such notice was sent."""
        with _work() as s:
            raw = s.scalar(
                select(func.max(AuditEvent.details["deadline"].as_string())).where(
                    AuditEvent.account_id == account_id,
                    AuditEvent.kind == "security",
                    AuditEvent.event == "purge_notice",
                    AuditEvent.at >= since,
                    AuditEvent.details["days"].as_integer() == days,
                )
            )
            try:
                return date.fromisoformat(raw) if raw else None
            except ValueError:
                return None

    @staticmethod
    def purge(account_id: int, now: datetime) -> dict[str, int]:
        """Delete the account's business data (every table holding its companies' rows or its account_id, but
        KEPT_TABLES), its tokens, sign-up requests and privacy setting; anonymize its users; set it closed. One
        transaction; returns {table: rows deleted} (files of the exports: the caller). Must run as the owner. Whether
        it is due: ClosureService._purge, on the same locked row."""
        counts: dict[str, int] = {}
        with _work() as s:
            a = s.scalar(select(Account).where(Account.id == account_id).with_for_update())
            if a is None or a.status == "closed":
                return counts
            a.status = "closing"
            s.flush()
            companies = select(Company.id).where(Company.account_id == account_id)
            users = select(User.id).where(User.account_id == account_id)
            parents = dict(company_tables())
            # the users first: their default branch goes with the branches
            for u in s.scalars(select(User).where(User.account_id == account_id)):
                u.username = f"deleted-{u.id}"
                u.name = ""
                u.password_hash = "!" + secrets.token_hex(16)
                u.active = False
                u.platform_role = ""
                u.marketing_consent_at = None
                u.default_branch_id = None
                u.session_version = (u.session_version or 0) + 1
                if u.deleted_at is None:
                    u.deleted_at = now
            s.flush()
            for t in reversed(Base.metadata.sorted_tables):
                if t.name in KEPT_TABLES:
                    continue
                where: list[ColumnElement[bool]] = []
                if "company_id" in t.c:
                    where.append(t.c.company_id.in_(companies))
                if "account_id" in t.c:
                    where.append(t.c.account_id == account_id)
                parent = parents.get(t)
                if not where and parent is not None:
                    where.append(t.c.parent_id.in_(select(parent.c.id).where(parent.c.company_id.in_(companies))))
                if not where:
                    continue
                n = s.execute(delete(t).where(or_(*where))).rowcount or 0
                if n:
                    counts[t.name] = int(n)
            counts["user_tokens"] = int(s.execute(delete(UserToken).where(UserToken.user_id.in_(users))).rowcount or 0)
            counts["signup_requests"] = int(
                s.execute(delete(SignupRequest).where(SignupRequest.user_id.in_(users))).rowcount or 0
            )
            s.execute(delete(Setting).where(Setting.key == f"privacy.policy.{account_id}"))
            a.status = "closed"
            a.closed_at = now
            a.billing_email = ""
            # the companies keep their names, business numbers and Stripe customer (the billing records): not the
            # billing e-mail (the owner's, from the sign-up)
            s.execute(update(Company).where(Company.account_id == account_id).values(billing_email=""))
        return counts

    @staticmethod
    def rows_of_companies(account_id: int) -> int:
        """The business rows left for the account's companies (tests and the purge log)."""
        total = 0
        with _work() as s:
            ids = [int(x) for x in s.scalars(select(Company.id).where(Company.account_id == account_id))]
            if not ids:
                return 0
            for t, parent in company_tables():
                if t.name in KEPT_TABLES:
                    continue
                if parent is None:
                    q = select(func.count()).select_from(t).where(t.c.company_id.in_(ids))
                else:
                    q = (
                        select(func.count())
                        .select_from(t)
                        .where(t.c.parent_id.in_(select(parent.c.id).where(parent.c.company_id.in_(ids))))
                    )
                total += int(s.scalar(q) or 0)
        return total


__all__ = ["KEPT_TABLES", "AccountRepository", "company_tables"]
