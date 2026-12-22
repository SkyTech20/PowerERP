"""The stock movements the indicators read, filtered by the database (read only).

The indicators need the movements of the period that took stock out or brought it back (OUT, and the ADJ of the
credit notes) and the last day each product went out; reading the whole ledger for that grew with every movement.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import func, select

from powererp import database
from powererp.core.tenant import company_id
from powererp.store import store

Row = dict[str, Any]


def movements_between(start: str, end: str) -> list[Row]:
    """The OUT and ADJ movements dated from `start` to `end` (ISO dates, included), without their lines."""
    return store("stock_movements").all(
        lines=False,
        where=lambda c: [
            c["dDate"] >= date.fromisoformat(start),
            c["dDate"] <= date.fromisoformat(end),
            c["cType"].in_(("OUT", "ADJ")),
        ],
    )


def last_out() -> dict[str, str]:
    """{PRODUCT: the last day it went out (ISO date)}, of every OUT movement."""
    movements = store("stock_movements")
    product, day = movements.cols["cProduct"], movements.cols["dDate"]
    q = (
        select(func.upper(product), func.max(day))
        .where(movements.t.c.company_id == company_id(), movements.cols["cType"] == "OUT")
        .group_by(func.upper(product))
    )
    return {str(code): d.isoformat() if d else "" for code, d in database.current().execute(q)}
