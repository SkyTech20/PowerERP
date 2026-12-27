"""The tables of the quotes (powererp/models/sales_quotes.py, record_attachments of models/records.py): the only place
that reads or writes them. Rows come back as plain dicts of their columns (snake case); the service turns them into
the API format. Every statement is filtered by the tenant's company (and the reads of a quote by the caller's
branches and the record scope the service gives).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from datetime import date, datetime
from typing import Any

from sqlalchemy import ColumnElement, and_, delete, func, insert, or_, select, update

from powererp import database
from powererp.core import tenant
from powererp.models.records import record_attachments
from powererp.models.sales_quotes import (
    sales_quote_events,
    sales_quote_line_taxes,
    sales_quote_lines,
    sales_quote_links,
    sales_quote_revisions,
    sales_quotes,
    sales_settings,
)

Row = dict[str, Any]
Q, REV, LN, TX, EV, LK = (
    sales_quotes,
    sales_quote_revisions,
    sales_quote_lines,
    sales_quote_line_taxes,
    sales_quote_events,
    sales_quote_links,
)
ATT = record_attachments
OPEN = ("draft", "pending", "approved")  # the current revision was never sent
SORTS = {
    "id": Q.c.id,
    "cQuoteNo": Q.c.quote_no,
    "cCustomer": Q.c.customer,
    "cCustomerName": Q.c.customer_name,
    "cStatus": Q.c.status,
    "dCreated": Q.c.created_at,
    "cSalesperson": Q.c.salesperson,
}


def _s() -> Any:
    return database.current()


def _one(stmt: Any) -> Row | None:
    r = _s().execute(stmt).mappings().first()
    return dict(r) if r is not None else None


def _all(stmt: Any) -> list[Row]:
    return [dict(r) for r in _s().execute(stmt).mappings().all()]


class QuoteRepository:
    # ------------------------------------------------------------ settings
    def settings(self) -> Row | None:
        t = sales_settings
        return _one(select(t).where(*tenant.scope(t)))

    def save_settings(self, values: Mapping[str, Any]) -> None:
        t = sales_settings
        if self.settings() is None:
            _s().execute(insert(t).values(company_id=tenant.company_id(), **values))
        else:
            _s().execute(update(t).where(*tenant.scope(t)).values(**values))

    # ------------------------------------------------------------ quotes
    def _quote_where(self, scope: Sequence[ColumnElement[bool]] = ()) -> list[ColumnElement[bool]]:
        return [*tenant.scope(Q), *tenant.branch_scope(Q), *scope]

    def quote(self, quote_id: int, scope: Sequence[ColumnElement[bool]] = (), lock: bool = False) -> Row | None:
        stmt = select(Q).where(Q.c.id == quote_id, *self._quote_where(scope))
        return _one(stmt.with_for_update() if lock else stmt)

    def open_of(self, customers: Sequence[str]) -> list[Row]:
        """The open quotes (OPEN) of these customers, locked in id order, in every branch and scope: a system path (the
        merge of customers)."""
        conds = [*tenant.scope(Q), func.lower(Q.c.customer).in_([c.lower() for c in customers]), Q.c.status.in_(OPEN)]
        return _all(select(Q).where(*conds).order_by(Q.c.id).with_for_update())

    def insert_quote(self, values: Mapping[str, Any]) -> int:
        stmt = insert(Q).values(company_id=tenant.company_id(), **values).returning(Q.c.id)
        return int(_s().execute(stmt).scalar_one())

    def update_quote(self, quote_id: int, values: Mapping[str, Any]) -> None:
        _s().execute(update(Q).where(Q.c.id == quote_id, *tenant.scope(Q)).values(**values))

    def delete_quote(self, quote_id: int) -> None:
        _s().execute(delete(Q).where(Q.c.id == quote_id, *tenant.scope(Q)))

    def page(
        self, args: Mapping[str, str], scope: Sequence[ColumnElement[bool]], page: int, size: int
    ) -> tuple[int, list[Row]]:
        conds = self._quote_where(scope)
        status = (args.get("status") or "").strip().lower()
        if status:
            conds.append(Q.c.status.in_([s.strip() for s in status.split(",") if s.strip()]))
        customer = (args.get("customer") or "").strip().lower()
        if customer:
            conds.append(func.lower(Q.c.customer) == customer)
        salesperson = (args.get("salesperson") or "").strip().lower()
        if salesperson:
            conds.append(func.lower(Q.c.salesperson) == salesperson)
        opportunity = (args.get("opportunity") or "").strip()
        if opportunity.isdigit():
            conds.append(Q.c.opportunity == int(opportunity))
        q = (args.get("q") or "").strip().lower()
        if q:
            like = f"%{q}%"
            conds.append(
                or_(
                    func.lower(Q.c.quote_no).like(like),
                    func.lower(Q.c.customer).like(like),
                    func.lower(Q.c.customer_name).like(like),
                )
            )
        total = int(_s().execute(select(func.count()).select_from(Q).where(*conds)).scalar_one())
        sort = args.get("sort") or "-id"
        desc = sort.startswith("-") or args.get("dir") == "desc"
        col = SORTS.get(sort.lstrip("-"), Q.c.id)
        order = [col.desc() if desc else col.asc(), Q.c.id.desc()]
        # the current revision's totals for the list
        cur = and_(REV.c.company_id == Q.c.company_id, REV.c.quote_id == Q.c.id, REV.c.revision == Q.c.current_revision)
        stmt = (
            select(
                Q,
                REV.c.total.label("rev_total"),
                REV.c.valid_until.label("rev_valid_until"),
                REV.c.date.label("rev_date"),
                REV.c.sent_at.label("rev_sent_at"),
            )
            .select_from(Q.outerjoin(REV, cur))
            .where(*conds)
            .order_by(*order)
            .limit(size)
            .offset((page - 1) * size)
        )
        return total, _all(stmt)

    # ------------------------------------------------------------ revisions
    def revisions(self, quote_id: int) -> list[Row]:
        cols = [c for c in REV.c if c.name != "snapshot"]
        stmt = select(*cols).where(REV.c.quote_id == quote_id, *tenant.scope(REV)).order_by(REV.c.revision)
        return _all(stmt)

    def revision(self, quote_id: int, number: int, lock: bool = False) -> Row | None:
        stmt = select(REV).where(REV.c.quote_id == quote_id, REV.c.revision == number, *tenant.scope(REV))
        return _one(stmt.with_for_update() if lock else stmt)

    def revision_by_id(self, revision_id: int, lock: bool = False) -> Row | None:
        stmt = select(REV).where(REV.c.id == revision_id, *tenant.scope(REV))
        return _one(stmt.with_for_update() if lock else stmt)

    def accepted_revision(self, quote_id: int) -> Row | None:
        return _one(select(REV).where(REV.c.quote_id == quote_id, REV.c.status == "accepted", *tenant.scope(REV)))

    def insert_revision(self, values: Mapping[str, Any]) -> int:
        stmt = insert(REV).values(company_id=tenant.company_id(), **values).returning(REV.c.id)
        return int(_s().execute(stmt).scalar_one())

    def update_revision(self, revision_id: int, values: Mapping[str, Any]) -> None:
        _s().execute(update(REV).where(REV.c.id == revision_id, *tenant.scope(REV)).values(**values))

    def ever_sent(self, quote_id: int) -> bool:
        stmt = select(func.count()).where(REV.c.quote_id == quote_id, REV.c.sent_at.is_not(None), *tenant.scope(REV))
        return bool(_s().execute(stmt).scalar_one())

    def due_expiry(self, today: date) -> list[Row]:
        """The sent revisions whose validity ended before `today` (the expiry job), the current ones of their quote."""
        stmt = (
            select(REV.c.id, REV.c.quote_id, REV.c.revision)
            .select_from(
                REV.join(Q, and_(Q.c.company_id == REV.c.company_id, Q.c.id == REV.c.quote_id)),
            )
            .where(*tenant.scope(REV), *tenant.scope(Q), REV.c.status == "sent", REV.c.valid_until < today)
            .order_by(REV.c.quote_id)
        )
        return _all(stmt)

    # ------------------------------------------------------------ lines
    def lines(self, revision_id: int) -> list[Row]:
        rows = _all(select(LN).where(LN.c.revision_id == revision_id, *tenant.scope(LN)).order_by(LN.c.seq))
        if not rows:
            return rows
        ids = [r["id"] for r in rows]
        taxes: dict[int, list[Row]] = {}
        for t in _all(select(TX).where(TX.c.line_id.in_(ids), *tenant.scope(TX)).order_by(TX.c.id)):
            taxes.setdefault(int(t["line_id"]), []).append(t)
        for r in rows:
            r["taxes"] = taxes.get(int(r["id"]), [])
        return rows

    def replace_lines(self, revision_id: int, lines: Iterable[Mapping[str, Any]]) -> None:
        """The lines of a revision (and their taxes) replaced by these: [{columns..., "taxes": [{columns}]}]."""
        _s().execute(delete(LN).where(LN.c.revision_id == revision_id, *tenant.scope(LN)))
        cid = tenant.company_id()
        for ln in lines:
            values = {k: v for k, v in ln.items() if k != "taxes"}
            line_id = (
                _s()
                .execute(insert(LN).values(company_id=cid, revision_id=revision_id, **values).returning(LN.c.id))
                .scalar_one()
            )
            for tx in ln.get("taxes") or []:
                _s().execute(insert(TX).values(company_id=cid, line_id=line_id, **tx))

    # ------------------------------------------------------------ events
    def add_event(self, values: Mapping[str, Any]) -> int:
        stmt = insert(EV).values(company_id=tenant.company_id(), **values).returning(EV.c.id)
        return int(_s().execute(stmt).scalar_one())

    def events(self, quote_id: int) -> list[Row]:
        return _all(select(EV).where(EV.c.quote_id == quote_id, *tenant.scope(EV)).order_by(EV.c.id))

    def count_events(self, quote_id: int, kind: str, revision_id: int | None = None) -> int:
        conds = [EV.c.quote_id == quote_id, EV.c.kind == kind, *tenant.scope(EV)]
        if revision_id is not None:
            conds.append(EV.c.revision_id == revision_id)
        return int(_s().execute(select(func.count()).where(*conds)).scalar_one())

    # ------------------------------------------------------------ attachments
    def add_attachment(self, values: Mapping[str, Any]) -> int:
        stmt = insert(ATT).values(company_id=tenant.company_id(), **values).returning(ATT.c.id)
        return int(_s().execute(stmt).scalar_one())

    def attachment(self, attachment_id: int, with_content: bool = False) -> Row | None:
        cols = list(ATT.c) if with_content else [c for c in ATT.c if c.name != "content"]
        return _one(select(*cols).where(ATT.c.id == attachment_id, *tenant.scope(ATT)))

    # ------------------------------------------------------------ links
    def add_link(self, values: Mapping[str, Any]) -> int:
        stmt = insert(LK).values(company_id=tenant.company_id(), **values).returning(LK.c.id)
        return int(_s().execute(stmt).scalar_one())

    def links(self, revision_id: int) -> list[Row]:
        return _all(select(LK).where(LK.c.revision_id == revision_id, *tenant.scope(LK)).order_by(LK.c.id))

    def link_by_hash(self, token_hash: str, lock: bool = False) -> Row | None:
        stmt = select(LK).where(LK.c.token_hash == token_hash, *tenant.scope(LK))
        return _one(stmt.with_for_update() if lock else stmt)

    def revoke_links(self, revision_id: int, at: datetime) -> int:
        stmt = (
            update(LK)
            .where(LK.c.revision_id == revision_id, LK.c.revoked_at.is_(None), *tenant.scope(LK))
            .values(revoked_at=at)
        )
        return int(_s().execute(stmt).rowcount or 0)

    def mark_viewed(self, link_id: int, at: datetime) -> bool:
        stmt = update(LK).where(LK.c.id == link_id, LK.c.viewed_at.is_(None), *tenant.scope(LK)).values(viewed_at=at)
        return bool(_s().execute(stmt).rowcount)
