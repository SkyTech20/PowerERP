"""The tables of the legal policies (docs/decisions/0038 section 4b), in the request's transaction.

policy_versions is a platform table (no account, no company): one row per policy, version and language.
policy_acceptances belongs to an account: rows are only ever added (legal evidence; the app role has no UPDATE nor
DELETE on it, and its foreign keys to the user and to the version are RESTRICT).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import Any, cast

from sqlalchemy import Table, and_, delete, func, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from powererp import database
from powererp.models import PolicyAcceptance, PolicyVersion, Role, User
from powererp.models.core import ADMIN_ROLE

Row = dict[str, Any]
VERSIONS = cast(Table, PolicyVersion.__table__)
ACCEPTANCES = cast(Table, PolicyAcceptance.__table__)
PUBLISHED = "published"
DRAFT = "draft"


def _rows(result: Iterable[Any]) -> list[Row]:
    return [dict(r._mapping) for r in result]


class LegalRepository:
    """Policy versions (one row per language) and the acceptances of the users."""

    @staticmethod
    def _s() -> Session:
        return database.current()

    # ------------------------------------------------------------ versions
    def rows(self, policy: str | None = None) -> list[Row]:
        """Every row of a policy (or of every policy), by policy, version and language."""
        t = VERSIONS
        q = select(t).order_by(t.c.policy, t.c.version, t.c.locale)
        if policy is not None:
            q = q.where(t.c.policy == policy)
        return _rows(self._s().execute(q))

    def version(self, policy: str, version: int, lock: bool = False) -> list[Row]:
        """The rows (one per language) of a version; locked (FOR UPDATE) when asked."""
        t = VERSIONS
        q = select(t).where(t.c.policy == policy, t.c.version == version).order_by(t.c.locale)
        if lock:
            q = q.with_for_update()
        return _rows(self._s().execute(q))

    def next_version(self, policy: str) -> int:
        t = VERSIONS
        last = self._s().scalar(select(func.max(t.c.version)).where(t.c.policy == policy))
        return int(last or 0) + 1

    def has_version(self, policy: str) -> bool:
        t = VERSIONS
        return self._s().scalar(select(t.c.id).where(t.c.policy == policy).limit(1)) is not None

    def insert(self, policy: str, version: int, contents: Mapping[str, str], by: str, if_absent: bool = False) -> None:
        """A new draft: one row per language. if_absent: a row already there is kept (the start-up load, two
        processes starting together)."""
        stmt = pg_insert(VERSIONS)
        if if_absent:
            stmt = stmt.on_conflict_do_nothing()
        self._s().execute(
            stmt,
            [
                {
                    "policy": policy,
                    "version": version,
                    "locale": loc,
                    "content": text,
                    "status": DRAFT,
                    "created_by": by,
                }
                for loc, text in contents.items()
            ],
        )

    def set_contents(self, policy: str, version: int, contents: Mapping[str, str]) -> None:
        t = VERSIONS
        for loc, text in contents.items():
            self._s().execute(
                update(t)
                .where(t.c.policy == policy, t.c.version == version, t.c.locale == loc, t.c.status == DRAFT)
                .values(content=text)
            )

    def delete_draft(self, policy: str, version: int) -> None:
        t = VERSIONS
        self._s().execute(delete(t).where(t.c.policy == policy, t.c.version == version, t.c.status == DRAFT))

    def publish(
        self, policy: str, version: int, contents: Mapping[str, str], effective_at: datetime, by: str, at: datetime
    ) -> None:
        t = VERSIONS
        for loc, text in contents.items():
            self._s().execute(
                update(t)
                .where(t.c.policy == policy, t.c.version == version, t.c.locale == loc)
                .values(content=text, status=PUBLISHED, effective_at=effective_at, published_by=by, published_at=at)
            )

    def current(self, now: datetime) -> dict[str, Row]:
        """policy -> {version, effective_at} of the highest published version in effect at `now`."""
        t = VERSIONS
        best = (
            select(t.c.policy, func.max(t.c.version).label("version"))
            .where(t.c.status == PUBLISHED, t.c.effective_at <= now)
            .group_by(t.c.policy)
            .subquery()
        )
        q = (
            select(t.c.policy, t.c.version, t.c.effective_at)
            .join(best, and_(best.c.policy == t.c.policy, best.c.version == t.c.version))
            .where(t.c.locale == "fr")
        )
        return {r.policy: {"version": int(r.version), "effective_at": r.effective_at} for r in self._s().execute(q)}

    # ------------------------------------------------------------ acceptances
    def outdated(self, user_id: int, now: datetime) -> list[Row]:
        """The policies whose version in effect is newer than the highest one the user accepted, in one statement
        (the gate of every request): [{policy, version, effective_at}]."""
        t = VERSIONS
        a = ACCEPTANCES
        best = (
            select(t.c.policy, func.max(t.c.version).label("version"))
            .where(t.c.status == PUBLISHED, t.c.effective_at <= now)
            .group_by(t.c.policy)
            .subquery()
        )
        accepted = (
            select(func.coalesce(func.max(a.c.version), 0))
            .where(a.c.user_id == user_id, a.c.policy == best.c.policy)
            .scalar_subquery()
        )
        q = (
            select(best.c.policy, best.c.version, t.c.effective_at)
            .join(t, and_(t.c.policy == best.c.policy, t.c.version == best.c.version, t.c.locale == "fr"))
            .where(best.c.version > accepted)
            .order_by(best.c.policy)
        )
        return [
            {"policy": r.policy, "version": int(r.version), "effective_at": r.effective_at}
            for r in self._s().execute(q)
        ]

    def accepted(self, user_id: int, policy: str, version: int) -> bool:
        a = ACCEPTANCES
        q = select(a.c.id).where(a.c.user_id == user_id, a.c.policy == policy, a.c.version == version).limit(1)
        return self._s().scalar(q) is not None

    def add_acceptance(self, row: Row) -> None:
        self._s().execute(insert(ACCEPTANCES).values(**row))

    # ------------------------------------------------------------ notices
    def administrators(self, verified_only: bool) -> list[Row]:
        """The account administrators who receive the notice of a new version: active, not deleted, with an e-mail
        (verified when asked: the online service): [{email, lang, account_id}]."""
        q = (
            select(User.email, User.lang, User.account_id)
            .join(Role, and_(Role.id == User.role_id, Role.account_id == User.account_id))
            .where(
                Role.code == ADMIN_ROLE,
                User.active.is_(True),
                User.deleted_at.is_(None),
                User.email != "",
            )
            .order_by(User.account_id, User.id)
        )
        if verified_only:
            q = q.where(User.email_verified_at.is_not(None))
        return [{"email": r.email, "lang": r.lang, "account_id": int(r.account_id)} for r in self._s().execute(q)]
