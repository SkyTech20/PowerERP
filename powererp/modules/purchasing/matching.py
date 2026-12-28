"""What a supplier invoice may bill, and its 3-way match (PO x reception x invoice): docs/decisions/0024, 0047.

Pure functions (no database): the services read the records and give them here.

- `invoiced` maps (RECEPTION, PRODUCT) to the quantity the invoices bill of it: the sum of the invoice lines that
  name that reception and that product (product in upper case). A reception line "still to invoice" is its quantity
  received minus what the invoices bill of its product, taken line after line (two lines of one product share it).
- An invoice line with a PO and no reception number bills its quantity only (decision 0047): `settle` spreads it over
  the receptions of the PO, after the lines that name a reception; what `invoiced` holds includes that share.
- A reception is billed when every product it received is fully invoiced (and an invoice names it); a reception
  without a product line is billed as soon as an invoice names it.
- The match of an invoice line with a product (on an invoice with a PO): its quantity against the quantity received
  and not invoiced yet (of its reception, else of every reception of the PO), its unit price against the price of the
  PO line of that product (tolerance in percent; a product ordered at several prices: PriceTiers) and, for information, against the reception's price.
- The TPS / TVQ of the form follow the calculation until the user types another amount (follow_tax).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from powererp.core.values import decimal_text, money, quantity, round_half_up, text, to_decimal

Row = dict[str, Any]
Invoiced = Mapping[tuple[str, str], Decimal]
NO_PRODUCT = ("", "LINE")  # an invoice line without a product (compute_invoice names it LINE): not matched
NOT_CHECKED = "not_checked"
TAX_GAP = Decimal("0.02")  # a tax typed that differs from the calculated one by more than this is shown
BLOCKING = ("qty", "price")  # the issues that keep an invoice from being Posted


def product_of(code: Any) -> str:
    """The product of an invoice line in upper case; "" for a line without a product (empty or LINE)."""
    p = text(code).upper()
    return "" if p in NO_PRODUCT else p


def line_qty(ln: Row) -> Decimal:
    """The quantity of an invoice line (empty: 1, as compute_invoice)."""
    return to_decimal(ln.get("dQuantite")) if decimal_text(ln.get("dQuantite"), "") else Decimal(1)


def billed_price(qty: Decimal, unit: Decimal, amount: Decimal) -> Decimal:
    """The unit price really billed by an invoice line. dCoutUnitaire is kept with 4 decimals (2 on the invoices saved
    before decision 0047) and the amount comes from the price typed: when they disagree, the amount / quantity."""
    if amount == 0 or qty == 0 or round_half_up(qty * unit, 2) == round_half_up(amount, 2):
        return unit
    return amount / qty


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


def reception_prices(det: Row | None) -> dict[str, list[Decimal]]:
    """PRODUCT -> unit prices of the reception (its lines with a price)."""
    out: dict[str, list[Decimal]] = {}
    for a in (det or {}).get("Articles") or []:
        p = text(a.get("CodeArticle")).upper()
        if p and decimal_text(a.get("PrixUnitaire"), ""):
            out.setdefault(p, []).append(to_decimal(a.get("PrixUnitaire")))
    return out


@dataclass(frozen=True)
class Billed:
    """What an invoice line bills: `reception` (the one it names, "" for none), `po` (the PO of its invoice, for a line
    without a reception), PRODUCT ("" for a line without one)."""

    product: str
    qty: Decimal
    price: Decimal | None = None
    reception: str = ""
    po: str = ""


@dataclass
class _Slot:
    """A reception line still to invoice."""

    no: str
    po: str
    line: int
    product: str
    left: Decimal
    price: Decimal | None


@dataclass
class Settled:
    """What the invoices bill of some receptions (settle)."""

    taken: dict[tuple[str, str], Decimal] = field(default_factory=dict)  # (RECEPTION, PRODUCT) -> quantity billed
    left: dict[tuple[str, int], Decimal] = field(default_factory=dict)  # (RECEPTION, line index) -> left to invoice
    left_po: dict[tuple[str, str], Decimal] = field(default_factory=dict)  # (PO, PRODUCT) -> left to invoice
    room: dict[tuple[str, str], Decimal] = field(default_factory=dict)  # (RECEPTION, PRODUCT) -> not named by a line

    def open_for(self, no: str, po: str, product: str) -> Decimal:
        """What a new line naming the reception may bill: what no line naming it billed, within what is left on its
        PO (the lines without a reception number take the receptions no line names first)."""
        return min(self.room.get((no, product), Decimal(0)), self.left_po.get((po, product), Decimal(0)))


def _net(pieces: list[tuple[Decimal, Decimal | None]]) -> list[tuple[Decimal, Decimal | None]]:
    """The quantities billed, a negative line (a credit) taken off the others, the ones at its price first."""
    out = [(q, price) for q, price in pieces if q > 0]
    for minus, at in ((-q, price) for q, price in pieces if q < 0):
        for i in sorted(range(len(out)), key=lambda i: _distance(out[i][1], at)):
            q, price = out[i]
            take = min(q, minus)
            out[i] = (q - take, price)
            minus -= take
    return out


def _distance(a: Decimal | None, b: Decimal | None) -> Decimal:
    return Decimal(0) if a is None or b is None else abs(a - b)


def _slots(no: str, po: str, det: Row | None) -> list[_Slot]:
    """The lines of a reception with a product and a quantity (a negative line is taken off the others)."""
    out: list[_Slot] = []
    minus: list[tuple[str, Decimal]] = []
    for i, a in enumerate((det or {}).get("Articles") or []):
        p, qty = text(a.get("CodeArticle")).upper(), to_decimal(a.get("QuantiteRecue"))
        if not p:
            continue
        if qty < 0:
            minus.append((p, -qty))
            continue
        price = to_decimal(a.get("PrixUnitaire")) if decimal_text(a.get("PrixUnitaire"), "") else None
        out.append(_Slot(no, po, i, p, qty, price))
    for p, qty in minus:
        for s in reversed([s for s in out if s.product == p]):
            take = min(s.left, qty)
            s.left -= take
            qty -= take
    return out


def settle(receptions: Iterable[tuple[str, str, Row | None]], billed: Iterable[Billed]) -> Settled:
    """What the invoices bill of these receptions: (number, PO, detail), every reception of a PO together, in order.

    First the invoice lines that name a reception, on its lines of that product; then the lines of an invoice with a
    PO and no reception number, on what is left on the receptions of that PO. Each quantity goes to the lines at its
    price first (two lines of one product at two prices), then in order; what is over the quantity received bills
    nothing more. A reception without a product line cannot be measured: it is billed (`taken` names it) by a line
    naming it, or by a line of an invoice of its PO without a reception and a product; one known only by its unbilled
    record (no detail), by a line of its PO with a product."""
    receptions = list(receptions)
    slots = [s for no, po, det in receptions for s in _slots(no, po, det)]
    by_reception: dict[tuple[str, str], list[_Slot]] = {}  # indexed once: a supplier may have thousands of receptions
    by_po: dict[tuple[str, str], list[_Slot]] = {}
    for s in slots:
        by_reception.setdefault((s.no, s.product), []).append(s)
        by_po.setdefault((s.po, s.product), []).append(s)
    out = Settled()
    named: dict[tuple[str, str], list[tuple[Decimal, Decimal | None]]] = {}
    shared: dict[tuple[str, str], list[tuple[Decimal, Decimal | None]]] = {}
    for b in billed:
        if b.reception:
            named.setdefault((b.reception, b.product), []).append((b.qty, b.price))
        elif b.po:
            shared.setdefault((b.po, b.product), []).append((b.qty, b.price))

    def take(pieces: list[tuple[Decimal, Decimal | None]], mine: list[_Slot]) -> None:
        for qty, price in _net(pieces):
            for s in sorted(mine, key=lambda s: _distance(s.price, price)):  # a stable sort: then in order
                q = min(s.left, qty)
                if q > 0:
                    s.left -= q
                    qty -= q
                    out.taken[(s.no, s.product)] = out.taken.get((s.no, s.product), Decimal(0)) + q

    for (no, p), pieces in named.items():
        out.taken.setdefault((no, p), Decimal(0))  # named, even when nothing was received of it
        take(pieces, by_reception.get((no, p), []))
    for s in slots:
        out.room[(s.no, s.product)] = out.room.get((s.no, s.product), Decimal(0)) + s.left
    for (po, p), pieces in shared.items():
        if p:
            take(pieces, by_po.get((po, p), []))
    goods = {po for po, p in shared if p}
    for no, po, det in receptions:
        if (det is None and po in goods) or (det is not None and not received(det) and (po, "") in shared):
            out.taken.setdefault((no, ""), Decimal(0))
    for s in slots:
        out.left[(s.no, s.line)] = s.left
        out.left_po[(s.po, s.product)] = out.left_po.get((s.po, s.product), Decimal(0)) + s.left
    return out


def billable_lines(
    no: str,
    det: Row | None,
    invoiced: Invoiced,
    prices: Mapping[str, Decimal],
    settled: Settled | None = None,
) -> list[Row]:
    """The invoice lines of what a reception received and is not invoiced yet: one per reception line with a
    product and a quantity left: `settled`'s, else what the invoices bill of a product is taken from its first lines.
    Unit cost: the reception's price, else the PO's (`prices`); GL account, cost center and project of the reception
    line."""
    left = of_reception(invoiced, no)
    out: list[Row] = []
    for i, a in enumerate((det or {}).get("Articles") or []):
        code = text(a.get("CodeArticle"))
        p = code.upper()
        if not p:
            continue
        if settled is not None:
            rest = settled.left.get((no, i), Decimal(0))
        else:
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


def _agrees(price: Decimal, ref: Decimal, tolerance: Decimal, qty: Decimal) -> bool:
    """`price` is `ref` within the tolerance (percent), or the quantity costs the same to the cent at both (a price
    with more decimals than the invoice keeps)."""
    pct = _pct(price, ref)
    if pct is not None and abs(pct) <= tolerance:
        return True
    return qty != 0 and round_half_up(price * qty, 2) == round_half_up(ref * qty, 2)


class PriceTiers:
    """A product a PO orders at several prices (10 at 10.00, 100 at 8.00): each quantity invoiced takes the quantity
    ordered at its price, so the 100 at 8.00 cannot be invoiced at 10.00. What was received over the quantity ordered
    (`over`) may be invoiced at any of the prices."""

    def __init__(self, ordered: Iterable[tuple[Decimal, Decimal]], received_qty: Decimal = Decimal(0)) -> None:
        self.tiers = [[qty, price] for qty, price in ordered if qty > 0]
        self.over = max(Decimal(0), received_qty - sum((t[0] for t in self.tiers), Decimal(0)))

    def _take(self, tiers: list[list[Decimal]], qty: Decimal) -> Decimal:
        for t in tiers:
            q = min(t[0], qty)
            t[0] -= q
            qty -= q
        return qty

    def bill(self, qty: Decimal, price: Decimal, tolerance: Decimal, force: bool = False) -> tuple[Decimal, bool]:
        """(PO price the line is compared with, whether its quantity was ordered at its price). force: an invoice
        already saved: what does not fit its price is taken from the nearest ones."""
        near = sorted(self.tiers, key=lambda t: abs(t[1] - price))
        fits = [t for t in near if _agrees(price, t[1], tolerance, qty)]
        rest = self._take(fits, qty)
        if rest > 0 and (fits or force):
            q = min(self.over, rest)
            self.over -= q
            rest -= q
        if rest > 0 and force:
            rest = self._take(near, rest)
        if rest <= 0 or not near:
            return (fits or near or [[Decimal(0), Decimal(0)]])[0][1], bool(fits)
        return next((t for t in near if t not in fits and t[0] > 0), near[0])[1], False


def price_tiers(po_det: Row | None, received_qty: Mapping[str, Decimal]) -> dict[str, PriceTiers]:
    """PRODUCT -> PriceTiers of the products the PO orders at more than one price; `received_qty`: PRODUCT -> quantity
    received on the PO."""
    ordered: dict[str, list[tuple[Decimal, Decimal]]] = {}
    for ln in (po_det or {}).get("ttPOdetail") or []:
        p = text(ln.get("cProductcode")).upper()
        if p:
            ordered.setdefault(p, []).append((to_decimal(ln.get("dQuantity")), to_decimal(ln.get("dUnitCost"))))
    return {
        p: PriceTiers(lines, received_qty.get(p, Decimal(0)))
        for p, lines in ordered.items()
        if len({price for _q, price in lines}) > 1
    }


def match_lines(
    lines: Iterable[Row],
    prices: Mapping[str, Decimal],
    open_by_reception: Mapping[tuple[str, str], Decimal],
    open_by_po: Mapping[str, Decimal],
    tolerance: Decimal,
    rec_prices: Mapping[tuple[str, str], Decimal | Sequence[Decimal]] | None = None,
    tiers: Mapping[str, PriceTiers] | None = None,
) -> list[Row | None]:
    """The match of each line of an invoice with a PO (None: a line without a product, not matched).

    open_by_reception: (RECEPTION, PRODUCT) -> quantity received and not invoiced by the other invoices; open_by_po:
    PRODUCT -> the same over every reception of the PO (for a line without a reception number; it also limits a line
    naming one, when given). `tiers`: the products the PO orders at several prices. The lines of this invoice take
    those quantities in order. Issues: "qty" (more than that, dOpen = what was left), "price" (the unit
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
        qty = line_qty(ln)
        unit = billed_price(qty, to_decimal(ln.get("dCoutUnitaire")), to_decimal(ln.get("dMontant")))
        if rec:
            left = open_by_reception.get((rec, p), Decimal(0)) - used_rec.get((rec, p), Decimal(0))
            if p in open_by_po:
                left = min(left, open_by_po[p] - used_po.get(p, Decimal(0)))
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
            if tiers and p in tiers:
                po_price, agrees = tiers[p].bill(qty, unit, tolerance)
            else:
                agrees = _agrees(unit, po_price, tolerance, qty)
            if not agrees:
                pct = _pct(unit, po_price)
                issues.append(
                    {"code": "price", "dPOPrice": decimal_text(po_price), "dPct": "" if pct is None else money(pct)}
                )
        refs = (rec_prices or {}).get((rec, p)) if rec else None
        rec_price: Decimal | None = None
        if refs is not None:  # received at several prices: the nearest one
            rec_price = refs if isinstance(refs, Decimal) else min(refs, key=lambda x: abs(x - unit))
            if not _agrees(unit, rec_price, tolerance, qty):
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


def not_checked() -> Row:
    """The match of a line that is a charge, not goods received (decision 0047): shown as not checked, not refused;
    that the PO does not order it is information."""
    issues = [{"code": NOT_CHECKED}, {"code": "not_on_po"}]
    return {"ok": False, "blocking": False, "issues": issues, "dOpen": "", "dPOPrice": "", "dRecPrice": ""}


def summary(matches: Iterable[Row | None], tolerance: Decimal) -> Row:
    """The match of the invoice: lines checked, lines without an issue, lines with a blocking issue
    (a charge is not counted)."""
    checked = [m for m in matches if m is not None and all(i["code"] != NOT_CHECKED for i in m["issues"])]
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
