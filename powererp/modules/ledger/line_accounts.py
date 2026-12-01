"""The accounting of a document line taken from its product (docs/decisions/0026): pure functions, no database.

A line names a GL account (cGL), a cost center (cCC1 department, cCC2 sub-department) and a project (cProject).
When a product is on the line, the empty ones are filled from it:
  purchase (PO, reception, supplier invoice): cGL = the product's cGLInventory when it is stocked, else cGLPurchase;
  sales (sales invoice, credit note): cGL = the product's cGLSales;
  both: the cost center of the product (cCostCenter, "CC1-CC2" or "CC1") and its project (cProject).
A value already on the line is never replaced. The cost center is one value: cCC1 and cCC2 are filled together, and
only when both are empty (a department typed by hand never gets the sub-department of another one).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from typing import Any

from powererp.core.values import text

Row = dict[str, Any]
ACCOUNT_FIELDS = ("cGL", "cCC1", "cCC2", "cProject")
USES = ("purchase", "sales")


def split_cost_center(code: Any, exists: Callable[[str, str], bool] | None = None) -> tuple[str, str]:
    """("CC1", "CC2") of a cost center written "CC1-CC2" (the lookup "cc"), ("CC1", "") of "CC1". With `exists`
    (cc1, cc2) -> bool, the first split at a "-" that names an existing cost center wins (a code may hold a "-");
    else the first "-"."""
    value = text(code)
    if not value:
        return "", ""
    if exists is not None:
        for i, ch in enumerate(value):
            if ch == "-" and exists(value[:i].strip(), value[i + 1 :].strip()):
                return value[:i].strip(), value[i + 1 :].strip()
        if exists(value, ""):
            return value, ""
    cc1, _sep, cc2 = value.partition("-")
    return cc1.strip(), cc2.strip()


def product_defaults(
    product: Mapping[str, Any] | None, use: str, split: Callable[[Any], tuple[str, str]] | None = None
) -> Row:
    """The account fields a line of this product takes (`use`: purchase or sales); {} without a product."""
    if not product:
        return {}
    if use == "sales":
        gl = text(product.get("cGLSales"))
    else:
        gl = text(product.get("cGLInventory") if product.get("lStocked") else product.get("cGLPurchase"))
    cc1, cc2 = (split or split_cost_center)(product.get("cCostCenter"))
    return {"cGL": gl, "cCC1": cc1, "cCC2": cc2, "cProject": text(product.get("cProject"))}


def fill_empty(line: Row, sources: Iterable[Mapping[str, Any] | None]) -> Row:
    """Fill the empty account fields of `line` (in place) from the first source that has each one; the cost center
    as a pair (cCC1 + cCC2, only when both are empty). Returns the fields it filled."""
    filled: Row = {}
    srcs = [s for s in sources if s]
    if not text(line.get("cGL")):
        gl = next((text(s.get("cGL")) for s in srcs if text(s.get("cGL"))), "")
        if gl:
            filled["cGL"] = gl
    if not text(line.get("cCC1")) and not text(line.get("cCC2")):
        src = next((s for s in srcs if text(s.get("cCC1"))), None)
        if src is not None:
            filled["cCC1"], filled["cCC2"] = text(src.get("cCC1")), text(src.get("cCC2"))
    if not text(line.get("cProject")):
        project = next((text(s.get("cProject")) for s in srcs if text(s.get("cProject"))), "")
        if project:
            filled["cProject"] = project
    line.update(filled)
    return filled
