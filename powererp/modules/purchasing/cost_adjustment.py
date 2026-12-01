"""A supplier invoice posted adjusts the cost of the stock it bills, and records the purchase price variance (PPV):
docs/decisions/0025.

When an invoice enters Posted (or is created Posted / Paid, from the screen or from SkyAI's apInvoiceWithPO.p), each
of its lines with a product and a reception number (iNoReception) of a reception put in the stock is compared with
what that reception put in the stock:

1. The invoice's unit cost in the company currency: the invoice in the company currency is taken as it is (rate 1);
   in the reception's currency, with the reception's exchange rate (dTauxChange, decision 0007); in another
   currency it is not adjusted (warning currency_mismatch). The price billed is the line's amount / its quantity
   (4 decimals; dCoutUnitaire is stored with 2), conv = unit_cost(price x rate). A piece whose amount billed equals,
   to the cent, the amount booked (money(conv x qty) == money(booked x qty)) has no difference.
2. The cost booked by the reception for each of its lines of the product: the REC movements of the reception, in
   their order, are the lines that went in, in theirs (as ReceptionStockService.post wrote them); else the weighted
   cost of its movements of that product. The invoice's quantity is spread over the reception lines of the product
   in line order, each up to what it received less what the invoices already adjusted on it (the variance rows);
   the rest is not adjusted (warning qty_over_received).
3. Per piece (invoice line x reception line): diff = conv - booked, total = money(diff x qty).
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

from powererp.core.errors import AppError
from powererp.core.values import (
    amount,
    decimal_text,
    quantity,
    round_half_up,
    text,
    to_decimal,
    today,
    today_date,
    unit_cost,
)
from powererp.modules.inventory.costing import Costing

from . import matching
from . import repository as repo

Row = dict[str, Any]
Rows = list[Row]
Booked = dict[int, tuple[str, Decimal, Decimal]]  # reception line -> (PRODUCT, quantity received, unit cost booked)
RateOf = Callable[[Row], tuple[Decimal | None, str]]  # ReceptionStockService.rate: (rate, currency) of a reception
LOCKED = ("Posted", "Paid")
ZERO = Decimal(0)


# ---------------------------------------------------------------------- pure functions


def invoice_rate(
    invoice_currency: Any, reception_currency: Any, company: Any, reception_rate: Decimal | None
) -> Decimal | None:
    """The rate from the invoice's currency to the company's: 1 for the company currency, the reception's rate for
    the reception's currency, None for another currency (or the reception's currency without a rate)."""
    comp = (text(company) or "CAD").upper()
    inv = (text(invoice_currency) or comp).upper()
    if inv == comp:
        return Decimal(1)
    if inv == (text(reception_currency) or comp).upper():
        return reception_rate if reception_rate is not None and reception_rate > 0 else None
    return None


def booked_costs(lines: Iterable[Row], movements: Iterable[Row]) -> Booked:
    """{reception line: (PRODUCT, quantity received, unit cost booked)} of the lines a reception put in the stock.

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
    out: Booked = {}
    for code, mine in moves.items():
        its_lines = by_line.get(code, [])
        if not its_lines:
            continue
        if len(mine) == len(its_lines):
            for (i, qty), mv in zip(its_lines, mine, strict=True):
                out[i] = (code, qty, to_decimal(mv.get("dUnitCost")))
            continue
        qty_in = sum((to_decimal(mv.get("dQty")) for mv in mine), ZERO)
        value = sum((to_decimal(mv.get("dValue")) for mv in mine), ZERO)
        cost = to_decimal(unit_cost(value / qty_in)) if qty_in > 0 else ZERO
        for i, qty in its_lines:
            out[i] = (code, qty, cost)
    return out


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


def line_qty(ln: Row) -> Decimal:
    """The quantity of an invoice line (empty: 1, as compute_invoice)."""
    return to_decimal(ln.get("dQuantite")) if decimal_text(ln.get("dQuantite"), "") else Decimal(1)


def line_price(ln: Row) -> Decimal:
    """The unit price billed by an invoice line, in its currency, with the precision of a cost (4 decimals): its amount
    / its quantity (compute_invoice stores dCoutUnitaire with 2 decimals, the amount from the price typed), else
    dCoutUnitaire."""
    amt = to_decimal(decimal_text(ln.get("dMontant"), "") or "0")
    qty = line_qty(ln)
    if amt != 0 and qty > 0:
        return to_decimal(unit_cost(amt / qty))
    return to_decimal(ln.get("dCoutUnitaire"))


def same_amount(conv: Decimal, booked: Decimal, qty: Decimal) -> bool:
    """The piece billed what the reception booked, to the cent (money(conv x qty) == money(booked x qty)): a price
    rounded on the invoice (12.35 for 12.3456) is no difference."""
    return round_half_up(conv * qty, 2) == round_half_up(booked * qty, 2)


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
        "dAvgBefore": d(r.get("avg_before")),
        "dAvgAfter": d(r.get("avg_after")),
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
    is in neither the company's currency nor the reception's), qty_over_received (detail: the quantity adjusted).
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
        if invoice_rate(inv.get("cDevise"), currency, company, rec_rate) is None:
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
    """A date filter of the report: exactly YYYY-MM-DD (anything else, trailing text included: 400 invalid_date)."""
    raw = text(value)
    if not raw:
        return None
    try:
        if len(raw) != 10:
            raise ValueError(raw)
        return date.fromisoformat(raw)
    except ValueError:
        raise AppError("invalid_date", field) from None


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
        booked = {no: booked_costs(r["lines"], self.reception_stock.movements(no)) for no, r in recs.items()}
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
            pieces, _rest = spread(line_qty(ln), mine, {line: taken.get((no, line), ZERO) for line, _q, _c in mine})
            price = line_price(ln)
            conv = to_decimal(unit_cost(price * rate))
            for line, qty, cost in pieces:
                taken[(no, line)] = taken.get((no, line), ZERO) + qty
                rows.append(
                    self._piece(inv, i, ln, rec, line, product, qty, cost, price, rate, conv, absorbed, user, day)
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
        price: Decimal,
        rate: Decimal,
        conv: Decimal,
        absorbed: dict[str, Decimal],
        user: str,
        day: str,
    ) -> Row:
        """One piece (invoice line i x reception line): the costs and the VAL movement written; its variance row."""
        stock = self.stock
        prod = stock.product(product) or {}  # read again: the previous piece may have moved its average
        method = cost_method(prod)
        on_hand = to_decimal(quantity(stock.product_totals(prod.get("cCode", product))[0]))
        avg_before = text(prod.get("dAvgCost"))
        if same_amount(conv, booked, qty):  # billed what was booked, to the cent: no difference
            conv = booked
        diff = conv - booked
        s = split_piece(diff, qty, on_hand, absorbed.get(product, ZERO), method, avg_before)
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
            "invoice_price": price,
            "currency": (text(inv.get("cDevise")) or self._company()).upper(),
            "exchange_rate": rate,
            "invoice_unit_cost": conv,
            "booked_unit_cost": booked,
            "unit_diff": diff,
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
        difference (total_diff <> 0: absorbed by the stock, variance, or both), and their totals (variance, absorbed by the stock, difference). A date that is not YYYY-MM-DD: 400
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
