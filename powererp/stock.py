"""Stock balances: read, update with each movement, rebuild from the ledger.

The key of a balance ignores case: the unique index uq_stock_balances_key is on the generated <col>_ci columns
(lower(<col>), docs/decisions/0038 §2, row-level security), so the upsert names them as its conflict target.

Concurrency: lock_product() takes a transaction-level advisory lock on the product before a movement is checked
against the stock, so two requests moving the same product run one after the other and the second sees the
stock left by the first (no negative stock from two simultaneous issues). The lock is released at commit.
"""

from collections.abc import Callable, Iterable, Mapping
from datetime import date
from typing import Any

from sqlalchemy import delete, func, insert, select, text

from . import database
from .core.tenant import company_id
from .models.stock import stock_balances as t

_UPSERT = text(
    """
INSERT INTO stock_balances (company_id, product, warehouse, location, lot, serial, qty, reserved, expiry)
VALUES (:cid, :product, :warehouse, :location, :lot, :serial, :dq, :dr, :expiry)
ON CONFLICT (company_id, product_ci, warehouse_ci, location_ci, lot_ci, serial_ci)
DO UPDATE SET qty = stock_balances.qty + EXCLUDED.qty,
              reserved = stock_balances.reserved + EXCLUDED.reserved,
              expiry = COALESCE(EXCLUDED.expiry, stock_balances.expiry)
"""
)


def lock_product(code: Any) -> None:
    """Serialize the movements of one product until the end of the transaction."""
    database.current().execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"stock:{company_id()}:{str(code).upper()}"}
    )


def lock_products(codes: Iterable[Any]) -> None:
    """lock_product() of every code, once each, in one order (sorted, upper case) for every request: two documents
    with the same products in another order wait for each other instead of deadlocking."""
    for code in sorted({str(c).upper() for c in codes if str(c or "").strip()}):
        lock_product(code)


# The movement numbers come from a PostgreSQL sequence (migration 0035): nextval() takes no row lock, so a request
# waiting for the lock of a product no longer holds the numbering of every other movement (doc_sequences did).
# A number is never given twice; a transaction that rolls back leaves a gap, like every sequence.
MOVEMENT_SEQUENCE = "stock_movement_no_seq"


def next_movement_no() -> int:
    return int(database.current().scalar(text(f"SELECT nextval('{MOVEMENT_SEQUENCE}')")))


def set_next_movement_no(value: int) -> None:
    """The next number given (after a reset or a load of movements): max(iNo) + 1, but never lower than the next
    number the sequence would give. setval() is not undone by a rollback: lowering it in a request that fails later
    (the old movements come back) would give numbers already used until past them."""
    database.current().execute(
        text(
            f"SELECT setval('{MOVEMENT_SEQUENCE}', GREATEST(:v, "
            f"(SELECT CASE WHEN is_called THEN last_value + 1 ELSE last_value END FROM {MOVEMENT_SEQUENCE})), false)"
        ),
        {"v": max(1, int(value))},
    )


def read() -> dict[tuple[str, ...], dict[str, Any]]:
    """{(PRODUCT, WAREHOUSE, LOCATION, LOT, SERIAL): {"cProduct", ..., "qty", "reserved", "dExpiry"}}."""
    rows = database.current().execute(select(t).where(t.c.company_id == company_id()).order_by(t.c.id)).mappings()
    out: dict[tuple[str, ...], dict[str, Any]] = {}
    for r in rows:
        key = (
            r["product"].upper(),
            r["warehouse"].upper(),
            r["location"].upper(),
            r["lot"].upper(),
            r["serial"].upper(),
        )
        out[key] = {
            "cProduct": r["product"],
            "cWarehouse": r["warehouse"],
            "cLocation": r["location"],
            "cLot": r["lot"],
            "cSerial": r["serial"],
            "qty": round(float(r["qty"]), 6),
            "reserved": round(float(r["reserved"]), 6),
            "dExpiry": r["expiry"].isoformat() if r["expiry"] else "",
        }
    return out


def _expiry(v):
    v = str(v or "").strip()[:10]
    return date.fromisoformat(v) if v else None


def apply(m: Mapping[str, Any], effects: Iterable[tuple[str, str, float, float]]) -> None:
    """Add the effects [(warehouse, location, on-hand change, reserved change)] of movement m to the balances."""
    s = database.current()
    cid = company_id()
    for wh, loc, dq, dr in effects:
        s.execute(
            _UPSERT,
            {
                "cid": cid,
                "product": m["cProduct"],
                "warehouse": wh,
                "location": loc or "",
                "lot": m.get("cLot") or "",
                "serial": m.get("cSerial") or "",
                "dq": round(dq, 6),
                "dr": round(dr, 6),
                "expiry": _expiry(m.get("dExpiry")) if m.get("dExpiry") and dq > 0 else None,
            },
        )


def rebuild(
    movements: Iterable[dict[str, Any]],
    effects_of: Callable[[dict[str, Any]], Iterable[tuple[str, str, float, float]]],
) -> None:
    """Recalculate every balance from the movements (after a reset or a load of older data)."""
    clear()
    out: dict[tuple, dict] = {}
    for m in movements:
        for wh, loc, dq, dr in effects_of(m):
            key = (
                m["cProduct"].upper(),
                wh.upper(),
                (loc or "").upper(),
                (m.get("cLot") or "").upper(),
                (m.get("cSerial") or "").upper(),
            )
            b = out.setdefault(
                key,
                {
                    "product": m["cProduct"],
                    "warehouse": wh,
                    "location": loc or "",
                    "lot": m.get("cLot") or "",
                    "serial": m.get("cSerial") or "",
                    "qty": 0.0,
                    "reserved": 0.0,
                    "expiry": None,
                },
            )
            b["qty"] = round(b["qty"] + dq, 6)
            b["reserved"] = round(b["reserved"] + dr, 6)
            if m.get("dExpiry") and dq > 0:
                b["expiry"] = _expiry(m["dExpiry"])
    rows = [{"company_id": company_id(), **b} for b in out.values()]
    s = database.current()
    for i in range(0, len(rows), 500):
        s.execute(insert(t).values(rows[i : i + 500]))


def clear() -> None:
    database.current().execute(delete(t).where(t.c.company_id == company_id()))


def count() -> int:
    return int(
        database.current().scalar(select(func.count()).select_from(t).where(t.c.company_id == company_id())) or 0
    )
