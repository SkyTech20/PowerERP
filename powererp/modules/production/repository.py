"""What the traceability reads, by lot, from the tables (SQLAlchemy Core): never a whole table.

TraceData answers the questions of TraceService (trace.py) one lot (or a few) at a time, each with an indexed query:
- movements(keys): the stock movements of these (product, lot) pairs (stock_movements: ix_stock_movements_lot, 0035);
- orders_making(keys) / orders_using(keys): the production orders that made / used these lots
  (production_orders_outputs and production_orders_issues: indexes on (lower(product|component), lower(lot)));
- sold(movement numbers): the posted sales documents that moved them (sales_invoices_allocations: index on movement);
- lot_products() / product_lots(product): the lookups of the screen (SELECT DISTINCT).
The indexes of the orders and the sales allocations come with migration 0037. Read only: nothing is written here.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from sqlalchemy import func, select, tuple_

from powererp import database
from powererp.core.tenant import company_id
from powererp.core.values import text
from powererp.models.master import SPECS
from powererp.store import store

Row = dict[str, Any]
Key = tuple[str, str]  # (product, lot), upper case
CHUNK = 500  # keys per query


def _chunks(keys: Iterable[Key]) -> list[list[Key]]:
    items = sorted({(text(p).lower(), text(lot).lower()) for p, lot in keys if text(lot)})
    return [items[i : i + CHUNK] for i in range(0, len(items), CHUNK)]


class TraceData:
    """The SQL side of the traceability (one instance per app; every call uses the request's session)."""

    def __init__(self) -> None:
        self._orders: dict[int, Row] = {}

    # ---------------------------------------------------------- stock movements
    def movements(self, keys: Iterable[Key]) -> list[Row]:
        moves = store("stock_movements")
        out: list[Row] = []
        for part in _chunks(keys):
            lots = sorted({lot for _p, lot in part})
            pairs = set(part)

            def where(c: dict[str, Any], lots: list[str] = lots) -> list[Any]:
                return [c["cLot"] != "", func.lower(c["cLot"]).in_(lots)]  # ix_stock_movements_lot (0035)

            out += [m for m in moves.all(where=where) if (m["cProduct"].lower(), m["cLot"].lower()) in pairs]
        return out

    def lot_products(self) -> list[str]:
        t = SPECS["stock_movements"].table
        q = (
            select(t.c.product)
            .where(t.c.company_id == company_id(), t.c.lot != "")
            .group_by(t.c.product)
            .order_by(t.c.product)
        )
        seen: dict[str, str] = {}
        for (code,) in database.current().execute(q):
            seen.setdefault(code.upper(), code)
        return [seen[k] for k in sorted(seen)]

    def product_lots(self, product: str) -> list[Row]:
        """The lots of a product: {cLot, dExpiry} (the expiry of its first receipt that has one)."""
        t = SPECS["stock_movements"].table
        q = (
            select(t.c.lot, func.min(t.c.expiry))
            .where(t.c.company_id == company_id(), func.lower(t.c.product) == text(product).lower(), t.c.lot != "")
            .group_by(t.c.lot)
        )
        seen: dict[str, Row] = {}
        for lot, expiry in database.current().execute(q):
            row = seen.setdefault(lot.upper(), {"cLot": lot, "dExpiry": ""})
            if expiry and (not row["dExpiry"] or expiry.isoformat() < row["dExpiry"]):
                row["dExpiry"] = expiry.isoformat()
        return [seen[k] for k in sorted(seen)]

    # ---------------------------------------------------------- production orders
    def _orders_where(self, child: str, product_col: str, keys: Iterable[Key]) -> list[Row]:
        spec = SPECS["production_orders"]
        t, ct = spec.table, spec.child_tables[child]
        s = database.current()
        nos: set[int] = set()
        for part in _chunks(keys):
            cond = tuple_(func.lower(ct.c[product_col]), func.lower(ct.c.lot)).in_(part)
            q = select(t.c.no).join(ct, ct.c.parent_id == t.c.id).where(t.c.company_id == company_id(), cond)
            nos |= {int(r[0]) for r in s.execute(q.distinct())}
        missing = sorted(nos - set(self._orders))
        for i in range(0, len(missing), CHUNK):
            chunk = missing[i : i + CHUNK]

            def where(_c: dict[str, Any], chunk: list[int] = chunk) -> list[Any]:
                return [t.c.no.in_(chunk)]

            for o in store("production_orders").all(where=where):
                self._orders[int(o["iNo"])] = o
        return [self._orders[n] for n in sorted(nos) if n in self._orders]

    def orders_making(self, keys: Iterable[Key]) -> list[Row]:
        return self._orders_where("outputs", "product", keys)

    def orders_using(self, keys: Iterable[Key]) -> list[Row]:
        return self._orders_where("issues", "component", keys)

    # ---------------------------------------------------------- sales
    def sold(self, movement_nos: Iterable[int]) -> dict[int, Row]:
        """Stock movement no -> the posted sales document that moved it (invoice or credit note)."""
        nos = sorted({int(n) for n in movement_nos if n})
        if not nos or "sales_invoices" not in SPECS:
            return {}
        spec = SPECS["sales_invoices"]
        t, at = spec.table, spec.child_tables["allocations"]
        s = database.current()
        by_invoice: dict[int, set[int]] = {}
        for i in range(0, len(nos), CHUNK):
            q = (
                select(t.c.no, at.c.movement)
                .join(at, at.c.parent_id == t.c.id)
                .where(t.c.company_id == company_id(), at.c.movement.in_(nos[i : i + CHUNK]))
            )
            for inv_no, mv in s.execute(q):
                by_invoice.setdefault(int(inv_no), set()).add(int(mv))
        if not by_invoice:
            return {}

        def where(_c: dict[str, Any]) -> list[Any]:
            return [t.c.no.in_(sorted(by_invoice))]

        out: dict[int, Row] = {}
        for inv in store("sales_invoices").all(lines=False, where=where):
            if inv.get("cStatus") == "posted":
                for mv in by_invoice.get(int(inv["iNo"]), set()):
                    out[mv] = inv
        return out
