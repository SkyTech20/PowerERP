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
from typing import Any, Protocol

from flask import g
from sqlalchemy import and_, func, or_

from powererp import stock as balances_table
from powererp.core.values import number, text

Row = dict[str, Any]
Key = tuple[str, str, str, str, str]  # product, warehouse, location, lot, serial (upper case)
Balances = dict[Key, Row]
Totals = dict[str, dict[str, tuple[float, float]]]  # PRODUCT -> WAREHOUSE -> (on hand, reserved)
Effect = tuple[str, str, float, float]  # warehouse, location, on-hand change, reserved change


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


def replay(movements: Iterable[Row], into: Balances | None = None) -> Balances:
    """Balances obtained by adding the effects of `movements` to `into` (a new dict by default)."""
    out: Balances = {} if into is None else into
    for m in movements:
        for wh, loc, dq, dr in effects(m):
            key = (
                m["cProduct"].upper(),
                wh.upper(),
                loc.upper(),
                m.get("cLot", "").upper(),
                m.get("cSerial", "").upper(),
            )
            b = out.setdefault(
                key,
                {
                    "cProduct": m["cProduct"],
                    "cWarehouse": wh,
                    "cLocation": loc,
                    "cLot": m.get("cLot", ""),
                    "cSerial": m.get("cSerial", ""),
                    "qty": 0.0,
                    "reserved": 0.0,
                    "dExpiry": "",
                },
            )
            b["qty"] = round(b["qty"] + dq, 6)
            b["reserved"] = round(b["reserved"] + dr, 6)
            if m.get("dExpiry") and dq > 0:
                b["dExpiry"] = m["dExpiry"]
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
            conds = [func.lower(c["cProduct"]) == text(product).lower()]
            if lot is not None:
                conds.append(func.lower(c["cLot"]) == text(lot).lower())
            if serial is not None:
                conds.append(func.lower(c["cSerial"]) == text(serial).lower())
            return conds

        return self.repo.all(where=where)

    def of_products(self, products: Iterable[str]) -> list[Row]:
        codes = sorted({text(p).lower() for p in products if text(p)})
        if not codes:
            return []
        return self.repo.all(where=lambda c: [func.lower(c["cProduct"]).in_(codes)])

    def of_document(self, doc_type: str, doc_no: str) -> list[Row]:
        return self.repo.all(where=lambda c: [c["cDocType"] == doc_type, c["cDocNo"] == text(doc_no)])

    def with_lots(self, product: str | None = None) -> list[Row]:
        def where(c: Any) -> list[Any]:
            conds = [c["cLot"] != ""]
            if product is not None:
                conds.append(func.lower(c["cProduct"]) == text(product).lower())
            return conds

        return self.repo.all(where=where)

    def used(self, product: str = "", warehouse: str = "", location: str | None = None) -> bool:
        def where(c: Any) -> list[Any]:
            conds = []
            if product:
                conds.append(func.lower(c["cProduct"]) == product.lower())
            if warehouse:
                wh = warehouse.lower()
                here = [func.lower(c["cWarehouse"]) == wh]
                there = [func.lower(c["cWhTo"]) == wh]
                if location is not None:
                    here.append(func.lower(c["cLocation"]) == location.lower())
                    there.append(func.lower(c["cLocTo"]) == location.lower())
                conds.append(or_(and_(*here), and_(*there)))
            return conds

        return self.repo.exists(where)

    def rebuild(self) -> None:
        balances_table.rebuild(self.repo.all(), effects)
        self.forget()

    @staticmethod
    def clear_balances() -> None:
        balances_table.clear()


def with_staged(balances: Balances, staged: Iterable[Row]) -> Balances:
    """The balances plus the effects of movements not posted yet (a copy)."""
    staged = list(staged)
    return replay(staged, copy.deepcopy(balances)) if staged else balances
