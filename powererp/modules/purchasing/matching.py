"""What a supplier invoice may bill, and its 3-way match (PO x reception x invoice): docs/decisions/0024.

Pure functions (no database): the services read the records and give them here.

- `invoiced` maps (RECEPTION, PRODUCT) to the quantity the invoices bill of it: the sum of the invoice lines that
  name that reception and that product (product in upper case). A reception line "still to invoice" is its quantity
  received minus what the invoices bill of its product, taken line after line (two lines of one product share it).
- A reception is billed when every product it received is fully invoiced (and an invoice names it); a reception
  without a product line is billed as soon as an invoice names it.
- The match of an invoice line with a product (on an invoice with a PO): its quantity against the quantity received
  and not invoiced yet (of its reception, else of every reception of the PO), its unit price against the price of the
  PO line of that product (tolerance in percent) and, for information, against the reception's price.
- The TPS / TVQ of the form follow the calculation until the user types another amount (follow_tax).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from decimal import Decimal
from typing import Any

from powererp.core.values import decimal_text, money, quantity, round_half_up, text, to_decimal

Row = dict[str, Any]
Invoiced = Mapping[tuple[str, str], Decimal]
NO_PRODUCT = ("", "LINE")  # an invoice line without a product (compute_invoice names it LINE): not matched
TAX_GAP = Decimal("0.02")  # a tax typed that differs from the calculated one by more than this is shown
BLOCKING = ("qty", "price")  # the issues that keep an invoice from being Posted


def product_of(code: Any) -> str:
    """The product of an invoice line in upper case; "" for a line without a product (empty or LINE)."""
    p = text(code).upper()
    return "" if p in NO_PRODUCT else p


def received(det: Row | None) -> dict[str, Decimal]:
    """PRODUCT -> quantity received by a reception (its lines with a product)."""
    out: dict[str, Decimal] = {}
    for a in (det or {}).get("Articles") or []:
        p = text(a.get("CodeArticle")).upper()
        if p:
            out[p] = out.get(p, Decimal(0)) + to_decimal(a.get("QuantiteRecue"))
    return out


def of_reception(invoiced: Invoiced, no: str) -> dict[str, Decimal]:
    """PRODUCT -> quantity invoiced of the reception `no`."""
    return {p: q for (r, p), q in invoiced.items() if r == no}


def named(invoiced: Invoiced, no: str) -> bool:
    """An invoice line names the reception `no`."""
    return any(r == no for r, _p in invoiced)


def fully_invoiced(det: Row | None, invoiced: Invoiced, no: str) -> bool:
    """Every product the reception received is invoiced in full (and an invoice names it); without a product line,
    an invoice naming it is enough."""
    if not named(invoiced, no):
        return False
    mine = of_reception(invoiced, no)
    return all(mine.get(p, Decimal(0)) >= q for p, q in received(det).items())


def by_reception(invoiced: Invoiced) -> dict[str, dict[str, Decimal]]:
    """RECEPTION -> PRODUCT -> quantity invoiced (`invoiced` grouped once, for many receptions)."""
    out: dict[str, dict[str, Decimal]] = {}
    for (r, p), q in invoiced.items():
        out.setdefault(r, {})[p] = q
    return out


def left_of(det: Row | None, mine: Mapping[str, Decimal]) -> dict[str, Decimal]:
    """PRODUCT -> quantity of the reception received and not invoiced yet (never below 0); `mine`: PRODUCT ->
    quantity the invoices bill of this reception."""
    return {p: max(Decimal(0), q - mine.get(p, Decimal(0))) for p, q in received(det).items()}


def open_quantities(det: Row | None, invoiced: Invoiced, no: str) -> dict[str, Decimal]:
    """PRODUCT -> quantity of the reception `no` received and not invoiced yet (never below 0)."""
    return left_of(det, of_reception(invoiced, no))


def po_prices(po_det: Row | None) -> dict[str, Decimal]:
    """PRODUCT -> unit cost of the PO (the first line of each product)."""
    out: dict[str, Decimal] = {}
    for ln in (po_det or {}).get("ttPOdetail") or []:
        p = text(ln.get("cProductcode")).upper()
        if p and p not in out:
            out[p] = to_decimal(ln.get("dUnitCost"))
    return out


def reception_prices(det: Row | None) -> dict[str, Decimal]:
    """PRODUCT -> unit price of the reception (the first line of each product with a price)."""
    out: dict[str, Decimal] = {}
    for a in (det or {}).get("Articles") or []:
        p = text(a.get("CodeArticle")).upper()
        if p and p not in out and decimal_text(a.get("PrixUnitaire"), ""):
            out[p] = to_decimal(a.get("PrixUnitaire"))
    return out


def billable_lines(no: str, det: Row | None, invoiced: Invoiced, prices: Mapping[str, Decimal]) -> list[Row]:
    """The invoice lines of what a reception received and is not invoiced yet: one per reception line with a
    product and a quantity left (what the invoices bill of a product is taken from its first lines). Unit cost:
    the reception's price, else the PO's (`prices`); GL account, cost center and project of the reception line."""
    left = of_reception(invoiced, no)
    out: list[Row] = []
    for a in (det or {}).get("Articles") or []:
        code = text(a.get("CodeArticle"))
        p = code.upper()
        if not p:
            continue
        qty = to_decimal(a.get("QuantiteRecue"))
        take = min(qty, left.get(p, Decimal(0)))
        left[p] = left.get(p, Decimal(0)) - take
        rest = qty - take
        if rest <= 0:
            continue
        unit = a.get("PrixUnitaire") if decimal_text(a.get("PrixUnitaire"), "") else prices.get(p, Decimal(0))
        out.append(
            {
                "cCodeProduit": code,
                "cDescription": text(a.get("Description")),
                "dQuantite": quantity(rest),
                "dCoutUnitaire": decimal_text(unit),
                "cGL": text(a.get("cGL")),
                "cCC1": text(a.get("cCC1")),
                "cCC2": text(a.get("cCC2")),
                "cProject": text(a.get("cProject")),
                "iNoReception": no,
            }
        )
    return out


def _pct(price: Decimal, ref: Decimal) -> Decimal | None:
    """Difference of `price` from `ref` in percent of `ref` (None: ref is 0 and price is not)."""
    if ref == 0:
        return Decimal(0) if price == 0 else None
    return (price - ref) / ref * 100


def match_lines(
    lines: Iterable[Row],
    prices: Mapping[str, Decimal],
    open_by_reception: Mapping[tuple[str, str], Decimal],
    open_by_po: Mapping[str, Decimal],
    tolerance: Decimal,
    rec_prices: Mapping[tuple[str, str], Decimal] | None = None,
) -> list[Row | None]:
    """The match of each line of an invoice with a PO (None: a line without a product, not matched).

    open_by_reception: (RECEPTION, PRODUCT) -> quantity received and not invoiced by the other invoices; open_by_po:
    PRODUCT -> the same over every reception of the PO (for a line without a reception number). The lines of this
    invoice take that quantity in order. Issues: "qty" (more than that, dOpen = what was left), "price" (the unit
    price differs from the PO's by more than `tolerance` percent), "not_on_po" (the PO does not order the product),
    "rec_price" (differs from the reception's price: information). ok: no issue; blocking: a qty or price issue."""
    used_rec: dict[tuple[str, str], Decimal] = {}
    used_po: dict[str, Decimal] = {}
    out: list[Row | None] = []
    for ln in lines:
        p = product_of(ln.get("cCodeProduit"))
        if not p:
            out.append(None)
            continue
        rec = text(ln.get("iNoReception"))
        rec = "" if rec == "0" else rec
        qty = to_decimal(ln.get("dQuantite")) if decimal_text(ln.get("dQuantite"), "") else Decimal(1)
        unit = to_decimal(ln.get("dCoutUnitaire"))
        if rec:
            left = open_by_reception.get((rec, p), Decimal(0)) - used_rec.get((rec, p), Decimal(0))
            used_rec[(rec, p)] = used_rec.get((rec, p), Decimal(0)) + qty
        else:
            left = open_by_po.get(p, Decimal(0)) - used_po.get(p, Decimal(0))
        used_po[p] = used_po.get(p, Decimal(0)) + qty
        left = max(Decimal(0), left)
        issues: list[Row] = []
        if qty > left:
            issues.append({"code": "qty", "dOpen": quantity(left), "dQty": quantity(qty)})
        po_price = prices.get(p)
        if po_price is None:
            issues.append({"code": "not_on_po"})
        else:
            pct = _pct(unit, po_price)
            if pct is None or abs(pct) > tolerance:
                issues.append(
                    {"code": "price", "dPOPrice": decimal_text(po_price), "dPct": "" if pct is None else money(pct)}
                )
        rec_price = (rec_prices or {}).get((rec, p)) if rec else None
        if rec_price is not None:
            pct = _pct(unit, rec_price)
            if pct is None or abs(pct) > tolerance:
                issues.append({"code": "rec_price", "dRecPrice": decimal_text(rec_price)})
        out.append(
            {
                "ok": not issues,
                "blocking": any(i["code"] in BLOCKING for i in issues),
                "issues": issues,
                "dOpen": quantity(left),
                "dPOPrice": "" if po_price is None else decimal_text(po_price),
                "dRecPrice": "" if rec_price is None else decimal_text(rec_price),
            }
        )
    return out


def summary(matches: Iterable[Row | None], tolerance: Decimal) -> Row:
    """The match of the invoice: lines checked, lines without an issue, lines with a blocking issue."""
    checked = [m for m in matches if m is not None]
    return {
        "iChecked": len(checked),
        "iOk": sum(1 for m in checked if m["ok"]),
        "iBlocking": sum(1 for m in checked if m["blocking"]),
        "dTolerance": decimal_text(tolerance),
    }


def blocking_detail(matches: Iterable[Row | None]) -> str:
    """The lines that keep an invoice from being Posted, for the error's detail ("line 1: qty 3 > 2; ...")."""
    parts = []
    for i, m in enumerate(matches, 1):
        for issue in (m or {}).get("issues", []):
            if issue["code"] == "qty":
                parts.append(f"line {i}: qty {issue['dQty']} > {issue['dOpen']}")
            elif issue["code"] == "price":
                pct = f" ({issue['dPct']} %)" if issue["dPct"] else ""
                parts.append(f"line {i}: price / PO {issue['dPOPrice']}{pct}")
    return "; ".join(parts)


def follow_tax(value: Any, previous: Any, calculated: Decimal, new: bool = True) -> str:
    """The TPS / TVQ the form keeps after a calculation. It follows the calculation while the user has not typed
    another amount: the field still holds the last calculated value (`previous`, sent back by the form; a saved
    invoice is read with the value calculated at that time), or it is empty; before any calculation, a new invoice
    (`new`) also follows from zero. Otherwise the amount typed (or saved: the supplier's paper invoice) is kept."""
    typed = decimal_text(value, "")
    if decimal_text(previous, ""):
        follows = typed == "" or to_decimal(typed) == to_decimal(previous)
    else:
        follows = typed == "" or (new and to_decimal(typed) == 0)
    return money(calculated) if follows else money(typed)


def tax_gap(value: Any, calculated: Decimal) -> bool:
    """The tax typed differs from the calculated one by more than TAX_GAP (a warning, not a refusal)."""
    return abs(round_half_up(to_decimal(value), 2) - round_half_up(calculated, 2)) > TAX_GAP
