"""Price lists and the price resolver (V2; v2 of decision 0041 section 3): what a customer pays for a product.

A price list has a kind: `customer` (a customer's own prices, `customers.cPriceList`) or `tier` (quantity tiers shared
by many customers: `customers.cTierList`, else the company's `cDefaultTierList`), and a currency (it prices only the
documents in that currency; the company's when empty). Its lines give prices by product, unit and minimum quantity
(quantity breaks: the line with the highest minimum quantity reached wins), each valid between two dates (empty =
open; days of the company's time zone, values.today() on the ERP clock); its discounts are by product category (a
category's discount also covers its subcategories). Saving a list refuses two lines of the same product, unit and
minimum quantity whose date ranges overlap: 422 price_overlap/lines, the line numbers in `detail`.

The price of a line (PriceResolver.price), in the unit asked for (the sales unit of the product by default), on the
document's date and in the document's currency, first match wins (decision 0041 §3):
1. the customer's own list (kind customer), when it is active, valid that day, in the document's currency and has an
   eligible line (valid that day, minimum quantity reached; highest minimum quantity first) (Team and up);
2. the tier list: the customer's `cTierList`, else the company's `cDefaultTierList` (kind tier), same rules (Team+);
3. the product's base price (Price 1, per sales unit) when the product's currency (the company's when empty) is the
   document's; else no price: `lNoPrice`, warning `no_price_in_currency` (the document then needs a typed price).
Two eligible lines of one list at the same minimum quantity and unit (data saved before the overlap check) is 422
ambiguous_price. Without the feature `sales.pricing_advanced` (Free, or a plan that ended: read mode) only step 3
runs. A line in another unit is converted (1 CS = 12 UN). The answer names the source (`cPriceSource`:
customer_list, tier_list, base) and the rule (`cPriceRule`, e.g. "HORECA #3, 2026-12-01..2026-12-31, min 10").

Discount: the discount of the winning line; else the discount of the product's category (or of a parent category)
in the customer's list, then in the tier list; else the customer's discount; else none. Net price = price x (1 -
discount %); below the product's minimum price it is flagged (the invoice refuses it).

Reprice (PriceResolver.reprice, decision 0041 §3): the lines of a DRAFT document priced again through the resolver,
the before / after of each line; lines with a `manual` price are kept unless listed. Never automatic: the sales
invoices (and the quotes / orders of W3 / W4) call it from their own `reprice` action; accepted / sent / issued
documents are never repriced and keep their stored prices whatever happens to the lists later.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from powererp import schemas as S
from powererp.core.errors import AppError
from powererp.core.http import require
from powererp.core.values import number, quantity, text, today, unit_cost
from powererp.modules.common.crud import CrudService
from powererp.modules.common.forms import Row
from powererp.modules.common.registry import ReferenceRegistry
from powererp.store import Store

FEATURE = "sales.pricing_advanced"  # customer / tier lists, dated lines, reprice (decision 0041 §12.1, Team and up)
CUSTOMER_LIST, TIER_LIST, BASE, MANUAL = "customer_list", "tier_list", "base", "manual"
NO_PRICE_IN_CURRENCY = "no_price_in_currency"
EPS = 1e-9


def _pct(value: Any, field: str, detail: str | None = None) -> None:
    if text(value) and not 0 <= number(value) <= 100:
        raise AppError("out_of_range", field, detail=f"{detail}: 0-100" if detail else "0-100")


def _day(value: Any) -> str:
    return text(value)[:10]


def is_valid_on(plist: Row, on: str) -> bool:
    """Active, and the day within its validity (an empty date is no limit)."""
    return bool(
        plist.get("lActive")
        and (not plist.get("dStartDate") or _day(plist["dStartDate"]) <= on)
        and (not plist.get("dEndDate") or _day(plist["dEndDate"]) >= on)
    )


def line_valid_on(line: Row, on: str) -> bool:
    """The line's own dates (decision 0041 §3): empty = open on that side; both ends included."""
    return (not line.get("dStartDate") or _day(line["dStartDate"]) <= on) and (
        not line.get("dEndDate") or _day(line["dEndDate"]) >= on
    )


def _overlap(a: Row, b: Row) -> bool:
    """Two date ranges (empty = open) share at least one day."""
    a_start, a_end = _day(a.get("dStartDate")) or "0000-01-01", _day(a.get("dEndDate")) or "9999-12-31"
    b_start, b_end = _day(b.get("dStartDate")) or "0000-01-01", _day(b.get("dEndDate")) or "9999-12-31"
    return a_start <= b_end and b_start <= a_end


def rule_text(plist: Row, n: int, line: Row) -> str:
    """The rule shown on a priced line: "<list> #<line>[, <from>..<to>], min <qty>" (decision 0041 §3)."""
    parts = [f"{plist['cCode']} #{n}"]
    start, end = _day(line.get("dStartDate")), _day(line.get("dEndDate"))
    if start or end:
        parts.append(f"{start}..{end}")
    parts.append(f"min {text(line.get('dMinQty')) or '0'}")
    return ", ".join(parts)


class PriceListService(CrudService):
    kind = "price_list"
    line_schema = S.PRICE_LIST_LINE
    children = {"discounts": S.PRICE_LIST_DISCOUNT}

    def __init__(self, repo: Store, refs: dict[str, Any], references: ReferenceRegistry):
        """refs: given by the container: products, categories (finders), converter (the unit converter); optional
        company_currency() (the currency of a list saved without one; CAD when missing)."""
        super().__init__(repo, S.PRICE_LIST, S.DEFAULTS["price_lists"])
        self.refs = refs
        self.references = references
        self.customers_of: Callable[[str], list[str]] = lambda code: []  # set by the module (customers' own list)
        self.tier_customers_of: Callable[[str], list[str]] = lambda code: []  # set by the module (their tier list)
        references.register("product", self.uses_product)
        references.register("category", self.uses_category)

    # ---------------------------------------------------------- references
    def uses_product(self, code: str) -> bool:
        return any(ln["cProduct"].upper() == code.upper() for p in self.repo.all() for ln in p.get("lines", []))

    def uses_category(self, code: str) -> bool:
        return any(d["cCategory"].upper() == code.upper() for p in self.repo.all() for d in p.get("discounts", []))

    def keep_line(self, line: Row) -> bool:
        return bool(text(line.get("cProduct")))

    def keep_child(self, key: str, line: Row) -> bool:
        return bool(text(line.get("cCategory")))

    def _company_currency(self) -> str:
        fn = self.refs.get("company_currency")
        return (text(fn()) if fn is not None else "").upper() or "CAD"

    # ---------------------------------------------------------- rules
    def validate(self, row: Row, is_new: bool) -> None:
        require(row, "cDescFR")
        row["cCode"] = row["cCode"].strip().upper()
        if row["dStartDate"] and row["dEndDate"] and row["dEndDate"] < row["dStartDate"]:
            raise AppError("invalid_range", "dEndDate")
        row["cCurrency"] = text(row.get("cCurrency")).strip().upper() or self._company_currency()
        if len(row["cCurrency"]) != 3 or not row["cCurrency"].isalpha():
            raise AppError("invalid_value", "cCurrency")
        if not is_new:
            self._check_kind(row)
        self._check_lines(row)
        self._check_discounts(row)

    def _check_kind(self, row: Row) -> None:
        """A list used as customers' own list stays a customer list, a tier list in use stays a tier list."""
        users = self.tier_customers_of(row["cCode"]) if row["cKind"] == "customer" else self.customers_of(row["cCode"])
        if users:
            raise AppError("invalid_choice", "cKind", detail=", ".join(users[:5]))

    def _check_lines(self, row: Row) -> None:
        numbered = list(enumerate(row.get("lines", []), 1))
        for i, ln in numbered:
            where = f"line {i}"
            prod = self.refs["products"](ln["cProduct"])
            if prod is None:
                raise AppError("unknown_ref", "lines", detail=f"{where}: {ln['cProduct']}")
            if not prod.get("lSellable"):
                raise AppError("not_sellable", "lines", detail=f"{where}: {prod['cCode']}")
            ln["cProduct"] = prod["cCode"]
            sales_uom = prod.get("cSalesUOM") or prod.get("cStockUOM") or ""
            ln["cUOM"] = (ln["cUOM"].strip() or sales_uom).upper()
            if self.refs["converter"].factor(ln["cUOM"], sales_uom, prod) is None:
                raise AppError("no_conversion", "lines", detail=f"{where}: {ln['cUOM']} -> {sales_uom}")
            if not text(ln["dPrice"]):
                raise AppError("required", "lines", detail=f"{where}: dPrice")
            if number(ln["dPrice"]) < 0 or number(ln["dMinQty"]) < 0:
                raise AppError("negative", "lines", detail=where)
            _pct(ln["dDiscountPct"], "lines", where)
            ln["dMinQty"] = quantity(number(ln["dMinQty"])) if text(ln["dMinQty"]) else "0"
            if ln.get("dStartDate") and ln.get("dEndDate") and _day(ln["dEndDate"]) < _day(ln["dStartDate"]):
                raise AppError("invalid_range", "lines", detail=f"{where}: dEndDate")
        # decision 0041 §3: one price per product, unit and minimum quantity on any day
        groups: dict[tuple[str, str, float], list[tuple[int, Row]]] = {}
        for i, ln in numbered:
            groups.setdefault((ln["cProduct"].upper(), ln["cUOM"], number(ln["dMinQty"])), []).append((i, ln))
        for (product, uom, _min), lines in groups.items():
            for a in range(len(lines)):
                for b in range(a + 1, len(lines)):
                    (i, x), (j, y) = lines[a], lines[b]
                    if _overlap(x, y):
                        raise AppError(
                            "price_overlap", "lines", detail=f"lines {i}, {j}: {product} {uom} {x['dMinQty']}"
                        )
        row["lines"] = sorted(
            row.get("lines", []),
            key=lambda ln: (
                ln["cProduct"].upper(),
                ln["cUOM"],
                number(ln["dMinQty"]),
                _day(ln.get("dStartDate")),
            ),
        )

    def _check_discounts(self, row: Row) -> None:
        seen = set()
        for i, d in enumerate(row.get("discounts", []), 1):
            where = f"line {i}"
            cat = self.refs["categories"](d["cCategory"])
            if cat is None:
                raise AppError("unknown_ref", "discounts", detail=f"{where}: {d['cCategory']}")
            d["cCategory"] = cat["cCode"]
            if cat["cCode"].upper() in seen:
                raise AppError("duplicate", "discounts", detail=f"{where}: {cat['cCode']}")
            seen.add(cat["cCode"].upper())
            if not text(d["dDiscountPct"]):
                raise AppError("required", "discounts", detail=f"{where}: dDiscountPct")
            _pct(d["dDiscountPct"], "discounts", where)

    def before_delete(self, row: Row) -> None:
        self.references.check(self.kind, row["cCode"])  # the customers (and the company) using it

    def view(self, row: Row, full: bool = True) -> Row:
        customers = sorted({*self.customers_of(row["cCode"]), *self.tier_customers_of(row["cCode"])})
        if full:
            return {**row, "customers": customers}
        return {
            **row,
            "iProducts": len({ln["cProduct"].upper() for ln in row.get("lines", [])}),
            "iCustomers": len(customers),
        }


class PriceResolver:
    """The price a customer pays for a product (see the module's docstring). One resolver for every sales document:
    sales invoices now, quotes (W3) and orders (W4) through container.get("pricing")."""

    def __init__(
        self,
        price_lists: PriceListService,
        customers: Any,
        products: Any,
        categories: Any,
        converter: Any,
        company: Callable[[], Row] | None = None,
        advanced: Callable[[], bool] | None = None,
    ):
        """company(): the company profile (cCurrency, cDefaultTierList); advanced(): may the company use the
        price lists (feature sales.pricing_advanced, writable)? Missing: everything allowed (single tenant)."""
        self.price_lists = price_lists
        self.customers = customers
        self.products = products
        self.categories = categories
        self.converter = converter
        self.company = company or (lambda: {})
        self.advanced = advanced or (lambda: True)

    def _company_currency(self) -> str:
        return text(self.company().get("cCurrency")).upper() or "CAD"

    def _category_discount(self, plist: Row, category: str) -> tuple[str, str] | None:
        """The discount of the category, else of its parent, grandparent... (category, pct)."""
        by_cat = {d["cCategory"].upper(): d["dDiscountPct"] for d in plist.get("discounts", [])}
        seen: set[str] = set()
        code = text(category)
        while code and code.upper() not in seen:
            seen.add(code.upper())
            if code.upper() in by_cat:
                return code, by_cat[code.upper()]
            cat = self.categories.find(code)
            code = text((cat or {}).get("cParent"))
        return None

    def _best_line(self, plist: Row, prod: Row, uom: str, qty: float, on: str) -> tuple[Row, float, int] | None:
        """The eligible line of the product (valid on `on`, minimum quantity reached) with the highest minimum
        quantity, the factor uom -> its unit and its number in the list (1-based). Two eligible lines of the same
        unit at the same minimum quantity: 422 ambiguous_price; of different units, the one in the unit asked for."""
        best: tuple[float, Row, float, int] | None = None
        for n, ln in enumerate(plist.get("lines", []), 1):
            if ln["cProduct"].upper() != prod["cCode"].upper() or not line_valid_on(ln, on):
                continue
            f = self.converter.factor(uom, ln["cUOM"] or prod.get("cSalesUOM", ""), prod)
            if f is None:
                continue
            threshold = number(ln["dMinQty"]) / f  # the minimum quantity in the unit asked for
            if threshold > qty + EPS:
                continue
            if best is None or threshold > best[0] + EPS:
                best = (threshold, ln, f, n)
            elif abs(threshold - best[0]) <= EPS:
                if ln["cUOM"] == best[1]["cUOM"]:
                    raise AppError(
                        "ambiguous_price", "product", detail=f"{plist['cCode']} #{best[3]}, #{n}: {prod['cCode']}"
                    )
                if ln["cUOM"] == uom:
                    best = (threshold, ln, f, n)
        return (best[1], best[2], best[3]) if best else None

    def _usable(self, code: str, kind: str, on: str, currency: str) -> Row | None:
        """The list of that code when it is of that kind, active and valid on the day, and in the currency."""
        plist = self.price_lists.find(code) if text(code) else None
        if plist is None or (plist.get("cKind") or "customer") != kind or not is_valid_on(plist, on):
            return None
        list_currency = text(plist.get("cCurrency")).upper() or self._company_currency()
        return plist if list_currency == currency else None

    def lists_for(self, customer: Row | None, on: str, currency: str) -> list[tuple[str, Row]]:
        """The lists that may price a document of this customer on that day in that currency, in their order:
        [(customer_list | tier_list, list)]; [] without the feature (Free: the base price only)."""
        if not self.advanced():
            return []
        out = []
        own = self._usable(text((customer or {}).get("cPriceList")), "customer", on, currency)
        if own is not None:
            out.append((CUSTOMER_LIST, own))
        tier_code = text((customer or {}).get("cTierList")) or text(self.company().get("cDefaultTierList"))
        tier = self._usable(tier_code, "tier", on, currency)
        if tier is not None:
            out.append((TIER_LIST, tier))
        return out

    def price(
        self,
        customer_code: str,
        product_code: str,
        qty: Any = 1,
        uom: str = "",
        on: str | None = None,
        currency: str | None = None,
    ) -> Row:
        on = _day(on) or today()
        prod = self.products.find(product_code) if text(product_code) else None
        if prod is None:
            raise AppError("required" if not text(product_code) else "unknown_ref", "product")
        customer = None
        if text(customer_code):
            customer = self.customers.find(customer_code)
            if customer is None:
                raise AppError("unknown_ref", "customer")
        q = number(qty, 1.0) if text(qty) else 1.0
        if q <= 0:
            raise AppError("positive", "qty")
        sales_uom = prod.get("cSalesUOM") or prod.get("cStockUOM") or ""
        uom = (text(uom) or sales_uom).upper()
        to_sales = self.converter.factor(uom, sales_uom, prod)
        if to_sales is None:
            raise AppError("no_conversion", "uom", detail=f"{uom} -> {sales_uom}")
        doc_currency = (
            text(currency).upper() or text((customer or {}).get("cCurrency")).upper() or self._company_currency()
        )
        base_currency = text(prod.get("cCurrency")).upper() or self._company_currency()
        base_ok = base_currency == doc_currency

        list_price = number(prod.get("dPrice1")) * to_sales
        lists = self.lists_for(customer, on, doc_currency)
        price: float | None = list_price if base_ok else None
        source, min_qty, line, rule, plist_used, line_no = BASE, "", None, "", None, 0
        for step, plist in lists:
            found = self._best_line(plist, prod, uom, q, on)
            if found:
                line, f, line_no = found
                price, source, min_qty, plist_used = number(line["dPrice"]) * f, step, line["dMinQty"], plist
                rule = rule_text(plist, line_no, line)
                break
        warnings: list[str] = []
        if price is None:
            warnings.append(NO_PRICE_IN_CURRENCY)
        elif source == BASE:
            rule = f"{prod['cCode']}: base"

        discount, discount_source, discount_category = "", "", ""
        if line is not None and text(line["dDiscountPct"]):
            discount, discount_source = line["dDiscountPct"], "line"
        else:
            for _step, plist in lists:
                if cat := self._category_discount(plist, prod.get("cCategory", "")):
                    discount_category, discount = cat
                    discount_source = "category"
                    plist_used = plist_used or plist
                    break
        if not discount_source and customer is not None and text(customer.get("dDiscountPct")):
            discount, discount_source = customer["dDiscountPct"], "customer"
        net = None if price is None else price * (1 - number(discount) / 100)
        has_min = base_ok and bool(text(prod.get("dMinPrice")))
        min_price = number(prod.get("dMinPrice")) * to_sales
        return {
            "cCustomer": (customer or {}).get("cCode", ""),
            "cProduct": prod["cCode"],
            "cUOM": uom,
            "dQty": quantity(q),
            "dDate": on,
            "cCurrency": doc_currency,
            "cPriceList": plist_used["cCode"] if plist_used else "",
            "cPriceSource": source,
            "cPriceRule": rule,
            "iPriceLine": line_no,
            "dMinQty": min_qty,
            "dListPrice": unit_cost(list_price) if base_ok else "",
            "dPrice": unit_cost(price) if price is not None else "",
            "dDiscountPct": quantity(number(discount)) if discount_source else "",
            "cDiscountSource": discount_source,
            "cDiscountCategory": discount_category,
            "dNetPrice": unit_cost(net) if net is not None else "",
            "dMinPrice": unit_cost(min_price) if has_min else "",
            "lBelowMinPrice": bool(has_min and net is not None and net < min_price - EPS),
            "lNoPrice": price is None or price <= 0,
            "warnings": warnings,
        }

    def reprice(
        self,
        lines: Iterable[Row],
        customer_code: str,
        on: str,
        currency: str,
        only: Iterable[int] = (),
    ) -> list[Row]:
        """The lines of a draft document priced again (decision 0041 §3), nothing changed: per line {iLine (1-based),
        cProduct, dQty, cUOM, before {dPrice, dDiscountPct, cPriceSource, cPriceRule}, after {...}, lRepriced,
        lChanged, reason}. A line with a manual price is kept (reason "manual") unless its number is in `only`; a line
        the resolver cannot price (no price in the currency) keeps its price (reason no_price_in_currency). The
        caller applies `after` to the lines marked lRepriced and saves the document (its version checked)."""
        chosen = {int(n) for n in only}
        out: list[Row] = []
        for n, ln in enumerate(lines, 1):
            before = {
                "dPrice": text(ln.get("dPrice")),
                "dDiscountPct": text(ln.get("dDiscountPct")),
                "cPriceSource": text(ln.get("cPriceSource")),
                "cPriceRule": text(ln.get("cPriceRule")),
            }
            entry: Row = {
                "iLine": n,
                "cProduct": ln.get("cProduct", ""),
                "dQty": text(ln.get("dQty")),
                "cUOM": text(ln.get("cUOM")),
                "before": before,
                "after": dict(before),
                "lRepriced": False,
                "lChanged": False,
                "reason": "",
            }
            out.append(entry)
            if before["cPriceSource"] == MANUAL and n not in chosen:
                entry["reason"] = MANUAL
                continue
            p = self.price(customer_code, ln.get("cProduct", ""), ln.get("dQty") or 1, ln.get("cUOM", ""), on, currency)
            if not text(p["dPrice"]):
                entry["reason"] = NO_PRICE_IN_CURRENCY
                continue
            after = {
                "dPrice": p["dPrice"],
                "dDiscountPct": p["dDiscountPct"] or "0",
                "cPriceSource": p["cPriceSource"],
                "cPriceRule": p["cPriceRule"],
            }
            entry["after"], entry["lRepriced"] = after, True
            entry["lChanged"] = number(after["dPrice"]) != number(before["dPrice"]) or number(
                after["dDiscountPct"]
            ) != number(before["dDiscountPct"])
        return out
