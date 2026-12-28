"""The stock ledger: movements (insert only) and the balances they add up to.

Two implementations of the same interface:
    DatabaseLedger  stock_movements + stock_balances tables, a lock per product, balances cached per request
    MemoryLedger    a list (the demo data is prepared with it at start-up, before the database is used)

The movements of one product, one document or one lot are read with a query on them (indexes of migration 0035),
never by reading the whole ledger; used() is an EXISTS.
"""

from __future__ import annotations

import copy
from collections.abc import Iterable
from datetime import date
from typing import Any, Protocol

from flask import g
from sqlalchemy import ColumnElement, and_, case, func, or_, select, union_all

from powererp import database
from powererp import stock as balances_table
from powererp.core import tenant
from powererp.core.values import number, text
from powererp.store import ci

Row = dict[str, Any]
Key = tuple[str, str, str, str, str]  # product, warehouse, location, lot, serial (upper case)
Balances = dict[Key, Row]
Totals = dict[str, dict[str, tuple[float, float]]]  # PRODUCT -> WAREHOUSE -> (on hand, reserved)
Effect = tuple[str, str, float, float]  # warehouse, location, on-hand change, reserved change
EPS = 1e-9
# the change of one stock line on one day: date, key, on-hand change, reserved change
Change = tuple[str, Key, float, float]


def effects(m: Row) -> list[Effect]:
    """(warehouse, location, on-hand change, reserved change) of a movement."""
    q = number(m["dQty"])
    wh, loc = m["cWarehouse"], m.get("cLocation", "")
    t = m["cType"]
    if t == "IN":
        return [(wh, loc, q, 0.0)]
    if t == "OUT":
        return [(wh, loc, -q, 0.0)]
    if t == "TRF":
        return [(wh, loc, -q, 0.0), (m["cWhTo"], m.get("cLocTo", ""), q, 0.0)]
    if t in ("ADJ", "CNT"):
        return [(wh, loc, q, 0.0)]
    if t == "RSV":
        return [(wh, loc, 0.0, q)]
    return []


def _lot_date(rows: Iterable[Row], given: str) -> str:
    """The expiry of a lot after an entry with the date `given`: the earliest of its balances with stock (decision 0048); they
    all take it. Call it before the entry changes a balance."""
    held = [b for b in rows if b["qty"] > EPS]
    earliest = min([given, *(b["dExpiry"] for b in held if b["dExpiry"])])
    for b in held:
        b["dExpiry"] = earliest
    return earliest


def replay(movements: Iterable[Row], into: Balances | None = None) -> Balances:
    """Balances obtained by adding the effects of `movements` to `into` (a new dict by default). The expiry of a lot
    follows the same rule as the table (powererp/stock.py)."""
    out: Balances = {} if into is None else into
    lots: dict[tuple[str, str], list[Row]] = {}
    for (p, _w, _loc, lot, _s), b in out.items():
        lots.setdefault((p, lot), []).append(b)
    for m in movements:
        product, lot = m["cProduct"].upper(), (m.get("cLot") or "").upper()
        for wh, loc, dq, dr in effects(m):
            key = (product, wh.upper(), (loc or "").upper(), lot, (m.get("cSerial") or "").upper())
            if key not in out:
                out[key] = {
                    "cProduct": m["cProduct"],
                    "cWarehouse": wh,
                    "cLocation": loc or "",
                    "cLot": m.get("cLot") or "",
                    "cSerial": m.get("cSerial") or "",
                    "qty": 0.0,
                    "reserved": 0.0,
                    "dExpiry": "",
                }
                lots.setdefault((product, lot), []).append(out[key])
            b = out[key]
            if m.get("dExpiry") and dq > 0:
                given = text(m["dExpiry"])[:10]
                b["dExpiry"] = _lot_date(lots[(product, lot)], given) if lot else given
            b["qty"] = round(b["qty"] + dq, 6)
            b["reserved"] = round(b["reserved"] + dr, 6)
    return out


def totals_of(bal: Balances) -> Totals:
    """On hand and reserved per product and warehouse, in one pass over the balances."""
    out: dict[str, dict[str, list[float]]] = {}
    for (p, w, *_rest), b in bal.items():
        t = out.setdefault(p, {}).setdefault(w, [0.0, 0.0])
        t[0] += b["qty"]
        t[1] += b["reserved"]
    return {p: {w: (v[0], v[1]) for w, v in ws.items()} for p, ws in out.items()}


class StockLedger(Protocol):
    def balances(self) -> Balances: ...
    def totals(self) -> Totals: ...
    def lock(self, product: str) -> None: ...
    def lock_many(self, products: Iterable[str]) -> None: ...
    def append(self, m: Row) -> Row: ...
    def all(self) -> list[Row]: ...
    def get(self, no: int) -> Row | None: ...
    def of_product(self, product: str, lot: str | None = None, serial: str | None = None) -> list[Row]: ...
    def of_products(self, products: Iterable[str]) -> list[Row]: ...
    def of_document(self, doc_type: str, doc_no: str) -> list[Row]: ...
    def changes_after(self, day: str, products: Iterable[str] | None = None, warehouse: str = "") -> list[Change]: ...
    def with_lots(self, product: str | None = None) -> list[Row]: ...
    def used(self, product: str = "", warehouse: str = "", location: str | None = None) -> bool: ...


def _same(a: Any, b: Any) -> bool:
    return text(a).upper() == text(b).upper()


def _matches(m: Row, product: str = "", warehouse: str = "", location: str | None = None) -> bool:
    """Does movement m touch this product / warehouse (/ location: on its side or on the side it goes to)?"""
    if product and not _same(m["cProduct"], product):
        return False
    if not warehouse:
        return True
    here = _same(m["cWarehouse"], warehouse) and (location is None or _same(m.get("cLocation"), location))
    there = _same(m.get("cWhTo"), warehouse) and (location is None or _same(m.get("cLocTo"), location))
    return here or there


class MemoryLedger:
    def __init__(self) -> None:
        self.movements: list[Row] = []

    def balances(self) -> Balances:
        return replay(self.movements)

    def totals(self) -> Totals:
        return totals_of(self.balances())

    def lock(self, product: str) -> None:
        """Nothing to lock: one thread prepares the data."""

    def lock_many(self, products: Iterable[str]) -> None:
        """Nothing to lock."""

    def append(self, m: Row) -> Row:
        m["iNo"] = len(self.movements) + 1
        self.movements.append(m)
        return m

    def all(self) -> list[Row]:
        return list(self.movements)

    def get(self, no: int) -> Row | None:
        return next((m for m in self.movements if m["iNo"] == no), None)

    def of_product(self, product: str, lot: str | None = None, serial: str | None = None) -> list[Row]:
        return [
            m
            for m in self.movements
            if _same(m["cProduct"], product)
            and (lot is None or _same(m.get("cLot"), lot))
            and (serial is None or _same(m.get("cSerial"), serial))
        ]

    def of_products(self, products: Iterable[str]) -> list[Row]:
        codes = {text(p).upper() for p in products}
        return [m for m in self.movements if m["cProduct"].upper() in codes]

    def of_document(self, doc_type: str, doc_no: str) -> list[Row]:
        return [m for m in self.movements if m.get("cDocType") == doc_type and text(m.get("cDocNo")) == text(doc_no)]

    def changes_after(self, day: str, products: Iterable[str] | None = None, warehouse: str = "") -> list[Change]:
        codes = None if products is None else {text(p).upper() for p in products}
        sums: dict[tuple[str, Key], tuple[float, float]] = {}
        for m in self.movements:
            on, code = text(m.get("dDate"))[:10], m["cProduct"].upper()
            if on <= day or (codes is not None and code not in codes):
                continue
            for wh, loc, dq, dr in effects(m):
                if warehouse and not _same(wh, warehouse):
                    continue
                lot, serial = text(m.get("cLot")).upper(), text(m.get("cSerial")).upper()
                k = (on, (code, wh.upper(), text(loc).upper(), lot, serial))
                q, r = sums.get(k, (0.0, 0.0))
                sums[k] = (q + dq, r + dr)
        return [(on, key, q, r) for (on, key), (q, r) in sorted(sums.items())]

    def with_lots(self, product: str | None = None) -> list[Row]:
        return [m for m in self.movements if text(m.get("cLot")) and (product is None or _same(m["cProduct"], product))]

    def used(self, product: str = "", warehouse: str = "", location: str | None = None) -> bool:
        return any(_matches(m, product, warehouse, location) for m in self.movements)


class DatabaseLedger:
    """stock_movements (Store) + stock_balances (powererp.stock), numbered by the sequence stock_movement_no_seq."""

    def __init__(self, movements: Any):
        self.repo = movements

    def balances(self) -> Balances:
        """Cached for the request (the lists ask once per row) until the next movement."""
        try:
            cached = g.get("inv_bal")
        except RuntimeError:
            cached = None
        if cached is None:
            cached = balances_table.read()
            try:
                g.inv_bal = cached
            except RuntimeError:
                pass
        return cached

    def totals(self) -> Totals:
        """totals_of(balances()), cached with them."""
        try:
            cached = g.get("inv_tot")
        except RuntimeError:
            cached = None
        if cached is None:
            cached = totals_of(self.balances())
            try:
                g.inv_tot = cached
            except RuntimeError:
                pass
        return cached

    @staticmethod
    def forget() -> None:
        try:
            g.pop("inv_bal", None)
            g.pop("inv_tot", None)
        except RuntimeError:
            pass

    def lock(self, product: str) -> None:
        """One movement of this product at a time (until the end of the transaction); the cache is dropped so the
        stock is read again after the wait (another request may have changed it)."""
        balances_table.lock_product(product)
        self.forget()

    def lock_many(self, products: Iterable[str]) -> None:
        """lock() of every product of a document, sorted: the order is the same for every request (no deadlock)."""
        balances_table.lock_products(products)
        self.forget()

    def append(self, m: Row) -> Row:
        m["iNo"] = balances_table.next_movement_no()
        self.repo.insert(m)
        balances_table.apply(m, effects(m))
        self.forget()
        return m

    def all(self) -> list[Row]:
        return self.repo.all()

    def get(self, no: int) -> Row | None:
        return self.repo.get(no)

    def of_product(self, product: str, lot: str | None = None, serial: str | None = None) -> list[Row]:
        def where(c: Any) -> list[Any]:
            conds = [ci(c["cProduct"]) == text(product).lower()]
            if lot is not None:
                conds.append(ci(c["cLot"]) == text(lot).lower())
            if serial is not None:
                conds.append(ci(c["cSerial"]) == text(serial).lower())
            return conds

        return self.repo.all(where=where)

    def of_products(self, products: Iterable[str]) -> list[Row]:
        codes = sorted({text(p).lower() for p in products if text(p)})
        if not codes:
            return []
        return self.repo.all(where=lambda c: [ci(c["cProduct"]).in_(codes)])  # ix_stock_movements_product

    def of_document(self, doc_type: str, doc_no: str) -> list[Row]:
        return self.repo.all(where=lambda c: [c["cDocType"] == doc_type, c["cDocNo"] == text(doc_no)])

    def changes_after(self, day: str, products: Iterable[str] | None = None, warehouse: str = "") -> list[Change]:
        """What the movements dated after `day` (YYYY-MM-DD) changed, summed by day and stock line, in date order: the
        same as effects(), added up by the database (a count of the past reads a few lines, not every movement).
        Only these products (ix_stock_movements_product) and this warehouse when given. Of every branch: a transfer
        from a warehouse of another branch changes the balances too, and the balances are the company's."""
        c = self.repo.cols
        conds = [*tenant.scope(self.repo.t), c["dDate"] > date.fromisoformat(day)]
        if products is not None:
            conds.append(ci(c["cProduct"]).in_(sorted({text(p).lower() for p in products})))

        def side(wh: Any, loc: Any, on_hand: Any, reserved: Any, *only: ColumnElement[bool]) -> Any:
            line = [func.upper(x) for x in (c["cProduct"], wh, loc, c["cLot"], c["cSerial"])]
            where = [*conds, *only, *([ci(wh) == warehouse.lower()] if warehouse else [])]
            columns = [x.label(n) for x, n in zip(line, ("p", "w", "l", "lot", "serial"), strict=True)]
            return select(c["dDate"].label("d"), *columns, on_hand.label("dq"), reserved.label("dr")).where(*where)

        kind, qty = c["cType"], c["dQty"]
        here = case((kind.in_(("OUT", "TRF")), -qty), (kind == "RSV", 0), else_=qty)
        out = side(c["cWarehouse"], c["cLocation"], here, case((kind == "RSV", qty), else_=0), kind != "VAL")
        into = side(c["cWhTo"], c["cLocTo"], qty, qty * 0, kind == "TRF")
        t = union_all(out, into).subquery()
        line = (t.c.d, t.c.p, t.c.w, t.c.l, t.c.lot, t.c.serial)
        q = select(*line, func.sum(t.c.dq), func.sum(t.c.dr)).group_by(*line).order_by(t.c.d)
        return [
            (d.isoformat(), (p.upper(), w.upper(), loc.upper(), lot.upper(), serial.upper()), float(dq), float(dr))
            for d, p, w, loc, lot, serial, dq, dr in database.current().execute(q)
        ]

    def with_lots(self, product: str | None = None) -> list[Row]:
        def where(c: Any) -> list[Any]:
            conds = [c["cLot"] != ""]
            if product is not None:
                conds.append(ci(c["cProduct"]) == text(product).lower())
            return conds

        return self.repo.all(where=where)

    def used(self, product: str = "", warehouse: str = "", location: str | None = None) -> bool:
        def where(c: Any) -> list[Any]:
            conds = []
            if product:
                conds.append(ci(c["cProduct"]) == product.lower())
            if warehouse:
                wh = warehouse.lower()
                here = [ci(c["cWarehouse"]) == wh]
                there = [ci(c["cWhTo"]) == wh]
                if location is not None:
                    here.append(ci(c["cLocation"]) == location.lower())
                    there.append(ci(c["cLocTo"]) == location.lower())
                conds.append(or_(and_(*here), and_(*there)))
            return conds

        return self.repo.exists(where)

    def rebuild(self) -> None:
        balances_table.load(replay(self.repo.all()).values())
        self.forget()

    @staticmethod
    def clear_balances() -> None:
        balances_table.clear()


def with_staged(balances: Balances, staged: Iterable[Row]) -> Balances:
    """The balances plus the effects of movements not posted yet (a copy)."""
    staged = list(staged)
    return replay(staged, copy.deepcopy(balances)) if staged else balances
