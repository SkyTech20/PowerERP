"""The sales invoices table (sales_invoices and its child tables), with the queries the invoices need.

A Store of "sales_invoices" plus what the service would otherwise do by reading every invoice of the company:
the posted invoice of a number, the credit notes of an invoice, the numbers used, a page of the list. The
MemoryInvoiceRepository gives the same methods on a list in memory (unit tests).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any

from sqlalchemy import Numeric, Text, and_, case, cast, false, func, or_, select

from powererp import database
from powererp.core import tenant
from powererp.core.pagination import paginate
from powererp.core.record_scope import EVERYTHING, RecordScope
from powererp.core.tenant import company_id
from powererp.core.values import text
from powererp.models.master import SPECS
from powererp.modules.common.memory import MemoryRepository
from powererp.store import Store, ci

Row = dict[str, Any]
NUMERIC = r"^-?[0-9]+(\.[0-9]+)?$"


def _summary(inv: Row, lines: int) -> Row:
    """An invoice of the list: its header and how many lines it has."""
    out = {k: v for k, v in inv.items() if k not in ("lines", "taxes", "allocations", "snapshot")}
    out["iLines"] = lines
    return out


class InvoiceRepository(Store):
    def __init__(self) -> None:
        super().__init__("sales_invoices")

    # ---------------------------------------------------------- one invoice
    def posted_invoice(self, number: str, lock: bool = False) -> Row | None:
        """The posted invoice (not a credit note) of that number; lock=True: its row locked (SELECT FOR UPDATE)."""
        n = text(number)
        if not n:
            return None
        c = self.cols
        no = database.current().scalar(
            select(c["iNo"]).where(
                *self._scope(),
                c["cType"] == "invoice",
                c["cStatus"] == "posted",
                c["cInvoiceNo"] == n,
            )
        )
        if no is None:
            return None
        return self.get_for_update(no) if lock else self.get(no)

    def credits_of(self, invoice_no: str) -> list[Row]:
        """The posted credit notes of an invoice (with their lines, taxes and allocations)."""
        c = self.cols
        return self.all(
            where=lambda _c: [c["cType"] == "credit", c["cStatus"] == "posted", c["cOrigInvoice"] == text(invoice_no)]
        )

    def branch_of(self, no: int) -> int | None:
        """The branch the invoice belongs to (its branch_id: where its draft was created), whatever the caller's."""
        c = self.cols
        q = select(self.t.c.branch_id).where(self.t.c.company_id == company_id(), c["iNo"] == no)
        return database.current().scalar(q)

    # ---------------------------------------------------------- numbers
    def numbers(self, kind: str) -> list[str]:
        """The numbers given to the posted invoices (kind "invoice") or credit notes ("credit")."""
        c = self.cols
        q = select(c["cInvoiceNo"]).where(
            self.t.c.company_id == company_id(), c["cType"] == kind, c["cInvoiceNo"] != ""
        )
        return [str(n) for n in database.current().scalars(q)]

    def document_ids(self) -> dict[str, int]:
        """{invoice / credit note number: iNo} of the posted ones (the stock card links its movements to them)."""
        c = self.cols
        q = select(c["cInvoiceNo"], c["iNo"]).where(self.t.c.company_id == company_id(), c["cInvoiceNo"] != "")
        return {str(n): int(i) for n, i in database.current().execute(q)}

    # ---------------------------------------------------------- references
    def uses(self, field: str, code: str) -> bool:
        return bool(self.exists(lambda c: [ci(c[field]) == text(code).lower()]))

    def uses_product(self, code: str) -> bool:
        lt, cols, _schema = self.children["lines"]
        q = (
            select(lt.c.id)
            .join(self.t, self.t.c.id == lt.c.parent_id)
            .where(self.t.c.company_id == company_id(), ci(cols["cProduct"]) == text(code).lower())
            .limit(1)
        )
        return database.current().execute(q).first() is not None

    # ---------------------------------------------------------- the list
    def headers(self) -> list[Row]:
        """Every invoice and credit note without its lines (the reports)."""
        return self.all(lines=False)

    def sales_by_month(self, start: date, end: date, scope: RecordScope = EVERYTHING) -> list[Row]:
        """The posted invoices less the posted credit notes (kept positive: subtracted here), before taxes, dated in
        [start, end), per month and currency: {month "2026-12", currency, amount}. An invoice has no salesperson: the
        record scope is that of its customer, for a merged customer that of the one it was merged into (its invoices keep
        its code)."""
        c = self.cols
        conds = [*self._scope(), c["cStatus"] == "posted", c["dDate"] >= start, c["dDate"] < end]
        if not scope.is_all:
            cust = SPECS["customers"].table
            mine = (
                select(func.lower(cust.c.code).label("code"))
                .where(*tenant.scope(cust), cust.c.merged_into == "", *scope.where(cust.c.salesperson, cust.c.team))
                .cte("mine", recursive=True)
            )
            merged = cust.alias("merged")
            mine = mine.union(  # not UNION ALL: a loop of merges ends
                select(func.lower(merged.c.code)).where(
                    *tenant.scope(merged), merged.c.merged_into != "", func.lower(merged.c.merged_into) == mine.c.code
                )
            )
            conds.append(func.lower(c["cCustomer"]).in_(select(mine.c.code)))
        month = func.to_char(c["dDate"], "YYYY-MM").label("month")
        value = case((c["cType"] == "credit", -c["dSubTotal"]), else_=c["dSubTotal"])
        q = select(month, c["cCurrency"].label("currency"), func.coalesce(func.sum(value), 0).label("amount"))
        q = q.where(*conds).group_by("month", c["cCurrency"])
        return [dict(r) for r in database.current().execute(q).mappings()]

    def _sort(self, field: str) -> list[Any]:
        col = self.cols[field]
        if self.fields[field] != "s":
            return [col]
        numeric = col.op("~")(NUMERIC)
        return [case((numeric, 0), else_=1), case((numeric, cast(col, Numeric)), else_=None), func.lower(col)]

    def page(self, args: Mapping[str, str], search: Sequence[str]) -> Row:
        """paginate() of the list (q, f_<field>, sort, dir, page, size) done by the database: one page of headers
        with iLines, instead of every invoice with its lines."""
        lt = self.children["lines"][0]
        n_lines = select(func.count()).where(lt.c.parent_id == self.t.c.id).scalar_subquery()
        conds: list[Any] = self._scope()  # the company, and the caller's branches (docs/decisions/0038)
        q = text(args.get("q")).lower()
        if q:
            like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            conds.append(or_(*[func.lower(cast(self.cols[f], Text)).like(like, escape="\\") for f in search]))
        for key, val in args.items():
            if not key.startswith("f_") or val == "":
                continue
            field = key[2:]
            if field not in self.cols:
                conds.append(false())
            elif self.fields[field] == "b":
                conds.append(
                    self.cols[field].is_(val.lower() == "true") if val.lower() in ("true", "false") else false()
                )
            else:
                conds.append(func.lower(cast(self.cols[field], Text)) == val.lower())
        sort = text(args.get("sort"))
        desc = args.get("dir") == "desc"
        if sort == "iLines":
            order = [n_lines]
        elif sort in self.cols:
            order = self._sort(sort)
        else:
            order, desc = [], False
        order = [o.desc() if desc else o.asc() for o in order] + self._order()
        try:
            size = max(1, min(int(args.get("size", 25)), 500))
            page = max(1, int(args.get("page", 1)))
        except ValueError:
            size, page = 25, 1
        s = database.current()
        total = s.scalar(select(func.count()).select_from(self.t).where(and_(*conds))) or 0
        rows = s.execute(
            select(self.t, n_lines.label("n_lines"))
            .where(and_(*conds))
            .order_by(*order)
            .limit(size)
            .offset((page - 1) * size)
        ).all()
        items = [_summary(self._row_out(r), int(r._mapping["n_lines"] or 0)) for r in rows]
        return {"total": total, "page": page, "size": size, "items": items}


class MemoryInvoiceRepository(MemoryRepository):
    """The same queries on a list in memory (unit tests)."""

    def __init__(self, rows: list[Row] | None = None):
        super().__init__(rows, keys=("iNo",))

    def get_for_update(self, *values: Any, ci: bool = True) -> Row | None:
        return self.get(*values, ci=ci)

    def posted_invoice(self, number: str, lock: bool = False) -> Row | None:
        n = text(number)
        return next(
            (
                self.get(i["iNo"])
                for i in self.rows
                if n and i.get("cType", "invoice") == "invoice" and i["cStatus"] == "posted" and i["cInvoiceNo"] == n
            ),
            None,
        )

    def credits_of(self, invoice_no: str) -> list[Row]:
        return [
            r
            for r in self.all()
            if r.get("cType") == "credit" and r["cStatus"] == "posted" and r["cOrigInvoice"] == text(invoice_no)
        ]

    def branch_of(self, no: int) -> int | None:
        row = next((r for r in self.rows if r.get("iNo") == no), None)
        return (row or {}).get("branch_id")

    def numbers(self, kind: str) -> list[str]:
        return [str(r["cInvoiceNo"]) for r in self.rows if r.get("cType", "invoice") == kind and r.get("cInvoiceNo")]

    def document_ids(self) -> dict[str, int]:
        return {str(r["cInvoiceNo"]): int(r["iNo"]) for r in self.rows if r.get("cInvoiceNo")}

    def uses(self, field: str, code: str) -> bool:
        return any(text(r.get(field)).lower() == text(code).lower() for r in self.rows)

    def uses_product(self, code: str) -> bool:
        return any(
            text(ln.get("cProduct")).lower() == text(code).lower() for r in self.rows for ln in r.get("lines", [])
        )

    def headers(self) -> list[Row]:
        return [{k: v for k, v in r.items() if k not in ("lines", "taxes", "allocations")} for r in self.all()]

    def page(self, args: Mapping[str, str], search: Sequence[str]) -> Row:
        return paginate([_summary(r, len(r.get("lines", []))) for r in self.all()], search, args)
