"""The catalogue (units, conversions, categories, products), the warehouses and locations, the stock, the counts and
the replenishment."""

from __future__ import annotations

from ..model import Area, Op, P, crud, load_examples, obj

MOVE_TYPES = ("IN", "OUT", "TRF", "ADJ", "RSV")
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
                        "400 unknown_ref",
                        "400 same_unit/cToUOM",
                        "400 positive/dFactor",
                        "400 conversion_exists/cToUOM",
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
                    errors=("400 no_conversion/to",),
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
                    create_errors=("400 invalid_ref/cParent", "400 unknown_ref/cParent", "400 category_cycle/cParent"),
                ),
                *crud(
                    "/api/products",
                    "/api/products/<path:key>",
                    "a product",
                    "products",
                    description="A product: units, costs, lot and serial control, suppliers (`lines`) and unit "
                    "`conversions` of its own.",
                    create_errors=(
                        "400 unknown_ref",
                        "400 unknown_ref/lines",
                        "400 unknown_ref/conversions",
                        "400 same_unit/conversions",
                        "400 duplicate/conversions",
                        "400 positive/conversions",
                        "400 no_conversion",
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
                    "`cShippingLoc` are locations of the warehouse.",
                    create_errors=(
                        "400 unknown_ref",
                        "400 wrong_location_type",
                        "400 blocked_location",
                        "409 stock_without_location/lUseLocations",
                    ),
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
                        "400 required/cAisleFrom",
                        "400 bad_range",
                        "400 too_many_locations/cAisleFrom",
                        "400 invalid_choice/cType",
                    ),
                ),
                *crud(
                    "/api/locations",
                    "/api/locations/<path:key>",
                    "a location",
                    "locations",
                    description="A location of a warehouse (`cWarehouse` + `cCode`).",
                    create_errors=("400 required/cCode", "409 stock_without_location/cWarehouse"),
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
                    create_errors=("400 unknown_ref/cDefaultLocation", "400 max_below_min/dMaxQty"),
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
                    errors=("400 required/product", "400 required/warehouse", "400 invalid_choice/type"),
                ),
                Op(
                    "GET /api/inventory/valuation",
                    "Stock valuation",
                    "The value of the stock per product (quantity x average cost) and `totalValue`, the total of the "
                    "search and filters (not only the page).",
                    paged="list",
                    search=("cProduct", "cDescFR", "cDescEN", "cCategory", "cGLInventory"),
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
                    "location.",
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
                        "400 invalid_choice/cType",
                        "400 required/dQty",
                        "400 positive/dQty",
                        "400 not_stocked/cProduct",
                        "400 unknown_ref",
                        "400 blocked_location",
                        "400 same_location/cLocTo",
                        "400 lot_required/cLot",
                        "400 serial_required/cSerial",
                        "400 serial_qty/dQty",
                        "400 required/dExpiry",
                        "400 insufficient_stock/dQty",
                        "400 insufficient_reserved/dQty",
                        "400 before_count/dDate",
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
                    "save checks it again.",
                    params=(
                        P("product", "The product.", required=True, example="LAP-14I7"),
                        P("warehouse", "The warehouse.", required=True, example="ENT-01"),
                        P("location", "The location.", required=True, example="A-01-01-A"),
                        P("lot", "The lot."),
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
                    "given, with the expected quantities of now.",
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
                    errors=("400 required/cWarehouse", "400 unknown_ref/cWarehouse"),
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
                    errors=("400 negative/lines", "400 unknown_ref/lines", "400 duplicate/lines", "409 posted"),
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
                    "Lists the lines again from the stock of now (the quantities entered are kept).",
                    path_params=NO,
                    errors=("409 posted",),
                ),
                Op(
                    "POST /api/stock-counts/<int:no>/post",
                    "Post a count",
                    "Adjusts the stock to the counted quantities (a `CNT` movement per difference). The lines not "
                    "counted are left as they are.",
                    path_params=NO,
                    errors=("400 nothing_counted/lines", "409 posted"),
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
                        "400 required/lines",
                        "400 unknown_ref/lines",
                        "400 no_supplier/lines",
                        "400 no_conversion/lines",
                    ),
                ),
            ],
            examples=inv,
        ),
    ]
