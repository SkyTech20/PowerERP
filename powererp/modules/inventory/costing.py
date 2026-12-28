"""How stock is valued (Strategy): the unit cost of a product and what a receipt does to it.

Every product keeps a moving average cost (dAvgCost), updated by each receipt (and by a supplier invoice posted at
another price than its reception: revalue, decision 0025), and the cost of its last purchase (dLastCost). Its cost method (cCostMethod) chooses which cost values the stock:
    avg   the moving average
    std   the standard cost (dStdCost) when there is one, else the moving average
A new method (e.g. FIFO) is a new class registered in COSTING, without touching the stock service.

Precision (docs/decisions/0048): the average is kept with COST_PLACES decimals and shown with 4 (values.unit_cost):
100,000 units at an average rounded to 4 decimals would be worth several dollars more or less than what was paid.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from typing import Any

from powererp.core.values import round_half_up, text, to_decimal, unit_cost

Row = dict[str, Any]
COST_PLACES = 10
ZERO = Decimal(0)


def exact_cost(value: Any) -> str:
    """An average cost as it is stored: COST_PLACES decimals, the trailing zeros removed down to 2 ("10.50")."""
    whole, _dot, places = f"{round_half_up(value, COST_PLACES):.{COST_PLACES}f}".partition(".")
    return f"{whole}.{places.rstrip('0').ljust(2, '0')}"


def stock_value(qty: Any, cost: Any) -> Decimal:
    """The value of a quantity at a unit cost, 2 decimals half up. Rounded to 5 decimals first: 2.5 / 7 kept with 10
    decimals and multiplied by 7 is 2.4999999999, and the cent must not depend on that."""
    return round_half_up(round_half_up(to_decimal(qty) * to_decimal(cost), 5), 2)


def split_value(quantities: Sequence[Any], cost: Any) -> list[Decimal]:
    """The value of each part of a stock (its warehouses): they add up to the value of the whole quantity, the cents
    of the roundings are in the largest part."""
    parts = [to_decimal(q) for q in quantities]
    values = [stock_value(q, cost) for q in parts]
    if values:
        largest = max(range(len(parts)), key=lambda i: abs(parts[i]))
        values[largest] += stock_value(sum(parts, ZERO), cost) - sum(values, ZERO)
    return values


class Costing:
    def unit_value(self, product: Row) -> Decimal:
        """The unit cost that values the stock, with all its decimals."""
        return to_decimal(product.get("dAvgCost"))

    def unit_cost(self, product: Row) -> float:
        return float(self.unit_value(product))

    def by_average(self, product: Row) -> bool:
        """Is the stock of this product valued at its moving average?"""
        return True

    def receipt_cost(self, product: Row, movement: Row) -> Decimal:
        """Cost of a receipt: the one given, else the average, last or standard cost of the product."""
        if text(movement.get("dUnitCost")):
            return to_decimal(movement["dUnitCost"])
        known = (to_decimal(product.get(f)) for f in ("dAvgCost", "dLastCost", "dStdCost"))
        return next((c for c in known if c > 0), ZERO)

    def receive(self, product: Row, qty_before: Decimal, qty: Decimal, cost: Decimal, is_purchase: bool) -> None:
        """Moving average after `qty` received at `cost` when `qty_before` was in stock (updates the product)."""
        new_qty = qty_before + qty
        average = to_decimal(product.get("dAvgCost"))
        new_avg = cost if qty_before <= 0 or new_qty <= 0 else (qty_before * average + qty * cost) / new_qty
        product["dAvgCost"] = exact_cost(new_avg)
        if is_purchase:
            product["dLastCost"] = unit_cost(cost)

    @staticmethod
    def average_after(avg: Any, on_hand: Decimal, value: Decimal) -> Decimal:
        """(on_hand x avg + value) / on_hand, never below 0; the average as it was with nothing on hand (or below)."""
        average = to_decimal(avg)
        return average if on_hand <= 0 else max(ZERO, (on_hand * average + value) / on_hand)

    @staticmethod
    def revalue(avg: Any, on_hand: Decimal, value: Decimal) -> str:
        """The average cost after `value` is added to the stock value of `on_hand` units without a quantity (a VAL
        movement), as it is shown: average_after() with 4 decimals half up; nothing on hand (or below): unchanged (the
        text given). StockService.revalue stores it with all its decimals. Never below 0 (the caller keeps what the
        stock cannot absorb as variance)."""
        if on_hand <= 0:
            return text(avg)
        return unit_cost(Costing.average_after(avg, on_hand, value))


class AverageCosting(Costing):
    pass


class StandardCosting(Costing):
    @staticmethod
    def _standard(product: Row) -> bool:
        return bool(text(product.get("dStdCost")))

    def unit_value(self, product: Row) -> Decimal:
        return to_decimal(product["dStdCost"]) if self._standard(product) else super().unit_value(product)

    def by_average(self, product: Row) -> bool:
        return not self._standard(product)

    def receipt_cost(self, product: Row, movement: Row) -> Decimal:
        """Without a cost given nothing was paid (a count, an adjustment): the standard cost, no variance."""
        if self._standard(product) and not text(movement.get("dUnitCost")):
            return self.unit_value(product)
        return super().receipt_cost(product, movement)


COSTING: dict[str, Costing] = {"avg": AverageCosting(), "std": StandardCosting()}


def costing_of(product: Row) -> Costing:
    return COSTING.get(product.get("cCostMethod") or "avg", COSTING["avg"])
