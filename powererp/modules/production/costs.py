"""The cost of a production order (docs/decisions/0049): what the quantity made has to carry, what is still in work in
progress, what no output could take. Pure functions on the order (a dict): nothing is read nor posted here.

    actual cost = the materials issued (net of returns) + the estimated operations for the quantity made
                = dReportedCost (carried by the outputs, the expensed shares of the co-products not stocked included)
                + dVariance (no output carries it) + work in progress (0 once the order is completed)

cost_due() is the cost the quantity made has to carry. For each material: what was issued, up to what the quantity made
needs (required x made / quantity of the order), the first issued first; a material issued above its requirement (real
consumption) is spread on the whole order. After every step of the shop floor dReportedCost + dVariance = cost_due().
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from powererp.core.values import amount, number, round_half_up, text, to_decimal, unit_cost

Row = dict[str, Any]
Rows = list[Row]
Key = tuple[str, ...]
ZERO = Decimal(0)
STEP = Decimal("0.0001")  # the precision of the stock: each issue of a backflush is rounded to it
DONE = ("completed", "closed")


def main_share(order: Row) -> Decimal:
    """The share of the cost of the order the main product carries: 1 - the cost shares of its co-products."""
    return 1 - sum((to_decimal(c.get("dCostPct")) for c in order.get("coproducts", [])), ZERO) / 100


def live_outputs(order: Row) -> Rows:
    """The outputs as they stand: without the reports that were reversed and the value adjustments (no quantity)."""
    rows = order.get("outputs", [])
    undone = {int(o["iReport"]) for o in rows if o.get("iReport") and number(o.get("dQty")) < 0}
    return [
        o
        for o in rows
        if int(o.get("iReport") or 0) not in undone and not (text(o.get("dQty")) and number(o["dQty"]) <= 0)
    ]


def reported_cost(order: Row) -> Decimal:
    """What the outputs carry (an order reported before 0037 kept only the values of its outputs)."""
    if text(order.get("dReportedCost")):
        return to_decimal(order["dReportedCost"])
    return sum((to_decimal(o["dValue"]) for o in order.get("outputs", [])), ZERO)


# ---------------------------------------------------------------- materials
def place(row: Row) -> Key:
    """Where a material was taken: a return goes back to the same warehouse, location, lot and serial number."""
    return tuple(text(row.get(f)).upper() for f in ("cWarehouse", "cLocation", "cLot", "cSerial"))


class _Layer:
    """A quantity issued and not returned, at its cost."""

    def __init__(self, row: Row):
        self.place, self.report = place(row), int(row.get("iReport") or 0)
        self.qty, self.value = to_decimal(row["dQty"]), to_decimal(row["dValue"])

    def take(self, qty: Decimal) -> Decimal:
        """Remove a quantity; its value."""
        value = self.value if qty >= self.qty else self.value * qty / self.qty
        self.qty -= min(qty, self.qty)
        self.value -= value
        return value


def _take_back(layers: list[_Layer], row_place: Key, report: int, qty: Decimal) -> Decimal:
    """Take a quantity back from the layers of its place, the last issued first (those of `report` before the
    others: a report reversed gives back what it took); its value."""
    mine = [x for x in reversed(layers) if x.place == row_place and x.qty > 0]
    value = ZERO
    for layer in sorted(mine, key=lambda x: x.report != report):
        if qty <= 0:
            break
        part = min(qty, layer.qty)
        value += layer.take(part)
        qty -= part
    return value


def _layers(order: Row, seq: int) -> tuple[list[_Layer], Decimal]:
    """The quantities of a material issued and not returned, oldest first, and the cents its returns left."""
    layers: list[_Layer] = []
    rest = ZERO
    for i in order.get("issues", []):
        if int(i.get("iSeq") or 0) != seq:
            continue
        if to_decimal(i["dQty"]) > 0:
            layers.append(_Layer(i))
        else:
            value = _take_back(layers, place(i), int(i.get("iReport") or 0), -to_decimal(i["dQty"]))
            rest += value + to_decimal(i["dValue"])  # a return's value is negative
    return [x for x in layers if x.qty > 0], rest


def return_value(order: Row, seq: int, row_place: Key, qty: Decimal, report: int = 0) -> Decimal:
    """The cost a quantity given back left the stock at (rounded to the cent)."""
    layers, _rest = _layers(order, seq)
    return round_half_up(_take_back(layers, row_place, report, qty), 2)


def _progress(order: Row) -> Decimal:
    qty = to_decimal(order.get("dQty"))
    return to_decimal(order.get("dQtyDone")) / qty if qty > 0 else ZERO


def net_issued(order: Row, seq: int) -> Decimal:
    rows = (i for i in order.get("issues", []) if int(i.get("iSeq") or 0) == seq)
    return sum((to_decimal(i["dQty"]) for i in rows), ZERO)


def returnable(order: Row, m: Row) -> Decimal:
    """What can be given back of a material: what was issued above the need of the quantity made."""
    need = round_half_up(to_decimal(m["dQtyRequired"]) * _progress(order), 4)
    return max(net_issued(order, int(m["iSeq"])) - need, ZERO)


def _material_due(order: Row, m: Row) -> Decimal:
    layers, rest = _layers(order, int(m["iSeq"]))
    if not layers:
        return rest
    issued = sum((x.qty for x in layers), ZERO)
    required, progress = to_decimal(m["dQtyRequired"]), min(_progress(order), Decimal(1))
    base = min(issued, required)
    need = required * progress
    share = progress if base <= 0 else Decimal(1) if need + STEP * len(layers) >= base else need / base
    left = issued * share
    value = rest * share
    for layer in layers:
        part = min(left, layer.qty)
        left -= part
        value += layer.take(part) if part > 0 else ZERO
    return value


def cost_due(order: Row) -> Decimal:
    """The cost the quantity made has to carry (see the module's docstring), to the cent. While nothing at all is
    consumed (no material issued, no operation in the estimate): the estimate for the quantity made."""
    progress = _progress(order)
    if progress <= 0:
        return ZERO
    operation = to_decimal(order.get("dEstOperationCost")) * progress
    if operation <= 0 and not any(net_issued(order, int(m["iSeq"])) > 0 for m in order.get("materials", [])):
        return round_half_up(to_decimal(order.get("dEstCost")) * progress, 2)
    return round_half_up(sum((_material_due(order, m) for m in order["materials"]), operation), 2)


# ---------------------------------------------------------------- figures of the order
def actuals(order: Row) -> Row:
    """The actual cost of an order so far: the materials issued (net of returns) and the estimated operation cost for
    the quantity made; the actual unit cost is the main product's share of it per unit made.

    dWip: the part still in work in progress. dVariance: the part no output carries (at completion the work in progress
    goes there: nothing disappears). dEstVariance: the actual cost against the estimated cost of the whole order (main
    product, co-products and by-products together) for the quantity made."""
    progress = _progress(order)
    material = sum((to_decimal(i["dValue"]) for i in order.get("issues", [])), ZERO)
    operation = round_half_up(to_decimal(order.get("dEstOperationCost")) * progress, 2)
    total = material + operation
    made = to_decimal(order.get("dQtyDone")) > 0
    rest = total - reported_cost(order)
    variance = rest if order.get("cStatus") in DONE else to_decimal(order.get("dVariance"))
    return {
        "dActMaterialCost": amount(material),
        "dActOperationCost": amount(operation),
        "dActCost": amount(total),
        "dActUnitCost": unit_cost(total * main_share(order) / to_decimal(order["dQtyDone"])) if made else "",
        "dVariance": amount(variance) if made or variance else "",
        "dEstVariance": amount(total - to_decimal(order.get("dEstCost")) * progress) if made and progress > 0 else "",
        "dWip": amount(rest - variance),
    }


def closed_figures(order: Row) -> Row:
    """The figures kept on a closed order. One closed before 0049 kept actual - estimated in dVariance: it is shown as
    dEstVariance, and dVariance is what its outputs did not take (nothing is written)."""
    out: Row = {"dWip": "0.00"}
    if not text(order.get("dEstVariance")) and text(order.get("dActCost")):
        out["dEstVariance"] = text(order.get("dVariance"))
        out["dVariance"] = amount(to_decimal(order["dActCost"]) - reported_cost(order))
    return out
