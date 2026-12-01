"""How stock is valued (Strategy): the unit cost of a product and what a receipt does to it.

Every product keeps a moving average cost (dAvgCost), updated by each receipt (and by a supplier invoice posted at
another price than its reception: revalue, decision 0025), and the cost of its last purchase (dLastCost). Its cost method (cCostMethod) chooses which cost values the stock:
    avg   the moving average
    std   the standard cost (dStdCost) when there is one, else the moving average
A new method (e.g. FIFO) is a new class registered in COSTING, without touching the stock service.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from powererp.core.values import number, text, to_decimal, unit_cost

Row = dict[str, Any]


class Costing:
    def unit_cost(self, product: Row) -> float:
        return number(product.get("dAvgCost"))

    def receipt_cost(self, product: Row, movement: Row) -> float:
        """Cost of a receipt: the one given, else the average, last or standard cost of the product."""
        if text(movement.get("dUnitCost")):
            return number(movement["dUnitCost"])
        return number(product.get("dAvgCost")) or number(product.get("dLastCost")) or number(product.get("dStdCost"))

    def receive(self, product: Row, qty_before: float, qty: float, cost: float, is_purchase: bool) -> None:
        """Moving average after `qty` received at `cost` when `qty_before` was in stock (updates the product)."""
        avg = number(product.get("dAvgCost"))
        new_qty = qty_before + qty
        new_avg = cost if qty_before <= 0 or new_qty <= 0 else (qty_before * avg + qty * cost) / new_qty
        product["dAvgCost"] = unit_cost(new_avg)
        if is_purchase:
            product["dLastCost"] = unit_cost(cost)

    @staticmethod
    def revalue(avg: Any, on_hand: Decimal, value: Decimal) -> str:
        """The average cost after `value` is added to the stock value of `on_hand` units without a quantity (a VAL
        movement): (on_hand x avg + value) / on_hand, 4 decimals half up; nothing on hand (or below): unchanged (the
        text given). Never below 0 (the caller keeps what the stock cannot absorb as variance)."""
        if on_hand <= 0:
            return text(avg)
        return unit_cost(max(Decimal(0), (on_hand * to_decimal(avg) + value) / on_hand))


class AverageCosting(Costing):
    pass


class StandardCosting(Costing):
    def unit_cost(self, product: Row) -> float:
        if text(product.get("dStdCost")):
            return number(product["dStdCost"])
        return super().unit_cost(product)


COSTING: dict[str, Costing] = {"avg": AverageCosting(), "std": StandardCosting()}


def costing_of(product: Row) -> Costing:
    return COSTING.get(product.get("cCostMethod") or "avg", COSTING["avg"])
