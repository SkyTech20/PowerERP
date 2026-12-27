"""The tables of the generic records (powererp/models/records.py): messages with their field changes, and activities.

Every statement is filtered by the tenant's company (tenant.scope) and, for the activities, by the caller's branches
(a row with no branch is the whole company's, 0039 §1). The rows go out as plain dicts of columns; the services make
the API view.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import date, datetime
from typing import Any

from sqlalchemy import BigInteger, ColumnElement, and_, any_, delete, func, insert, literal, or_, select, update
from sqlalchemy.dialects.postgresql import ARRAY

from powererp import database
from powererp.core import tenant
from powererp.core.values import MAX_ID
from powererp.models.records import activities, record_message_changes, record_messages

Row = dict[str, Any]
# what the caller may see of the activities (0045 C3): (its user name, {res_model: condition on res_id, None = every
# record of the model}). An activity of the caller, or of a record it may see.
Access = tuple[str, Mapping[str, Callable[[Any], ColumnElement[bool]] | None]]


def _branch_scope(t: Any) -> list[ColumnElement[bool]]:
    """The caller's branches, and the rows of no branch (a record of the whole company)."""
    ids = tenant.branch_ids()
    return [] if ids is None else [or_(t.c.branch_id.is_(None), t.c.branch_id.in_(ids))]


def scope(t: Any) -> list[ColumnElement[bool]]:
    return [*tenant.scope(t), *_branch_scope(t)]


def _access(t: Any, access: Access | None) -> list[ColumnElement[bool]]:
    if access is None:
        return []
    user, models = access
    records = [
        t.c.res_model == model if visible is None else and_(t.c.res_model == model, visible(t.c.res_id))
        for model, visible in models.items()
    ]
    return [or_(func.lower(t.c.assigned_user) == user.lower(), *records)]


class MessageRepository:
    """record_messages and record_message_changes."""

    def add(self, values: Row, changes: Iterable[Row] = ()) -> int:
        s = database.current()
        new_id = s.execute(
            insert(record_messages).values(company_id=tenant.company_id(), **values).returning(record_messages.c.id)
        ).scalar_one()
        rows = [{"message_id": new_id, **c} for c in changes]
        if rows:
            s.execute(insert(record_message_changes).values(rows))
        return int(new_id)

    def of_record(
        self, res_model: str, res_id: int, before: tuple[datetime, int] | None = None, limit: int = 50
    ) -> list[Row]:
        """The messages of a record, newest first, with their changes ("changes": [...]); keyset paging: before =
        (created_at, id) of the last row of the previous page."""
        t = record_messages
        q = select(t).where(*tenant.scope(t), t.c.res_model == res_model, t.c.res_id == res_id)
        if before is not None:
            at, mid = before
            q = q.where(or_(t.c.created_at < at, (t.c.created_at == at) & (t.c.id < mid)))
        rows = [
            dict(r)
            for r in database.current()
            .execute(q.order_by(t.c.created_at.desc(), t.c.id.desc()).limit(limit))
            .mappings()
        ]
        by_id = {r["id"]: r for r in rows}
        for r in rows:
            r["changes"] = []
        if by_id:
            c = record_message_changes
            q2 = select(c).where(c.c.message_id.in_(list(by_id))).order_by(c.c.message_id, c.c.id)
            for ch in database.current().execute(q2).mappings():
                by_id[ch["message_id"]]["changes"].append(dict(ch))
        return rows

    def forget(self, res_model: str, res_ids: Sequence[int]) -> None:
        """Delete the messages of these records (their changes cascade): the record itself is deleted."""
        if not res_ids:
            return
        t = record_messages
        database.current().execute(
            delete(t).where(*tenant.scope(t), t.c.res_model == res_model, t.c.res_id.in_(list(res_ids)))
        )


class ActivityRepository:
    """activities."""

    t = activities

    def insert(self, values: Row) -> Row:
        row = (
            database.current()
            .execute(insert(self.t).values(company_id=tenant.company_id(), **values).returning(self.t))
            .mappings()
            .one()
        )
        return dict(row)

    def get(self, activity_id: int, lock: bool = False, access: Access | None = None) -> Row | None:
        if activity_id > MAX_ID:
            return None
        q = select(self.t).where(*scope(self.t), *_access(self.t, access), self.t.c.id == activity_id)
        if lock:
            q = q.with_for_update()
        row = database.current().execute(q).mappings().first()
        return dict(row) if row is not None else None

    def update(self, activity_id: int, values: Row) -> Row:
        row = (
            database.current()
            .execute(
                update(self.t).where(*scope(self.t), self.t.c.id == activity_id).values(**values).returning(self.t)
            )
            .mappings()
            .one()
        )
        return dict(row)

    def delete(self, activity_id: int) -> None:
        database.current().execute(delete(self.t).where(*scope(self.t), self.t.c.id == activity_id))

    def forget(self, res_model: str, res_ids: Sequence[int]) -> None:
        if not res_ids:
            return
        t = self.t
        database.current().execute(
            delete(t).where(*tenant.scope(t), t.c.res_model == res_model, t.c.res_id.in_(list(res_ids)))
        )

    def search(
        self,
        *,
        user: str | None = None,
        statuses: Sequence[str] = ("open",),
        due: str = "",
        today: date | None = None,
        res_model: str = "",
        res_ids: Sequence[int] | None = None,
        day_from: date | None = None,
        day_to: date | None = None,
        page: int = 1,
        size: int = 50,
        models: Sequence[str] | None = None,
        access: Access | None = None,
        reminded: bool = False,
    ) -> tuple[int, list[Row]]:
        """(total, rows of the page) of the activities matching, by due date then id. due: overdue / today /
        planned against `today` (the business day); models: only the records of these tables; access: what the
        caller may see (None: everything); reminded: only those whose reminder was sent."""
        t = self.t
        conds: list[Any] = [*scope(t), *_access(t, access)]
        if models is not None:
            conds.append(t.c.res_model.in_(list(models)))
        if reminded:
            conds.append(t.c.reminded_at.is_not(None))
        if user is not None:
            conds.append(func.lower(t.c.assigned_user) == user.lower())
        if statuses:
            conds.append(t.c.status.in_(list(statuses)))
        if due and today is not None:
            conds.append(
                {"overdue": t.c.deadline < today, "today": t.c.deadline == today, "planned": t.c.deadline > today}[due]
            )
        if res_model:
            conds.append(t.c.res_model == res_model)
        if res_ids is not None:
            conds.append(t.c.res_id.in_(list(res_ids)))
        if day_from is not None:
            conds.append(t.c.deadline >= day_from)
        if day_to is not None:
            conds.append(t.c.deadline <= day_to)
        s = database.current()
        total = int(s.scalar(select(func.count()).select_from(t).where(*conds)) or 0)
        q = select(t).where(*conds).order_by(t.c.deadline, t.c.id).offset((page - 1) * size).limit(size)
        return total, [dict(r) for r in s.execute(q).mappings()]

    def of_record(
        self, res_model: str, res_id: int, before: tuple[datetime, int] | None = None, limit: int = 50
    ) -> list[Row]:
        """Every activity of a record (open and closed), newest first (keyset paging as the messages)."""
        t = self.t
        q = select(t).where(*scope(t), t.c.res_model == res_model, t.c.res_id == res_id)
        if before is not None:
            at, aid = before
            q = q.where(or_(t.c.created_at < at, (t.c.created_at == at) & (t.c.id < aid)))
        q = q.order_by(t.c.created_at.desc(), t.c.id.desc()).limit(limit)
        return [dict(r) for r in database.current().execute(q).mappings()]

    def next_open(self, res_model: str, res_ids: Sequence[int]) -> dict[int, Row]:
        """The open activity due first of each record (id, res_id, type_code, summary, deadline, status), in one
        query. The ids go as one array: a kanban may hold more of them than a statement takes parameters."""
        if not res_ids:
            return {}
        t = self.t
        ids = literal(list(res_ids), ARRAY(BigInteger))
        q = (
            select(t.c.id, t.c.res_id, t.c.type_code, t.c.summary, t.c.deadline, t.c.status)
            .distinct(t.c.res_id)
            .where(*scope(t), t.c.res_model == res_model, t.c.res_id == any_(ids), t.c.status == "open")
            .order_by(t.c.res_id, t.c.deadline, t.c.id)
        )
        return {int(r["res_id"]): dict(r) for r in database.current().execute(q).mappings()}

    def due_reminders(self, now: datetime, limit: int = 500) -> list[Row]:
        """The open activities of the tenant's company whose reminder time has come and was not sent, locked (SKIP
        LOCKED: two runners never send one twice). Every branch: a platform job."""
        t = self.t
        q = (
            select(t)
            .where(
                *tenant.scope(t),
                t.c.status == "open",
                t.c.remind_at.is_not(None),
                t.c.remind_at <= now,
                t.c.reminded_at.is_(None),
            )
            .order_by(t.c.remind_at, t.c.id)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        return [dict(r) for r in database.current().execute(q).mappings()]

    def mark_reminded(self, ids: Sequence[int], at: datetime) -> None:
        if ids:
            t = self.t
            database.current().execute(update(t).where(*tenant.scope(t), t.c.id.in_(list(ids))).values(reminded_at=at))
