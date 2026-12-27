"""crm_leads and crm_leads_tags (powererp/models/crm.py): the leads and opportunities in their API format.

The API names are those of powererp/schemas.py (LEAD, LEAD_EXTRA); the columns follow the naming of the TableSpec
tables (column_name: cPartnerName -> partner_name) but for the timestamps (dCreated -> created_at...). Every
statement is filtered by the tenant's company and the caller's branches (a lead with no branch is the whole
company's, 0039 §1); the list, the kanban and the won report take the caller's record scope from the service (0039 §5:
own / team / all); get() does not (the service checks one lead with scope.allows: 404). visible() gives the same scope
as a condition on the activities (0045 C3). SalespersonRepository: the users of the salesperson fields (0045 C5).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import ColumnElement, and_, delete, exists, func, insert, or_, select, update

from powererp import database
from powererp import schemas as S
from powererp.core import tenant
from powererp.core.errors import AppError
from powererp.core.record_scope import EVERYTHING, RecordScope
from powererp.core.values import MAX_INT
from powererp.models import Role, RolePermission, User, UserCompany
from powererp.models.crm import crm_leads, crm_leads_tags
from powererp.models.master import column_name

from ..records.service import ts_out

Row = dict[str, Any]
FIELDS = {**S.LEAD, **S.LEAD_EXTRA}
_TS_COLUMNS = {  # the columns not named after their field
    "iNo": "no",
    "iVersion": "version",
    "dCreated": "created_at",
    "dConverted": "converted_at",
    "dAssigned": "assigned_at",
    "dStageChanged": "stage_changed_at",
    "dLastActivity": "last_activity_at",
    "dClosed": "closed_at",
    "cReferredBy": "referrer",  # free text (not a user name: no "_by" column, privacy)
}
COLUMNS = {f: _TS_COLUMNS.get(f) or column_name(f) for f in FIELDS}
# the sort keys of the list (?sort=, "-" in front: descending)
SORTS = ("iNo", "cName", "dCreated", "dExpectedClose", "dExpectedRevenue", "cStage", "cPriority", "cSalesperson")
SEARCHED = ("name", "partner_name", "contact_name", "email", "phone")

Scope = Callable[[Any], list[ColumnElement[bool]]]


def _out(kind: Any, value: Any) -> Any:
    if kind == "d":
        return "" if value is None else format(value, "f")
    if kind == "date":
        return value.isoformat() if value else ""
    if kind == "ts":
        return ts_out(value)
    if kind == "b":
        return bool(value)
    if kind == "i":
        return int(value or 0)
    return "" if value is None else value


def _in(kind: Any, value: Any, field: str) -> Any:
    try:
        if kind == "d":
            v = str(value if value is not None else "").strip()
            if not v:
                return None
            d = Decimal(v)
            if not d.is_finite():
                raise ValueError(v)
            return d
        if kind == "date":
            if isinstance(value, date):
                return value
            v = str(value or "").strip()[:10]
            return date.fromisoformat(v) if v else None
        if kind == "ts":
            return value if isinstance(value, datetime) or value is None else None
        if kind == "b":
            return bool(value)
        if kind == "i":
            return int(value or 0)
    except (InvalidOperation, ValueError, TypeError):
        raise AppError("invalid_value", field) from None
    return "" if value is None else str(value)


def like_text(value: str) -> str:
    """A LIKE pattern "contains this text": its % and _ are the characters typed, not wildcards (escape "\\")."""
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _branch_scope() -> list[ColumnElement[bool]]:
    ids = tenant.branch_ids()
    t = crm_leads
    return [] if ids is None else [or_(t.c.branch_id.is_(None), t.c.branch_id.in_(ids))]


class LeadRepository:
    t = crm_leads

    def __init__(self, scope: Scope | None = None) -> None:
        self.scope = scope or (lambda _t: [])

    def _where(self) -> list[ColumnElement[bool]]:
        return [*tenant.scope(self.t), *_branch_scope(), *self.scope(self.t)]

    # ------------------------------------------------------------ conversion
    def _row(self, m: Any) -> Row:
        row = {f: _out(k, m[COLUMNS[f]]) for f, k in FIELDS.items()}
        row["id"] = m["id"]
        row["branchId"] = m["branch_id"]
        row["score"] = int(m["score"] or 0)  # 0-100, the scoring rules (scoring.py)
        return row

    @staticmethod
    def values(row: Mapping[str, Any]) -> Row:
        """The column values of the API fields present in `row`."""
        out = {COLUMNS[f]: _in(k, row[f], f) for f, k in FIELDS.items() if f in row}
        if "branchId" in row:
            out["branch_id"] = row["branchId"]
        if "score" in row:
            out["score"] = max(0, min(100, int(row["score"] or 0)))
        return out

    def _tags(self, ids: Sequence[int]) -> dict[int, list[Row]]:
        out: dict[int, list[Row]] = {i: [] for i in ids}
        if ids:
            tt = crm_leads_tags
            q = select(tt).where(tt.c.parent_id.in_(list(ids))).order_by(tt.c.parent_id, tt.c.line_no)
            for r in database.current().execute(q).mappings():
                out[r["parent_id"]].append({"cTag": r["tag"]})
        return out

    # ------------------------------------------------------------ reads
    def get(self, no: int, lock: bool = False) -> Row | None:
        if no > MAX_INT:
            return None
        q = select(self.t).where(*self._where(), self.t.c.no == no)
        if lock:
            q = q.with_for_update()
        m = database.current().execute(q).mappings().first()
        if m is None:
            return None
        row = self._row(m)
        row["tags"] = self._tags([m["id"]])[m["id"]]
        return row

    def by_ids(self, ids: Sequence[int]) -> dict[int, Row]:
        if not ids:
            return {}
        q = select(self.t).where(*self._where(), self.t.c.id.in_(list(ids)))
        return {m["id"]: self._row(m) for m in database.current().execute(q).mappings()}

    def branch_of(self, lead_id: int) -> int | None:
        q = select(self.t.c.branch_id).where(*tenant.scope(self.t), self.t.c.id == lead_id)
        return database.current().execute(q).scalar()

    def lock(self, lead_id: int) -> bool:
        """Lock the lead's row until the end of the transaction (an activity done writes on it); False: it is gone."""
        q = select(self.t.c.id).where(*tenant.scope(self.t), self.t.c.id == lead_id).with_for_update()
        return database.current().execute(q).first() is not None

    def visible(self, scope: RecordScope) -> Callable[[Any], ColumnElement[bool]] | None:
        """The leads of a record scope as a condition on the column that holds their row id (the activities' res_id):
        None when the scope holds every lead."""
        if scope.is_all:
            return None
        t = self.t
        ids = select(t.c.id).where(*self._where(), *scope.where(t.c.salesperson, t.c.team))
        return lambda res_id: res_id.in_(ids)

    def search(
        self, filters: Mapping[str, Any], page: int, size: int, sort: str, scope: RecordScope = EVERYTHING
    ) -> tuple[int, list[Row]]:
        """(total, rows of the page). filters: type, team, stage, salesperson, status, active (bool), q (text),
        tag; scope: the caller's record scope."""
        t = self.t
        conds = [*self._where(), *scope.where(t.c.salesperson, t.c.team)]
        for f in ("type", "team", "stage", "salesperson", "status"):
            if filters.get(f):
                conds.append(func.lower(t.c[f]) == str(filters[f]).lower())
        if filters.get("active") is not None:
            conds.append(t.c.active.is_(bool(filters["active"])))
        if filters.get("q"):
            like = like_text(str(filters["q"]))
            conds.append(or_(*(t.c[c].ilike(like, escape="\\") for c in SEARCHED)))
        if filters.get("tag"):
            tt = crm_leads_tags
            conds.append(t.c.id.in_(select(tt.c.parent_id).where(func.lower(tt.c.tag) == str(filters["tag"]).lower())))
        desc = sort.startswith("-")
        key = sort.lstrip("-") or "iNo"
        col = t.c[COLUMNS[key]]
        s = database.current()
        total = int(s.scalar(select(func.count()).select_from(t).where(*conds)) or 0)
        q = (
            select(t)
            .where(*conds)
            .order_by(col.desc() if desc else col, t.c.id.desc() if desc else t.c.id)
            .offset((page - 1) * size)
            .limit(size)
        )
        rows = [self._row(m) for m in s.execute(q).mappings()]
        tags = self._tags([r["id"] for r in rows])
        for r in rows:
            r["tags"] = tags[r["id"]]
        return total, rows

    def _open_where(self, team: str, salesperson: str, scope: RecordScope) -> list[ColumnElement[bool]]:
        """The open, active opportunities (a team, a salesperson: "" = all) in the record scope."""
        t = self.t
        conds = [
            *self._where(),
            *scope.where(t.c.salesperson, t.c.team),
            t.c.type == "opportunity",
            t.c.status == "open",
            t.c.active.is_(True),
        ]
        if team:
            conds.append(func.lower(t.c.team) == team.lower())
        if salesperson:
            conds.append(func.lower(t.c.salesperson) == salesperson.lower())
        return conds

    def board(self, team: str, salesperson: str, scope: RecordScope = EVERYTHING) -> list[Row]:
        """The cards of the kanban: the open, active opportunities in the record scope."""
        t = self.t
        q = select(t).where(*self._open_where(team, salesperson, scope)).order_by(t.c.priority.desc(), t.c.no)
        return [self._row(m) for m in database.current().execute(q).mappings()]

    def funnel(self, team: str, salesperson: str, scope: RecordScope = EVERYTHING) -> list[Row]:
        """The same opportunities summed by the database, per stage and currency: {stage, currency, n, revenue,
        weighted}, the exact amounts (the caller rounds the sums)."""
        t = self.t
        rev = func.coalesce(t.c.expected_revenue, 0)
        q = (
            select(
                t.c.stage,
                t.c.currency,
                func.count(t.c.id).label("n"),
                func.sum(rev).label("revenue"),
                func.sum(rev * func.coalesce(t.c.probability, 0)).label("points"),
            )
            .where(*self._open_where(team, salesperson, scope))
            .group_by(t.c.stage, t.c.currency)
        )
        return [
            {
                "stage": r["stage"],
                "currency": r["currency"],
                "n": int(r["n"]),
                "revenue": Decimal(r["revenue"]),
                "weighted": Decimal(r["points"]) / 100,  # here: PostgreSQL rounds a division
            }
            for r in database.current().execute(q).mappings()
        ]

    def won(
        self, start: datetime | None, end: datetime | None, team: str, salesperson: str, scope: RecordScope = EVERYTHING
    ) -> list[Row]:
        """Count and expected revenue of the leads won in [start, end), per currency: each lead once (in the record
        scope)."""
        t = self.t
        conds = [*self._where(), *scope.where(t.c.salesperson, t.c.team), t.c.status == "won"]
        if start is not None:
            conds.append(t.c.closed_at >= start)
        if end is not None:
            conds.append(t.c.closed_at < end)
        if team:
            conds.append(func.lower(t.c.team) == team.lower())
        if salesperson:
            conds.append(func.lower(t.c.salesperson) == salesperson.lower())
        q = (
            select(
                t.c.currency,
                func.count(t.c.id).label("n"),
                func.count(t.c.id).filter(t.c.won_order != 0).label("by_order"),
                func.coalesce(func.sum(t.c.expected_revenue), 0).label("revenue"),
            )
            .where(*conds)
            .group_by(t.c.currency)
            .order_by(t.c.currency)
        )
        return [dict(r) for r in database.current().execute(q).mappings()]

    def uses(self, field: str, code: str) -> bool:
        """A lead names this code (team, stage, source...): the masters' delete check."""
        t = self.t
        q = select(t.c.id).where(*tenant.scope(t), func.lower(t.c[field]) == code.lower()).limit(1)
        return database.current().execute(q).first() is not None

    def uses_tag(self, code: str) -> bool:
        t, tt = self.t, crm_leads_tags
        q = (
            select(tt.c.id)
            .join(t, t.c.id == tt.c.parent_id)
            .where(*tenant.scope(t), func.lower(tt.c.tag) == code.lower())
            .limit(1)
        )
        return database.current().execute(q).first() is not None

    # ------------------------------------------------------------ writes
    def insert(self, row: Mapping[str, Any]) -> int:
        s = database.current()
        values = self.values({k: v for k, v in row.items() if k != "tags"})
        new_id = int(
            s.execute(
                insert(self.t).values(company_id=tenant.company_id(), **values).returning(self.t.c.id)
            ).scalar_one()
        )
        self._write_tags(new_id, row.get("tags") or [])
        return new_id

    def update(self, lead_id: int, changes: Mapping[str, Any]) -> None:
        s = database.current()
        values = self.values({k: v for k, v in changes.items() if k != "tags"})
        if values:
            s.execute(update(self.t).where(*tenant.scope(self.t), self.t.c.id == lead_id).values(**values))
        if "tags" in changes:
            s.execute(delete(crm_leads_tags).where(crm_leads_tags.c.parent_id == lead_id))
            self._write_tags(lead_id, changes["tags"] or [])

    def _write_tags(self, lead_id: int, tags: Iterable[Mapping[str, Any]]) -> None:
        rows = [{"parent_id": lead_id, "line_no": i, "tag": str(tg["cTag"])} for i, tg in enumerate(tags, 1)]
        if rows:
            database.current().execute(insert(crm_leads_tags).values(rows))

    def delete(self, lead_id: int) -> None:
        database.current().execute(delete(self.t).where(*tenant.scope(self.t), self.t.c.id == lead_id))

    def ids(self) -> list[int]:
        q = select(self.t.c.id).where(*tenant.scope(self.t))
        return [int(i) for i in database.current().execute(q).scalars()]

    def clear(self) -> None:
        database.current().execute(delete(self.t).where(*tenant.scope(self.t)))

    def count(self) -> int:
        return int(
            database.current().scalar(select(func.count()).select_from(self.t).where(*tenant.scope(self.t))) or 0
        )

    def open_batch(self, after_id: int, size: int) -> list[Row]:
        """The open, active leads of the company whose id is above `after_id`, in id order (at most `size`): the
        scoring's recompute of every lead."""
        t = self.t
        q = (
            select(t)
            .where(*tenant.scope(t), t.c.status == "open", t.c.active.is_(True), t.c.id > after_id)
            .order_by(t.c.id)
            .limit(size)
        )
        return [self._row(m) for m in database.current().execute(q).mappings()]

    def open_prospects(self) -> int:
        """The open, active leads of the company that have no customer: what the Free plan's limit `limit.contacts`
        counts with the customers' contacts (docs/decisions/0041 section 2.2; every branch)."""
        t = self.t
        q = (
            select(func.count())
            .select_from(t)
            .where(*tenant.scope(t), t.c.status == "open", t.c.active.is_(True), t.c.customer == "")
        )
        return int(database.current().scalar(q) or 0)


class SalespersonRepository:
    def all(self) -> list[Row]:
        """{username, name} of the active users who work in the tenant's company (every company of the account, or a
        row of user_companies; an external member or a suspended seat does not) and who are administrators or have a
        permission of the CRM or of Sales, by name (0045 C5)."""
        member = exists().where(UserCompany.user_id == User.id, UserCompany.company_id == tenant.company_id())
        works = and_(UserCompany.kind == "internal", UserCompany.seat_state == "active")
        sells = exists().where(
            RolePermission.role_id == Role.id,
            or_(RolePermission.permission.like("crm.%"), RolePermission.permission.like("sales.%")),
        )
        label = func.coalesce(func.nullif(User.name, ""), User.username)
        q = (
            select(User.username, label.label("name"))
            .join(Role, Role.id == User.role_id)
            .where(
                User.account_id == tenant.account_id(),
                User.active.is_(True),
                User.deleted_at.is_(None),
                Role.active.is_(True),
                or_(Role.is_admin.is_(True), sells),
                or_(member.where(works), and_(User.all_companies.is_(True), ~member)),
            )
            .order_by(func.lower(label), User.username)
        )
        return [dict(m) for m in database.current().execute(q).mappings()]
