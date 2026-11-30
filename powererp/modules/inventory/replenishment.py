"""Replenishment: what to order (reorder point, min / max, order quantity) and the purchase orders that follow.

The list reads the products, the parameters, the quantities on order and the stock once each (no query per row).
The taxes of a PO it creates are computed on the total of the lines that are taxed alike (the same purchase tax
group, or the supplier's TPS / TVQ numbers), like the PO screen does on its subtotal: not line by line.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from decimal import Decimal
from typing import Any

from powererp.core.errors import AppError
from powererp.core.values import number, quantity, round_half_up, text, to_decimal, today, unit_cost

Row = dict[str, Any]
FIRST_PO = 500501
GST_RATE, QST_RATE = 0.05, 0.09975  # when the product has no purchase tax group: the supplier's TPS / TVQ numbers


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
        tax_calculator: Any,
        username: Callable[[], str],
        unit_factor: Callable[..., float | None] | None = None,
    ) -> None:
        self.stock = stock  # StockService
        self.params_repo = params_repo
        self.suppliers = suppliers
        self.pos = purchase_orders
        self.taxes = tax_calculator
        self.username = username
        self.unit_factor = unit_factor  # the unit converter: stock units in one purchase unit (1 CS = 25 UN)

    def rows(self) -> list[Row]:
        """Available + on order at or below the trigger (reorder point, else minimum) -> suggested quantity up to the
        maximum (or the order quantity), rounded to the supplier minimum and to purchase units."""
        rows = []
        supplier_names = {s["cCode"]: s["cName"] for s in self.suppliers.list()}
        params = self.params_repo.all()
        products = {p["cCode"].upper(): p for p in self.stock.products_repo.all()}
        on_order = self.pos.quantities_on_order()  # every product at once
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
                    "iLeadTimeDays": (sup or {}).get("iLeadTimeDays") or par.get("iLeadTimeDays") or 0,
                }
            )
        rows.sort(key=lambda r: (r["cSupplierCode"] or "~", r["cProduct"]))
        return rows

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

    def po_taxes(self, group: str, supplier: Row, amount_: Any, on: str) -> tuple[Decimal, Decimal]:
        """TPS / TVQ of an amount (the lines of a PO taxed alike): the purchase tax group, else the supplier's TPS /
        TVQ numbers (5 % / 9.975 %), rounded half up once on that amount."""
        base = to_decimal(amount_)
        res = self.taxes.calc(group, base, on) if group and self.taxes is not None else None
        if res is None:
            return (
                round_half_up(base * to_decimal(GST_RATE), 2) if supplier.get("cNoTPS") else Decimal(0),
                round_half_up(base * to_decimal(QST_RATE), 2) if supplier.get("cNoTVQ") else Decimal(0),
            )
        gst = sum((to_decimal(t["dTax"]) for t in res["taxes"] if t["cKind"] in ("gst", "hst")), Decimal(0))
        pst = sum((to_decimal(t["dTax"]) for t in res["taxes"] if t["cKind"] not in ("gst", "hst")), Decimal(0))
        return gst, pst

    def create_pos(self, p: Row) -> list[Row]:
        """One PO per supplier: {"lines": [{"cProduct", "dPurchaseQty", "cSupplierCode"?, "dUnitCost"?}]}.
        Quantities and prices come in purchase units; the PO lines are in stock units (like the receptions)."""
        lines = [ln for ln in (p.get("lines") or []) if isinstance(ln, dict) and number(ln.get("dPurchaseQty")) > 0]
        if not lines:
            raise AppError("required", "lines")
        groups: dict[str, tuple[Row, list]] = {}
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
            groups.setdefault(supplier["cCode"], (supplier, []))[1].append(
                (prod, number(ln["dPurchaseQty"]) * factor, price / factor, number(ln["dPurchaseQty"]))
            )
        on = today()
        created = []
        for code, (supplier, items) in groups.items():
            po_lines: list[Row] = []
            taxed: dict[str, Decimal] = {}  # purchase tax group ("" = the supplier's numbers) -> amount of its lines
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
                group = text(prod.get("cPurchaseTaxGroup"))
                taxed[group] = taxed.get(group, Decimal(0)) + line_total
            gst = pst = Decimal(0)
            for group, total in taxed.items():
                g, s_ = self.po_taxes(group, supplier, total, on)
                gst, pst = gst + g, pst + s_
            cpo = self.pos.next_number(FIRST_PO)
            view = self.pos.save(
                cpo,
                {
                    "cSupplierCode": code,
                    "cSupplierName": supplier.get("cName", ""),
                    "cBuyerCode": supplier.get("cCodeAch", ""),
                    "cBuyerName": supplier.get("cDescAch", ""),
                    "cApplicantCode": self.username(),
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
                    "dTotalAmount": view["dTotalAmount"],
                }
            )
        return created
