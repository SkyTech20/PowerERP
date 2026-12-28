"""The customers, the price lists and the sales invoices."""

from __future__ import annotations

from ..model import (
    IDEMPOTENCY_ERRORS,
    IDEMPOTENCY_KEY,
    IF_MATCH,
    VERSION_ERRORS,
    Area,
    Op,
    P,
    crud,
    load_examples,
    obj,
)

SALES_INVOICE = obj(
    {
        "cType": ("invoice", "credit"),
        "cCustomer": "string",
        "dDate": "date",
        "cCustomerPO": "string",
        "cShipTo": "string A ship-to address of the customer (its default when empty).",
        "cWarehouse": "string The warehouse that ships (the customer's when empty).",
        "cLang": ("fr", "en"),
        "cOrigInvoice": "string The invoice a credit note credits.",
        "cNotes": "string",
        "lines": {
            "type": "array",
            "items": obj(
                {
                    "cProduct": "string",
                    "cDescription": "string",
                    "dQty": "decimal",
                    "cUOM": "string",
                    "dPrice": "decimal The price resolver's when empty (customer list, tier list, base price).",
                    "dDiscountPct": "decimal",
                    "cGL": "string",
                    "cCC1": "string",
                    "cCC2": "string",
                    "cProject": "string",
                }
            ),
        },
    },
    ("cCustomer", "dDate"),
)
LINE_ERRORS = (
    "422 inactive/cCustomer",
    "422 unknown_ref/cShipTo",
    "422 unknown_ref/cWarehouse",
    "422 invalid_choice/cLang",
    "422 unknown_ref/lines",
    "422 not_sellable/lines",
    "422 positive/lines",
    "422 negative/lines",
    "422 out_of_range/lines",
    "422 below_min_price/lines",
    "422 no_tax_rate/lines",
    "422 required/cOrigInvoice",
    "422 before_invoice/dDate",
    "422 not_invoiced/lines",
    "422 over_credit/lines",
    "422 over_credit_amount/lines",
    "422 above_invoice_price/lines",
)
NO = {"no": "The invoice number (`iNo`)."}


def areas() -> list[Area]:
    sales = load_examples("sales")
    return [
        Area(
            "Customers and prices",
            "The customers (addresses, contacts, terms, tax group, price list) and the price lists with their "
            "quantity breaks and discounts (*Sales > Customers*, *Sales > Price lists*).",
            [
                *crud(
                    "/api/customers",
                    "/api/customers/<path:key>",
                    "a customer",
                    "customers",
                    description="A customer with its `addresses` (one is the default ship-to) and `contacts`.\n\n"
                    "Customers v2 (decision 0041 §2.2): `cStatus` (`prospect`, `active`, `on_hold`, `archived`; "
                    "`lActive` is false only when archived, and a change of `lActive` alone archives / reactivates), "
                    "`cCurrency` (the company's when empty; 409 `currency_in_use` while the customer has an open "
                    "document), `cExternalId` (unique), `cSalesperson` / `cTeam` (record scope: a user whose role is "
                    "`own` sees only its customers and the unassigned ones, the others answer 404), credit limit and "
                    "hold. Read only: `cEmailNorm`, `cNameNorm`, `cMergedInto`, `iVersion` (send it back with a PUT: "
                    "another value is 409 `stale_version`). A contact keeps its `cUid` (send it back); `lBilling` "
                    "(alias `lInvoices` for one release), `lPurchasing`, `lPrimary`. An empty `cCode` (or the preview "
                    "of *Next customer code*) takes the next automatic code (`C-00001`).",
                    create_errors=(
                        "422 unknown_ref",
                        "422 unknown_ref/cWarehouse",
                        "422 unknown_ref/cPriceList",
                        "422 out_of_range/dDiscountPct",
                        "422 invalid_email",
                        "422 invalid_choice/cStatus",
                        "422 invalid_value/cCurrency",
                        "422 negative/dCreditLimit",
                        "422 required/cCreditHoldReason",
                        "422 required/addresses",
                        "422 duplicate/addresses",
                        "422 one_default/addresses",
                        "422 required/contacts",
                        "422 one_primary/contacts",
                        "409 duplicate/cExternalId",
                        "409 conflict/cCode",
                        "409 limit_reached/contacts",
                    ),
                    update_errors=(
                        "409 limit_reached/contacts",
                        "409 stale_version/iVersion",
                        "409 currency_in_use/cCurrency",
                        "422 invalid_value/iVersion",
                    ),
                ),
                Op(
                    "GET /api/v1/customers/duplicates",
                    "Possible duplicates",
                    "The customers that may be the same as an e-mail and / or a name (a warning, never a block): the "
                    "same normalized e-mail (the customer's or one of its contacts'), or a normalized name (no "
                    "accents, punctuation or `inc` / `ltée` / `ltd` / `llc`) with a trigram similarity of 0.6 or "
                    "more. Merged customers are left out; only the customers of the caller's record scope.",
                    params=(
                        P("email", "An e-mail address."),
                        P("name", "A customer name."),
                        P("exclude", "A customer code to leave out (the one being edited)."),
                    ),
                    response=[
                        {
                            "cCode": "MAPLE-FOODS",
                            "cName": "Maple Foods Distribution Ltd.",
                            "cEmail": "ap@maplefoods.example",
                            "cStatus": "active",
                            "cSalesperson": "",
                            "lEmail": False,
                            "lName": True,
                            "dScore": "0.82",
                        }
                    ],
                    errors=("422 required/email",),
                ),
                Op(
                    "GET /api/v1/crm/contacts",
                    "Contacts",
                    "The contacts of the customers that are not archived, of the caller's record scope (permission "
                    "`crm.contacts:view`). Read only: a contact is changed in its customer (`PUT /api/customers/<key>`). "
                    "`cContact` is its name (`cName` in the customer).",
                    params=(
                        P("q", "The contacts whose name, title, phone, e-mail, customer code or name contains this."),
                        P("customer", "The contacts of this customer (its code)."),
                        P("page", "The page, from 1.", type="integer"),
                        P("size", "Contacts per page (25 by default, 200 at most).", type="integer"),
                        P(
                            "sort",
                            "`cContact` (default), `cTitle`, `cPhone`, `cEmail`, `cCustomer` or `cCustomerName`; `-` in "
                            "front: descending.",
                        ),
                    ),
                    response={
                        "total": 1,
                        "page": 1,
                        "size": 25,
                        "items": [
                            {
                                "cUid": "6f1d2c3b-0e8a-4f1d-9d6f-5f0c7a522b1e",
                                "cContact": "Julie Tremblay",
                                "cTitle": "Buyer",
                                "cPhone": "418-555-0143",
                                "cMobile": "418-555-0199",
                                "cEmail": "julie@tremblay.example.com",
                                "cCustomer": "C0012",
                                "cCustomerName": "Usinage Tremblay inc.",
                                "lBilling": False,
                            }
                        ],
                    },
                    errors=(
                        "422 invalid_choice/sort",
                        "422 invalid_value/q",
                        "422 invalid_value/page",
                        "422 invalid_value/size",
                    ),
                ),
                Op(
                    "GET /api/v1/customers/next-code",
                    "Next customer code",
                    "The code the next customer created without a code would get (the company's prefix and digits, "
                    "*Company profile*): a preview, the number is taken only when the customer is saved.",
                    response={"cCode": "C-00001"},
                ),
                *crud(
                    "/api/price-lists",
                    "/api/price-lists/<path:key>",
                    "a price list",
                    "price lists",
                    description="A price list: prices per product, unit and minimum quantity (`lines`), and "
                    "discounts per category (`discounts`), valid between two dates.\n\n"
                    "Decision 0041 §3: `cKind` `customer` (a customer's own prices, `cPriceList` of the customer) or "
                    "`tier` (quantity tiers: `cTierList` of the customer, else `cDefaultTierList` of the company "
                    "profile); `cCurrency` (the company's when empty): the list prices only the documents in that "
                    "currency. Each line has its own `dStartDate` / `dEndDate` (empty = open, days of the company's "
                    "time zone). Two lines of the same product, unit and `dMinQty` whose dates overlap are refused "
                    "(422 `price_overlap/lines`, `detail` = the line numbers). A list used by customers keeps its "
                    "kind (422 `invalid_choice/cKind`). Plan: Team and up (`sales.pricing_advanced`).",
                    create_errors=(
                        "422 invalid_range/dEndDate",
                        "422 invalid_range/lines",
                        "422 invalid_value/cCurrency",
                        "422 invalid_choice/cKind",
                        "422 unknown_ref/lines",
                        "422 not_sellable/lines",
                        "422 no_conversion/lines",
                        "422 price_overlap/lines",
                        "422 unknown_ref/discounts",
                        "422 duplicate/discounts",
                    ),
                ),
                Op(
                    "GET /api/pricing",
                    "Price of a product",
                    "The price a customer pays for a quantity of a product on a day: the list price, the discount and "
                    "the net price, with where each comes from.",
                    params=(
                        P("product", "The product.", required=True),
                        P("customer", "The customer (its price list and discount)."),
                        P("qty", "The quantity (the quantity breaks).", type="number"),
                        P("uom", "The unit (the product's sales unit by default)."),
                        P("date", "The day (today by default).", type="date"),
                    ),
                    errors=(
                        "422 required/product",
                        "422 invalid_date/date",
                        "422 unknown_ref/customer",
                        "422 positive/qty",
                        "422 no_conversion/uom",
                        "422 ambiguous_price/product",
                    ),
                ),
                Op(
                    "GET /api/v1/pricing/resolve",
                    "Resolve a price",
                    "The price of a document line (decision 0041 §3), first match wins: the customer's own list, "
                    "then its tier list (the customer's, else the company's default), then the item's base price. "
                    "Only lists in the document's `currency`, valid on `date` (lines included) and lines whose "
                    "minimum quantity is reached (the highest first). Without the plan feature "
                    "`sales.pricing_advanced` (Free) only the base price. An item whose base price is in another "
                    "currency has no price (`noPrice`, warning `no_price_in_currency`): the document needs a typed "
                    "price. `source` is `customer_list`, `tier_list` or `base`; `rule` the rule shown on the line. "
                    "Quotes, orders and invoices use the same resolver.",
                    params=(
                        P("item", "The item (product code).", required=True),
                        P("customer", "The customer (its lists, discount and currency)."),
                        P("qty", "The quantity (the quantity breaks).", type="number"),
                        P("uom", "The unit (the item's sales unit by default)."),
                        P("date", "The document date (today in the company's time zone by default).", type="date"),
                        P("currency", "The document currency (the customer's, else the company's, by default)."),
                    ),
                    response={
                        "price": "90.00",
                        "discountPct": "",
                        "netPrice": "90.00",
                        "source": "customer_list",
                        "rule": "CUST-C01 #1, 2026-12-01..2026-12-31, min 0",
                        "priceList": "CUST-C01",
                        "customer": "C01",
                        "item": "P100",
                        "qty": "12",
                        "uom": "UN",
                        "date": "2026-12-15",
                        "currency": "CAD",
                        "listPrice": "100.00",
                        "discountSource": "",
                        "belowMinPrice": False,
                        "noPrice": False,
                        "warnings": [],
                    },
                    errors=(
                        "422 required/product",
                        "422 unknown_ref/product",
                        "422 invalid_date/date",
                        "422 invalid_value/currency",
                        "422 unknown_ref/customer",
                        "422 positive/qty",
                        "422 no_conversion/uom",
                        "422 ambiguous_price/product",
                    ),
                ),
            ],
            examples=sales,
        ),
        Area(
            "Sales invoices",
            "Sales invoices and credit notes (*Sales > Invoices*). Posting an invoice takes the goods out of the "
            "stock and gives it its number; a credit note brings them back.",
            [
                Op(
                    "GET /api/sales-invoices",
                    "List sales invoices",
                    "The invoices and credit notes without their lines, with `iLines`.",
                    paged="list",
                    search=("iNo", "cInvoiceNo", "cOrigInvoice", "cCustomer", "cCustomerName", "cCustomerPO", "dDate"),
                ),
                Op(
                    "POST /api/sales-invoices/calc",
                    "Calculate a sales invoice",
                    "Prices, discounts, taxes and totals of an invoice being edited, without saving it. `cPricedFor` "
                    "(optional): the code of the customer the prices sent were made for; when `cCustomer` is another "
                    "one, the lines are priced again as in the update, and `customerChange` says how (decision 0050). "
                    "Send `cPriceSource` = `manual` on a line whose price you change, or leave `cPricedFor` out.",
                    body=SALES_INVOICE,
                    errors=LINE_ERRORS,
                ),
                Op(
                    "POST /api/sales-invoices",
                    "Create a sales invoice",
                    "Creates a draft invoice (or credit note). Prices come from the customer's price list unless sent. "
                    "`cTermCode`: the customer's when empty, else a term of the company or `N<days>`.\n\n"
                    "Send an `Idempotency-Key` to retry safely (decision 0042).",
                    params=(IDEMPOTENCY_KEY,),
                    status=201,
                    body=SALES_INVOICE,
                    errors=("422 required/cCustomer", "422 unknown_ref/cTermCode", *LINE_ERRORS, *IDEMPOTENCY_ERRORS),
                ),
                Op(
                    "GET /api/sales-invoices/<int:no>",
                    "Read a sales invoice",
                    "One invoice with its lines and, once posted, its stock allocations. `cCurrency` is the "
                    "currency of its amounts (the customer's when it was created, else the company's; a credit note: "
                    "its invoice's), rounded to that currency's decimals; the tax of each line is rounded, then "
                    "summed per tax code (decision 0041). `dDueDate` is set when it is posted, from its payment term. "
                    "The header `ETag` is its version (`iVersion`), for `If-Match`.",
                    path_params=NO,
                ),
                Op(
                    "POST /api/sales-invoices/<int:no>/calc",
                    "Calculate a saved sales invoice",
                    "Like the calculation of a new invoice, for an invoice being changed.",
                    path_params=NO,
                    body=SALES_INVOICE,
                    errors=LINE_ERRORS,
                ),
                Op(
                    "PUT /api/sales-invoices/<int:no>",
                    "Update a sales invoice",
                    "Changes a draft invoice. The lines sent replace its lines. With `If-Match` (or `iVersion` in "
                    "the body), refused with 409 `stale_version` when another request changed it since that version. "
                    "Answers the invoice with its new `ETag`.\n\n"
                    "Another `cCustomer` (decision 0050): the currency, language, ship-to, taxes and terms become the "
                    "new customer's and the lines are priced again; a price typed by hand is kept only in the same "
                    "currency; a line without a price in the new currency is refused (422 `required` / `lines`). The "
                    "answer then has `customerChange`: `cFrom`, `cTo`, `cCurrencyFrom`, `cCurrencyTo`, `kept` (line "
                    "numbers), `header` (`cField`, `before`, `after`: the header fields replaced) and `lines` (`iLine`, `cProduct`, `cAction` = `repriced` / `kept` / `no_price`, "
                    "`before`, `after`).\n\n"
                    "A draft is answered with `cPricedFor`, the customer its prices were made for; sent back, it says whose "
                    "prices the lines carry. Send `cPriceSource` = `manual` on a line whose price you change, or leave `cPricedFor` out.",
                    path_params=NO,
                    params=(IF_MATCH,),
                    body=SALES_INVOICE,
                    errors=(*LINE_ERRORS, "422 unknown_ref/cTermCode", "409 posted", *VERSION_ERRORS),
                ),
                Op(
                    "DELETE /api/sales-invoices/<int:no>",
                    "Delete a sales invoice",
                    "Deletes a draft invoice (with `If-Match`: only that version of it).",
                    path_params=NO,
                    params=(IF_MATCH,),
                    errors=("409 posted", *VERSION_ERRORS),
                ),
                Op(
                    "POST /api/sales-invoices/<int:no>/check",
                    "Check before posting",
                    "The stock each line would take (`allocations`: location, lot, quantity) and the `problems` that "
                    "stop the posting (not enough stock...). Changes nothing.",
                    path_params=NO,
                ),
                Op(
                    "POST /api/sales-invoices/<int:no>/post",
                    "Post a sales invoice",
                    "Gives the invoice its number, takes the goods out of the stock (first expiry, first in) and "
                    "freezes it. A credit note brings the goods back.\n\n"
                    "It checks everything first, like `check`: the first problem is the error (422, `detail` names "
                    "the line) and nothing moves. 409 `posted` when it is no longer a draft. Stores its due date "
                    "(`dDueDate`) from its payment term. With `If-Match`, only that version is posted.\n\n"
                    "On a plan with a quota of issued invoices (Free: 5 a month, decision 0040 §6) an invoice takes one "
                    "unit when it is posted (a credit note none): 409 `quota_exhausted` when none is left, the invoice "
                    "stays a draft.",
                    path_params=NO,
                    params=(IF_MATCH,),
                    errors=(
                        *LINE_ERRORS,
                        "409 quota_exhausted/invoices",
                        "422 no_lines/lines",
                        "422 required/cWarehouse",
                        "422 no_conversion/lines",
                        "422 insufficient_stock/lines",
                        "422 insufficient_released/lines",
                        "422 over_return/lines",
                        "409 posted",
                        *VERSION_ERRORS,
                    ),
                ),
                Op(
                    "POST /api/sales-invoices/<int:no>/credit",
                    "Credit a sales invoice",
                    "Creates a draft credit note of a posted invoice, with what is left to credit: the quantities not "
                    "returned yet, at the price left after the price adjustments (a line with `lReturn` false and a "
                    "net price below the invoice's credits an amount only, decision 0050). When all the goods of a line came "
                    "back at a lower price, the amount kept back then is proposed too, on a line without return whose "
                    "number is in `keptBack`: delete it to keep that amount.\n\n"
                    "Send an `Idempotency-Key` to retry safely: the same key with the same request answers the same "
                    "draft again (header `Idempotent-Replayed: true`) instead of a second one (decision 0042).",
                    path_params=NO,
                    params=(IDEMPOTENCY_KEY,),
                    status=201,
                    errors=("409 not_posted", "409 fully_credited", *IDEMPOTENCY_ERRORS),
                ),
                Op(
                    "POST /api/v1/sales-invoices/<int:no>/reprice",
                    "Reprice a draft invoice",
                    "Prices the lines of a draft invoice again through the price resolver (decision 0041 §3), never "
                    'automatically. `{"confirm": false}` (default) answers the before / after of each line and the '
                    'totals and saves nothing; `{"confirm": true, "iVersion": n}` (or `If-Match`) applies it '
                    "(409 `stale_version` when the invoice changed). Lines with a `manual` price are kept unless their "
                    "number (1-based) is listed in `lines`; a line with no price in the invoice's currency keeps its "
                    "price. A posted invoice or a credit note is never repriced (409 `invalid_state`, `detail` = "
                    "`posted` / `credit`). Plan: Team and up (`sales.pricing_advanced`).",
                    path_params=NO,
                    params=(IF_MATCH,),
                    body=obj(
                        {
                            "confirm": "boolean false: the preview; true: apply.",
                            "iVersion": "integer The version read (required with confirm).",
                            "lines": {"type": "array", "items": {"type": "integer"}},
                        }
                    ),
                    request={"confirm": True, "iVersion": 3, "lines": []},
                    response={
                        "iNo": 12,
                        "confirmed": False,
                        "iVersion": 3,
                        "cCurrency": "CAD",
                        "dTotalBefore": "1241.73",
                        "dTotalAfter": "1310.71",
                        "lines": [
                            {
                                "iLine": 1,
                                "cProduct": "P100",
                                "dQty": "12",
                                "cUOM": "UN",
                                "before": {
                                    "dPrice": "90.00",
                                    "dDiscountPct": "0",
                                    "cPriceSource": "customer_list",
                                    "cPriceRule": "CUST-C01 #1, 2026-12-01..2026-12-10, min 0",
                                },
                                "after": {
                                    "dPrice": "95.00",
                                    "dDiscountPct": "0",
                                    "cPriceSource": "tier_list",
                                    "cPriceRule": "TIERS #1, min 10",
                                },
                                "lRepriced": True,
                                "lChanged": True,
                                "reason": "",
                            }
                        ],
                    },
                    errors=(
                        *LINE_ERRORS,
                        "422 invalid_value/lines",
                        "422 required/lines",
                        "422 required/iVersion",
                        "409 invalid_state/cStatus",
                        "409 invalid_state/cType",
                        *VERSION_ERRORS,
                    ),
                ),
                Op(
                    "GET /api/sales-invoices/<int:no>/print",
                    "Print a sales invoice",
                    "The invoice as an HTML page ready to print (company profile, logo, customer, lines, taxes). With "
                    "`format=pdf`: the same invoice as a PDF (`application/pdf`, shared print templates, decision 0041 "
                    "§4.6; a draft carries the DRAFT / BROUILLON watermark; not stored).",
                    path_params=NO,
                    params=(
                        P("lang", "Language (the invoice's by default).", enum=("fr", "en")),
                        P("format", "html (default): the page to print; pdf: a PDF file.", enum=("html", "pdf")),
                    ),
                    media="text/html",
                    response_description="The HTML page (`format=pdf`: the PDF, `application/pdf`).",
                    errors=("422 invalid_choice/format", "503 pdf_unavailable"),
                ),
            ],
            examples=sales,
        ),
        Area(
            "Currencies and payment terms",
            "The money masters of the sales documents (decision 0041): the currencies with the decimals their "
            "amounts are rounded to, and the payment terms that give an invoice its due date. New routes: under "
            "`/api/v1` only. A company with no row for a currency or a term uses the standard one (CAD, USD, EUR "
            "with 2 decimals; DUE, N15, N30, N45, N60, EOM30).",
            [
                *crud(
                    "/api/v1/currencies",
                    "/api/v1/currencies/<path:key>",
                    "a currency",
                    "currencies",
                    description="A currency: its ISO 4217 code (`cCode`, 3 letters), names and `iDecimals` (0 to 4).",
                    create_errors=("422 invalid_value/cCode", "422 required/cDescFR", "422 out_of_range/iDecimals"),
                    update_errors=("422 required/cDescFR", "422 out_of_range/iDecimals"),
                ),
                *crud(
                    "/api/v1/payment-terms",
                    "/api/v1/payment-terms/<path:key>",
                    "a payment term",
                    "payment terms",
                    description="A payment term: an invoice is due `iDays` after its date (`cBasis` `invoice_date`) "
                    "or after the last day of its month (`end_of_month`).",
                    create_errors=("422 required/cDescFR", "422 out_of_range/iDays", "422 invalid_choice/cBasis"),
                    update_errors=("422 required/cDescFR", "422 out_of_range/iDays", "422 invalid_choice/cBasis"),
                ),
            ],
        ),
    ]
