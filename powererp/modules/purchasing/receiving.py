"""Entry of a reception into the stock: check what it would put in, then post it once.

check(no) lists, without changing anything, what each line will put into the stock and what must be fixed first:
- a line with a product of the item master goes in, in stock units (the quantities of a reception are in stock
  units, like the PO lines), at its unit cost, in the reception's warehouse;
- the unit cost is in the company's currency (company profile, CAD by default): a reception in another currency
  (Devise) needs its exchange rate (dTauxChange: company currency for 1 unit of the reception's) and its prices are
  converted with it; without the rate it cannot go into the stock (decision 0007). The converted cost is shown with 4
  decimals and goes to the stock with all of them, so the value is the one of the quantity x price x rate (0048);
- a line without an item (freight, a service) or with a product that is not stocked (a fixed asset) is skipped;
- the location: the line's, else the default location of the product in that warehouse (Inventory > Replenishment
  parameters), else the receiving location of the warehouse; when the default location holds another lot of the
  product (one lot per location) or another product (no mixing), the receiving location is taken instead;
- the lot of a lot-controlled product: the line's, else <reception>-<line> (e.g. 900107-2); the supplier's lot
  (cSupplierLot) is kept with it, for the traceability "one step back";
- the expiry of an expiry-controlled product: the line's, else the reception date + the shelf life of the product;
- every movement is then checked by the stock service (blocked locations, one lot per location, serial numbers...);
- a negative unit price must be fixed (the screens refuse it since decision 0047, an older line may have one);
- warnings (posting is not refused): a product the PO does not order, more than the PO still waits for, no price or a
  price of 0 (the goods go in at no cost), another currency than the PO's.
post(no) locks the reception, checks that it is still not in the stock (decision 0003: a second post waits, then
gets 409 posted), locks its products, checks again and, when nothing is left to fix, posts one IN movement per line
(document REC <number>), writes the location / lot / expiry used on the lines and marks the reception as in stock:
it can no longer be changed or deleted (a mistake is corrected with a stock movement). The supplier invoices posted
before it was put in the stock then adjust its cost (on_stock_posted, decision 0025: the reception, then its products,
already locked).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from powererp.core.errors import AppError
from powererp.core.values import amount, number, quantity, text, to_decimal, unit_cost

from .services import ReceptionService

Row = dict[str, Any]
Rows = list[Row]

DOC_TYPE = "REC"
MIXED = ("location_mixed", "location_mixed_lots")  # the rules of a location that another location may not have


class ReceptionStockService:
    def __init__(
        self,
        receptions: ReceptionService,
        stock: Callable[[], Any],
        username: Callable[[], str],
        company_currency: Callable[[], str] = lambda: "CAD",
    ) -> None:
        self.receptions = receptions
        self._stock = stock  # the StockService (registered after Purchasing)
        self.username = username
        self.company_currency = company_currency
        # set by the module (CostAdjustmentService.post_reception): the invoices posted before the reception was put in
        # the stock adjust its cost once it is in (decision 0025); None in the unit tests
        self.on_stock_posted: Callable[[str], Any] | None = None

    @property
    def stock(self) -> Any:
        return self._stock()

    # ---------------------------------------------------------- view
    def with_stock(self, view: Row) -> Row:
        """The reception, with the movements it posted (`movements`) once it is in the stock."""
        if not view.get("lStockPosted"):
            return view
        return {**view, "movements": self.movements(view["NoReception"])}

    def movements(self, no: str) -> Rows:
        return self.stock.movements_of_document(DOC_TYPE, text(no))

    # ---------------------------------------------------------- check
    def rate(self, rec: Row) -> tuple[Decimal | None, str]:
        """(exchange rate to the company currency, currency of the reception): rate 1 for a reception in the company
        currency, None when it is in another currency without a rate."""
        company = (text(self.company_currency()) or "CAD").upper()
        currency = (text(rec.get("Devise")) or company).upper()
        if currency == company:
            return Decimal(1), currency
        rate = to_decimal(rec.get("dTauxChange"))
        return (rate if rate > 0 else None), currency

    def check(self, no: str, rec: Row | None = None) -> Row:
        """What posting would put into the stock: {ok, problems: [{iLine, cProduct, code, field, detail}],
        entries: [...], warnings: [...]}. Nothing is saved (the products of the lines stay locked until the end of
        the request, like posting, so a check and a post lock them in the same order)."""
        rec = rec if rec is not None else self.receptions.not_posted(no)
        problems: Rows = []
        entries: Rows = []
        warnings: Rows = []
        wh = self._warehouse(rec, problems)
        rate, currency = self.rate(rec)
        if rate is None:
            problems.append(
                {
                    "iLine": 0,
                    "cProduct": "",
                    "code": "exchange_rate_required",
                    "field": "dTauxChange",
                    "detail": currency,
                }
            )
        elif rate != 1:
            warnings.append({"iLine": 0, "code": "currency_converted", "detail": f"1 {currency} = {rate}"})
        po_warnings = getattr(self.receptions, "po_warnings", None)
        if callable(po_warnings):
            warnings.extend(po_warnings(rec))
        warnings.extend(
            {"iLine": i, "cProduct": text(ln.get("CodeArticle")), "code": "zero_price", "detail": ""}
            for i, ln in enumerate(rec["lines"], 1)
            if text(ln.get("CodeArticle"))
            and number(ln.get("QuantiteRecue")) > 0
            and to_decimal(ln.get("PrixUnitaire")) == 0
        )
        self.stock.lock_products(text(ln.get("CodeArticle")) for ln in rec["lines"])
        staged: Rows = []
        for i, ln in enumerate(rec["lines"], 1):
            entry = self._entry(rec, wh, i, ln, problems, rate or Decimal(1))
            if entry is None:
                continue
            auto = entry.pop("_auto", False)
            entries.append(entry)
            if entry["cSkip"] or wh is None:
                continue
            m = self._checked(rec, wh, entry, auto, ln, staged, problems)
            if m is not None:
                staged.append(m)
                warnings.extend(self._stock_warnings(entry, m))
        if not any(not e["cSkip"] for e in entries) and not problems:
            problems.append({"iLine": 0, "cProduct": "", "code": "no_lines", "field": "lines", "detail": ""})
        return {"ok": not problems, "problems": problems, "entries": entries, "warnings": warnings}

    def _checked(self, rec: Row, wh: Row, entry: Row, auto: bool, ln: Row, staged: Rows, problems: Rows) -> Row | None:
        """The movement of a line, checked by the stock service. A location chosen by the ERP that already holds
        another lot (or another product) of the location's rules gives way to the receiving location."""
        while True:
            m = self.stock.movement_from(self._payload(rec, entry))
            try:
                self.stock.check(m, staged)
                return m
            except AppError as e:
                receiving = text(wh.get("cReceivingLoc"))
                if auto and e.code in MIXED and receiving and entry["cLocation"].upper() != receiving.upper():
                    entry["cLocation"], auto = receiving, False
                    continue
                problems.append(self._problem(entry["iLine"], ln, e))
                return None

    def _warehouse(self, rec: Row, problems: Rows) -> Row | None:
        code = text(rec.get("Entrepot"))
        wh = self.stock.warehouse(code) if code else None
        if wh is None:
            code_ = "unknown_ref" if code else "required"
            problems.append({"iLine": 0, "cProduct": "", "code": code_, "field": "Entrepot", "detail": code})
        return wh

    def _entry(self, rec: Row, wh: Row | None, i: int, ln: Row, problems: Rows, rate: Decimal) -> Row | None:
        code = text(ln.get("CodeArticle"))
        qty = number(ln.get("QuantiteRecue"))
        price = text(ln.get("PrixUnitaire"))
        base = {
            "iLine": i,
            "cProduct": code,
            "cDescription": text(ln.get("Description")),
            "dQty": quantity(qty),
            "cUOM": "",
            # the cost in the company currency, as it is shown (the stock gets it exact: _payload); dPrice: the line's,
            # in the reception's
            "dUnitCost": unit_cost(to_decimal(price) * rate) if price and rate != 1 else price,
            "dPrice": price,
            "cLocation": "",
            "cLot": "",
            "cSupplierLot": text(ln.get("cSupplierLot")),
            "cSerial": text(ln.get("cSerial")),
            "dExpiry": "",
            "cSkip": "",
        }
        if not code:
            return {**base, "cSkip": "no_item"}
        prod = self.stock.product(code)
        if prod is None:
            problems.append({"iLine": i, "cProduct": code, "code": "unknown_ref", "field": "CodeArticle", "detail": ""})
            return None
        base.update(cProduct=prod["cCode"], cUOM=text(prod.get("cStockUOM")))
        if not prod.get("lStocked"):
            return {**base, "cSkip": "not_stocked"}
        if qty == 0:
            return {**base, "cSkip": "nothing_received"}
        if qty < 0:
            problems.append({"iLine": i, "cProduct": code, "code": "positive", "field": "QuantiteRecue", "detail": ""})
            return None
        if to_decimal(price) < 0:
            problems.append({"iLine": i, "cProduct": code, "code": "negative", "field": "PrixUnitaire", "detail": ""})
            return None
        lot = text(ln.get("cLot"))
        if prod.get("lLotControl") and not lot:
            lot = f"{rec['NoReception']}-{i}"
        expiry = text(ln.get("dExpiry"))
        if prod.get("lExpiryControl") and not expiry:
            expiry = self._expiry(rec, prod)
            if not expiry:
                problems.append({"iLine": i, "cProduct": code, "code": "required", "field": "dExpiry", "detail": ""})
                return None
        base.update(
            cDescription=base["cDescription"] or text(prod.get("cDescFR")),
            cLocation=text(ln.get("cLocation")) or (self._location(prod, wh) if wh else ""),
            _auto=not text(ln.get("cLocation")),
            cLot=lot if prod.get("lLotControl") else text(ln.get("cLot")),
            dExpiry=expiry,
        )
        return base

    @staticmethod
    def _expiry(rec: Row, prod: Row) -> str:
        days = int(number(prod.get("iShelfLifeDays")))
        received = text(rec.get("DateReception"))[:10]
        if days <= 0 or not received:
            return ""
        try:
            return (date.fromisoformat(received) + timedelta(days=days)).isoformat()
        except ValueError:
            return ""

    def _location(self, prod: Row, wh: Row) -> str:
        """The default location of the product in the warehouse, else the warehouse's receiving location."""
        return self.stock.default_location(prod["cCode"], wh["cCode"]) or text(wh.get("cReceivingLoc"))

    def _payload(self, rec: Row, e: Row) -> Row:
        rate, _currency = self.rate(rec)
        price = text(e["dPrice"])
        # never the 4 decimals shown: 1,000,000 units at 0.0012 USD would lose 46.28 at a rate of 1.3719
        cost = f"{to_decimal(price) * rate:f}" if price and rate is not None and rate != 1 else price
        comment = " · ".join(x for x in (f"PO {text(rec.get('NoBonCommande'))}", e["cSupplierLot"]) if x.strip())
        return {
            "cType": "IN",
            "cProduct": e["cProduct"],
            "dQty": e["dQty"],
            "dUnitCost": cost,
            "cWarehouse": text(rec.get("Entrepot")),
            "cLocation": e["cLocation"],
            "cLot": e["cLot"],
            "cSerial": e["cSerial"],
            "dExpiry": e["dExpiry"],
            "cDocType": DOC_TYPE,
            "cDocNo": rec["NoReception"],
            "cReason": text(rec.get("CodeFournisseur")),
            "cComment": comment,
            "dDate": text(rec.get("DateReception"))[:10],
        }

    @staticmethod
    def _problem(i: int, ln: Row, e: AppError) -> Row:
        field = {"cWarehouse": "Entrepot", "cProduct": "CodeArticle", "dQty": "QuantiteRecue"}.get(
            e.field or "", e.field or ""
        )
        return {
            "iLine": i,
            "cProduct": text(ln.get("CodeArticle")),
            "code": e.code,
            "field": field,
            "detail": e.detail or "",
        }

    @staticmethod
    def _stock_warnings(e: Row, m: Row) -> Rows:
        """What the stock service says of the movement of a line (a lot already in stock with another expiry date)."""
        return [
            {"iLine": e["iLine"], "cProduct": e["cProduct"], "code": w["code"], "detail": text(w.get("detail"))}
            for w in m.get("warnings") or []
        ]

    # ---------------------------------------------------------- post
    def post(self, no: str) -> Row:
        """Lock, check, then put the reception into the stock (see the module's docstring). The first problem is
        the error (422 / 409), and then nothing has moved. `warnings` of the answer: those of the movements posted."""
        rec = self.receptions.lock_with_po(no)  # locked: a second post waits here, then gets 409 posted
        result = self.check(no, rec)
        if result["problems"]:
            p = result["problems"][0]
            detail = f"line {p['iLine']}: {p['cProduct']} {p['detail']}".strip() if p["iLine"] else p["detail"]
            raise AppError(p["code"], p["field"] or None, detail=detail or None)
        stock = self.stock
        staged: list[tuple[Row, Row]] = []
        for e in result["entries"]:
            if e["cSkip"]:
                continue
            m = stock.movement_from(self._payload(rec, e))
            staged.append((m, stock.check(m, [s for s, _p in staged])))
        posted = [e for e in result["entries"] if not e["cSkip"]]
        warnings: Rows = []
        for e, (m, prod) in zip(posted, staged, strict=True):
            done = stock.post(m, prod)
            e["dExpiry"] = text(m.get("dExpiry")) or e["dExpiry"]  # the date the lot really has
            warnings.extend(self._stock_warnings(e, m))
            e["iMovement"] = done["iNo"]
            e["dValue"] = amount(to_decimal(done["dValue"]))
            e["dUnitCost"] = unit_cost(to_decimal(done["dUnitCost"]))
        self.receptions.mark_in_stock(no, posted, self.username())
        if self.on_stock_posted is not None:
            self.on_stock_posted(no)
        view = self.with_stock(self.receptions.get(no))
        view["entries"] = result["entries"]
        view["warnings"] = warnings
        return view
