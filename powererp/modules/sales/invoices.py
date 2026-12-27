"""Sales invoices (V3: drafts): the customer, where the goods go, the lines priced for the customer, the taxes.

What a draft is calculated from (calc(), on every save and by POST /api/sales-invoices/calc for the screen):
- the customer gives the defaults: ship-to address (its default one), warehouse, language, payment terms;
- the taxes follow the place of delivery: the tax group of the ship-to address, else the customer's (an exempt
  customer, EXO, pays none); a product whose sales tax group is zero-rated or exempt (e.g. basic groceries) keeps
  it on its line; every other line takes the invoice's;
- each line: an empty price or discount takes the customer's (PriceResolver, V2: price list, category, customer
  discount); a price typed by hand is kept (source "manual"); net price = price x (1 - discount %), never below
  the minimum price of the product; amount = quantity x net price, to the cent;
- the taxes of each line are calculated on its amount and rounded half up, then summed per tax group and code
  (decision 0041 §7.2, calc.py; the rates of TaxCalculator: GST, QST, HST...), at the date of the invoice; amounts
  are rounded to the decimals of the invoice's currency (cCurrency: the customer's when it has one, else the
  company's; a credit note takes its invoice's).
- the version (iVersion, decision 0041 §11): 1 when created, + 1 on each save and on the posting; a change sent with
  another version (body iVersion or If-Match) is 409 stale_version (core/versioning.py). Posting stores the due date
  (dDueDate) from the payment term (money.py).

Posting (V4, post()): everything is checked first (check(): the same calculation, then the stock), and nothing
moves while one problem is left. Then, in one transaction:
- each line of a stocked product goes out of the invoice's warehouse, in stock units (the unit of the line
  converted), in the order of the product's pick policy (cPickPolicy): FEFO, the lots expiring first; FIFO, the
  stock received first; LIFO, the stock received last; empty = FEFO for a product with an expiry date, else FIFO
  (an expired lot is never sold);
  one OUT movement per lot / location / serial (document "SO", the invoice number), kept on the invoice
  (allocations) with its value at the average cost; a product not stocked (a service) does not move;
- the invoice takes its definitive number (sequence SALES_INVOICE, never below the company profile's
  iInvoiceStart, without gaps) and can no longer be changed or deleted.

Credit notes (V6: cType "credit"): they credit a posted invoice (cOrigInvoice, its number), usually made from it
(credit_from(): every line still creditable). The header is the invoice's (customer, places, language, tax group);
each line credits a line of the invoice (iOrigLine), at its price and discount unless typed, at most the quantity
invoiced minus what posted credit notes already credited; the taxes are those of the invoice's date. Posting it:
the lines marked lReturn bring the goods back to the stock, into the lots / locations / serial numbers they went out
of, at their cost (ADJ movements, document "SO"); the others only credit the price. Numbered NC-1, NC-2... (sequence
SALES_CREDIT).

Rules of a credit note (docs/decisions/0013): its date is not before the invoice's; a price typed is never negative
and its net price never above the invoice line's; a line never credits more than what is left of the invoice line
(quantity and amount); the credit note that completes a line (or a tax group) takes what is left of it, so the
credit notes of an invoice add up to the invoice to the cent. Posting it locks the invoice credited first, so two
credit notes of one invoice are checked one after the other.

Posting locks the draft (SELECT ... FOR UPDATE) and checks its status on that locked copy (docs/decisions/0003);
the number is unique per type in the table (uq_sales_invoices_number). A missing tax rate is an error, never a tax
of 0 (no_tax_rate; only the preview of the screen calculates without it, with a warning). What is printed of the
customer, the company and the taxes is kept on the posted invoice (snapshot, docs/decisions/0017): a reprint shows
what was sent.

The accounting of the lines (docs/decisions/0026): the empty GL account, cost center and project of a line are filled
from its product (cGLSales, cCostCenter, cProject) on every calculation, a credit note line first from the invoice line
it credits; a value typed is kept. On a save, a check and a post (not the preview), they must exist and be active and
an account that requires a cost center needs one (the ledger's AccountingCheck). They are not printed.
"""

from __future__ import annotations

import copy
import re
from collections.abc import Callable, Mapping, Sequence
from datetime import date
from decimal import Decimal
from typing import Any

from powererp import schemas as S
from powererp.core import clock, versioning
from powererp.core.errors import AppError, NotFound
from powererp.core.values import amount, now, number, quantity, round_half_up, text, to_decimal, today, unit_cost
from powererp.modules.common.forms import RecordForm, Row
from powererp.modules.common.registry import ReferenceRegistry
from powererp.modules.inventory.picking import location_usable, pick_order, received_dates, shortage_code

from . import calc

DRAFT_SEQUENCE = "SALES_INVOICE_DRAFT"
INVOICE_SEQUENCE = "SALES_INVOICE"
CREDIT_SEQUENCE = "SALES_CREDIT"
CREDIT_PREFIX = "NC-"
# the doc_prefix of a branch in front of a number given in that branch ("MTL-123", "MTL-NC-4"; docs/decisions/0038)
BRANCH_PREFIXED = r"(?:[A-Z0-9]{1,6}-)?"
EPS = 1e-9
CENT = Decimal("0.01")
MONEY_DECIMALS = calc.DEFAULT_DECIMALS  # (inside the class, `calc` is the method)
ZERO = Decimal(0)
Rows = list[Row]
SALES_MONTHS = 6  # the sales of the dashboard
# what the snapshot of a posted invoice keeps (printing.context reads these)
ADDRESS_PRINTED = ("cName", "cAddress1", "cAddress2", "cCity", "cProvince", "cZipCode", "cCountry")
CUSTOMER_PRINTED = (*ADDRESS_PRINTED, "cLegalName", "cTaxExemptNo")
TAX_CODE_PRINTED = ("cCode", "cDescFR", "cDescEN", "cRegistrationNo")


def number_of(no: Any, lead: str = "") -> int | None:
    """The number of a posted invoice ("123", "MTL-123") or, with lead = CREDIT_PREFIX, of a credit note ("NC-4",
    "MTL-NC-4"); None for a number typed otherwise."""
    found = re.fullmatch(BRANCH_PREFIXED + re.escape(lead) + r"(\d+)", text(no))
    return int(found.group(1)) if found else None


def _month(first: date, months: int) -> date:
    """The first day of the month `months` after (before, when negative) the one of `first`."""
    year, month = divmod(first.year * 12 + first.month - 1 + months, 12)
    return date(year, month + 1, 1)


def _net(price: Any, discount: Any) -> Decimal:
    return calc.net_price(price, discount)


def _unchanged_price(stored: Row | None, ln: Row, sent: Decimal) -> bool:
    """The price of a line sent back as it was saved: the stored line at its place has the same product, unit and
    quantity, a price from the resolver (not typed, not empty) and that same price. Such a line is not "manual"
    (decision 0041 §3: a saved price does not move, and only a price the user changed is kept out of a reprice). A
    new quantity is a new pricing (another break may apply): the old source and rule no longer say where it comes
    from."""
    if not stored:
        return False
    source = text(stored.get("cPriceSource"))
    if source in ("", "manual") or not text(stored.get("dPrice")):
        return False
    same_item = text(stored.get("cProduct")).upper() == text(ln.get("cProduct")).upper()
    same_uom = text(stored.get("cUOM")).upper() == text(ln.get("cUOM")).upper()
    same_qty = text(stored.get("dQty")) != "" and to_decimal(stored["dQty"]) == to_decimal(ln.get("dQty"))
    return same_item and same_uom and same_qty and to_decimal(stored["dPrice"]) == sent


class SalesInvoiceService:
    def __init__(
        self,
        repo: Any,
        refs: dict[str, Any],
        numbering: Any,
        username: Callable[[], str],
        references: ReferenceRegistry,
    ):
        """repo: an InvoiceRepository (repository.py; MemoryInvoiceRepository in the unit tests).
        refs: given by the container: customers, products, warehouses, tax_groups (services with find),
        pricing (PriceResolver), tax_calculator (TaxCalculator); for the posting: stock (StockService),
        unit_factor (UnitConverter.factor) and invoice_start (the first invoice number); for the snapshot printed:
        company() (the company profile's view) and tax_codes() (the tax codes); optional, for the accounting of the
        lines (decision 0026): fill_accounts (LineAccounts.fill) and check_lines (AccountingCheck.lines); optional,
        the plan's meter (decision 0040 §6): usage(meter, request_id, ref_type=, ref_id=), called at the post of an
        invoice (not a credit note), 409 quota_exhausted when the month's invoices are used up."""
        self.repo = repo
        self.refs = refs
        self.numbering = numbering
        self.username = username
        self.form = RecordForm(S.SALES_INVOICE)
        self.line_form = RecordForm(S.SALES_INVOICE_LINE)
        references.register("customer", lambda code: self.repo.uses("cCustomer", code))
        references.register("product", self.repo.uses_product)

    # ---------------------------------------------------------- read
    def page(self, args: Mapping[str, str], search: Sequence[str]) -> Row:
        """One page of the list (headers with iLines; search, filters and sort done by the repository)."""
        return dict(self.repo.page(args, search))

    def headers(self) -> list[Row]:
        """Every invoice and credit note without its lines (the reports)."""
        return list(self.repo.headers())

    def monthly_sales(self) -> Row:
        """The sales of the last SALES_MONTHS business months, oldest first, a month without a sale included (0046
        D3): {"months": [{cMonth, totals: [{cCurrency, dAmount}]}]}. Before taxes, credit notes deducted, by invoice
        date, one total per currency, for the customers of the caller's record scope."""
        this = clock.today().replace(day=1)
        firsts = [_month(this, n) for n in range(1 - SALES_MONTHS, 2)]  # the last one: where the period ends
        sums: dict[str, dict[str, Decimal]] = {f"{d:%Y-%m}": {} for d in firsts[:-1]}
        for r in self.repo.sales_by_month(firsts[0], firsts[-1], self.refs["customers"].scope()):
            month, currency = sums[r["month"]], text(r["currency"]).upper() or self.company_currency()
            month[currency] = month.get(currency, ZERO) + to_decimal(r["amount"])
        places = {cur: self._decimals({"cCurrency": cur}) for month in sums.values() for cur in month}
        return {
            "months": [
                {
                    "cMonth": key,
                    "totals": [
                        {"cCurrency": cur, "dAmount": calc.money_text(value, places[cur])}
                        for cur, value in sorted(month.items())
                    ],
                }
                for key, month in sums.items()
            ]
        }

    def list(self) -> list[Row]:
        """Every invoice with its lines (prefer page() or headers())."""
        return list(self.repo.all())

    def get(self, no: int) -> Row:
        inv = self.repo.get(no)
        if inv is None:
            raise NotFound()
        return dict(inv)

    def draft(self, no: int, lock: bool = False) -> Row:
        """The draft; lock=True: its row locked until the end of the request, the status checked on that copy."""
        inv = self.repo.get_for_update(no) if lock else self.repo.get(no)
        if inv is None:
            raise NotFound()
        if inv["cStatus"] != "draft":
            raise AppError("posted", status=409)
        return dict(inv)

    @staticmethod
    def view(inv: Row, full: bool = True) -> Row:
        if full:
            return inv
        out = {k: v for k, v in inv.items() if k not in ("lines", "taxes", "allocations", "snapshot")}
        out["iLines"] = len(inv.get("lines", []))
        return out

    # ---------------------------------------------------------- calculation
    def _apply(self, inv: Row, payload: Row) -> Row:
        self.form.apply(inv, payload, skip=("cType", "cOrigInvoice") if inv.get("iNo") else ())
        if "lines" in payload:
            inv["lines"] = self.line_form.lines(payload, lambda ln: bool(text(ln.get("cProduct"))))
        return inv

    @staticmethod
    def _shown(payload: Row) -> Sequence[int] | None:
        """The position in the request (as on the screen, from 1) of each line _apply keeps (a line without a
        product is dropped); None: the payload does not change the lines (they are numbered as saved)."""
        if "lines" not in payload:
            return None
        rows = payload.get("lines") or []
        return [n for n, ln in enumerate(rows, 1) if isinstance(ln, dict) and text(ln.get("cProduct"))]

    def blank(self) -> Row:
        inv = self.form.blank()
        inv.update(
            {
                "iNo": 0,
                "cStatus": "draft",
                "cInvoiceNo": "",
                "cCustomerName": "",
                "cTaxGroup": "",
                "cCurrency": "",
                "dDueDate": "",
                "iVersion": 0,
                "dSubTotal": "0.00",
                "dDiscountTotal": "0.00",
                "dTaxTotal": "0.00",
                "dTotal": "0.00",
                "cUser": "",
                "dCreated": "",
                "dPosted": "",
                "cPostedBy": "",
                "dCost": "0.00",
                "lines": [],
                "taxes": [],
                "allocations": [],
            }
        )
        return inv

    def calc(
        self,
        inv: Row,
        strict: bool = True,
        shown: Sequence[int] | None = None,
        stored: Sequence[Row] | None = None,
    ) -> Row:
        """Check the draft and fill in everything calculated (see the module's docstring). Changes inv in place.
        strict=False (the preview): a tax rate missing is listed in inv["warnings"] instead of an error.
        shown (_shown()): the screen's number of each line, used in the errors; None: their place in inv.
        stored: the lines as saved before this change (same positions), so a price sent back unchanged keeps the
        source the resolver gave it (_line); None: a new draft, every price is compared with the resolver."""
        lines = inv.get("lines", [])
        if shown is None or len(shown) != len(lines):
            shown = list(range(1, len(lines) + 1))
        if inv.get("cType") == "credit":
            orig = self._credit_header(inv)
            done = self._credited(orig, inv.get("iNo") or 0)
            products: dict[str, Row] = {}
            for i, ln in enumerate(lines, 1):
                self._credit_line(inv, orig, ln, i, done, products, shown[i - 1])
            # the invoice line credited first (decision 0026)
            credited = orig.get("lines", [])
            self._fill_accounts(inv, products, lambda ln: [credited[int(ln["iOrigLine"]) - 1]])
            self._check_accounts(inv, strict, shown)
            return self._totals(inv, orig["dDate"], strict, (orig, done))
        customer = self._header(inv)
        group = self.refs["tax_groups"].find(inv["cTaxGroup"]) if inv["cTaxGroup"] else None
        invoice_taxable = group is None or group.get("cTreatment") == "taxable"
        products = {}
        before = list(stored or [])
        for i, (ln, n) in enumerate(zip(lines, shown, strict=True)):
            prev = before[i] if i < len(before) else None
            self._line(inv, customer, ln, n, invoice_taxable, products, strict, prev)
        self._fill_accounts(inv, products)
        self._check_accounts(inv, strict, shown)
        return self._totals(inv, inv["dDate"], strict)

    def _fill_accounts(self, inv: Row, products: dict[str, Row], sources: Callable[[Row], Rows] | None = None) -> None:
        """The empty GL account, cost center and project of the lines from `sources`, then their product (decision
        0026), in one call for the whole invoice (`products`: the ones its lines already read)."""
        fill = self.refs.get("fill_accounts")
        if fill is not None:
            fill(inv.get("lines", []), "cProduct", "sales", sources, products)

    def _check_accounts(self, inv: Row, strict: bool, shown: Sequence[int]) -> None:
        """The accounts of the lines exist and are active (a save, a check, a post; the preview does not refuse).
        A line the save dropped is an empty placeholder, so the error detail keeps the screen's number (shown)."""
        check = self.refs.get("check_lines")
        if strict and check is not None:
            rows: list[Row] = [{} for _ in range(max(shown, default=0))]
            for ln, n in zip(inv.get("lines", []), shown, strict=True):
                rows[n - 1] = ln
            check(rows)

    def _totals(self, inv: Row, tax_date: str, strict: bool, credit: tuple[Row, Row] | None = None) -> Row:
        """The taxes of each line rounded, summed per tax group and code (at tax_date; calc.py, decision 0041 §7.2),
        and the totals, to the decimals of the invoice's currency."""
        decimals = self._decimals(inv)
        warnings: list[str] = list(inv.pop("_price_warnings", []))  # the lines without a price (_line, preview)
        rates: dict[str, list[calc.TaxRate]] = {}
        for code in sorted({ln["cTaxGroup"] for ln in inv.get("lines", []) if ln["cTaxGroup"]}):
            found = self.refs["tax_calculator"].rates(code, tax_date, strict=strict)
            if found is None:  # the group of a line no longer exists: never "no tax" silently
                if strict:
                    raise AppError("no_tax_rate", "lines", detail=f"{code}: unknown tax group")
                warnings.append(f"{code}: unknown tax group")
                rates[code] = []
                continue
            warnings += found.get("warnings", [])
            rates[code] = [calc.TaxRate.of(r) for r in found["rates"]]
        totals = calc.document_totals(
            (calc.CalcLine(ln["dQty"], ln["dPrice"], ln["dAmount"], ln["cTaxGroup"]) for ln in inv.get("lines", [])),
            rates.__getitem__,
            decimals,
        )
        taxes: list[Row] = [
            {
                "cTaxGroup": t.group,
                "cTaxCode": t.code,
                "cKind": t.kind,
                "dRate": quantity(t.rate),
                "dBase": calc.money_text(t.base, decimals),
                "dTax": calc.money_text(t.tax, decimals),
            }
            for t in totals.taxes
        ]
        if credit is not None:
            self._tax_remainders(taxes, totals.bases, *credit, decimals=decimals)
        tax_total = sum((to_decimal(tx["dTax"]) for tx in taxes), ZERO)
        inv["taxes"] = taxes
        inv["dSubTotal"] = calc.money_text(totals.sub_total, decimals)
        inv["dDiscountTotal"] = calc.money_text(totals.discount_total, decimals)
        inv["dTaxTotal"] = calc.money_text(tax_total, decimals)
        inv["dTotal"] = calc.money_text(totals.sub_total + tax_total, decimals)
        if strict:
            inv.pop("warnings", None)
        else:
            inv["warnings"] = warnings
        return inv

    # ---------------------------------------------------------- money (decision 0041 §7)
    def company_currency(self) -> str:
        """The main currency of the company (its profile's), CAD without one."""
        fn = self.refs.get("company_currency")
        return (text(fn()) if fn is not None else "").upper() or "CAD"

    def _decimals(self, inv: Row) -> int:
        """The decimals of an amount in the invoice's currency (2 when it has none, or without the currencies)."""
        fn = self.refs.get("currency_decimals")
        code = text(inv.get("cCurrency"))
        return int(fn(code)) if fn is not None and code else calc.DEFAULT_DECIMALS

    def _due_date(self, inv: Row) -> str:
        """The due date of a posted invoice: from its payment term (money.PaymentTermService), else its date."""
        terms = self.refs.get("payment_terms")
        day = text(inv.get("dDate"))[:10]
        return str(terms.due_date(inv.get("cTermCode"), day)) if terms is not None else day

    def _header(self, inv: Row) -> Row:
        code = text(inv["cCustomer"])
        customer = self.refs["customers"].find(code) if code else None
        if customer is None:
            raise AppError("required" if not code else "unknown_ref", "cCustomer")
        if not customer.get("lActive"):
            raise AppError("inactive", "cCustomer")
        changed = inv.get("cCustomer") != customer["cCode"] or inv.get("cCustomerName") != customer["cName"]
        inv["cCustomer"], inv["cCustomerName"] = customer["cCode"], customer["cName"]
        customers = self.refs["customers"]
        if inv["cShipTo"]:
            address = customers.ship_to(customer, inv["cShipTo"])
            if address is None:
                raise AppError("unknown_ref", "cShipTo")
            inv["cShipTo"] = address["cCode"]
        else:
            address = customers.ship_to(customer)
            inv["cShipTo"] = address["cCode"] if address else ""
        inv["cTaxGroup"] = customers.tax_group_for(customer, inv["cShipTo"])
        inv["dDate"] = inv["dDate"] or today()
        inv["cWarehouse"] = text(inv["cWarehouse"]) or customer.get("cWarehouse", "")
        if inv["cWarehouse"]:
            wh = self.refs["warehouses"].find(inv["cWarehouse"])
            if wh is None:
                raise AppError("unknown_ref", "cWarehouse")
            inv["cWarehouse"] = wh["cCode"]
        inv["cLang"] = (text(inv["cLang"]) or customer.get("cLang") or "fr").lower()
        if inv["cLang"] not in S.LANGS:
            raise AppError("invalid_choice", "cLang")
        if changed or not inv["cTermCode"]:
            inv["cTermCode"], inv["cTermDesc"] = customer.get("cTermCode", ""), customer.get("cTermDesc", "")
        if changed or not text(inv.get("cCurrency")):  # the customer's at creation, copied (decision 0041 §7.1)
            inv["cCurrency"] = text(customer.get("cCurrency")).upper() or self.company_currency()
        return dict(customer)

    def _line(
        self,
        inv: Row,
        customer: Row,
        ln: Row,
        n: int,
        invoice_taxable: bool,
        products: dict[str, Row] | None = None,
        strict: bool = True,
        stored: Row | None = None,
    ) -> None:
        """One line checked and priced; n: its number on the screen (the error details). A line the resolver cannot
        price (no price in the invoice's currency, decision 0041 §3) needs a typed price: 422 required on a save, a
        warning in the preview (strict=False). A price sent that is the resolver's price today takes its source and
        rule now. Otherwise it is "manual" unless the user left it as saved: the stored line at this place (same
        product, unit and quantity) had a price from the resolver and the price sent is that same price, it keeps its
        source and rule even if the resolver gives another price today (prices only move with reprice)."""
        where = f"line {n}"
        prod = self.refs["products"].find(ln["cProduct"])
        if prod is None:
            raise AppError("unknown_ref", "lines", detail=f"{where}: {ln['cProduct']}")
        if not prod.get("lSellable") or prod.get("cStatus") != "active":
            raise AppError("not_sellable", "lines", detail=f"{where}: {prod['cCode']}")
        ln["cProduct"] = prod["cCode"]
        if products is not None:
            products[prod["cCode"].upper()] = prod
        if not text(ln["dQty"]) or to_decimal(ln["dQty"]) <= 0:
            raise AppError("positive", "lines", detail=f"{where}: dQty")
        ln["dQty"] = quantity(ln["dQty"])
        if not ln["cDescription"]:
            en = inv["cLang"] == "en" and prod.get("cDescEN")
            ln["cDescription"] = en or prod.get("cDescFR", "")
        try:
            p = self.refs["pricing"].price(
                customer["cCode"], prod["cCode"], ln["dQty"], ln["cUOM"], inv["dDate"], inv.get("cCurrency") or None
            )
        except AppError as e:
            raise AppError(e.code, "lines", detail=f"{where}: {e.detail or e.field}") from None
        ln["cUOM"] = p["cUOM"]
        if text(ln["dPrice"]):
            if to_decimal(ln["dPrice"]) < 0:
                raise AppError("negative", "lines", detail=f"{where}: dPrice")
            sent = to_decimal(unit_cost(ln["dPrice"]))
            if text(p["dPrice"]) and sent == to_decimal(p["dPrice"]):
                # the resolver's price today: its source and rule now (a stored source may be stale)
                ln["cPriceSource"], ln["cPriceRule"] = p["cPriceSource"], p.get("cPriceRule", "")
            elif stored is not None and _unchanged_price(stored, ln, sent):
                ln["cPriceSource"] = text(stored.get("cPriceSource"))
                ln["cPriceRule"] = text(stored.get("cPriceRule"))
            else:
                ln["cPriceSource"], ln["cPriceRule"] = "manual", ""
            ln["dPrice"] = unit_cost(ln["dPrice"])
        elif not text(p["dPrice"]):  # no price in the invoice's currency: it must be typed
            if strict:
                raise AppError("required", "lines", detail=f"{where}: dPrice")
            inv.setdefault("_price_warnings", []).append(f"{where}: {', '.join(p.get('warnings') or [])}")
            ln["dPrice"], ln["cPriceSource"], ln["cPriceRule"] = "", "", ""  # still empty: typed on the screen
        else:
            ln["dPrice"], ln["cPriceSource"] = p["dPrice"], p["cPriceSource"]
            ln["cPriceRule"] = p.get("cPriceRule", "")
        if not text(ln["dDiscountPct"]):
            ln["dDiscountPct"] = p["dDiscountPct"] or "0"
        if not 0 <= to_decimal(ln["dDiscountPct"]) <= 100:
            raise AppError("out_of_range", "lines", detail=f"{where}: dDiscountPct 0-100")
        ln["dDiscountPct"] = quantity(ln["dDiscountPct"])
        net = _net(ln["dPrice"], ln["dDiscountPct"])
        if text(p["dMinPrice"]) and net < to_decimal(p["dMinPrice"]):
            raise AppError("below_min_price", "lines", detail=f"{where}: {unit_cost(net)} < {p['dMinPrice']}")
        ln["dNetPrice"] = unit_cost(net)
        decimals = self._decimals(inv)
        ln["dAmount"] = calc.money_text(
            calc.line_amount(ln["dQty"], ln["dPrice"], ln["dDiscountPct"], decimals), decimals
        )
        ln["cTaxGroup"] = self._line_tax_group(inv, prod, invoice_taxable)

    def _line_tax_group(self, inv: Row, prod: Row, invoice_taxable: bool) -> str:
        """The invoice's tax group, unless it is taxable and the product is zero-rated or exempt."""
        if invoice_taxable and prod.get("cSalesTaxGroup"):
            own = self.refs["tax_groups"].find(prod["cSalesTaxGroup"])
            if own is not None and own.get("cTreatment") in ("zero", "exempt"):
                return str(own["cCode"])
        return str(inv["cTaxGroup"])

    # ---------------------------------------------------------- credit notes (V6)
    def posted_invoice(self, number_: str, lock: bool = False) -> Row | None:
        """The posted invoice of that number (not a credit note); lock=True: its row locked."""
        inv = self.repo.posted_invoice(text(number_), lock=lock)
        return dict(inv) if inv is not None else None

    def _credited(self, orig: Row, but: int = 0) -> Row:
        """What the posted credit notes of the invoice (other than the draft `but`) already credited:
        lines {invoice line: {qty, amount, notes}}, groups {tax group: base}, taxes {(group, code): [base, tax]}."""
        lines: dict[int, dict[str, Any]] = {}
        groups: dict[str, Decimal] = {}
        taxes: dict[tuple[str, str], list[Decimal]] = {}
        for c in self.repo.credits_of(orig["cInvoiceNo"]):
            if c["iNo"] == but:
                continue
            for ln in c.get("lines", []):
                d = lines.setdefault(int(ln["iOrigLine"]), {"qty": ZERO, "amount": ZERO, "notes": 0})
                d["qty"] += to_decimal(ln["dQty"])
                d["amount"] += to_decimal(ln["dAmount"])
                d["notes"] += 1
                if ln.get("cTaxGroup"):
                    groups[ln["cTaxGroup"]] = groups.get(ln["cTaxGroup"], ZERO) + to_decimal(ln["dAmount"])
            for tx in c.get("taxes", []):
                t = taxes.setdefault((tx["cTaxGroup"], tx["cTaxCode"].upper()), [ZERO, ZERO])
                t[0] += to_decimal(tx["dBase"])
                t[1] += to_decimal(tx["dTax"])
        return {"lines": lines, "groups": groups, "taxes": taxes}

    def credited(self, invoice_no: str, but: int = 0) -> dict[int, float]:
        """Quantity credited per line of the invoice by its posted credit notes (other than the draft `but`)."""
        done = self._credited({"cInvoiceNo": invoice_no}, but)["lines"]
        return {n: float(d["qty"]) for n, d in done.items()}

    def _credit_header(self, inv: Row) -> Row:
        if not text(inv["cOrigInvoice"]):
            raise AppError("required", "cOrigInvoice")
        orig = self.posted_invoice(inv["cOrigInvoice"])
        if orig is None:
            raise AppError("unknown_ref", "cOrigInvoice")
        for f in ("cCustomer", "cCustomerName", "cShipTo", "cWarehouse", "cLang", "cTaxGroup", "cCustomerPO"):
            inv[f] = orig[f]
        inv["cCurrency"] = text(orig.get("cCurrency")).upper() or self.company_currency()
        inv["cTermCode"], inv["cTermDesc"] = "", ""
        inv["dDate"] = inv["dDate"] or max(today(), text(orig["dDate"])[:10])  # never before the invoice
        if text(inv["dDate"])[:10] < text(orig["dDate"])[:10]:
            raise AppError("before_invoice", "dDate", detail=f"{inv['dDate']} < {orig['dDate']}")
        return orig

    def _credit_line(
        self,
        inv: Row,
        orig: Row,
        ln: Row,
        i: int,
        done: Row,
        products: dict[str, Row] | None = None,
        shown: int | None = None,
    ) -> None:
        """Line i of the credit note (its place in inv["lines"]) checked and priced; shown: its number on the screen
        (the error details), i if None."""
        where = f"line {shown or i}"
        lines = orig.get("lines", [])
        n = int(ln.get("iOrigLine") or 0)
        if not n:  # the first line of the invoice with that product
            n = next((k for k, ol in enumerate(lines, 1) if ol["cProduct"].upper() == text(ln["cProduct"]).upper()), 0)
        if not 1 <= n <= len(lines):
            raise AppError("not_invoiced", "lines", detail=f"{where}: {ln['cProduct']}")
        ol = lines[n - 1]
        ln["iOrigLine"] = n
        ln["cProduct"], ln["cUOM"], ln["cTaxGroup"] = ol["cProduct"], ol["cUOM"], ol["cTaxGroup"]
        ln["cDescription"] = ln["cDescription"] or ol["cDescription"]
        if not text(ln["dQty"]) or to_decimal(ln["dQty"]) <= 0:
            raise AppError("positive", "lines", detail=f"{where}: dQty")
        before = [x for x in inv["lines"][: i - 1] if x.get("iOrigLine") == n]  # this note's earlier lines
        credited = done["lines"].get(n, {"qty": ZERO, "amount": ZERO, "notes": 0})
        qty = to_decimal(quantity(ln["dQty"]))
        left = to_decimal(ol["dQty"]) - credited["qty"] - sum((to_decimal(x["dQty"]) for x in before), ZERO)
        if qty > left:
            raise AppError("over_credit", "lines", detail=f"{where}: {ol['cProduct']} {qty:f} > {left.normalize():f}")
        ln["dQty"] = quantity(qty)
        if text(ln["dPrice"]) and to_decimal(ln["dPrice"]) < 0:
            raise AppError("negative", "lines", detail=f"{where}: dPrice")
        ln["dPrice"] = unit_cost(ln["dPrice"] if text(ln["dPrice"]) else ol["dPrice"])
        ln["cPriceSource"] = "invoice" if to_decimal(ln["dPrice"]) == to_decimal(ol["dPrice"]) else "manual"
        disc = to_decimal(ln["dDiscountPct"] if text(ln["dDiscountPct"]) else ol["dDiscountPct"])
        if not 0 <= disc <= 100:
            raise AppError("out_of_range", "lines", detail=f"{where}: dDiscountPct 0-100")
        ln["dDiscountPct"] = quantity(disc)
        net = _net(ln["dPrice"], disc)
        invoiced_net = _net(ol["dPrice"], ol["dDiscountPct"])
        if round_half_up(net, 4) > round_half_up(invoiced_net, 4):  # a credit never pays back more than was paid
            raise AppError(
                "above_invoice_price", "lines", detail=f"{where}: {unit_cost(net)} > {unit_cost(invoiced_net)}"
            )
        ln["dNetPrice"] = unit_cost(net)
        decimals = self._decimals(inv)
        value = calc.round_money(qty * net, decimals)
        remaining = (
            to_decimal(ol["dAmount"]) - credited["amount"] - sum((to_decimal(x["dAmount"]) for x in before), ZERO)
        )
        remaining = max(remaining, ZERO)
        drift = CENT * (credited["notes"] + len(before) + 1)  # at most half a cent of rounding per credit note
        if qty == left and round_half_up(net, 4) == round_half_up(invoiced_net, 4) and abs(remaining - value) <= drift:
            value = remaining  # the last credit of the line takes what is left of it, to the cent
        ln["dAmount"] = calc.money_text(min(value, remaining), decimals)
        prod = self.refs["products"].find(ln["cProduct"]) or {}
        if prod and products is not None:
            products[str(prod["cCode"]).upper()] = prod
        ln["lReturn"] = bool(ln.get("lReturn")) and bool(prod.get("lStocked"))

    @staticmethod
    def _tax_remainders(
        taxes: Rows, bases: dict[str, Decimal], orig: Row, done: Row, decimals: int = MONEY_DECIMALS
    ) -> None:
        """The credit note that completes the base of a tax group takes what is left of each of its taxes, so the
        credit notes of an invoice add up to the invoice's taxes to the cent."""
        invoiced: dict[str, Decimal] = {}
        for ol in orig.get("lines", []):
            if ol.get("cTaxGroup"):
                invoiced[ol["cTaxGroup"]] = invoiced.get(ol["cTaxGroup"], ZERO) + to_decimal(ol["dAmount"])
        orig_taxes = {(t["cTaxGroup"], t["cTaxCode"].upper()): t for t in orig.get("taxes", [])}
        for tx in taxes:
            group = tx["cTaxGroup"]
            if done["groups"].get(group, ZERO) + bases.get(group, ZERO) != invoiced.get(group):
                continue
            key = (group, tx["cTaxCode"].upper())
            ot = orig_taxes.get(key)
            if ot is None:
                continue
            base_done, tax_done = done["taxes"].get(key, [ZERO, ZERO])
            tx["dBase"] = calc.money_text(to_decimal(ot["dBase"]) - base_done, decimals)
            tx["dTax"] = calc.money_text(max(to_decimal(ot["dTax"]) - tax_done, ZERO), decimals)

    def credit_from(self, no: int) -> Row:
        """A draft credit note of a posted invoice: every line still creditable, the goods coming back."""
        orig = self.get(no)
        if orig.get("cType") == "credit" or orig["cStatus"] != "posted":
            raise AppError("not_posted", status=409)
        done = self._credited(orig)["lines"]
        lines = []
        for n, ol in enumerate(orig.get("lines", []), 1):
            left = to_decimal(ol["dQty"]) - done.get(n, {"qty": ZERO})["qty"]
            if left > 0:
                lines.append({"iOrigLine": n, "cProduct": ol["cProduct"], "dQty": quantity(left), "lReturn": True})
        if not lines:
            raise AppError("fully_credited", status=409)
        return self.create({"cType": "credit", "cOrigInvoice": orig["cInvoiceNo"], "lines": lines})

    def preview(self, payload: Row, no: int | None = None) -> Row:
        """The draft calculated from a payload, without saving it (the screen shows the prices and taxes); a tax
        rate missing is a warning here (inv["warnings"]), an error when it is saved or posted."""
        inv = copy.deepcopy(self.draft(no)) if no else self.blank()
        stored = copy.deepcopy(inv.get("lines") or [])
        return self.calc(self._apply(inv, payload), strict=False, shown=self._shown(payload), stored=stored)

    # ---------------------------------------------------------- write
    def create(self, payload: Row) -> Row:
        inv = self.calc(self._apply(self.blank(), payload), shown=self._shown(payload))
        inv["iNo"] = self.numbering.next(DRAFT_SEQUENCE)
        inv["cUser"] = self.username()
        inv["dCreated"] = now()
        inv["iVersion"] = 1
        self.repo.insert(inv)
        return inv

    def update(self, no: int, payload: Row, if_match: str | None = None) -> Row:
        """Save the draft; the version sent (payload iVersion or if_match), if any, must be the stored one."""
        sent = versioning.expected(payload, if_match)
        current = self.draft(no, lock=True)  # a post running at the same time: wait, then see it posted
        versioning.check(current, sent)
        inv = self.calc(
            self._apply(copy.deepcopy(current), payload),
            shown=self._shown(payload),
            stored=current.get("lines") or [],
        )
        versioning.bump(inv)
        self.repo.update(inv, [current["iNo"]])
        return inv

    def reprice(self, no: int, payload: Row, if_match: str | None = None) -> Row:
        """Price the lines of a draft invoice again through the resolver (decision 0041 §3); never automatic.
        {"confirm": false} (default): the before / after of each line and the totals, nothing saved.
        {"confirm": true, "iVersion": n} (or If-Match): applied and saved (version required, 409 stale_version).
        Lines with a manual price are kept unless their number (1-based) is in "lines". Only a draft invoice:
        409 invalid_state (detail: its status, or "credit" for a credit note, priced from its invoice)."""
        confirm = payload.get("confirm") is True or text(payload.get("confirm")).lower() == "true"
        only = payload.get("lines") or []
        if not isinstance(only, list) or not all(isinstance(n, int) and not isinstance(n, bool) for n in only):
            raise AppError("invalid_value", "lines")
        sent = versioning.expected(payload, if_match)
        current = self.repo.get_for_update(no) if confirm else self.repo.get(no)
        if current is None:
            raise NotFound()
        if current["cStatus"] != "draft":
            raise AppError("invalid_state", "cStatus", status=409, detail=current["cStatus"])
        if current.get("cType") == "credit":
            raise AppError("invalid_state", "cType", status=409, detail="credit")
        versioning.check(current, sent, required=confirm)
        inv = copy.deepcopy(current)
        self._header(inv)
        changes = self.refs["pricing"].reprice(
            inv.get("lines", []), inv["cCustomer"], inv["dDate"], inv["cCurrency"], only
        )
        for ln, ch in zip(inv.get("lines", []), changes, strict=True):
            if ch["lRepriced"]:
                ln["dPrice"], ln["dDiscountPct"] = ch["after"]["dPrice"], ch["after"]["dDiscountPct"]
        before_total = current.get("dTotal", "")
        self.calc(inv, strict=confirm, stored=current.get("lines") or [])
        out = {
            "iNo": current["iNo"],
            "confirmed": confirm,
            "lines": changes,
            "dTotalBefore": before_total,
            "dTotalAfter": inv["dTotal"],
            "cCurrency": inv["cCurrency"],
        }
        if not confirm:
            out["iVersion"] = versioning.current(current)
            return out
        versioning.bump(inv)
        self.repo.update(inv, [current["iNo"]])
        out["iVersion"] = inv["iVersion"]
        out["invoice"] = inv
        return out

    def delete(self, no: int, if_match: str | None = None) -> None:
        sent = versioning.expected(None, if_match)
        current = self.draft(no, lock=True)
        versioning.check(current, sent)
        self.repo.delete(current)

    # ---------------------------------------------------------- posting (V4)
    def check(self, no: int) -> Row:
        """What posting the draft would do, without doing it: {ok, problems: [{iLine, cProduct, code, detail}],
        allocations: [...]} (the invoice is calculated again; nothing is saved)."""
        return self._check(copy.deepcopy(self.draft(no)))

    def _check(self, inv: Row) -> Row:
        """check() of a draft already read (calculated in place)."""
        problems: list[Row] = []
        allocations: list[Row] = []
        try:
            self.calc(inv, stored=copy.deepcopy(inv.get("lines") or []))  # the stored prices keep their source
        except AppError as e:
            problems.append(self._problem(e))
        if not problems:
            if not inv.get("lines"):
                problems.append({"iLine": 0, "cProduct": "", "code": "no_lines", "field": "lines", "detail": ""})
            elif inv["cType"] == "credit":
                allocations, problems = self._returns(inv)
            elif not inv["cWarehouse"]:
                problems.append({"iLine": 0, "cProduct": "", "code": "required", "field": "cWarehouse", "detail": ""})
            else:
                allocations, problems = self._allocate(inv)
        return {"ok": not problems, "problems": problems, "allocations": allocations}

    @staticmethod
    def _problem(e: AppError) -> Row:
        line = 0
        if e.detail and e.detail.startswith("line "):
            head = e.detail[5:].split(":", 1)[0]
            line = int(head) if head.isdigit() else 0
        return {"iLine": line, "cProduct": "", "code": e.code, "field": e.field or "", "detail": e.detail or ""}

    def _allocate(self, inv: Row) -> tuple[Rows, Rows]:
        """The stock each line takes (in the order of its pick policy), against the balances and what the previous lines already took."""
        stock = self.refs["stock"]
        wh = self.refs["warehouses"].find(inv["cWarehouse"]) or {}
        allow_negative = bool(wh.get("lAllowNegative"))
        bal = {k: dict(v) for k, v in stock.balances().items()}
        received = received_dates(stock, {text(ln["cProduct"]).upper() for ln in inv["lines"]})
        held = self.refs.get("held_lots", set)()
        allocations: Rows = []
        problems: Rows = []

        def usable(location: str) -> bool:
            return location_usable(stock, wh.get("cCode", ""), location)

        for i, ln in enumerate(inv["lines"], 1):
            prod = self.refs["products"].find(ln["cProduct"]) or {}
            if not prod.get("lStocked"):
                continue  # a service: nothing goes out
            stock_uom = prod.get("cStockUOM") or ln["cUOM"]
            factor = self.refs["unit_factor"](ln["cUOM"], stock_uom, prod)
            if factor is None:
                problems.append(self._line_problem(i, prod, "no_conversion", f"{ln['cUOM']} -> {stock_uom}"))
                continue
            need = round(number(ln["dQty"]) * factor, 6)
            lots = bool(prod.get("lLotControl") or prod.get("lSerialControl"))
            candidates = pick_order(prod, wh.get("cCode", ""), bal, inv["dDate"], received, usable, held)
            left = need
            for b, free in candidates:
                if left <= EPS:
                    break
                take = round(min(free, left), 6)
                b["qty"] = round(b["qty"] - take, 6)
                left = round(left - take, 6)
                allocations.append(self._allocation(i, prod, wh, b, take, stock_uom))
            if left > EPS:
                if allow_negative and not lots:
                    allocations.append(
                        self._allocation(i, prod, wh, {"cLocation": "", "cLot": "", "cSerial": ""}, left, stock_uom)
                    )
                    continue
                available = quantity(need - left)
                problems.append(
                    self._line_problem(
                        i,
                        prod,
                        shortage_code(prod, wh.get("cCode", ""), bal, held),
                        f"{quantity(need)} {stock_uom} > {available} {stock_uom}",
                    )
                )
        return allocations, problems

    def _returns(self, inv: Row) -> tuple[Rows, Rows]:
        """A credit note: the lines marked lReturn come back to the stock, into what their invoice line took out
        (its allocations), less what posted credit notes already brought back."""
        orig = self.posted_invoice(inv["cOrigInvoice"]) or {}
        back: dict[tuple, float] = {}  # (invoice line, location, lot, serial) -> quantity already returned
        for c in self.repo.credits_of(orig.get("cInvoiceNo", "")) if orig else []:
            for a in c.get("allocations", []):
                ol = c["lines"][a["iLine"] - 1]["iOrigLine"]
                k = (ol, a["cLocation"], a["cLot"], a["cSerial"])
                back[k] = back.get(k, 0.0) + number(a["dQty"])
        allocations: Rows = []
        problems: Rows = []
        for i, ln in enumerate(inv["lines"], 1):
            if not ln.get("lReturn"):
                continue
            prod = self.refs["products"].find(ln["cProduct"]) or {}
            stock_uom = prod.get("cStockUOM") or ln["cUOM"]
            factor = self.refs["unit_factor"](ln["cUOM"], stock_uom, prod)
            if factor is None:  # never guessed as 1: the quantity back would be wrong
                problems.append(self._line_problem(i, prod, "no_conversion", f"{ln['cUOM']} -> {stock_uom}"))
                continue
            left = round(number(ln["dQty"]) * factor, 6)
            for a in orig.get("allocations", []):
                if a["iLine"] != ln["iOrigLine"] or left <= EPS:
                    continue
                k = (a["iLine"], a["cLocation"], a["cLot"], a["cSerial"])
                free = number(a["dQty"]) - back.get(k, 0.0)
                if free <= EPS:
                    continue
                take = round(min(free, left), 6)
                back[k] = back.get(k, 0.0) + take
                left = round(left - take, 6)
                row = self._allocation(i, prod, {"cCode": a["cWarehouse"]}, a, take, stock_uom)
                value = to_decimal(a["dValue"]) / to_decimal(a["dQty"]) * to_decimal(take) if number(a["dQty"]) else 0
                row["dValue"] = amount(value)
                allocations.append(row)
            if left > EPS:
                problems.append(self._line_problem(i, prod, "over_return", f"{quantity(left)} {stock_uom}"))
        return allocations, problems

    @staticmethod
    def _line_problem(i: int, prod: Row, code: str, detail: str) -> Row:
        return {
            "iLine": i,
            "cProduct": prod.get("cCode", ""),
            "code": code,
            "field": "lines",
            "detail": f"line {i}: {prod.get('cCode', '')} {detail}",
        }

    @staticmethod
    def _allocation(i: int, prod: Row, wh: Row, b: Row, qty: float, uom: str) -> Row:
        return {
            "iLine": i,
            "cProduct": prod["cCode"],
            "cWarehouse": wh["cCode"],
            "cLocation": b.get("cLocation", ""),
            "cLot": b.get("cLot", ""),
            "cSerial": b.get("cSerial", ""),
            "dExpiry": b.get("dExpiry", "") or "",
            "dQty": quantity(qty),
            "cUOM": uom,
            "iMovement": 0,
            "dValue": "",
        }

    def post(self, no: int, if_match: str | None = None) -> Row:
        """Check everything, then take the stock out and give the invoice its number (see the module's docstring).
        The first problem is the error (422 / 409); nothing has moved then.

        Lock order (docs/decisions/0003, 0018): the draft, then (a credit note) the invoice it credits, then the
        products of its lines (stock.lock_products, sorted), then the stock is read; the status and the quantities
        left are checked on what was read locked."""
        sent = versioning.expected(None, if_match)
        current = self.draft(no, lock=True)
        versioning.check(current, sent)
        credit = current.get("cType") == "credit"
        if credit:  # two credit notes of one invoice: the second waits, then sees what the first credited
            self.posted_invoice(current["cOrigInvoice"], lock=True)
        stock = self.refs["stock"]
        # then the products, sorted, before the stock is read (decision 0018: no deadlock with a reception, a count
        # or the shop floor moving the same products)
        stock.lock_products(sorted({text(ln.get("cProduct")).upper() for ln in current.get("lines") or []} - {""}))
        inv = copy.deepcopy(current)
        result = self._check(inv)  # calculated again on the locked copy
        if result["problems"]:
            p = result["problems"][0]
            raise AppError(p["code"], p["field"] or None, detail=p["detail"])
        meter = self.refs.get("usage")
        if meter is not None and not credit:  # the plan's quota of issued invoices: 409 quota_exhausted, still a draft
            meter("invoices", f"sales_invoice:{current['iNo']}", ref_type="sales_invoice", ref_id=str(current["iNo"]))
        # the prefix of the branch the document belongs to (where its draft was created), not the poster's branch
        branch = self.repo.branch_of(no)
        number_ = self._next_credit_no(branch) if credit else self._next_invoice_no(branch)
        staged: list[tuple[Row, Row]] = []
        for a in result["allocations"]:
            payload = {
                "cType": "ADJ" if credit else "OUT",
                "cProduct": a["cProduct"],
                "dQty": a["dQty"],
                "cWarehouse": a["cWarehouse"],
                "cLocation": a["cLocation"],
                "cLot": a["cLot"],
                "cSerial": a["cSerial"],
                "cDocType": "SO",
                "cDocNo": number_,
                "cReason": f"{inv['cCustomer']} {inv['cOrigInvoice']}".strip() if credit else inv["cCustomer"],
                "dDate": inv["dDate"],
            }
            if credit:  # back at the cost it went out at, into its lot
                payload["dUnitCost"] = (
                    unit_cost(to_decimal(a["dValue"]) / to_decimal(a["dQty"])) if number(a["dQty"]) else ""
                )
                payload["dExpiry"] = a["dExpiry"]
            m = stock.movement_from(payload)
            try:
                prod = stock.check(m, [s for s, _p in staged])
            except AppError as e:
                raise AppError(
                    e.code, "lines", e.status, detail=f"line {a['iLine']}: {a['cProduct']} {e.detail or ''}".strip()
                ) from None
            staged.append((m, prod))
        cost = ZERO
        for a, (m, prod) in zip(result["allocations"], staged, strict=True):
            done = stock.post(m, prod)
            a["iMovement"] = done["iNo"]
            a["dValue"] = amount(abs(to_decimal(done["dValue"])))
            cost += to_decimal(a["dValue"])
        inv.update(
            {
                "cStatus": "posted",
                "cInvoiceNo": number_,
                "dPosted": now(),
                "cPostedBy": self.username(),
                "dCost": amount(cost),
                "allocations": result["allocations"],
                "snapshot": self._snapshot(inv),
                "dDueDate": "" if credit else self._due_date(inv),
            }
        )
        versioning.bump(inv)
        self.repo.update(inv, [current["iNo"]])
        return inv

    # ---------------------------------------------------------- printing (V5)
    def _current_sources(self, inv: Row) -> tuple[Row, Row | None, Row | None, dict[str, Row]]:
        """The company, customer, ship-to address and tax codes as they are today."""
        customers = self.refs["customers"]
        customer = customers.find(inv["cCustomer"]) if text(inv.get("cCustomer")) else None
        ship_to = customers.ship_to(customer, inv["cShipTo"]) if customer and inv.get("cShipTo") else None
        company = self.refs["company"]() if "company" in self.refs else {}
        codes = {t["cCode"].upper(): t for t in self.refs["tax_codes"]()} if "tax_codes" in self.refs else {}
        return company, customer, ship_to, codes

    def _snapshot(self, inv: Row) -> Row:
        """What the invoice prints of the master data, kept when it is posted (docs/decisions/0017)."""
        company, customer, ship_to, codes = self._current_sources(inv)
        used = {t["cTaxCode"].upper() for t in inv.get("taxes", [])}
        return {
            "company": {k: v for k, v in company.items() if k != "cLogo"},
            "customer": {k: (customer or {}).get(k, "") for k in CUSTOMER_PRINTED},
            "shipTo": {k: ship_to.get(k, "") for k in ADDRESS_PRINTED} if ship_to else None,
            "taxCodes": {c: {k: codes[c].get(k, "") for k in TAX_CODE_PRINTED} for c in sorted(used) if c in codes},
        }

    def print_sources(self, inv: Row) -> tuple[Row, Row | None, Row | None, dict[str, Row]]:
        """(company, customer, ship-to address, tax codes by CODE) to print: a posted invoice prints what was kept
        when it was posted (its snapshot), a draft (or an invoice posted before the snapshot) today's master data."""
        snap = inv.get("snapshot") if inv.get("cStatus") == "posted" else None
        if not isinstance(snap, dict) or not snap:
            return self._current_sources(inv)
        codes = {str(k).upper(): dict(v) for k, v in (snap.get("taxCodes") or {}).items()}
        return dict(snap.get("company") or {}), snap.get("customer"), snap.get("shipTo"), codes

    # ---------------------------------------------------------- numbers
    def _next_credit_no(self, branch_id: int | None) -> str:
        # one series per company; the branch's doc_prefix in front ("MTL-NC-12"), docs/decisions/0038
        found = (number_of(n, CREDIT_PREFIX) for n in self.repo.numbers("credit"))
        used = [n for n in found if n is not None]
        value = self.numbering.next(CREDIT_SEQUENCE, minimum=max(used, default=0) + 1)
        return self.numbering.prefix(branch_id) + CREDIT_PREFIX + str(value)

    def _next_invoice_no(self, branch_id: int | None) -> str:
        start = max(1, int(self.refs["invoice_start"]() or 0))
        used = [n for x in self.repo.numbers("invoice") if (n := number_of(x)) is not None]
        value = self.numbering.next(INVOICE_SEQUENCE, start=start, minimum=max([start - 1, *used]) + 1)
        return self.numbering.prefix(branch_id) + str(value)
