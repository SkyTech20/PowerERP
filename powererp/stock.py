"""Stock balances: read, update with each movement, load from the ledger.

The key of a balance ignores case: the unique index uq_stock_balances_key is on the generated <col>_ci columns
(lower(<col>), docs/decisions/0038 §2, row-level security), so the upsert names them as its conflict target.

Concurrency: lock_product() takes a transaction-level advisory lock on the product before a movement is checked
against the stock, so two requests moving the same product run one after the other and the second sees the
stock left by the first (no negative stock from two simultaneous issues). The lock is released at commit.

Expiry (docs/decisions/0048): a lot has one expiry date, the earliest given while it is in stock. An entry never makes
it later, and an entry with an earlier date applies to every balance of the lot that holds stock. The stock kept
without a lot takes the date of its last entry.
"""

from collections.abc import Iterable, Mapping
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
              expiry = CASE WHEN stock_balances.lot <> '' AND stock_balances.qty > 0
                            THEN LEAST(EXCLUDED.expiry, stock_balances.expiry)
                            ELSE COALESCE(EXCLUDED.expiry, stock_balances.expiry) END
"""
)
# the other places of the lot (LEAST ignores a NULL: a lot without a date gets it)
_LOT_EXPIRY = text(
    """
UPDATE stock_balances SET expiry = :expiry
WHERE company_id = :cid AND product_ci = lower(:product) AND lot_ci = lower(:lot) AND qty > 0
  AND (expiry IS NULL OR expiry > :expiry)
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
        expiry = _expiry(m.get("dExpiry")) if dq > 0 else None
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
                "expiry": expiry,
            },
        )
        if expiry and m.get("cLot"):
            s.execute(_LOT_EXPIRY, {"cid": cid, "product": m["cProduct"], "lot": m["cLot"], "expiry": expiry})


def load(balances: Iterable[Mapping[str, Any]]) -> None:
    """Replace every balance of the company by these (the ledger replayed: after a reset or a load of older data)."""
    clear()
    cid = company_id()
    rows = [
        {
            "company_id": cid,
            "product": b["cProduct"],
            "warehouse": b["cWarehouse"],
            "location": b["cLocation"] or "",
            "lot": b["cLot"] or "",
            "serial": b["cSerial"] or "",
            "qty": b["qty"],
            "reserved": b["reserved"],
            "expiry": _expiry(b["dExpiry"]),
        }
        for b in balances
    ]
    s = database.current()
    for i in range(0, len(rows), 500):
        s.execute(insert(t).values(rows[i : i + 500]))


def clear() -> None:
    database.current().execute(delete(t).where(t.c.company_id == company_id()))


def count() -> int:
    return int(
        database.current().scalar(select(func.count()).select_from(t).where(t.c.company_id == company_id())) or 0
    )
