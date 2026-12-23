"""The read models of the CRM around a lead and a customer, and the owner report (docs/decisions/0039 T6, 0041 §2.5;
wave W2 task B). Nothing here writes.

GET /api/v1/crm/leads/<no>/history ?before=&limit=     the timeline of a lead: its notes, e-mails, field changes
                                                       (stage...), activities and the changes of the audit log
GET /api/v1/crm/leads/<no>/related                     the related panel: its customer, the customer's contacts, the
                                                       other open opportunities (of the customer, or of the same
                                                       e-mail for a prospect), the open activities, the invoices
GET /api/v1/customers/<code>/timeline ?before=&limit=  the timeline of a customer: the messages and activities of its
                                                       leads, the audit of the customer and of its leads, its sales
                                                       documents (invoices, credit notes)
GET /api/v1/customers/<code>/summary                   the related panel of a customer
GET /api/v1/crm/reports/owners ?from=&to=&team=&salesperson=
                                                       per owner (salesperson) and currency: the open pipeline value
                                                       and weighted value, won and lost (closed in the period), the
                                                       overdue activities per assignee

Every lead read goes through the record scope of the caller (powererp/core/record_scope.py: own / team / all) on top of
the company and branch filter: a lead or a customer outside it answers 404; the report and the lists count only the
leads inside it. Each source of a timeline / panel is there only when the caller may see its screen: the audit of a
customer with sales.customers:view, the invoices with sales.invoices:view (0041 §2.5). Quotes and orders join when
their tables exist (waves W3 / W4: register_source / register_related).

Timeline paging (as RecordLog.timeline): newest first on (instant, rank, id); `next` = "<ISO instant>|<rank>|<id>" of
the last item, given back as `before`; ranks: message 0, activity 1, audit 2, document 3. Amounts are never summed
across currencies (0041 §7.1).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import datetime, time, timedelta
from decimal import Decimal
from typing import Any

from flask import Blueprint, Flask, jsonify, request
from sqlalchemy import ColumnElement, and_, case, func, or_, select

from powererp import database
from powererp.container import Container
from powererp.core import clock, tenant
from powererp.core.errors import AppError, NotFound
from powererp.core.record_scope import RecordScope, current_record_scope
from powererp.core.security import current_can
from powererp.core.values import amount, business_tz, text
from powererp.models import AuditEvent
from powererp.models.crm import crm_leads
from powererp.models.master import SPECS
from powererp.models.records import activities, record_message_changes, record_messages

from ..records.service import ActivityService, RecordLog, _cursor_in, day_in, ts_out
from .repository import LeadRepository, _branch_scope
from .service import MODEL, LeadService, TeamService

Row = dict[str, Any]
Cursor = tuple[datetime, int, int] | None
RANKS = {"message": 0, "activity": 1, "audit": 2, "document": 3}
MAX_PAGE = 200
MAX_LEADS = 500  # the leads of one customer read for its timeline (the newest)
LIST_SIZE = 10  # the items of a panel list
# audit rows already shown by their own items (the note, the activity): not repeated
AUDIT_SKIPPED_OPS = ("messages", "activities")
UNASSIGNED = ""


def _money(value: Any) -> str:
    """2 decimals, half away from zero like the rest of the code base (CONTRIBUTING.md: money)."""
    return amount(value or 0)


def _before(at_col: Any, id_col: Any, rank: int, cursor: Cursor) -> ColumnElement[bool] | None:
    """The rows of a source of `rank` that come after the cursor, newest first on (instant, rank, id)."""
    if cursor is None:
        return None
    at, c_rank, c_id = cursor
    if rank < c_rank:
        return at_col <= at
    if rank > c_rank:
        return at_col < at
    return or_(at_col < at, and_(at_col == at, id_col < c_id))


def _limit(args: Mapping[str, str]) -> int:
    try:
        return max(1, min(int(args.get("limit") or 50), MAX_PAGE))
    except ValueError:
        raise AppError("invalid_value", "limit") from None


def _op_of(path: str, method: str) -> str:
    """The action of an audited call: the last part of its path (stage, convert, win...), else from its method."""
    last = text(path).rstrip("/").rsplit("/", 1)[-1]
    if last and not last.isdigit() and last not in ("leads", "customers"):
        return last
    return {"POST": "create", "PUT": "edit", "PATCH": "edit", "DELETE": "delete"}.get(method.upper(), "edit")


class CrmInsights:
    def __init__(
        self,
        leads: LeadService,
        repo: LeadRepository,
        teams: TeamService,
        records: RecordLog,
        acts: ActivityService,
        customer: Callable[[str], Row | None],
        customer_scoped: Callable[[str], Row],
    ) -> None:
        """customer(code): the customer row (unscoped, None when unknown); customer_scoped(code): the same through
        the caller's record scope of the customers (404)."""
        self.leads = leads
        self.repo = repo
        self.teams = teams
        self.records = records
        self.acts = acts
        self.customer = customer
        self.customer_scoped = customer_scoped

    # ------------------------------------------------------------ scope
    def scope(self) -> RecordScope:
        return current_record_scope(self.teams.teams_of)

    def _lead_where(self, scope: RecordScope) -> list[ColumnElement[bool]]:
        t = crm_leads
        return [*tenant.scope(t), *_branch_scope(), *scope.where(t.c.salesperson, t.c.team)]

    def lead(self, no: int) -> Row:
        """The lead, 404 when unknown, outside the caller's branches or outside its record scope."""
        row = self.leads.get(no)
        if not self.scope().allows(row["cSalesperson"], row["cTeam"]):
            raise NotFound()
        return row

    def _customer_leads(self, code: str, scope: RecordScope) -> list[Row]:
        t = crm_leads
        q = (
            select(t.c.id, t.c.no)
            .where(*self._lead_where(scope), func.lower(t.c.customer) == code.lower())
            .order_by(t.c.created_at.desc(), t.c.id.desc())
            .limit(MAX_LEADS)
        )
        return [dict(r) for r in database.current().execute(q).mappings()]

    # ------------------------------------------------------------ timeline sources
    def _messages(self, model: str, ids: Sequence[int], cursor: Cursor, limit: int) -> list[tuple]:
        if not ids:
            return []
        t = record_messages
        conds = [*tenant.scope(t), t.c.res_model == model, t.c.res_id.in_(list(ids))]
        after = _before(t.c.created_at, t.c.id, RANKS["message"], cursor)
        if after is not None:
            conds.append(after)
        q = select(t).where(*conds).order_by(t.c.created_at.desc(), t.c.id.desc()).limit(limit)
        rows = [dict(r) for r in database.current().execute(q).mappings()]
        by_id = {r["id"]: r for r in rows}
        for r in rows:
            r["changes"] = []
        if by_id:
            c = record_message_changes
            q2 = select(c).where(c.c.message_id.in_(list(by_id))).order_by(c.c.message_id, c.c.id)
            for ch in database.current().execute(q2).mappings():
                by_id[ch["message_id"]]["changes"].append(dict(ch))
        labels = self.leads.labels(sorted({r["res_id"] for r in rows})) if model == MODEL and len(ids) > 1 else {}
        out = []
        for m in rows:
            item: Row = {"type": "message", **self.records.message_view(m)}
            if m["res_id"] in labels:
                item["record"] = labels[m["res_id"]]
            out.append((m["created_at"], RANKS["message"], m["id"], item))
        return out

    def _activities(self, model: str, ids: Sequence[int], cursor: Cursor, limit: int) -> list[tuple]:
        if not ids:
            return []
        t = activities
        conds = [*tenant.scope(t), *_branch_scope_of(t), t.c.res_model == model, t.c.res_id.in_(list(ids))]
        after = _before(t.c.created_at, t.c.id, RANKS["activity"], cursor)
        if after is not None:
            conds.append(after)
        q = select(t).where(*conds).order_by(t.c.created_at.desc(), t.c.id.desc()).limit(limit)
        rows = [dict(r) for r in database.current().execute(q).mappings()]
        views = self.acts.views(rows)
        return [
            (a["created_at"], RANKS["activity"], a["id"], {"type": "activity", **v})
            for a, v in zip(rows, views, strict=True)
        ]

    @staticmethod
    def _audit(pairs: Iterable[tuple[str, Sequence[str]]], cursor: Cursor, limit: int) -> list[tuple]:
        """The changes of the audit log of these (screen, records) of the tenant's company: who did what, when (the
        values sent are not shown: the field changes are the tracking messages)."""
        ors = [
            and_(AuditEvent.screen == screen, func.lower(AuditEvent.record).in_(sorted({r.lower() for r in recs})))
            for screen, recs in pairs
            if recs
        ]
        if not ors:
            return []
        conds = [AuditEvent.company_id == tenant.company_id(), AuditEvent.kind == "change", or_(*ors)]
        after = _before(AuditEvent.at, AuditEvent.id, RANKS["audit"], cursor)
        if after is not None:
            conds.append(after)
        q = select(AuditEvent).where(*conds).order_by(AuditEvent.at.desc(), AuditEvent.id.desc()).limit(limit * 2)
        out = []
        for e in database.current().scalars(q):
            op = _op_of(e.path, e.method)
            if op in AUDIT_SKIPPED_OPS:
                continue
            item = {
                "type": "audit",
                "id": e.id,
                "cScreen": e.screen,
                "cEvent": e.event,
                "cOp": op,
                "cRecord": e.record,
                "cAuthor": e.username,
                "dCreated": ts_out(e.at),
            }
            out.append((e.at, RANKS["audit"], e.id, item))
            if len(out) >= limit:
                break
        return out

    @staticmethod
    def _documents(code: str, cursor: Cursor, limit: int) -> list[tuple]:
        """The sales invoices and credit notes of the customer (sales.invoices:view), when they were created. Their
        times are naive business times (the documents' convention, core/values.now_local): placed in the business
        time zone to be merged with the instants of the other sources."""
        t = SPECS["sales_invoices"].table
        tz = business_tz()
        conds = [*tenant.scope(t), *tenant.branch_scope(t), func.lower(t.c.customer) == code.lower()]
        local = None if cursor is None else (cursor[0].astimezone(tz).replace(tzinfo=None), cursor[1], cursor[2])
        after = _before(t.c.created, t.c.id, RANKS["document"], local)
        if after is not None:
            conds.append(after)
        q = select(t).where(*conds, t.c.created.is_not(None)).order_by(t.c.created.desc(), t.c.id.desc()).limit(limit)
        out = []
        for r in database.current().execute(q).mappings():
            item = {
                "type": "document",
                "id": r["id"],
                "cDocType": r["type"],
                "iNo": r["no"],
                "cInvoiceNo": r["invoice_no"],
                "cStatus": r["status"],
                "dDate": r["date"].isoformat() if r["date"] else "",
                "dTotal": _money(r["total"]),
                "cCurrency": r["currency"],
                "dCreated": ts_out(r["created"].replace(tzinfo=tz)),
                "dPosted": ts_out(r["posted"].replace(tzinfo=tz)) if r["posted"] else "",
            }
            out.append((r["created"].replace(tzinfo=tz), RANKS["document"], r["id"], item))
        return out

    @staticmethod
    def _page(items: list[tuple], limit: int) -> Row:
        items.sort(key=lambda it: (it[0], it[1], it[2]), reverse=True)
        page = items[:limit]
        nxt = ""
        if len(items) > limit:
            at, rank, rid, _row = page[-1]
            nxt = f"{at.isoformat()}|{rank}|{rid}"
        return {"items": [it[3] for it in page], "next": nxt}

    # ------------------------------------------------------------ timelines
    def lead_history(self, no: int, args: Mapping[str, str]) -> Row:
        row = self.lead(no)
        limit, cursor = _limit(args), _cursor_in(text(args.get("before")))
        ids = [int(row["id"])]
        items = [
            *self._messages(MODEL, ids, cursor, limit + 1),
            *self._activities(MODEL, ids, cursor, limit + 1),
            *self._audit([("crm.pipeline", [str(no)])], cursor, limit + 1),
        ]
        return self._page(items, limit)

    def customer_timeline(self, code: str, args: Mapping[str, str]) -> Row:
        cust = self.customer_scoped(code)
        code = text(cust["cCode"])
        limit, cursor = _limit(args), _cursor_in(text(args.get("before")))
        leads = self._customer_leads(code, self.scope()) if current_can("crm.pipeline:view") else []
        ids = [int(r["id"]) for r in leads]
        pairs: list[tuple[str, Sequence[str]]] = [("crm.pipeline", [str(r["no"]) for r in leads])]
        if current_can("sales.customers:view"):
            pairs.append(("sales.customers", [code]))
        items = [
            *self._messages(MODEL, ids, cursor, limit + 1),
            *self._activities(MODEL, ids, cursor, limit + 1),
            *self._audit(pairs, cursor, limit + 1),
        ]
        if current_can("sales.invoices:view"):
            items += self._documents(code, cursor, limit + 1)
        return self._page(items, limit)

    # ------------------------------------------------------------ the related panel
    def _opportunities(self, scope: RecordScope, cond: ColumnElement[bool], exclude: int | None) -> Row:
        t = crm_leads
        conds = [*self._lead_where(scope), t.c.status == "open", t.c.active.is_(True), t.c.type == "opportunity", cond]
        if exclude is not None:
            conds.append(t.c.id != exclude)
        s = database.current()
        sums = s.execute(
            select(
                t.c.currency,
                func.count(t.c.id).label("n"),
                func.coalesce(func.sum(t.c.expected_revenue), 0).label("rev"),
                func.coalesce(func.sum(t.c.expected_revenue * func.coalesce(t.c.probability, 0) / 100), 0).label("w"),
            )
            .where(*conds)
            .group_by(t.c.currency)
            .order_by(t.c.currency)
        ).mappings()
        by_currency = [
            {
                "cCurrency": r["currency"],
                "count": int(r["n"]),
                "dRevenue": _money(r["rev"]),
                "dWeighted": _money(r["w"]),
            }
            for r in sums
        ]
        q = (
            select(t.c.no, t.c.name, t.c.stage, t.c.salesperson, t.c.expected_revenue, t.c.currency, t.c.probability)
            .where(*conds)
            .order_by(t.c.expected_close.asc().nulls_last(), t.c.no.desc())
            .limit(LIST_SIZE)
        )
        items = [
            {
                "iNo": r["no"],
                "cName": r["name"],
                "cStage": r["stage"],
                "cSalesperson": r["salesperson"],
                "dExpectedRevenue": "" if r["expected_revenue"] is None else _money(r["expected_revenue"]),
                "cCurrency": r["currency"],
                "dProbability": "" if r["probability"] is None else format(r["probability"], "f"),
            }
            for r in s.execute(q).mappings()
        ]
        return {"count": sum(c["count"] for c in by_currency), "byCurrency": by_currency, "items": items}

    def _open_activities(self, lead_ids: Sequence[int]) -> Row:
        if not lead_ids:
            return {"open": 0, "overdue": 0}
        t = activities
        today = clock.today()
        r = (
            database.current()
            .execute(
                select(
                    func.count(t.c.id).label("open"),
                    func.count(t.c.id).filter(t.c.deadline < today).label("overdue"),
                ).where(
                    *tenant.scope(t),
                    *_branch_scope_of(t),
                    t.c.res_model == MODEL,
                    t.c.res_id.in_(list(lead_ids)),
                    t.c.status == "open",
                )
            )
            .mappings()
            .one()
        )
        return {"open": int(r["open"]), "overdue": int(r["overdue"])}

    @staticmethod
    def _invoices(code: str) -> Row:
        t = SPECS["sales_invoices"].table
        conds = [*tenant.scope(t), *tenant.branch_scope(t), func.lower(t.c.customer) == code.lower()]
        s = database.current()
        sign = case((t.c.type == "credit", -1), else_=1)
        sums = s.execute(
            select(
                t.c.currency,
                func.count(t.c.id).filter(t.c.status == "posted").label("posted"),
                func.count(t.c.id).filter(t.c.status == "draft").label("drafts"),
                func.coalesce(func.sum(sign * t.c.total).filter(t.c.status == "posted"), 0).label("total"),
            )
            .where(*conds)
            .group_by(t.c.currency)
            .order_by(t.c.currency)
        ).mappings()
        by_currency = [
            {
                "cCurrency": r["currency"],
                "posted": int(r["posted"]),
                "drafts": int(r["drafts"]),
                "dInvoiced": _money(r["total"]),
            }
            for r in sums
        ]
        q = select(t).where(*conds).order_by(t.c.created.desc().nulls_last(), t.c.id.desc()).limit(5)
        items = [
            {
                "iNo": r["no"],
                "cDocType": r["type"],
                "cInvoiceNo": r["invoice_no"],
                "cStatus": r["status"],
                "dDate": r["date"].isoformat() if r["date"] else "",
                "dTotal": _money(r["total"]),
                "cCurrency": r["currency"],
            }
            for r in s.execute(q).mappings()
        ]
        return {
            "count": sum(c["posted"] + c["drafts"] for c in by_currency),
            "byCurrency": by_currency,
            "items": items,
        }

    @staticmethod
    def _customer_view(cust: Row) -> Row:
        keys = ("cCode", "cName", "cStatus", "cEmail", "cPhone", "cCity", "cCurrency", "cSalesperson", "lCreditHold")
        return {k: cust.get(k, "") for k in keys}

    @staticmethod
    def _contacts(cust: Row) -> list[Row]:
        keys = ("cUid", "cName", "cTitle", "cEmail", "cPhone", "cMobile", "lPrimary", "lBilling")
        rows = [{k: c.get(k, "") for k in keys} for c in cust.get("contacts") or []]
        return sorted(rows, key=lambda c: (not c["lPrimary"], text(c["cName"]).lower()))

    def _summary(self, cust: Row | None, email_norm: str, exclude: int | None, hidden_code: str = "") -> Row:
        """The related panel. `hidden_code`: the customer of the lead is outside the caller's customer scope: only its
        code is shown (no contacts, no invoices, no later-wave parts), the opportunities stay those of the leads the
        caller may see (0041 §2.5: each part present only when permitted)."""
        scope = self.scope()
        t = crm_leads
        out: Row = {"customer": None, "contacts": []}
        if cust is not None or hidden_code:
            code = text(cust["cCode"]) if cust is not None else hidden_code
            if cust is not None:
                out["customer"] = self._customer_view(cust)
                out["contacts"] = self._contacts(cust)
            else:
                out["customer"] = {"cCode": code}
            same = func.lower(t.c.customer) == code.lower()
            lead_ids = [int(r["id"]) for r in self._customer_leads(code, scope)]
        elif email_norm:
            same = and_(t.c.customer == "", t.c.email_norm == email_norm)
            q = select(t.c.id).where(*self._lead_where(scope), same).limit(MAX_LEADS)
            lead_ids = [int(i) for i in database.current().execute(q).scalars()]
        else:
            same = t.c.id == exclude if exclude is not None else t.c.id == -1
            lead_ids = [exclude] if exclude is not None else []
        out["opportunities"] = self._opportunities(scope, same, exclude)
        out["activities"] = self._open_activities(lead_ids)
        if cust is not None and current_can("sales.invoices:view"):
            out["invoices"] = self._invoices(text(cust["cCode"]))
        for name, fn in _related.items():  # the quotes / orders waves
            part = fn(cust, exclude)
            if part is not None:
                out[name] = part
        return out

    def lead_related(self, no: int) -> Row:
        row = self.lead(no)
        code, cust, hidden = text(row.get("cCustomer")).strip(), None, ""
        if code and self.customer(code) is not None:
            try:  # through the caller's customer scope: a customer outside it shows only its code
                cust = self.customer_scoped(code)
            except NotFound:
                hidden = code
        return {"iNo": row["iNo"], **self._summary(cust, text(row.get("cEmailNorm")), int(row["id"]), hidden)}

    def customer_summary(self, code: str) -> Row:
        cust = self.customer_scoped(code)
        return self._summary(cust, "", None)

    # ------------------------------------------------------------ the owner report
    def owner_report(self, args: Mapping[str, str]) -> Row:
        """Per owner and currency: the open pipeline (open, active opportunities: count, expected and weighted
        value), won and lost (closed between ?from= and ?to=, business days, both included: count and value, each
        lead once); the overdue activities of the CRM per assignee. Record scope of the caller; ?team=, ?salesperson=
        narrow it."""
        tz = business_tz()
        start_day, end_day = day_in(args.get("from"), "from"), day_in(args.get("to"), "to")
        if start_day and end_day and end_day < start_day:
            raise AppError("invalid_range", "to")
        start = datetime.combine(start_day, time.min, tz) if start_day else None
        end = datetime.combine(end_day + timedelta(days=1), time.min, tz) if end_day else None
        team, person = text(args.get("team")).strip(), text(args.get("salesperson")).strip()
        scope = self.scope()
        t = crm_leads
        conds = self._lead_where(scope)
        if team:
            conds.append(func.lower(t.c.team) == team.lower())
        if person:
            conds.append(func.lower(t.c.salesperson) == person.lower())
        is_open = and_(t.c.status == "open", t.c.active.is_(True), t.c.type == "opportunity")
        closed: list[Any] = [t.c.closed_at.is_not(None)]
        if start is not None:
            closed.append(t.c.closed_at >= start)
        if end is not None:
            closed.append(t.c.closed_at < end)
        won = and_(t.c.status == "won", *closed)
        lost = and_(t.c.status == "lost", *closed)
        rev = func.coalesce(t.c.expected_revenue, 0)
        weighted = rev * func.coalesce(t.c.probability, 0) / 100
        owner = func.coalesce(t.c.salesperson, "")
        q = (
            select(
                owner.label("owner"),
                t.c.currency,
                func.count(t.c.id).filter(is_open).label("open_n"),
                func.coalesce(func.sum(rev).filter(is_open), 0).label("open_v"),
                func.coalesce(func.sum(weighted).filter(is_open), 0).label("open_w"),
                func.count(t.c.id).filter(won).label("won_n"),
                func.coalesce(func.sum(rev).filter(won), 0).label("won_v"),
                func.count(t.c.id).filter(lost).label("lost_n"),
                func.coalesce(func.sum(rev).filter(lost), 0).label("lost_v"),
            )
            .where(*conds, or_(is_open, won, lost))
            .group_by(owner, t.c.currency)
            .order_by(owner, t.c.currency)
        )
        owners: dict[str, Row] = {}
        totals: dict[str, Row] = {}
        for r in database.current().execute(q).mappings():
            line = {
                "cCurrency": r["currency"],
                "openCount": int(r["open_n"]),
                "dOpen": Decimal(r["open_v"]),
                "dWeighted": Decimal(r["open_w"]),
                "wonCount": int(r["won_n"]),
                "dWon": Decimal(r["won_v"]),
                "lostCount": int(r["lost_n"]),
                "dLost": Decimal(r["lost_v"]),
            }
            key = text(r["owner"]).lower()
            o = owners.setdefault(key, {"cSalesperson": text(r["owner"]), "overdue": 0, "byCurrency": []})
            o["byCurrency"].append(line)
            tot = totals.setdefault(
                r["currency"], {**{k: 0 for k in ("openCount", "wonCount", "lostCount")}, "cCurrency": r["currency"]}
            )
            for k, v in line.items():
                if k != "cCurrency":
                    tot[k] = tot.get(k, 0) + v
        # the overdue CRM activities per assignee, on the leads of the same scope and filters
        a = activities
        today = clock.today()
        lead_ids = select(t.c.id).where(*conds)
        assignee = func.coalesce(a.c.assigned_user, "")
        q2 = (
            select(assignee.label("user"), func.count(a.c.id).label("n"))
            .where(
                *tenant.scope(a),
                *_branch_scope_of(a),
                a.c.res_model == MODEL,
                a.c.status == "open",
                a.c.deadline < today,
                a.c.res_id.in_(lead_ids),
            )
            .group_by(assignee)
        )
        overdue_total = 0
        for r in database.current().execute(q2).mappings():
            if person and text(r["user"]).lower() != person.lower():
                continue
            key = text(r["user"]).lower()
            o = owners.setdefault(key, {"cSalesperson": text(r["user"]), "overdue": 0, "byCurrency": []})
            o["overdue"] += int(r["n"])
            overdue_total += int(r["n"])

        def money_line(line: Row) -> Row:
            return {k: (_money(v) if k.startswith("d") else v) for k, v in line.items()}

        rows = sorted(owners.values(), key=lambda o: (o["cSalesperson"] == UNASSIGNED, o["cSalesperson"].lower()))
        return {
            "from": start_day.isoformat() if start_day else "",
            "to": end_day.isoformat() if end_day else "",
            "team": team,
            "salesperson": person,
            "scope": scope.kind,
            "owners": [{**o, "byCurrency": [money_line(x) for x in o["byCurrency"]]} for o in rows],
            "totals": [money_line(totals[c]) for c in sorted(totals)],
            "overdue": overdue_total,
        }


def _branch_scope_of(t: Any) -> list[ColumnElement[bool]]:
    ids = tenant.branch_ids()
    return [] if ids is None else [or_(t.c.branch_id.is_(None), t.c.branch_id.in_(ids))]


# name -> fn(customer row | None, lead id | None) -> part | None: a later wave adds its documents to the related panel
_related: dict[str, Callable[[Row | None, int | None], Row | None]] = {}


def register_related(name: str, fn: Callable[[Row | None, int | None], Row | None]) -> None:
    """A part of the related panel (e.g. "quotes" in wave W3): fn(customer, lead id) -> its part, None to leave it
    out (no permission, nothing to show)."""
    _related[name] = fn


def register(app: Flask, c: Container, leads: LeadService, repo: LeadRepository, teams: TeamService) -> CrmInsights:
    customers = c.get("customers")
    insights = c.register(
        "crm_insights",
        CrmInsights(leads, repo, teams, c.get("records"), c.get("activities"), customers.find, customers.get),
    )
    bp = Blueprint("crm_insights", __name__)

    @bp.route("/api/v1/crm/leads/<int:no>/history")
    def lead_history(no):
        return jsonify(insights.lead_history(no, request.args))

    @bp.route("/api/v1/crm/leads/<int:no>/related")
    def lead_related(no):
        return jsonify(insights.lead_related(no))

    @bp.route("/api/v1/customers/<code>/timeline")
    def customer_timeline(code):
        return jsonify(insights.customer_timeline(code, request.args))

    @bp.route("/api/v1/customers/<code>/summary")
    def customer_summary(code):
        return jsonify(insights.customer_summary(code))

    @bp.route("/api/v1/crm/reports/owners")
    def owner_report():
        return jsonify(insights.owner_report(request.args))

    app.register_blueprint(bp)
    return insights
