"""The tables agent_keys and agent_key_activity (docs/decisions/0034).

Creating and revoking a key work in the request's transaction (database.current()). The reads of the guard (by_prefix),
the counter of the rate limit with the last use (touch), the activity and its purge work in a transaction of their
own: they are kept even when the request fails afterwards (a refused call still counts and is still logged).
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime, time, timedelta
from typing import Any

from sqlalchemy import case, delete, func, or_, select, update

from powererp import database
from powererp.core import tenant
from powererp.models import Account, AgentKey, AgentKeyActivity, Branch, Company

Row = dict[str, Any]
KEY_FIELDS = (
    "id",
    "account_id",
    "company_id",
    "branch_id",
    "scope",
    "name",
    "prefix",
    "key_hash",
    "created_by",
    "created_at",
    "expires_at",
    "revoked_at",
    "revoked_by",
    "last_used_at",
    "last_used_ip",
)


def _row(k: AgentKey) -> Row:
    return {f: getattr(k, f) for f in KEY_FIELDS}


class AgentKeyRepository:
    def exists(self, name: str) -> bool:
        s = database.current()
        found = s.scalar(
            select(AgentKey.id)
            .where(AgentKey.account_id == tenant.account_id(), func.lower(AgentKey.name) == name.lower())
            .limit(1)
        )
        return found is not None

    def add(self, row: Row) -> Row:
        """A key of the tenant's account; company_id / branch_id from the row, else the request's company (branch
        null = the company's main branch, docs/decisions/0038)."""
        s = database.current()
        row = {**row, "company_id": row.get("company_id") or tenant.company_id()}
        k = AgentKey(**row, account_id=tenant.account_id())
        s.add(k)
        s.flush()
        s.refresh(k)
        return _row(k)

    def all(self) -> list[Row]:
        """The keys of the tenant's account (docs/decisions/0038: keys belong to an account)."""
        s = database.current()
        q = select(AgentKey).where(AgentKey.account_id == tenant.account_id()).order_by(AgentKey.id.desc())
        return [_row(k) for k in s.scalars(q)]

    def place_error(self, company_id: int | None, branch_id: int | None) -> str | None:
        """The field of a company that is not the account's, or a branch that is not that company's (None: fine)."""
        s = database.current()
        account = tenant.account_id()
        if company_id is not None:
            found = s.scalar(select(Company.id).where(Company.id == company_id, Company.account_id == account))
            if found is None:
                return "companyId"
        if branch_id is not None:
            company = company_id or tenant.company_id()
            found = s.scalar(select(Branch.id).where(Branch.id == branch_id, Branch.company_id == company))
            if found is None:
                return "branchId"
        return None

    def count_active(self, now: datetime) -> int:
        """The active keys of the account (max_agent_keys), its row locked first: two creations at once cannot both
        pass the limit."""
        s = database.current()
        account = tenant.account_id()
        s.execute(select(Account.id).where(Account.id == account).with_for_update())
        q = select(func.count()).where(
            AgentKey.account_id == account,
            AgentKey.revoked_at.is_(None),
            or_(AgentKey.expires_at.is_(None), AgentKey.expires_at > now),
        )
        return int(s.scalar(q) or 0)

    @staticmethod
    def _one(key_id: int, lock: bool = False) -> AgentKey | None:
        """The key with this id when it belongs to the tenant's account (another account's: None, a 404)."""
        q = select(AgentKey).where(AgentKey.id == key_id, AgentKey.account_id == tenant.account_id())
        return database.current().scalar(q.with_for_update() if lock else q)

    def get(self, key_id: int) -> Row | None:
        k = self._one(key_id)
        return _row(k) if k is not None else None

    def get_for_update(self, key_id: int) -> Row | None:
        k = self._one(key_id, lock=True)
        return _row(k) if k is not None else None

    def revoke(self, key_id: int, by: str, at: datetime) -> Row:
        s = database.current()
        k = self._one(key_id)
        assert k is not None
        k.revoked_at, k.revoked_by = at, by[:80]
        s.flush()
        return _row(k)

    def by_prefix(self, prefix: str) -> list[Row]:
        with database.session_scope() as s:
            return [_row(k) for k in s.scalars(select(AgentKey).where(AgentKey.prefix == prefix))]

    def touch(self, key_id: int, ip: str, now: datetime, window: datetime, every: timedelta) -> int:
        """One UPDATE (the row lock makes concurrent requests count one after the other): the count of this
        one-minute window (1 when the window changed), and the last use once `every` has passed. Returns the count."""
        stale = or_(AgentKey.last_used_at.is_(None), AgentKey.last_used_at <= now - every)
        stmt = (
            update(AgentKey)
            .where(AgentKey.id == key_id)
            .values(
                rate_count=case((AgentKey.rate_window == window, AgentKey.rate_count + 1), else_=1),
                rate_window=window,
                last_used_at=case((stale, now), else_=AgentKey.last_used_at),
                last_used_ip=case((stale, ip[:64]), else_=AgentKey.last_used_ip),
            )
            .returning(AgentKey.rate_count)
        )
        with database.session_scope() as s:
            return int(s.execute(stmt).scalar_one())

    def add_activity(self, row: Row) -> None:
        with database.session_scope() as s:
            s.add(AgentKeyActivity(**row))

    def activity(self, key_id: int, f: Mapping[str, Any], page: int, size: int) -> tuple[int, list[Row]]:
        q = select(AgentKeyActivity).where(AgentKeyActivity.key_id == key_id)
        if f.get("from"):
            start = datetime.combine(datetime.fromisoformat(f["from"]).date(), time.min, UTC)
            q = q.where(AgentKeyActivity.at >= start)
        if f.get("to"):
            end = datetime.combine(datetime.fromisoformat(f["to"]).date() + timedelta(days=1), time.min, UTC)
            q = q.where(AgentKeyActivity.at < end)
        if f.get("method"):
            q = q.where(AgentKeyActivity.method == f["method"])
        if "status_from" in f:
            q = q.where(AgentKeyActivity.status >= f["status_from"], AgentKeyActivity.status <= f["status_to"])
        if f.get("path"):
            q = q.where(func.lower(AgentKeyActivity.path).contains(str(f["path"]).lower(), autoescape=True))
        with database.session_scope() as s:
            total = int(s.scalar(select(func.count()).select_from(q.subquery())) or 0)
            rows = s.scalars(
                q.order_by(AgentKeyActivity.at.desc(), AgentKeyActivity.id.desc()).limit(size).offset((page - 1) * size)
            )
            items = [
                {
                    c: getattr(a, c)
                    for c in ("id", "at", "method", "path", "query", "status", "ip", "duration_ms", "record")
                }
                for a in rows
            ]
        return total, items

    def purge(self, before: datetime) -> int:
        with database.session_scope() as s:
            return int(s.execute(delete(AgentKeyActivity).where(AgentKeyActivity.at < before)).rowcount or 0)
