"""The customers, the price lists and the sales invoices."""

from __future__ import annotations

from ..model import Area, Op, P, crud, load_examples, obj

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
                    "dPrice": "decimal The price list's when empty.",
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
    "400 inactive/cCustomer",
    "400 unknown_ref/cShipTo",
    "400 unknown_ref/cWarehouse",
    "400 invalid_choice/cLang",
    "400 unknown_ref/lines",
    "400 not_sellable/lines",
    "400 positive/lines",
    "400 negative/lines",
    "400 out_of_range/lines",
    "400 below_min_price/lines",
    "400 no_tax_rate/lines",
    "400 required/cOrigInvoice",
    "400 before_invoice/dDate",
    "400 not_invoiced/lines",
    "400 over_credit/lines",
    "400 above_invoice_price/lines",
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
                    description="A customer with its `addresses` (one is the default ship-to) and `contacts`.",
                    create_errors=(
                        "400 unknown_ref",
                        "400 unknown_ref/cWarehouse",
                        "400 unknown_ref/cPriceList",
                        "400 out_of_range/dDiscountPct",
                        "400 invalid_email",
                        "400 required/addresses",
                        "400 duplicate/addresses",
                        "400 one_default/addresses",
                        "400 required/contacts",
                    ),
                ),
                *crud(
                    "/api/price-lists",
                    "/api/price-lists/<path:key>",
                    "a price list",
                    "price lists",
                    description="A price list: prices per product, unit and minimum quantity (`lines`), and "
                    "discounts per category (`discounts`), valid between two dates.",
                    create_errors=(
                        "400 invalid_range/dEndDate",
                        "400 unknown_ref/lines",
                        "400 not_sellable/lines",
                        "400 no_conversion/lines",
                        "400 duplicate/lines",
                        "400 unknown_ref/discounts",
                        "400 duplicate/discounts",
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
                        "400 required/product",
                        "400 invalid_date/date",
                        "400 unknown_ref/customer",
                        "400 positive/qty",
                        "400 no_conversion/uom",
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
                    "Prices, discounts, taxes and totals of an invoice being edited, without saving it.",
                    body=SALES_INVOICE,
                    errors=LINE_ERRORS,
                ),
                Op(
                    "POST /api/sales-invoices",
                    "Create a sales invoice",
                    "Creates a draft invoice (or credit note). Prices come from the customer's price list unless sent.",
                    status=201,
                    body=SALES_INVOICE,
                    errors=("400 required/cCustomer", *LINE_ERRORS),
                ),
                Op(
                    "GET /api/sales-invoices/<int:no>",
                    "Read a sales invoice",
                    "One invoice with its lines and, once posted, its stock allocations.",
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
                    "Changes a draft invoice. The lines sent replace its lines.",
                    path_params=NO,
                    body=SALES_INVOICE,
                    errors=(*LINE_ERRORS, "409 posted"),
                ),
                Op(
                    "DELETE /api/sales-invoices/<int:no>",
                    "Delete a sales invoice",
                    "Deletes a draft invoice.",
                    path_params=NO,
                    errors=("409 posted",),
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
                    "It checks everything first, like `check`: the first problem is the error (400, `detail` names "
                    "the line) and nothing moves. 409 `posted` when it is no longer a draft.",
                    path_params=NO,
                    errors=(
                        *LINE_ERRORS,
                        "400 no_lines/lines",
                        "400 required/cWarehouse",
                        "400 no_conversion/lines",
                        "400 insufficient_stock/lines",
                        "400 insufficient_released/lines",
                        "400 over_return/lines",
                        "409 posted",
                    ),
                ),
                Op(
                    "POST /api/sales-invoices/<int:no>/credit",
                    "Credit a sales invoice",
                    "Creates a draft credit note of a posted invoice, with the quantities not credited yet.",
                    path_params=NO,
                    status=201,
                    errors=("409 not_posted", "409 fully_credited"),
                ),
                Op(
                    "GET /api/sales-invoices/<int:no>/print",
                    "Print a sales invoice",
                    "The invoice as an HTML page ready to print (company profile, logo, customer, lines, taxes).",
                    path_params=NO,
                    params=(P("lang", "Language (the invoice's by default).", enum=("fr", "en")),),
                    media="text/html",
                    response_description="The HTML page.",
                ),
            ],
            examples=sales,
        ),
    ]
