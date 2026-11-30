"""The TPS / TVQ of a purchase (a PO, a reception, a PO of the replenishment or of a SkyAI requisition): one rule
(docs/decisions/0023).

- The lines are grouped by the purchase tax group of their product (cPurchaseTaxGroup) and each group is calculated
  by the TaxCalculator on the total of its lines, rounded half up once per tax (decisions 0004 and 0013, lenient):
  the taxes of kind gst / hst are the TPS (dGST, TPS), the others the TVQ (dPST, TVQ).
- A line without a product, a product without a purchase tax group (or with a group that no longer exists) and the
  freight are taxed by the supplier's numbers: 5 % TPS when it has a TPS number, 9.975 % TVQ when it has a TVQ
  number, on their total, rounded half up once.
- A supplier without a TPS number charges no TPS, without a TVQ number no TVQ, whatever the group of the product.
  (A compound group keeps its TVQ calculated on the amount + the TPS, even when that TPS is not charged.)
- A tax of a group without a rate at the date is not charged and is named in `warnings` (lenient, decision 0013):
  the forms show it under the totals.

The PowerERP web services keep the taxes they send (a PO saved with taxes given is never recalculated here).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from decimal import Decimal
from typing import Any

from powererp.core.values import round_half_up, text, to_decimal

Row = dict[str, Any]
GST_RATE, QST_RATE = Decimal("0.05"), Decimal("0.09975")  # the supplier's TPS / TVQ numbers
FEDERAL_KINDS = ("gst", "hst")  # these taxes are the TPS of a purchase; the others are its TVQ
Taxes = tuple[Decimal, Decimal]  # (TPS, TVQ)


def registered(supplier: Row | None) -> tuple[bool, bool]:
    """Does the supplier charge TPS / TVQ: it has a TPS number / a TVQ number."""
    s = supplier or {}
    return bool(text(s.get("cNoTPS"))), bool(text(s.get("cNoTVQ")))


def supplier_taxes(supplier: Row | None, base: Any) -> Taxes:
    """TPS / TVQ of an amount taxed by the supplier's numbers (5 % / 9.975 %), rounded half up once."""
    tps, tvq = registered(supplier)
    amount = to_decimal(base)
    return (
        round_half_up(amount * GST_RATE, 2) if tps else Decimal(0),
        round_half_up(amount * QST_RATE, 2) if tvq else Decimal(0),
    )


def purchase_taxes(
    calculator: Any,
    supplier: Row | None,
    amounts: Iterable[tuple[str, Any]],
    freight: Any = 0,
    on: str | None = None,
    warnings: list[str] | None = None,
) -> Taxes:
    """TPS / TVQ of a purchase: `amounts` are (purchase tax group of the line's product, "" when none; amount of the
    line). `calculator` is the TaxCalculator (None: every line by the supplier's numbers). The taxes without a rate
    at the date are added to `warnings` when it is given ("GROUP: CODE date")."""
    by_group: dict[str, Decimal] = {}
    for group, amount in amounts:
        key = text(group).upper()
        by_group[key] = by_group.get(key, Decimal(0)) + to_decimal(amount)
    tps_ok, tvq_ok = registered(supplier)
    by_supplier = to_decimal(freight)
    gst = pst = Decimal(0)
    for group, base in by_group.items():
        res = calculator.calc(group, base, on) if group and calculator is not None else None
        if res is None:  # no group, or a group that no longer exists: the supplier's numbers
            by_supplier += base
            continue
        if warnings is not None:
            warnings.extend(w for w in res.get("warnings", []) if w not in warnings)
        for tax in res["taxes"]:
            if tax.get("cKind") in FEDERAL_KINDS:
                gst += to_decimal(tax["dTax"]) if tps_ok else Decimal(0)
            else:
                pst += to_decimal(tax["dTax"]) if tvq_ok else Decimal(0)
    g, p = supplier_taxes(supplier, by_supplier)
    return gst + g, pst + p


class PurchaseTaxes:
    """purchase_taxes() with the records it needs, given by the module and read when called (the products are
    registered after Purchasing): the TaxCalculator, a supplier by code, and the purchase tax groups of products
    (CODE in upper case -> group, read at once for all the lines)."""

    def __init__(
        self,
        calculator: Callable[[], Any],
        supplier: Callable[[str], Row | None],
        groups: Callable[[Iterable[str]], dict[str, str]],
    ) -> None:
        self.calculator = calculator
        self.supplier = supplier
        self.groups = groups

    def of_amounts(
        self,
        supplier: Row | None,
        amounts: Iterable[tuple[str, Any]],
        freight: Any = 0,
        on: str | None = None,
        warnings: list[str] | None = None,
    ) -> Taxes:
        """(purchase tax group, amount) of each line already known (the replenishment reads the products itself)."""
        return purchase_taxes(self.calculator(), supplier, amounts, freight, on, warnings)

    def of_lines(
        self,
        supplier_code: str,
        lines: Iterable[tuple[str, Any]],
        freight: Any = 0,
        on: str | None = None,
        warnings: list[str] | None = None,
    ) -> Taxes:
        """(product code, amount) of each line of a PO or a reception, for the supplier `supplier_code`. A line
        without a product, or an unknown product, has no group."""
        lines = list(lines)
        groups = self.groups([text(p) for p, _a in lines if text(p)])
        code = text(supplier_code)
        supplier = self.supplier(code) if code else None
        amounts = [(groups.get(text(p).upper(), ""), amount) for p, amount in lines]
        return self.of_amounts(supplier, amounts, freight, on, warnings)
