"""The catalogue (units, conversions, categories, products), the warehouses and locations, the stock, the counts and
the replenishment."""

from __future__ import annotations

from ..model import IDEMPOTENCY_ERRORS, IDEMPOTENCY_KEY, Area, Op, P, crud, load_examples, obj

MOVE_TYPES = ("IN", "OUT", "TRF", "ADJ", "RSV")
VARIANCE_KINDS = ("standard_price", "negative_stock", "standard_change", "method_change")
NO = {"no": "The number (`iNo`)."}


def areas() -> list[Area]:
    inv = load_examples("inventory")
    return [
        Area(
            "Catalog",
            "Units of measure and their conversions, product categories and products (*Inventory > Products*, "
            "*Administration > Units*). A product keeps its stock in one unit; its purchase and sales units need a "
            "conversion to it.",
            [
                *crud(
                    "/api/uom",
                    "/api/uom/<path:key>",
                    "a unit",
                    "units of measure",
                    description="A unit of measure (`cType`: count, weight, length, area, volume, time).",
                ),
                *crud(
                    "/api/uom-conversions",
                    "/api/uom-conversions/<path:key>",
                    "a unit conversion",
                    "unit conversions",
                    description="A conversion between two units: 1 `cFromUOM` = `dFactor` `cToUOM`.",
                    create_errors=(
                        "422 unknown_ref",
                        "422 same_unit/cToUOM",
                        "422 positive/dFactor",
                        "422 conversion_exists/cToUOM",
                    ),
                ),
                Op(
                    "GET /api/uom-conversions/factor",
                    "Conversion factor",
                    "How many `to` units make one `from` unit, through the conversions of the product when given, "
                    "then the general ones (also through an intermediate unit).",
                    params=(
                        P("from", "Unit to convert from.", required=True, example="KG"),
                        P("to", "Unit to convert to.", required=True, example="G"),
                        P("product", "The product (its own conversions first)."),
                    ),
                    errors=("422 no_conversion/to",),
                ),
                Op(
                    "POST /api/uom-conversions/standard",
                    "Add the standard units",
                    "Adds the standard units and conversions that are missing (kg, g, l, ml, m, cm...). Answers how "
                    "many were added.",
                ),
                *crud(
                    "/api/categories",
                    "/api/categories/<path:key>",
                    "a category",
                    "product categories",
                    description="A product category, in a tree (`cParent`).",
                    create_errors=("422 invalid_ref/cParent", "422 unknown_ref/cParent", "422 category_cycle/cParent"),
                ),
                *crud(
                    "/api/item-attributes",
                    "/api/item-attributes/<path:key>",
                    "an item attribute",
                    "item attributes",
                    description="An attribute of the variants (size, colour) and its `values` (`cCode`, `cDescFR`, "
                    "`cDescEN`, `iSeq`), decision 0041 §3. The codes are letters, digits, `.`, `_` and `-` (they "
                    "make the codes of the variants). An attribute, or a value, that a variant names cannot go.",
                    create_errors=(
                        "422 invalid_value/cCode",
                        "422 required/cDescFR",
                        "422 invalid_value/values",
                        "422 duplicate/values",
                    ),
                    update_errors=(
                        "422 required/cDescFR",
                        "422 invalid_value/values",
                        "422 duplicate/values",
                        "409 in_use/values",
                    ),
                ),
                *crud(
                    "/api/products",
                    "/api/products/<path:key>",
                    "a product",
                    "products",
                    description="A product: units, costs, lot and serial control, suppliers (`lines`) and unit "
                    "`conversions` of its own.\n\n"
                    "Catalog v2 (decision 0041 §3): `cUPC` is a GTIN-8, 12, 13 or 14 with its check digit, unique in "
                    "the company (a barcode stored before is only checked when it changes). A template (`lTemplate`) "
                    "is not stocked, sold or bought itself; a variant names its template (`cTemplate`) and one value "
                    "of each attribute (`variant_values`: `cAttribute`, `cValue`, see `/api/item-attributes`), a "
                    "combination (`cCombinationKey`, read only) no other variant of the template has. An archived "
                    "product (`cStatus` inactive or discontinued) stays on the documents made before.\n\n"
                    "Costs and margins (`dStdCost`, `dAvgCost`, `dLastCost`, `dMarginPct`, `dStockValue`, the "
                    "`dPurchasePrice` of the supplier lines and the `dValue` of the stock by warehouse) are answered "
                    "only to a caller with `inv.items:cost`; without it they are left out of every answer and a save "
                    "keeps the stored ones.\n\n"
                    "`iVersion` goes up on every change of the product (not on a movement of its stock): send back the "
                    "one you read, an older one is refused. The stock unit cannot change once the product moved, and "
                    "lot or serial control is not turned on over stock kept without one. Changing the standard cost or "
                    "the costing method with stock on hand records a stock value variance (decision 0048).",
                    create_errors=(
                        "422 unknown_ref",
                        "422 unknown_ref/lines",
                        "422 unknown_ref/conversions",
                        "422 same_unit/conversions",
                        "422 duplicate/conversions",
                        "422 positive/conversions",
                        "422 no_conversion",
                        "422 invalid_value/cUPC",
                        "409 duplicate/cUPC",
                        "422 unknown_ref/cTemplate",
                        "422 invalid_value/cTemplate",
                        "422 invalid_value/lTemplate",
                        "422 required/variant_values",
                        "422 unknown_ref/variant_values",
                        "422 duplicate/variant_values",
                        "409 duplicate/variant_values",
                        "409 in_use/lTemplate",
                        "422 negative/dStdCost",
                    ),
                    update_errors=(
                        "409 unit_in_use/cStockUOM",
                        "409 stock_without_lot/lLotControl",
                        "409 stock_without_serial/lSerialControl",
                        "409 stale_version/iVersion",
                        "422 invalid_value/iVersion",
                    ),
                ),
                Op(
                    "GET /api/v1/items/by-barcode/<path:code>",
                    "Find a product by its barcode",
                    "The product whose `cUPC` is this barcode (spaces left out), as `GET /api/products/<code>` "
                    "answers it (costs only with `inv.items:cost`). 404 `not_found` when no product of the company "
                    "has it.",
                    path_params={"code": "The barcode (GTIN)."},
                ),
                Op(
                    "POST /api/v1/items/<path:code>/variants",
                    "Generate the variants of a template",
                    "Makes the variants of the template `code` for every combination of the values sent that it "
                    "does not have yet: code `<template>-<value>-<value>...` (attributes in code order), a copy of "
                    "the template (units, prices, taxes, suppliers) with the descriptions of the values added. "
                    "An empty list takes every value of the attribute. Answers the variants made (list rows; empty "
                    "when every combination exists). Send an `Idempotency-Key` to retry safely (decision 0042).",
                    path_params={"code": "The template product."},
                    params=(IDEMPOTENCY_KEY,),
                    status=201,
                    body=obj({"attributes": "object Attribute code -> list of value codes ([] = every value)."}),
                    request={"attributes": {"COLOR": ["RED", "BLUE"], "SIZE": []}},
                    response=[
                        {
                            "cCode": "TSHIRT-RED-M",
                            "cTemplate": "TSHIRT",
                            "cCombinationKey": "COLOR=RED;SIZE=M",
                            "cDescFR": "T-shirt Rouge, Moyen",
                            "dQtyOnHand": "0",
                        }
                    ],
                    errors=(
                        "422 invalid_value/lTemplate",
                        "422 required/attributes",
                        "422 unknown_ref/attributes",
                        "422 invalid_value/attributes",
                        "422 duplicate/attributes",
                        "422 out_of_range/attributes",
                        "409 duplicate/cCode",
                        *IDEMPOTENCY_ERRORS,
                    ),
                ),
                Op(
                    "POST /api/products/unit-check",
                    "Check the units of a product",
                    "The units of a product being edited (purchase, sales) that have no conversion to its stock unit. "
                    "Saving refuses them.",
                    body=obj(
                        {
                            "cStockUOM": "string",
                            "cPurchaseUOM": "string",
                            "cSalesUOM": "string",
                            "conversions": {"type": "array", "items": obj({"cUOM": "string", "dFactor": "decimal"})},
                        }
                    ),
                ),
            ],
            examples=inv,
        ),
        Area(
            "Warehouses",
            "Warehouses, their locations (zone-aisle-rack-level) and the stock parameters per product and "
            "warehouse (*Inventory > Warehouses*).",
            [
                *crud(
                    "/api/warehouses",
                    "/api/warehouses/<path:key>",
                    "a warehouse",
                    "warehouses",
                    description="A warehouse. `lUseLocations`: its stock is kept per location; `cReceivingLoc` and "
                    "`cShippingLoc` are locations of the warehouse. `iVersion` goes up on every change: send back the one "
                    "you read, an older one is refused.",
                    create_errors=(
                        "422 unknown_ref",
                        "422 wrong_location_type",
                        "422 blocked_location",
                        "409 stock_without_location/lUseLocations",
                    ),
                    update_errors=("409 stale_version/iVersion", "422 invalid_value/iVersion"),
                ),
                Op(
                    "POST /api/warehouses/<code>/generate-locations",
                    "Generate locations",
                    "Creates the locations of a range: zone x aisles x racks x levels (x bins). With `preview=1`, "
                    "only answers what would be created (200); else creates them (201). Existing codes are skipped.",
                    path_params={"code": "The warehouse."},
                    params=(P("preview", "`1`: only count and list the codes.", enum=("1",)),),
                    body=obj(
                        {
                            "cZone": "string",
                            "cAisleFrom": "string",
                            "cAisleTo": "string",
                            "cRackFrom": "string",
                            "cRackTo": "string",
                            "cLevelFrom": "string",
                            "cLevelTo": "string",
                            "cBinFrom": "string",
                            "cBinTo": "string",
                            "cType": ("picking", "reserve", "receiving", "shipping", "quarantine", "staging"),
                        },
                        ("cAisleFrom",),
                    ),
                    errors=(
                        "422 required/cAisleFrom",
                        "422 bad_range",
                        "422 too_many_locations/cAisleFrom",
                        "422 invalid_choice/cType",
                    ),
                ),
                *crud(
                    "/api/locations",
                    "/api/locations/<path:key>",
                    "a location",
                    "locations",
                    description="A location of a warehouse (`cWarehouse` + `cCode`).",
                    create_errors=("422 required/cCode", "409 stock_without_location/cWarehouse"),
                    update_errors=(
                        "409 warehouse_default_location/cType",
                        "409 warehouse_default_location/lBlocked",
                        "409 warehouse_default_location/lActive",
                    ),
                    delete_errors=("409 in_use", "409 warehouse_default_location/cCode"),
                ),
                *crud(
                    "/api/stock-params",
                    "/api/stock-params/<path:key>",
                    "stock parameters",
                    "stock parameters",
                    description="Minimum, maximum and default location of a product in a warehouse (the "
                    "replenishment uses them).",
                    create_errors=("422 unknown_ref/cDefaultLocation", "422 max_below_min/dMaxQty"),
                ),
            ],
            examples=inv,
        ),
        Area(
            "Stock",
            "The stock on hand, its value, and the stock movements (*Inventory > Stock*). Every change of the stock "
            "is a movement: receptions, sales, production and the manual movements below. A movement is never "
            "changed: correct it with another one.",
            [
                Op(
                    "GET /api/inventory/stock",
                    "Stock on hand",
                    "The quantity on hand, reserved and available per product, warehouse, location, lot and serial.",
                    paged="list",
                    search=("cProduct", "cDescFR", "cDescEN", "cLocation", "cLot", "cSerial"),
                    params=(P("zero", "`true` (or `1`, `yes`, `on`): also the lines at zero.", type="boolean"),),
                ),
                Op(
                    "GET /api/inventory/stock/card",
                    "Stock card",
                    "The movements of one line of the stock on hand with the quantity in, out and the running "
                    "balance, over a period.",
                    params=(
                        P("product", "The product.", required=True, example="LAP-14I7"),
                        P("warehouse", "The warehouse.", required=True, example="ENT-01"),
                        P("location", "The location."),
                        P("lot", "The lot."),
                        P("serial", "The serial number."),
                        P("from", "First day.", type="date"),
                        P("to", "Last day.", type="date"),
                        P("type", "Movement types, separated by commas (IN,OUT,...)."),
                    ),
                    errors=("422 required/product", "422 required/warehouse", "422 invalid_choice/type"),
                ),
                Op(
                    "GET /api/inventory/valuation",
                    "Stock valuation",
                    "The value of the stock per product (quantity x average cost) and `totalValue`, the total of the "
                    "search and filters (not only the page). A product at standard cost is valued at it. The cents of "
                    "the roundings are in its largest warehouse: its lines add up to the value of the product.",
                    paged="list",
                    search=("cProduct", "cDescFR", "cDescEN", "cCategory", "cGLInventory"),
                ),
                Op(
                    "GET /api/v1/inventory/value-variances",
                    "Stock value variances",
                    "What the movements of a period are worth and the stock value did not take (decision 0048). `cKind`: "
                    "`standard_price` a receipt at another cost than the standard cost, `negative_stock` a receipt into "
                    "a negative stock, `standard_change` / `method_change` the standard cost or the costing method "
                    "changed with stock on hand (no `iMovement`). For each product, the change of its stock value is "
                    "the sum of the `dValue` of its movements plus the sum of the `dAmount` here (`dStockChange` - "
                    "`dMovementValue`); `dVariance` is the opposite of `dAmount`: above 0, more was paid than what the "
                    "stock shows. The invoice prices are in `/api/invoices/price-variances`, never counted here.",
                    params=(
                        P("from", "First day.", type="date"),
                        P("to", "Last day.", type="date"),
                        P("product", "The product."),
                        P("kind", "The reason.", enum=VARIANCE_KINDS),
                    ),
                    errors=("422 invalid_date/from", "422 invalid_date/to", "422 invalid_choice/kind"),
                ),
                Op(
                    "GET /api/v1/inventory/value-variances/export",
                    "Export the stock value variances (CSV)",
                    "The same lines as a CSV file.",
                    params=(
                        P("from", "First day.", type="date"),
                        P("to", "Last day.", type="date"),
                        P("product", "The product."),
                        P("kind", "The reason.", enum=VARIANCE_KINDS),
                        P("lang", "The language of the header.", enum=("fr", "en")),
                    ),
                    errors=("422 invalid_date/from", "422 invalid_date/to", "422 invalid_choice/kind"),
                ),
                Op(
                    "GET /api/stock-movements",
                    "List stock movements",
                    "Every movement, newest first.",
                    paged="list",
                    search=("cProduct", "cDescFR", "cDescEN", "cDocNo", "cLot", "cSerial", "cReason", "cWarehouse"),
                ),
                Op(
                    "POST /api/stock-movements",
                    "Post a manual movement",
                    "A movement by hand (document `MAN`): `IN` an entry, `OUT` an exit, `TRF` a transfer (to "
                    "`cWhTo` / `cLocTo`), `ADJ` an adjustment (signed quantity), `RSV` a reservation (administrators "
                    "and keys only). Lots and serials follow the product's control. Not before the last count of the "
                    "warehouse. A lot has one expiry date: without `dExpiry` an entry takes the lot's, a transfer always "
                    "does, and another date than the one of the stock on hand gives the whole lot the earliest of the "
                    "two; the answer says so in `warnings` (`lot_expiry_kept`, `lot_expiry_earlier`; `detail` the date "
                    "the lot had).",
                    status=201,
                    body=obj(
                        {
                            "cType": MOVE_TYPES,
                            "cProduct": "string",
                            "dQty": "decimal",
                            "cWarehouse": "string",
                            "cLocation": "string",
                            "cWhTo": "string Transfer: the warehouse to.",
                            "cLocTo": "string Transfer: the location to.",
                            "cLot": "string",
                            "cSerial": "string",
                            "dExpiry": "date",
                            "dUnitCost": "decimal Entry: the unit cost (the average cost when empty).",
                            "dDate": "date",
                            "cReason": "string",
                            "cComment": "string",
                        },
                        ("cType", "cProduct", "dQty", "cWarehouse"),
                    ),
                    errors=(
                        "422 invalid_choice/cType",
                        "422 required/dQty",
                        "422 positive/dQty",
                        "422 not_stocked/cProduct",
                        "422 unknown_ref",
                        "422 blocked_location",
                        "422 same_location/cLocTo",
                        "422 lot_required/cLot",
                        "422 serial_required/cSerial",
                        "422 serial_qty/dQty",
                        "422 required/dExpiry",
                        "422 insufficient_stock/dQty",
                        "422 negative/dUnitCost",
                        "422 insufficient_reserved/dQty",
                        "422 before_count/dDate",
                        "403 forbidden/cType",
                        "409 duplicate/cSerial",
                    ),
                ),
                Op("GET /api/stock-movements/<int:no>", "Read a stock movement", "One movement.", path_params=NO),
                Op(
                    "PUT /api/stock-movements/<int:no>",
                    "Update a stock movement (refused)",
                    "Always 409 `posted`: a movement is never changed; post another one to correct it.",
                    path_params=NO,
                    errors=("409 posted",),
                ),
                Op(
                    "DELETE /api/stock-movements/<int:no>",
                    "Delete a stock movement (refused)",
                    "Always 409 `posted`: a movement is never deleted; post another one to correct it.",
                    path_params=NO,
                    errors=("409 posted",),
                ),
                Op(
                    "GET /api/stock-movements/check-destination",
                    "Can a location receive",
                    "Whether a location can receive a lot of a product (blocked location, a location that holds "
                    'another product or lot...): `{"ok": true}` or `{"ok": false, "error", "detail"}`. The '
                    "save checks it again. With `expiry`, also `warnings`: what the save would say of that date for the "
                    "lot (`lot_expiry_kept`, `lot_expiry_earlier`).",
                    params=(
                        P("product", "The product.", required=True, example="LAP-14I7"),
                        P("warehouse", "The warehouse.", required=True, example="ENT-01"),
                        P("location", "The location.", required=True, example="A-01-01-A"),
                        P("lot", "The lot."),
                        P("expiry", "The expiry date of the stock that comes in.", type="date"),
                    ),
                ),
            ],
            examples=inv,
        ),
        Area(
            "Stock counts",
            "Physical counts (*Inventory > Stock counts*): a count lists the expected quantities of a part of a "
            "warehouse; the counted quantities are entered, then posting it adjusts the stock (`CNT` movements).",
            [
                Op(
                    "GET /api/stock-counts",
                    "List counts",
                    "The counts without their lines.",
                    paged="list",
                    search=("cWarehouse", "cDescription", "cStatus"),
                ),
                Op(
                    "POST /api/stock-counts",
                    "Create a count",
                    "Creates a count of a warehouse, limited to locations and products starting with the prefixes "
                    "given, with the expected quantities at the end of its date (`dDate`, today by default, never later).",
                    status=201,
                    body=obj(
                        {
                            "cWarehouse": "string",
                            "cLocationPrefix": "string",
                            "cProductPrefix": "string",
                            "cDescription": "string",
                            "dDate": "date",
                        },
                        ("cWarehouse",),
                    ),
                    errors=("422 required/cWarehouse", "422 unknown_ref/cWarehouse", "422 future_date/dDate"),
                ),
                Op("GET /api/stock-counts/<int:no>", "Read a count", "One count with its lines.", path_params=NO),
                Op(
                    "PUT /api/stock-counts/<int:no>",
                    "Enter the counted quantities",
                    "Saves the description and the counted quantity of the lines (`dQtyCounted`; empty: not counted).",
                    path_params=NO,
                    body=obj(
                        {
                            "cDescription": "string",
                            "lines": {
                                "type": "array",
                                "items": obj(
                                    {
                                        "cProduct": "string",
                                        "cLocation": "string",
                                        "cLot": "string",
                                        "cSerial": "string",
                                        "dQtyCounted": "decimal",
                                    }
                                ),
                            },
                        }
                    ),
                    errors=("422 negative/lines", "422 unknown_ref/lines", "422 duplicate/lines", "409 posted"),
                ),
                Op(
                    "DELETE /api/stock-counts/<int:no>",
                    "Delete a count",
                    "Deletes a count not posted.",
                    path_params=NO,
                    errors=("409 posted",),
                ),
                Op(
                    "POST /api/stock-counts/<int:no>/generate",
                    "Refresh the expected quantities",
                    "Lists the lines again from the stock at the end of the count's date (the quantities entered are kept).",
                    path_params=NO,
                    errors=("409 posted",),
                ),
                Op(
                    "POST /api/stock-counts/<int:no>/post",
                    "Post a count",
                    "Compares each counted quantity with the stock at the end of the count's date and posts the "
                    "difference (a `CNT` movement) at that date: the movements made since stay. The lines not counted "
                    "are left as they are. Refused when a later posted count counted one of the lines "
                    "(`before_count`), or when more went out since than what was counted (`insufficient_stock`). When "
                    "the stock at the count's date is no longer `dQtyExpected` (a movement of that day or before was "
                    "entered since the sheet), nothing is posted: `count_changed`, `detail` lists the lines "
                    "(`iLine`, `cProduct`, `cLocation`, `cLot`, `cSerial`, `dQtyExpected`, `dQtyNow`). Refresh the "
                    "sheet and correct the counted quantities, or send `lConfirm` true when they were counted after "
                    "those movements.",
                    path_params=NO,
                    body=obj({"lConfirm": "boolean"}),
                    errors=(
                        "422 nothing_counted/lines",
                        "422 future_date/dDate",
                        "422 before_count/dDate",
                        "422 insufficient_stock/lines",
                        "409 count_changed/lines",
                        "409 posted",
                    ),
                ),
            ],
            examples=inv,
        ),
        Area(
            "Replenishment",
            "What to buy (*Inventory > Replenishment*): the products below their minimum, and the purchase orders "
            "made from them.",
            [
                Op(
                    "GET /api/inventory/replenishment",
                    "Products to order",
                    "The products whose available stock is below the minimum of their stock parameters, with the "
                    "quantity to order (up to the maximum) in the purchase unit, and the main supplier.",
                    paged="list",
                    search=("cProduct", "cDescFR", "cDescEN", "cSupplierCode", "cSupplierName"),
                ),
                Op(
                    "POST /api/inventory/replenishment/po",
                    "Create the purchase orders",
                    "Creates one purchase order per supplier for the lines sent (quantities in the purchase unit).",
                    status=201,
                    body=obj(
                        {
                            "lines": {
                                "type": "array",
                                "items": obj(
                                    {"cProduct": "string", "dPurchaseQty": "decimal", "cSupplierCode": "string"}
                                ),
                            }
                        },
                        ("lines",),
                    ),
                    errors=(
                        "422 required/lines",
                        "422 unknown_ref/lines",
                        "422 no_supplier/lines",
                        "422 no_conversion/lines",
                    ),
                ),
            ],
            examples=inv,
        ),
    ]
