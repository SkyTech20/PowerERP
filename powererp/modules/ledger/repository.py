"""Is a GL account, a cost center or a project still used? (read only, for the delete of one of them)

The document lines (POs, receptions, supplier invoices, sales invoices and credit notes) and the products name GL
accounts, cost centers and projects by their code; these EXISTS queries answer for the references registry
(CONTRIBUTING.md: a delete is refused while a checker says the record is used). They only read.
"""

from __future__ import annotations

from sqlalchemy import Table, func, or_, select

from powererp import database
from powererp.core.tenant import company_id
from powererp.models import purchasing as pm
from powererp.models.master import SPECS
from powererp.store import store

PRODUCT_GL_FIELDS = ("cGLSales", "cGLPurchase", "cGLInventory", "cGLCOGS")


def _line_exists(lines: Table, parent: Table, *where) -> bool:
    q = (
        select(lines.c.id)
        .join(parent, parent.c.id == lines.c.parent_id)
        .where(parent.c.company_id == company_id(), *where)
        .limit(1)
    )
    return database.current().execute(q).first() is not None


def _document_lines() -> list[tuple[Table, Table, dict[str, str]]]:
    """(lines, parent, {field: column}) of each document with the accounting on its lines (decision 0026)."""
    purchase = {"cGL": "gl_account", "cCC1": "cc1", "cCC2": "cc2", "cProject": "project"}
    sales = SPECS["sales_invoices"]
    return [
        (pm.purchase_order_lines, pm.purchase_orders, purchase),
        (pm.reception_lines, pm.receptions, purchase),
        (pm.ap_invoice_lines, pm.ap_invoices, purchase),
        (sales.child_tables["lines"], sales.table, {"cGL": "gl", "cCC1": "cc1", "cCC2": "cc2", "cProject": "project"}),
    ]


def _used_on_lines(field: str, value: str) -> bool:
    return any(
        _line_exists(lines, parent, func.lower(lines.c[cols[field]]) == value)
        for lines, parent, cols in _document_lines()
    )


def gl_account_used(code: str) -> bool:
    """A document line or a product names this GL account."""
    c = code.strip().lower()
    if not c:
        return False
    if _used_on_lines("cGL", c):
        return True
    products = store("products")
    fields = [f for f in PRODUCT_GL_FIELDS if f in products.cols]
    return bool(fields) and bool(products.exists(lambda cols: [or_(*[func.lower(cols[f]) == c for f in fields])]))


def cost_center_used(cc1: str, cc2: str = "") -> bool:
    """A document line or a product (cCostCenter "CC1" or "CC1-CC2") names this department (any of its
    sub-departments counts) or this sub-department."""
    a, b = cc1.strip().lower(), cc2.strip().lower()
    if not a:
        return False
    if store("products").exists(lambda cols: [_product_center(cols["cCostCenter"], a, b)]):
        return True
    for lines, parent, cols in _document_lines():
        where = [func.lower(lines.c[cols["cCC1"]]) == a]
        if b:
            where.append(func.lower(lines.c[cols["cCC2"]]) == b)
        if _line_exists(lines, parent, *where):
            return True
    return False


def _product_center(col, a: str, b: str):
    """The product's cost center ("CC1" or "CC1-CC2", any case and spaces) is department `a` (or one of its
    sub-departments), or sub-department `b` of it."""
    value = func.lower(func.replace(col, " ", ""))
    if b:
        return value == f"{a}-{b}"
    return or_(value == a, value.startswith(f"{a}-", autoescape=True))


def project_used(code: str) -> bool:
    """A document line or a product names this project."""
    c = code.strip().lower()
    if not c:
        return False
    if _used_on_lines("cProject", c):
        return True
    return bool(store("products").exists(lambda cols: [func.lower(cols["cProject"]) == c]))
