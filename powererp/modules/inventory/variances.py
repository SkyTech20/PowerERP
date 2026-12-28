"""The variances of the stock value (docs/decisions/0048): what a change of the stock is worth in its movement and is
not worth in the stock, with the reason.

    standard_price   a receipt booked at another cost than the standard cost that values the stock
    negative_stock   a receipt into a negative stock: the units already issued went out at another cost
    standard_change  the standard cost was changed with stock on hand
    method_change    the cost method (average / standard) was changed with stock on hand

One row per movement (or per change of a product), written by the StockService and never changed. For each product:
    change of the stock value = sum of the movement values (dValue) + sum of the variances (amount)
with amount = stock_change - movement_value. The report also gives dVariance = -dAmount, the sign of the purchase price
variance (decision 0025): above 0, it cost more than what the stock shows. The two never count the same money: the
purchase price variance is the invoice against the reception, these are the reception against the stock.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Callable
from datetime import date
from decimal import Decimal
from typing import Any, Protocol

from sqlalchemy import delete, insert, select

from powererp import database
from powererp.core.errors import AppError
from powererp.core.spreadsheet import cell
from powererp.core.tenant import company_id
from powererp.core.values import amount, filter_day, quantity, text, unit_cost
from powererp.models.stock import VARIANCE_KINDS, stock_value_variances
from powererp.store import ci

Row = dict[str, Any]


class VarianceLog(Protocol):
    def add(self, row: Row) -> None: ...
    def rows(self, date_from: date | None, date_to: date | None, product: str, kind: str) -> list[Row]: ...


class MemoryVarianceLog:
    """A list (the demo data prepared at start-up, the unit tests)."""

    def __init__(self) -> None:
        self.items: list[Row] = []

    def add(self, row: Row) -> None:
        self.items.append(row)

    def rows(self, date_from: date | None, date_to: date | None, product: str, kind: str) -> list[Row]:
        return [
            r
            for r in self.items
            if (date_from is None or r["day"] >= date_from)
            and (date_to is None or r["day"] <= date_to)
            and (not product or r["product"].lower() == product.lower())
            and (not kind or r["kind"] == kind)
        ]


class DatabaseVarianceLog:
    """The table stock_value_variances."""

    def add(self, row: Row) -> None:
        database.current().execute(insert(stock_value_variances).values(company_id=company_id(), **row))

    def rows(self, date_from: date | None, date_to: date | None, product: str, kind: str) -> list[Row]:
        t = stock_value_variances
        q = select(t).where(t.c.company_id == company_id())
        if date_from:
            q = q.where(t.c.day >= date_from)
        if date_to:
            q = q.where(t.c.day <= date_to)
        if product:
            q = q.where(ci(t.c.product) == product.lower())
        if kind:
            q = q.where(t.c.kind == kind)
        return [dict(r) for r in database.current().execute(q.order_by(t.c.day, t.c.id)).mappings()]

    @staticmethod
    def clear() -> None:
        t = stock_value_variances
        database.current().execute(delete(t).where(t.c.company_id == company_id()))


class ValueVarianceReport:
    """GET /api/v1/inventory/value-variances and its export."""

    def __init__(self, log: VarianceLog, product: Callable[[str], Row | None]):
        self.log = log
        self.product = product

    def report(self, date_from: str = "", date_to: str = "", product: str = "", kind: str = "") -> Row:
        """The variances of a period (inclusive), a product and / or a kind, with their totals. 422 invalid_date/from,
        /to; 422 invalid_choice/kind."""
        start, end = filter_day(date_from, "from"), filter_day(date_to, "to")
        if kind and kind not in VARIANCE_KINDS:
            raise AppError("invalid_choice", "kind")
        rows = self.log.rows(
            date.fromisoformat(start) if start else None,
            date.fromisoformat(end) if end else None,
            text(product),
            kind,
        )
        products = {code: self.product(code) or {} for code in {r["product"] for r in rows}}

        def total(field: str) -> Decimal:
            return sum((r[field] for r in rows), Decimal(0))

        return {
            "items": [self._view(r, products[r["product"]]) for r in rows],
            "total": len(rows),
            "dTotalMovementValue": amount(total("movement_value")),
            "dTotalStockChange": amount(total("stock_change")),
            "dTotalAmount": amount(total("amount")),
            "dTotalVariance": amount(-total("amount")),
        }

    @staticmethod
    def _view(r: Row, prod: Row) -> Row:
        return {
            "dDate": r["day"].isoformat(),
            "cKind": r["kind"],
            "cProduct": r["product"],
            "cDescFR": prod.get("cDescFR", ""),
            "cDescEN": prod.get("cDescEN", ""),
            "cWarehouse": r["warehouse"],
            "cDocType": r["doc_type"],
            "cDocNo": r["doc_no"],
            "iMovement": r["movement_no"] if r["movement_no"] is not None else "",
            "cCostMethod": r["cost_method"],
            "dQty": quantity(r["qty"]),
            "dUnitCost": unit_cost(r["unit_cost"]),
            "dStockUnitCost": unit_cost(r["stock_unit_cost"]),
            "dMovementValue": amount(r["movement_value"]),
            "dStockChange": amount(r["stock_change"]),
            "dAmount": amount(r["amount"]),
            "dVariance": amount(-r["amount"]),
        }


KIND_TEXTS = {
    "standard_price": ("Standard cost", "Coût standard"),
    "negative_stock": ("Negative stock", "Stock négatif"),
    "standard_change": ("Standard cost changed", "Coût standard modifié"),
    "method_change": ("Cost method changed", "Méthode de coût modifiée"),
}
CSV_COLUMNS = (
    ("dDate", "Date", "Date"),
    ("cKind", "Reason", "Raison"),
    ("cProduct", "Product", "Produit"),
    ("cDesc", "Description", "Description"),
    ("cWarehouse", "Warehouse", "Entrepôt"),
    ("cDocType", "Document type", "Type de document"),
    ("cDocNo", "Document", "Document"),
    ("iMovement", "Movement", "Mouvement"),
    ("cCostMethod", "Costing method", "Méthode de coût"),
    ("dQty", "Quantity", "Quantité"),
    ("dUnitCost", "Unit cost booked", "Coût unitaire inscrit"),
    ("dStockUnitCost", "Unit cost of the stock", "Coût unitaire du stock"),
    ("dMovementValue", "Value of the movement", "Valeur du mouvement"),
    ("dStockChange", "Change of the stock value", "Changement de la valeur du stock"),
    ("dVariance", "Variance", "Écart"),
)


def report_csv(report: Row, lang: str = "en") -> str:
    """The report as CSV text (one header line in the language asked); a text a spreadsheet would run as a formula is
    written as text (core.spreadsheet.cell)."""
    fr = lang == "fr"
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\r\n")
    w.writerow([label_fr if fr else label_en for _f, label_en, label_fr in CSV_COLUMNS])
    for r in report["items"]:
        row = {
            **r,
            "cKind": KIND_TEXTS[r["cKind"]][fr],
            "cDesc": r["cDescFR"] if fr else r["cDescEN"] or r["cDescFR"],
        }
        w.writerow([row[f] if f[0] in "di" else cell(row[f]) for f, _en, _fr in CSV_COLUMNS])
    return out.getvalue()
