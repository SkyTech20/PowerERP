"""A supplier invoice posted adjusts the cost of the stock it bills, and records the purchase price variance (PPV):
docs/decisions/0025.

When an invoice enters Posted (or is created Posted / Paid, from the screen or from SkyAI's apInvoiceWithPO.p), each
of its lines with a product and a reception number (iNoReception) of a reception put in the stock is compared with
what that reception put in the stock:

1. The invoice's unit cost in the company currency: the invoice must be in the reception's currency, converted with
   the reception's exchange rate (dTauxChange, decision 0007; 1 for the company currency); in another currency, the
   company's included, it is not adjusted (warning currency_mismatch, decision 0047). The price billed is the unit
   cost, or the line's amount / its quantity when they disagree (matching.billed_price); conv = price x rate, with
   all its decimals (4 are shown). A piece billed at the price of the reception line, or whose amount equals to the
   cent the amount booked, has no difference (piece_difference, decision 0048).
2. The cost booked by the reception for each of its lines of the product: the REC movements of the reception, in
   their order, are the lines that went in, in theirs (as ReceptionStockService.post wrote them); else the weighted
   cost of its movements of that product. What was booked is the value of the movement: its unit cost has 4 decimals
   only (and a foreign cost was rounded to them before it was valued, on the receptions of before 0048). The invoice's quantity is spread over the reception lines of the product
   in line order, each up to what it received less what the invoices already adjusted on it (the variance rows);
   the rest is not adjusted (warning qty_over_received).
3. Per piece (invoice line x reception line): total = money(conv x qty) - its share of the value booked, and
   diff = total / qty.
   avg product: the part of the quantity still on hand (on hand read after the lock, less what this invoice already
   absorbed of the product) moves the average cost: stock_amount = money(diff x stock_qty) (never below the value of
   the stock: the average never goes under 0); the rest is the variance: amount = total - stock_amount.
   std product (with a standard cost; without one it is valued, and adjusted, as avg): dStdCost never changes, all
   of it is the variance (amount = total, stock_amount 0); dAvgCost moves the
   same way, for information only.
   The last cost (dLastCost) becomes conv. A VAL movement (no quantity) records the change of value (or of the
   average of a std product); none when nothing changed (diff 0: only the row, which counts the quantity adjusted).
4. It never refuses anything (the SkyAI contract): a line it cannot adjust is skipped; the invoice view lists why
   (costWarnings), apInvoiceWithPO.p's answer does not change.

A reception put in the stock after its invoice was posted is adjusted then (post_reception, called by
ReceptionStockService.post). Posted is final: there is no reversal; Posted -> Paid adjusts nothing again.
Lock order (decisions 0008 and 0018): the invoice, its POs, its receptions (BillingService.lock_for), the document
number, then all the products at once (stock.lock_products); a reception being put in the stock: the reception, then
its products. The unique piece (invoice, line, reception, reception line) keeps a piece from being adjusted twice.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from datetime import date
from decimal import Decimal
from typing import Any

from powererp.core.values import (
    amount,
    decimal_text,
    filter_day,
    quantity,
    round_half_up,
    text,
    to_decimal,
    today,
    today_date,
    unit_cost,
)
from powererp.modules.inventory.costing import COST_PLACES, Costing

from . import matching
from . import repository as repo

Row = dict[str, Any]
Rows = list[Row]
Booked = dict[int, tuple[str, Decimal, Decimal]]  # reception line -> (PRODUCT, quantity received, unit cost booked)
RateOf = Callable[[Row], tuple[Decimal | None, str]]  # ReceptionStockService.rate: (rate, currency) of a reception
LOCKED = ("Posted", "Paid")
ZERO = Decimal(0)
CENT = Decimal("0.01")


# ---------------------------------------------------------------------- pure functions


def invoice_rate(
    invoice_currency: Any, reception_currency: Any, company: Any, reception_rate: Decimal | None
) -> Decimal | None:
    """The rate from the invoice's currency to the company's: the reception's rate (1 in the company currency) when
    the invoice is in the reception's currency; None for another currency, the company's included (a price in CAD for
    goods received in USD is a wrong currency, not a price difference: decision 0047), or without a rate."""
    comp = (text(company) or "CAD").upper()
    inv = (text(invoice_currency) or comp).upper()
    if inv != (text(reception_currency) or comp).upper():
        return None
    if inv == comp:
        return Decimal(1)
    return reception_rate if reception_rate is not None and reception_rate > 0 else None


def _shown_or_exact(cost: Any, qty: Decimal, value: Decimal) -> Decimal:
    """The unit cost of a value booked: the 4 decimals shown when they give it (a movement may be worth a cent more or
    less than quantity x cost, decision 0048), else value / quantity."""
    shown = to_decimal(unit_cost(cost))
    return shown if qty <= 0 or abs(round_half_up(shown * qty, 2) - value) <= CENT else value / qty


def _booked(lines: Iterable[Row], movements: Iterable[Row]) -> dict[int, tuple[str, Decimal, Decimal, Decimal]]:
    """{reception line: (PRODUCT, quantity received, unit cost booked, value booked)} of the lines a reception put in
    the stock.

    `lines`: the reception's lines (CodeArticle, QuantiteRecue), line 1 first; `movements`: its REC movements. For
    each product, its movements in their order (iNo) are its lines with a quantity received, in theirs (the post
    writes one IN per line, in line order); when the counts differ, every line of the product gets the weighted cost
    of its movements. A product without a movement (not stocked, skipped) has no line here."""
    by_line: dict[str, list[tuple[int, Decimal]]] = {}
    for i, ln in enumerate(lines, 1):
        code = text(ln.get("CodeArticle")).upper()
        qty = to_decimal(ln.get("QuantiteRecue"))
        if code and qty > 0:
            by_line.setdefault(code, []).append((i, qty))
    moves: dict[str, list[Row]] = {}
    for mv in sorted(movements, key=lambda x: int(x.get("iNo") or 0)):
        if mv.get("cType") == "IN":
            moves.setdefault(text(mv.get("cProduct")).upper(), []).append(mv)
    out: dict[int, tuple[str, Decimal, Decimal, Decimal]] = {}
    for code, mine in moves.items():
        its_lines = by_line.get(code, [])
        if not its_lines:
            continue
        if len(mine) == len(its_lines):
            for (i, qty), mv in zip(its_lines, mine, strict=True):
                cost = to_decimal(mv.get("dUnitCost"))
                value = to_decimal(mv["dValue"]) if text(mv.get("dValue")) else round_half_up(cost * qty, 2)
                out[i] = (code, qty, _shown_or_exact(cost, qty, value), value)
            continue
        qty_in = sum((to_decimal(mv.get("dQty")) for mv in mine), ZERO)
        value = sum((to_decimal(mv.get("dValue")) for mv in mine), ZERO)
        average = value / qty_in if qty_in > 0 else ZERO
        cost = _shown_or_exact(average, qty_in, value)
        for i, qty in its_lines:
            out[i] = (code, qty, cost, average * qty)
    return out


def booked_costs(lines: Iterable[Row], movements: Iterable[Row]) -> Booked:
    """{reception line: (PRODUCT, quantity received, unit cost booked)}: see _booked."""
    return {i: (code, qty, cost) for i, (code, qty, cost, _value) in _booked(lines, movements).items()}


def booked_values(lines: Iterable[Row], movements: Iterable[Row]) -> dict[int, Decimal]:
    """{reception line: the value it put in the stock}: see _booked."""
    return {i: value for i, (_code, _qty, _cost, value) in _booked(lines, movements).items()}


def spread(
    qty: Decimal, lines: Iterable[tuple[int, Decimal, Decimal]], taken: Mapping[int, Decimal]
) -> tuple[list[tuple[int, Decimal, Decimal]], Decimal]:
    """The pieces (line, quantity, unit cost booked) of an invoice quantity over the reception lines of its product
    (`lines`: (line, received, booked), in line order), each up to what it received less what is already adjusted on
    it (`taken`: line -> quantity); and the quantity left over (not adjusted)."""
    pieces: list[tuple[int, Decimal, Decimal]] = []
    left = qty
    for line, received, booked in lines:
        if left <= 0:
            break
        room = received - taken.get(line, ZERO)
        if room <= 0:
            continue
        q = min(room, left)
        pieces.append((line, q, booked))
        left -= q
    return pieces, max(left, ZERO)


def split_piece(diff: Decimal, qty: Decimal, on_hand: Decimal, absorbed: Decimal, method: str, avg: Any) -> Row:
    """What a piece does: total (money(diff x qty)), stock_qty (the part still on hand: on hand less what the invoice
    already absorbed of the product, at most qty), stock_amount (what the stock value absorbs; 0 for a std product),
    amount (the variance: total - stock_amount) and avg_after (the average cost after it; for a std product moved the
    same way, for information). The stock never absorbs more than its value (the average stays at 0 or above): when
    that floor clips it, stock_qty stays the quantity on hand the difference was applied to and stock_amount is less
    than diff x stock_qty (the rest is in amount)."""
    total = round_half_up(diff * qty, 2)
    stock_qty = min(max(on_hand - absorbed, ZERO), qty)
    moved = round_half_up(diff * stock_qty, 2)
    if on_hand > 0:
        moved = max(moved, -round_half_up(on_hand * to_decimal(avg), 2))
        avg_after = Costing.revalue(avg, on_hand, moved)
    else:
        moved, avg_after = ZERO, text(avg)
    stock_amount = ZERO if method == "std" else moved
    return {
        "total": total,
        "stock_qty": stock_qty,
        "stock_amount": stock_amount,
        "amount": total - stock_amount,
        "avg_after": avg_after,
    }


line_qty = matching.line_qty


def billed_price(ln: Row) -> Decimal:
    """The unit price billed by an invoice line, in its currency, with all its decimals."""
    amt = to_decimal(decimal_text(ln.get("dMontant"), "") or "0")
    return matching.billed_price(line_qty(ln), to_decimal(ln.get("dCoutUnitaire")), amt)


def line_price(ln: Row) -> Decimal:
    """The same as it is kept and shown (4 decimals)."""
    return to_decimal(unit_cost(billed_price(ln)))


def same_amount(conv: Decimal, booked: Decimal, qty: Decimal) -> bool:
    """Two unit costs (or prices) give the same amount, to the cent (money(conv x qty) == money(booked x qty)): a
    price rounded on the invoice (12.35 for 12.3456) is no difference."""
    return round_half_up(conv * qty, 2) == round_half_up(booked * qty, 2)


def piece_difference(
    price: Decimal, rate: Decimal, qty: Decimal, taken: Decimal, received: Decimal, value: Decimal, own: Decimal
) -> Decimal:
    """What `qty` units billed at `price` (x `rate`) cost more than what the reception line put in the stock: the line
    received `received` units at `own` (its price, in the same currency), worth `value`; `taken` units of it are
    adjusted already.

    No difference when the price is the reception's and the line was booked at it (within the cent a movement may be
    off), or when both amounts are the same to the cent. Else the amount billed less the share of `value` of these
    units; the shares of a line add up to its value. A foreign reception booked at a cost rounded to 4 decimals
    (before decision 0048) so gives back what that rounding took, at most."""
    exact = round_half_up(received * own * rate, 2)
    if same_amount(price, own, qty) and abs(exact - value) <= CENT:
        return ZERO
    if same_amount(price * rate, value / received, qty):
        return ZERO
    share = round_half_up(value * (taken + qty) / received, 2) - round_half_up(value * taken / received, 2)
    return round_half_up(price * rate * qty, 2) - share


def cost_method(prod: Row) -> str:
    """std only for a product at standard cost that has a standard cost (else its stock is valued at the average,
    StandardCosting, so it is adjusted like an avg product)."""
    return "std" if prod.get("cCostMethod") == "std" and decimal_text(prod.get("dStdCost"), "") else "avg"


def row_view(r: Row) -> Row:
    """A variance row in the format of the API (invoice view, report)."""

    def d(v: Any) -> str:
        return "" if v is None else format(v, "f")

    return {
        "iInvoice": r["invoice_no"],
        "cNoFacture": text(r.get("invoice_number")),
        "dDateFacture": r["invoice_date"].isoformat() if r.get("invoice_date") else "",
        "cNoFourn": text(r.get("supplier_code")),
        "iLine": r["invoice_line"],
        "cReception": r["reception_no"],
        "iReceptionLine": r["reception_line"],
        "cProduct": r["product"],
        "cCostMethod": r["cost_method"],
        "dQty": quantity(r["qty"]),
        "dInvoicePrice": d(r["invoice_price"]),
        "cDevise": text(r.get("currency")),
        "dExchangeRate": d(r["exchange_rate"]),
        "dInvoiceUnitCost": unit_cost(r["invoice_unit_cost"]),
        "dBookedUnitCost": unit_cost(r["booked_unit_cost"]),
        "dUnitDiff": unit_cost(r["unit_diff"]),
        "dTotalDiff": amount(r["total_diff"]),
        "dStockQty": quantity(r["stock_qty"]),
        "dStockAmount": amount(r["stock_amount"]),
        "dAmount": amount(r["amount"]),
        "cGL": text(r.get("gl_account")),
        "cCC1": text(r.get("cc1")),
        "cCC2": text(r.get("cc2")),
        # shown with 4 decimals; the stock keeps the average with more
        "dAvgBefore": "" if r.get("avg_before") is None else unit_cost(r["avg_before"]),
        "dAvgAfter": "" if r.get("avg_after") is None else unit_cost(r["avg_after"]),
        "iMovement": r.get("movement_no") or "",
        "cUser": text(r.get("user")),
    }


def warnings_of(
    inv: Row,
    rows: Iterable[Row],
    receptions: Mapping[str, Row | None],
    stocked: Mapping[str, bool],
    company: str,
    rate_of: RateOf,
) -> Rows:
    """Why lines of a posted invoice were not adjusted (or not in full), from what is recorded:
    no_reception (a product on an invoice with a PO, no reception number: not adjusted), unknown_reception,
    not_in_stock (its reception is not in the stock yet: adjusted when it is put in), currency_mismatch (the invoice
    is not in the reception's currency), qty_over_received (detail: the quantity adjusted).
    A line of a product that is not stocked has nothing to adjust (no warning). `rows`: the invoice's variance rows;
    not_on_reception (the reception received none of the product);
    `receptions`: NoReception -> its view (None: unknown); `stocked`: PRODUCT -> stocked; `rate_of`: the rate and
    currency of a reception."""
    done: dict[int, Decimal] = {}
    for r in rows:
        done[int(r["invoice_line"])] = done.get(int(r["invoice_line"]), ZERO) + to_decimal(r["qty"])
    out: Rows = []
    for i, ln in enumerate(inv.get("lines") or [], 1):
        product = matching.product_of(ln.get("cCodeProduit"))
        if not product:
            continue
        no = text(ln.get("iNoReception"))
        no = "" if no == "0" else no
        base = {"iLine": i, "cProduct": text(ln.get("cCodeProduit")), "cReception": no}
        if not no:
            if text(inv.get("cNoCommAch")):
                out.append({**base, "code": "no_reception", "detail": ""})
            continue
        rec = receptions.get(no)
        if rec is None:
            out.append({**base, "code": "unknown_reception", "detail": ""})
            continue
        if not stocked.get(product, False):
            continue
        if not rec.get("lStockPosted"):
            out.append({**base, "code": "not_in_stock", "detail": ""})
            continue
        rec_rate, currency = rate_of(rec)
        if invoice_rate(inv.get("cDevise"), currency, company, rec_rate) is None and i not in done:
            out.append({**base, "code": "currency_mismatch", "detail": f"{text(inv.get('cDevise'))} / {currency}"})
            continue
        received = {
            text(a.get("CodeArticle")).upper() for a in rec.get("lines") or [] if to_decimal(a.get("QuantiteRecue")) > 0
        }
        if product not in received:
            out.append({**base, "code": "not_on_reception", "detail": ""})
            continue
        if done.get(i, ZERO) < line_qty(ln):
            out.append({**base, "code": "qty_over_received", "detail": quantity(done.get(i, ZERO))})
    return out


def _day(value: Any) -> date | None:
    """The day of a stored date or date-time (its first 10 characters); None when there is none or it is not one."""
    try:
        return date.fromisoformat(text(value)[:10]) if text(value) else None
    except ValueError:
        return None


def _filter_day(value: Any, field: str) -> date | None:
    """A date filter of the report: values.filter_day (exactly YYYY-MM-DD, else 422 invalid_date) as a date."""
    day = filter_day(value, field)
    return date.fromisoformat(day) if day else None


# ---------------------------------------------------------------------- service


class CostAdjustmentService:
    """Adjusts the stock cost when a supplier invoice is posted (see the module's docstring); the variance report."""

    def __init__(
        self,
        stock: Callable[[], Any],
        reception_stock: Any,
        username: Callable[[], str],
        company_currency: Callable[[], str] = lambda: "CAD",
    ) -> None:
        self._stock = stock  # the StockService (registered after Purchasing)
        self.reception_stock = reception_stock  # ReceptionStockService: the receptions, their rate and movements
        self.username = username
        self.company_currency = company_currency

    @property
    def stock(self) -> Any:
        return self._stock()

    def _company(self) -> str:
        return (text(self.company_currency()) or "CAD").upper()

    # ------------------------------------------------------------------ posting
    def post_invoice(self, inv: Row) -> Rows:
        """Adjust every line of a posted invoice naming a reception in the stock (the caller locked the invoice, its
        POs and receptions). Returns the variance rows written."""
        return self._adjust(inv, None)

    def post_reception(self, no: str) -> Rows:
        """A reception just put in the stock (locked by the caller): adjust the lines naming it of the invoices posted
        before. Returns the variance rows written."""
        out: Rows = []
        for inv in repo.posted_invoices_naming(text(no), LOCKED):
            out.extend(self._adjust(inv, text(no)))
        return out

    def _adjust(self, inv: Row, only: str | None) -> Rows:
        work: list[tuple[int, Row, str, str]] = []
        for i, ln in enumerate(inv.get("lines") or [], 1):
            no = text(ln.get("iNoReception"))
            product = matching.product_of(ln.get("cCodeProduit"))
            if product and no not in ("", "0") and (only is None or no == only):
                work.append((i, ln, no, product))
        if not work:
            return []
        recs = {no: self.reception_stock.receptions.find(no) for no in sorted({w[2] for w in work})}
        recs = {no: r for no, r in recs.items() if r is not None and r.get("lStockPosted")}
        moves = {no: self.reception_stock.movements(no) for no in recs}
        booked = {no: booked_costs(r["lines"], moves[no]) for no, r in recs.items()}
        values = {no: booked_values(r["lines"], moves[no]) for no, r in recs.items()}
        # only the products their reception put in the stock (a reception being put in has them locked already)
        work = [w for w in work if w[2] in recs and any(p == w[3] for p, _q, _c in booked[w[2]].values())]
        if not work:
            return []
        stock = self.stock
        stock.lock_products(sorted({w[3] for w in work}))  # all at once, after the documents (decision 0018)
        done = {(int(r["invoice_line"]), r["reception_no"]) for r in repo.ppv_of_invoice(inv["id"])}
        taken = repo.ppv_adjusted(recs)
        company = self._company()
        user = self.username()
        day = today()
        absorbed: dict[str, Decimal] = {}
        rows: Rows = []
        for i, ln, no, product in work:
            if (i, no) in done:
                continue
            rec = recs[no]
            prod = stock.product(product)
            if prod is None or not prod.get("lStocked"):
                continue
            rec_rate, rec_currency = self.reception_stock.rate(rec)
            rate = invoice_rate(inv.get("cDevise"), rec_currency, company, rec_rate)
            if rate is None:
                continue
            mine = sorted((line, q, cost) for line, (p, q, cost) in booked[no].items() if p == product)
            price, fx = billed_price(ln), to_decimal(rate)

            def difference(
                line: int, qty: Decimal, done_: Decimal, no: str = no, price: Decimal = price, fx: Decimal = fx
            ) -> Decimal:
                own = to_decimal(recs[no]["lines"][line - 1].get("PrixUnitaire"))
                return piece_difference(price, fx, qty, done_, booked[no][line][1], values[no][line], own)

            def other_price(x: tuple[int, Decimal, Decimal], cost: Decimal = to_decimal(unit_cost(price * fx))) -> bool:
                """Not booked at this price, nor at it rounded to 4 decimals (before decision 0048)."""
                return difference(x[0], x[1], ZERO) != 0 and not same_amount(cost, x[2], x[1])

            mine.sort(key=other_price)  # received at two prices: the lines booked at this price first, then in order
            pieces, _rest = spread(line_qty(ln), mine, {line: taken.get((no, line), ZERO) for line, _q, _c in mine})
            for line, qty, cost in pieces:
                before = taken.get((no, line), ZERO)
                total = difference(line, qty, before)
                taken[(no, line)] = before + qty
                rows.append(
                    self._piece(inv, i, ln, rec, line, product, qty, cost, fx, price * fx, total, absorbed, user, day)
                )
        repo.ppv_insert(inv["id"], rows)
        return rows

    def _piece(
        self,
        inv: Row,
        i: int,
        ln: Row,
        rec: Row,
        line: int,
        product: str,
        qty: Decimal,
        booked: Decimal,
        rate: Decimal,
        conv: Decimal,
        total: Decimal,
        absorbed: dict[str, Decimal],
        user: str,
        day: str,
    ) -> Row:
        """One piece (invoice line i x reception line): the costs and the VAL movement written; its variance row. `total`:
        its difference (piece_difference)."""
        stock = self.stock
        prod = stock.product(product) or {}  # read again: the previous piece may have moved its average
        method = cost_method(prod)
        on_hand = to_decimal(quantity(stock.product_totals(prod.get("cCode", product))[0]))
        avg_before = text(prod.get("dAvgCost"))
        # kept with the decimals of an average cost, shown with 4; no difference: the cost booked
        booked = round_half_up(booked, COST_PLACES)
        conv = booked if total == 0 else round_half_up(conv, COST_PLACES)
        s = split_piece(total / qty, qty, on_hand, absorbed.get(product, ZERO), method, avg_before)
        absorbed[product] = absorbed.get(product, ZERO) + s["stock_qty"]
        no = text(rec.get("NoReception"))
        mv = stock.revalue(
            prod.get("cCode", product),
            s["stock_amount"],
            s["avg_after"],
            unit_cost(conv),
            doc_no=text(inv["id"]),
            warehouse=text(rec.get("Entrepot")),
            reason=text(inv.get("cNoFourn")),
            comment=f"{text(inv.get('cNoFacture'))} · REC {no}-{line}",
            day=day,
            user=user,
        )
        return {
            "invoice_no": int(inv["id"]),
            "invoice_number": text(inv.get("cNoFacture")),
            "invoice_line": i,
            "reception_no": no,
            "reception_line": line,
            "product": prod.get("cCode", product),
            "supplier_code": text(inv.get("cNoFourn")),
            "cost_method": method,
            "qty": qty,
            "invoice_price": line_price(ln),
            "currency": (text(inv.get("cDevise")) or self._company()).upper(),
            "exchange_rate": rate,
            "invoice_unit_cost": conv,
            "booked_unit_cost": booked,
            "unit_diff": conv - booked,
            "total_diff": s["total"],
            "stock_qty": s["stock_qty"],
            "stock_amount": s["stock_amount"],
            "amount": s["amount"],
            "gl_account": text(ln.get("cGL")) or None,
            "cc1": text(ln.get("cCC1")) or None,
            "cc2": text(ln.get("cCC2")) or None,
            "avg_before": to_decimal(avg_before) if decimal_text(avg_before, "") else None,
            "avg_after": to_decimal(s["avg_after"]) if decimal_text(s["avg_after"], "") else None,
            "movement_no": mv["iNo"] if mv else None,
            "invoice_date": _day(inv.get("dDateFacture")) or today_date(),
            "user": user,
        }

    # ------------------------------------------------------------------ view and report
    def of_invoice(self, inv: Row) -> Row:
        """costAdjustments (the variance rows of a posted invoice) and costWarnings (why lines were not adjusted, or
        not in full); both empty while the invoice is not posted."""
        if text(inv.get("cStatut")) not in LOCKED or inv.get("id") in (None, ""):
            return {"costAdjustments": [], "costWarnings": []}
        rows = repo.ppv_of_invoice(inv["id"])
        numbers = {text(ln.get("iNoReception")) for ln in inv.get("lines") or []} - {"", "0"}
        recs = {no: self.reception_stock.receptions.find(no) for no in sorted(numbers)}
        stocked: dict[str, bool] = {}
        for ln in inv.get("lines") or []:
            p = matching.product_of(ln.get("cCodeProduit"))
            if p and p not in stocked:
                prod = self.stock.product(p)
                stocked[p] = bool(prod and prod.get("lStocked"))
        return {
            "costAdjustments": [row_view(r) for r in rows],
            "costWarnings": warnings_of(inv, rows, recs, stocked, self._company(), self.reception_stock.rate),
        }

    @staticmethod
    def report(date_from: str = "", date_to: str = "", supplier: str = "") -> Row:
        """The purchase price variance of a period (invoice dates, inclusive) and / or a supplier: the pieces with a
        difference (total_diff <> 0: absorbed by the stock, variance, or both), and their totals (variance, absorbed by the stock, difference). A date that is not YYYY-MM-DD: 422
        invalid_date (field from / to)."""
        start, end = _filter_day(date_from, "from"), _filter_day(date_to, "to")
        rows = repo.ppv_report(start, end, text(supplier))  # every piece with a difference
        total = sum((r["amount"] for r in rows), ZERO)
        stock_total = sum((r["stock_amount"] for r in rows), ZERO)
        diff = sum((r["total_diff"] for r in rows), ZERO)
        return {
            "items": [row_view(r) for r in rows],
            "total": len(rows),
            "dTotalAmount": amount(total),
            "dTotalStockAmount": amount(stock_total),
            "dTotalDiff": amount(diff),
        }


CSV_COLUMNS = (
    ("dDateFacture", "Invoice date", "Date de la facture"),
    ("iInvoice", "Invoice (ERP)", "Facture (ERP)"),
    ("cNoFacture", "Invoice number", "Numéro de facture"),
    ("cNoFourn", "Supplier", "Fournisseur"),
    ("iLine", "Line", "Ligne"),
    ("cReception", "Reception", "Réception"),
    ("iReceptionLine", "Reception line", "Ligne de réception"),
    ("cProduct", "Product", "Produit"),
    ("cCostMethod", "Costing method", "Méthode de coût"),
    ("dQty", "Quantity", "Quantité"),
    ("dInvoicePrice", "Invoice price", "Prix facturé"),
    ("cDevise", "Currency", "Devise"),
    ("dExchangeRate", "Exchange rate", "Taux de change"),
    ("dInvoiceUnitCost", "Invoice unit cost", "Coût unitaire facturé"),
    ("dBookedUnitCost", "Received unit cost", "Coût unitaire reçu"),
    ("dUnitDiff", "Unit difference", "Écart unitaire"),
    ("dTotalDiff", "Total difference", "Écart total"),
    ("dStockQty", "Qty on hand", "Qté en stock"),
    ("dStockAmount", "Absorbed by the stock", "Absorbé par le stock"),
    ("dAmount", "Price variance", "Écart sur prix"),
    ("cGL", "GL", "GL"),
    ("cCC1", "CC1", "CC1"),
    ("cCC2", "CC2", "CC2"),
    ("iMovement", "Movement", "Mouvement"),
)


def report_csv(report: Row, lang: str = "en") -> str:
    """The report as CSV text (comma separated, one header line in the language asked). The numbers (d... / i...
    fields, made by the server) are written as they are, a negative amount included; a text that a spreadsheet would
    run as a formula (a supplier's invoice number...) is written as text: core.spreadsheet.cell."""
    import csv
    import io

    from powererp.core.spreadsheet import cell

    fr = lang == "fr"
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\r\n")
    w.writerow([fr_l if fr else en for _f, en, fr_l in CSV_COLUMNS])
    for r in report["items"]:
        w.writerow([r.get(f, "") if f[0] in "di" else cell(r.get(f, "")) for f, _en, _fr in CSV_COLUMNS])
    return out.getvalue()
