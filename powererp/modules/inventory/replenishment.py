"""Replenishment: what to order (reorder point, min / max, order quantity) and the purchase orders that follow.

The list reads the products, the parameters, the quantities on order and the stock once each (no query per row).
The taxes of a PO it creates follow the rule of every purchase (purchasing/taxes.py, decision 0023, the service
"purchase_taxes"): the lines grouped by the purchase tax group of their product, each group taxed on its total (not
line by line), the lines without a group by the supplier's TPS / TVQ numbers, and a supplier without a number charges
no such tax.

A supplier's price is in the currency of its line on the product (cCurrency), the last and average costs in the company's:
a PO has one currency, so one supplier gets one PO per currency (decision 0047).
"""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

from powererp.core.errors import AppError
from powererp.core.values import number, quantity, round_half_up, text, to_decimal, today, unit_cost

Row = dict[str, Any]
FIRST_PO = 500501


def preferred_supplier(prod: Row) -> Row | None:
    lines = prod.get("lines") or []
    return next((ln for ln in lines if ln.get("lPreferred")), lines[0] if lines else None)


class ReplenishmentService:
    def __init__(
        self,
        stock: Any,
        params_repo: Any,
        suppliers: Any,
        purchase_orders: Any,
        purchase_taxes: Any,
        username: Callable[[], str],
        unit_factor: Callable[..., float | None] | None = None,
    ) -> None:
        self.stock = stock  # StockService
        self.params_repo = params_repo
        self.suppliers = suppliers
        self.pos = purchase_orders
        self.taxes = purchase_taxes  # PurchaseTaxes (purchasing): the TPS / TVQ of a purchase
        self.username = username
        self.unit_factor = unit_factor  # the unit converter: stock units in one purchase unit (1 CS = 25 UN)

    def _company_currency(self) -> str:
        currency = getattr(self.pos, "company_currency", None)
        return (text(currency()).upper() if currency else "") or "CAD"

    def rows(self) -> list[Row]:
        """Available + on order at or below the trigger (reorder point, else minimum) -> suggested quantity up to the
        maximum (or the order quantity), rounded to the supplier minimum and to purchase units."""
        rows = []
        supplier_names = {s["cCode"]: s["cName"] for s in self.suppliers.list()}
        params = self.params_repo.all()
        products = {p["cCode"].upper(): p for p in self.stock.products_repo.all()}
        on_order = self.pos.quantities_on_order()  # every product at once
        company = self._company_currency()
        params_per_product: dict[str, list[Row]] = {}
        for x in params:
            params_per_product.setdefault(text(x["cProduct"]).upper(), []).append(x)
        for par in params:
            if not par.get("lActive", True):
                continue
            prod = products.get(text(par["cProduct"]).upper())
            if not prod or prod.get("cStatus") != "active" or not prod.get("lPurchasable", True):
                continue
            qty, res = self.stock.product_totals(prod["cCode"], par["cWarehouse"])
            avail = qty - res
            # Open POs are not by warehouse: they count for the product's default warehouse (or its only one)
            params_of_prod = params_per_product.get(prod["cCode"].upper(), [])
            home = prod.get("cDefaultWarehouse") or (
                params_of_prod[0]["cWarehouse"] if len(params_of_prod) == 1 else ""
            )
            ordered = on_order.get(prod["cCode"].upper(), 0.0) if home.upper() == par["cWarehouse"].upper() else 0.0
            projected = avail + ordered
            rop, mn, mx, oq = (
                number(par.get(f)) if text(par.get(f)) else None
                for f in ("dReorderPoint", "dMinQty", "dMaxQty", "dOrderQty")
            )
            trigger = rop if rop is not None else mn
            if trigger is None or projected > trigger + 1e-9:
                continue
            if mx is not None and mx > projected:
                need = mx - projected
            elif oq:
                need = oq
            else:
                need = max((mn or 0) - projected, trigger - projected, 0) or 1
            if oq and need < oq:
                need = oq
            sup = preferred_supplier(prod)
            moq = number((sup or {}).get("dMinOrderQty"))
            if moq and need < moq:
                need = moq
            factor = self.purchase_factor(prod)
            purchase_qty = math.ceil(need / factor - 1e-9)
            # Price per purchase unit (e.g. a case): the supplier's, else the last / average cost x the factor
            price = (
                number((sup or {}).get("dPurchasePrice"))
                or (number(prod.get("dLastCost")) or number(prod.get("dAvgCost"))) * factor
            )
            rows.append(
                {
                    "cProduct": prod["cCode"],
                    "cDescFR": prod.get("cDescFR", ""),
                    "cDescEN": prod.get("cDescEN", ""),
                    "cWarehouse": par["cWarehouse"],
                    "dQtyAvailable": quantity(avail),
                    "dQtyOnOrder": quantity(ordered),
                    "dReorderPoint": par.get("dReorderPoint", ""),
                    "dMinQty": par.get("dMinQty", ""),
                    "dMaxQty": par.get("dMaxQty", ""),
                    "dSuggestedQty": quantity(purchase_qty * factor),
                    "cStockUOM": prod.get("cStockUOM", ""),
                    "dPurchaseQty": quantity(purchase_qty),
                    "cPurchaseUOM": prod.get("cPurchaseUOM", ""),
                    "dPurchaseFactor": quantity(factor),
                    "cSupplierCode": (sup or {}).get("cSupplierCode", ""),
                    "cSupplierName": supplier_names.get((sup or {}).get("cSupplierCode"), ""),
                    "cSupplierItem": (sup or {}).get("cSupplierItem", ""),
                    "dUnitCost": unit_cost(price),
                    "cCurrency": self.price_currency(sup, company),
                    "iLeadTimeDays": (sup or {}).get("iLeadTimeDays") or par.get("iLeadTimeDays") or 0,
                }
            )
        rows.sort(key=lambda r: (r["cSupplierCode"] or "~", r["cProduct"]))
        return rows

    @staticmethod
    def price_currency(line: Row | None, company: str) -> str:
        """The currency of the price proposed: the supplier line's when it has a price, else the company's (the last /
        average cost)."""
        priced = bool(number((line or {}).get("dPurchasePrice")))
        return (text((line or {}).get("cCurrency")).upper() if priced else "") or company

    def purchase_factor(self, prod: Row, strict: bool = False) -> float:
        """Stock units in one purchase unit of the product, from the unit conversions (1 without a purchase unit).
        A purchase unit without a conversion (the product's save refuses it; a conversion deleted since): 1 for the
        suggestions (one product does not stop the screen), AppError("no_conversion") with strict=True (a PO)."""
        if self.unit_factor is None or not text(prod.get("cPurchaseUOM")):
            return 1.0
        factor = self.unit_factor(prod["cPurchaseUOM"], prod.get("cStockUOM", ""), prod)
        if factor:
            return float(factor)
        if strict:
            raise AppError(
                "no_conversion", "lines", detail=f"{prod['cCode']}: {prod['cPurchaseUOM']} -> {prod.get('cStockUOM')}"
            )
        return 1.0

    def create_pos(self, p: Row) -> list[Row]:
        """One PO per supplier and currency: {"lines": [{"cProduct", "dPurchaseQty", "cSupplierCode"?, "dUnitCost"?}]}.
        A price sent is in the currency the list shows for the product (the supplier line's).
        Quantities and prices come in purchase units; the PO lines are in stock units (like the receptions)."""
        lines = [ln for ln in (p.get("lines") or []) if isinstance(ln, dict) and number(ln.get("dPurchaseQty")) > 0]
        if not lines:
            raise AppError("required", "lines")
        company = self._company_currency()
        groups: dict[tuple[str, str], tuple[Row, list]] = {}
        for i, ln in enumerate(lines, 1):
            prod = self.stock.products_repo.get(text(ln.get("cProduct"))) if text(ln.get("cProduct")) else None
            if prod is None:
                raise AppError("unknown_ref", "lines", detail=f"line {i}: {ln.get('cProduct')}")
            sup_line = preferred_supplier(prod) or {}
            code = text(ln.get("cSupplierCode")) or sup_line.get("cSupplierCode", "")
            supplier = self.suppliers.find(code)
            if supplier is None:
                raise AppError("no_supplier", "lines", detail=f"line {i}: {prod['cCode']}")
            item = next((x for x in prod.get("lines", []) if x["cSupplierCode"] == supplier["cCode"]), sup_line)
            factor = self.purchase_factor(prod, strict=True)
            price = (
                number(ln.get("dUnitCost"))
                if text(ln.get("dUnitCost"))
                else (
                    number(item.get("dPurchasePrice"))
                    or (number(prod.get("dLastCost")) or number(prod.get("dAvgCost"))) * factor
                )
            )
            key = (supplier["cCode"], self.price_currency(item, company))
            groups.setdefault(key, (supplier, []))[1].append(
                (prod, number(ln["dPurchaseQty"]) * factor, price / factor, number(ln["dPurchaseQty"]))
            )
        on = today()
        created = []
        for (code, currency), (supplier, items) in groups.items():
            po_lines: list[Row] = []
            taxed: list[tuple[str, Any]] = []  # (purchase tax group of the product, "" = none; amount of the line)
            for n, (prod, qty, price, pqty) in enumerate(items, 1):
                desc = prod.get("cDescFR", "")
                if prod.get("cPurchaseUOM") and prod.get("cPurchaseUOM") != prod.get("cStockUOM"):
                    desc += f" ({quantity(pqty)} {prod['cPurchaseUOM']})"
                po_lines.append(
                    {
                        "cUnique": str(n),
                        "cProductcode": prod["cCode"],
                        "cProductDesc": desc,
                        "dQuantity": quantity(qty),
                        "dUnitCost": unit_cost(price),
                    }
                )
                line_total = round_half_up(to_decimal(quantity(qty)) * to_decimal(unit_cost(price)), 2)
                taxed.append((text(prod.get("cPurchaseTaxGroup")), line_total))
            gst, pst = self.taxes.of_amounts(supplier, taxed, 0, on)
            cpo = self.pos.next_number(FIRST_PO)
            view = self.pos.save(
                cpo,
                {
                    "cSupplierCode": code,
                    "cSupplierName": supplier.get("cName", ""),
                    "cBuyerCode": supplier.get("cCodeAch", ""),
                    "cBuyerName": supplier.get("cDescAch", ""),
                    "cApplicantCode": self.username(),
                    "cDevise": currency,
                    "dOrderDate": on,
                    "dCreationDate": on,
                    "dFreight": 0,
                    "dGST": str(gst),
                    "dPST": str(pst),
                    "lines": po_lines,
                    "lUnbilled": True,
                },
            )
            self.pos.update_header(cpo, {"cReference": "REAPPRO " + text(p.get("cWarehouse")), "cSource": "ERP"})
            created.append(
                {
                    "cPO": cpo,
                    "cSupplierCode": code,
                    "cSupplierName": supplier.get("cName", ""),
                    "lineCount": len(po_lines),
                    "cDevise": currency,
                    "dTotalAmount": view["dTotalAmount"],
                }
            )
        return created
