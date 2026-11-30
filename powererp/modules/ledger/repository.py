"""Is a GL account or a cost center still used? (read only, for the delete of an account / a cost center)

The purchase lines (receptions, supplier invoices) and the products name GL accounts and cost centers by their code;
these EXISTS queries answer for the references registry (CONTRIBUTING.md: a delete is refused while a checker says
the record is used). They only read.
"""

from __future__ import annotations

from sqlalchemy import Table, func, or_, select

from powererp import database
from powererp.models import purchasing as pm
from powererp.store import company_id, store

PRODUCT_GL_FIELDS = ("cGLSales", "cGLPurchase", "cGLInventory", "cGLCOGS")


def _line_exists(lines: Table, parent: Table, *where) -> bool:
    q = (
        select(lines.c.id)
        .join(parent, parent.c.id == lines.c.parent_id)
        .where(parent.c.company_id == company_id(), *where)
        .limit(1)
    )
    return database.current().execute(q).first() is not None


def _purchase_lines() -> list[tuple[Table, Table]]:
    return [(pm.reception_lines, pm.receptions), (pm.ap_invoice_lines, pm.ap_invoices)]


def gl_account_used(code: str) -> bool:
    """A reception line, a supplier invoice line or a product names this GL account."""
    c = code.strip().lower()
    if not c:
        return False
    if any(_line_exists(lines, parent, func.lower(lines.c.gl_account) == c) for lines, parent in _purchase_lines()):
        return True
    products = store("products")
    fields = [f for f in PRODUCT_GL_FIELDS if f in products.cols]
    return bool(fields) and bool(products.exists(lambda cols: [or_(*[func.lower(cols[f]) == c for f in fields])]))


def cost_center_used(cc1: str, cc2: str = "") -> bool:
    """A purchase line names this department (any of its sub-departments counts) or this sub-department."""
    a, b = cc1.strip().lower(), cc2.strip().lower()
    if not a:
        return False
    for lines, parent in _purchase_lines():
        where = [func.lower(lines.c.cc1) == a]
        if b:
            where.append(func.lower(lines.c.cc2) == b)
        if _line_exists(lines, parent, *where):
            return True
    return False
