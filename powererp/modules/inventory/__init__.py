"""Inventory module: products, warehouses / locations, replenishment parameters, stock movements and balances,
stock and valuation lists, replenishment (POs) and physical counts.

    masters.py        ProductService, WarehouseService, LocationService, StockParamService (CrudService)
    variants.py       VariantService: the variants of a template product (decision 0041 §3)
    barcodes.py       GTIN check digits of the barcodes
    stock.py          StockService: movements checked, costed and posted; balances; stock, valuation, product figures
    costing.py        Costing strategies (moving average, standard)
    ledger.py         StockLedger: DatabaseLedger (tables, lock per product) and MemoryLedger (demo data)
    replenishment.py  ReplenishmentService
    counts.py         CountService
    variances.py      the variances of the stock value and their report (decision 0048)

The demo data's opening stock is posted at start-up by the same services, on memory repositories and a memory
ledger: the products get their average cost the same way as in use, and the result seeds the tables.
"""

from __future__ import annotations

import copy
from collections.abc import Callable
from typing import Any

from flask import Blueprint, Flask, Response, jsonify, request

from powererp import stock as balances_table
from powererp.container import Container
from powererp.core.errors import AppError
from powererp.core.http import json_payload
from powererp.core.idempotency import idempotent
from powererp.core.pagination import paginate_request
from powererp.core.security import current_can, current_username
from powererp.core.values import amount, boolean, round_half_up, text, to_decimal
from powererp.modules.common.crud import register_crud_routes
from powererp.modules.common.memory import MemoryRepository
from powererp.modules.common.registry import label_lookup
from powererp.store import store

from .counts import CountService
from .ledger import DatabaseLedger, MemoryLedger
from .masters import LocationService, ProductService, StockParamService, WarehouseService
from .replenishment import ReplenishmentService
from .stock import StockService
from .variances import DatabaseVarianceLog, ValueVarianceReport, report_csv
from .variants import VariantService

__all__ = [
    "CountService",
    "LocationService",
    "ProductService",
    "ReplenishmentService",
    "StockParamService",
    "StockService",
    "VariantService",
    "WarehouseService",
    "register",
]

DESC_FR, DESC_EN = ("cDescFR",), ("cDescEN", "cDescFR")
MOVEMENT_SEARCH = ("cProduct", "cDescFR", "cDescEN", "cDocNo", "cLot", "cSerial", "cReason", "cWarehouse")
VALUATION_SEARCH = ("cProduct", "cDescFR", "cDescEN", "cCategory", "cGLInventory")


def build_services(
    repos: dict,
    ledger: Any,
    refs: dict,
    on_order: Callable[[str], float] = lambda code: 0.0,
    username: Callable[[], str] = current_username,
) -> dict[str, Any]:
    """The inventory services on a set of repositories (tables, or memory for the demo data)."""
    locations = LocationService(repos["locations"], repos["warehouses"])
    stock = StockService(
        ledger, repos["products"], repos["warehouses"], locations, repos["stock_params"], on_order, username
    )
    locations.stock = stock
    products = ProductService(repos["products"], {**refs, "warehouses": repos["warehouses"].get}, stock)
    warehouses = WarehouseService(repos["warehouses"], locations, repos["stock_params"], stock)
    params = StockParamService(repos["stock_params"], repos["products"], repos["warehouses"], locations, stock)
    return {"locations": locations, "stock": stock, "products": products, "warehouses": warehouses, "params": params}


def prepare_demo(seed: dict, refs: dict) -> dict:
    """The demo inventory with its opening stock posted (memory): products with their costs, and the movements."""
    repos = {
        "warehouses": MemoryRepository(copy.deepcopy(seed.get("warehouses", []))),
        "locations": MemoryRepository(copy.deepcopy(seed.get("locations", [])), keys=("cWarehouse", "cCode")),
        "products": MemoryRepository(copy.deepcopy(seed.get("products", []))),
        "stock_params": MemoryRepository(copy.deepcopy(seed.get("stock_params", [])), keys=("cProduct", "cWarehouse")),
    }
    for p in repos["products"].rows:
        p.setdefault("lines", [])
        p.setdefault("dAvgCost", "")
        p.setdefault("dLastCost", "")
    for row in (*repos["products"].rows, *repos["warehouses"].rows):
        row.setdefault("iVersion", 1)
    ledger = MemoryLedger()
    services = build_services(repos, ledger, refs, username=lambda: "system")
    for raw in seed.get("movements", []):
        services["stock"].add(raw, user="system")
    return {**{k: r.rows for k, r in repos.items()}, "movements": ledger.movements}


def _codes(value: str | None) -> list[str]:
    """A list parameter sent as codes separated by commas (`type=IN,ADJ`), empty items left out (the service checks them)."""
    return [p for p in text(value).split(",") if p.strip()]


def _blueprint(
    s: dict,
    counts: CountService,
    replenishment: ReplenishmentService,
    variants: VariantService,
    variances: ValueVarianceReport,
) -> Blueprint:
    bp = Blueprint("inventory", __name__)
    stock: StockService = s["stock"]
    register_crud_routes(
        bp,
        "products",
        "products",
        s["products"],
        ("cCode", "cDescFR", "cDescEN", "cCategory", "cBrand", "cUPC", "cMfrPartNo", "cManufacturer"),
    )
    register_crud_routes(
        bp, "warehouses", "warehouses", s["warehouses"], ("cCode", "cNameFR", "cNameEN", "cCity", "cManager")
    )
    register_crud_routes(
        bp, "locations", "locations", s["locations"], ("cWarehouse", "cCode", "cZone", "cDescription", "cType")
    )

    @bp.route("/api/warehouses/<code>/generate-locations", methods=["POST"])
    def warehouses_generate_locations(code):
        """Generate locations (aisle x rack x level x bin); ?preview=1 only says what would be created."""
        preview = request.args.get("preview") in ("1", "true")
        return jsonify(s["locations"].generate(code, json_payload(), preview=preview)), 200 if preview else 201

    register_crud_routes(
        bp, "stock-params", "stock_params", s["params"], ("cProduct", "cWarehouse", "cDescFR", "cDescEN")
    )

    @bp.route("/api/v1/items/<path:code>/variants", methods=["POST"])
    @idempotent
    def items_variants(code):
        """Generate the missing variants of a template: {"attributes": {"SIZE": ["S", "M"], "COLOR": []}} ([] = every
        value of the attribute); answers the variants made (decision 0041 §3)."""
        return jsonify(variants.generate(code, json_payload().get("attributes"))), 201

    @bp.route("/api/v1/items/by-barcode/<path:code>")
    def items_by_barcode(code):
        """The product of a barcode (cUPC), 404 when none has it."""
        return jsonify(s["products"].view(s["products"].by_barcode(code)))

    @bp.route("/api/products/unit-check", methods=["POST"])
    def products_unit_check():
        """The purchase / sales units of the product being edited that have no conversion to its stock unit
        (the screen warns while the user picks them; saving refuses them)."""
        p = json_payload()
        row = {
            "cStockUOM": text(p.get("cStockUOM")),
            "cPurchaseUOM": text(p.get("cPurchaseUOM")),
            "cSalesUOM": text(p.get("cSalesUOM")),
            "conversions": [c for c in (p.get("conversions") or []) if isinstance(c, dict) and text(c.get("cUOM"))],
        }
        return jsonify({"missing": s["products"].missing_conversions(row)})

    @bp.route("/api/stock-movements", methods=["GET", "POST"])
    def movements_collection():
        if request.method == "GET":
            return jsonify(paginate_request(stock.movements_view(), MOVEMENT_SEARCH))
        # a manual movement (document MAN). A reservation by hand needs "inv.movements:reserve": an administrator or
        # the API key (no role can be given it: the sales and the production reserve through their documents)
        may_reserve = current_can("inv.movements:reserve")
        return jsonify(stock.view(stock.add_manual(json_payload(), may_reserve=may_reserve))), 201

    @bp.route("/api/stock-movements/check-destination")
    def movements_check_destination():
        """?product=&warehouse=&location=&lot= can the location receive that lot of the product (before Save; the
        save checks it again with the same rules): {"ok": true} or {"ok": false, "error", "detail"}.
        &expiry=: also "warnings", what the save would say of that expiry date for the lot (decision 0048)."""
        a = request.args
        product, lot = text(a.get("product")), text(a.get("lot"))
        out = stock.destination_check(product, text(a.get("warehouse")), text(a.get("location")), lot)
        if text(a.get("expiry")):
            out["warnings"] = stock.expiry_warnings(product, lot, text(a.get("expiry")))
        return jsonify(out)

    @bp.route("/api/stock-movements/<int:no>", methods=["GET", "PUT", "DELETE"])
    def movements_item(no):
        m = stock.get_movement(no)
        if request.method != "GET":
            raise AppError("posted", status=409)  # correct a movement with another movement
        return jsonify(m)

    @bp.route("/api/inventory/stock")
    def inventory_stock():
        rows = stock.stock_rows(boolean(request.args.get("zero")))
        return jsonify(paginate_request(rows, ("cProduct", "cDescFR", "cDescEN", "cLocation", "cLot", "cSerial")))

    @bp.route("/api/inventory/stock/card")
    def inventory_stock_card():
        """The stock card of one line of Stock on hand: its movements with in, out and the running balance."""
        a = request.args
        return jsonify(
            stock.statement(
                text(a.get("product")),
                text(a.get("warehouse")),
                text(a.get("location")),
                text(a.get("lot")),
                text(a.get("serial")),
                text(a.get("from")),
                text(a.get("to")),
                _codes(a.get("type")),
            )
        )

    @bp.route("/api/inventory/valuation")
    def inventory_valuation():
        rows = stock.valuation_rows()
        page = paginate_request(rows, VALUATION_SEARCH)
        # The total follows the search and the filters, not only the page shown
        total = to_decimal(0)
        q = (request.args.get("q") or "").strip().lower()
        for r in rows:
            if q and not any(q in text(r.get(f)).lower() for f in VALUATION_SEARCH):
                continue
            if any(
                k.startswith("f_") and v and text(r.get(k[2:])).lower() != v.lower() for k, v in request.args.items()
            ):
                continue
            total += to_decimal(r["dValue"])
        page["totalValue"] = amount(total)
        return jsonify(page)

    def variance_report() -> dict[str, Any]:
        a = request.args
        return variances.report(a.get("from", ""), a.get("to", ""), a.get("product", ""), a.get("kind", ""))

    @bp.route("/api/v1/inventory/value-variances")
    def value_variances():
        """?from=&to=&product=&kind= what the movements are worth and the stock value did not take (decision 0048)."""
        return jsonify(variance_report())

    @bp.route("/api/v1/inventory/value-variances/export")
    def value_variances_export():
        """The same as CSV (+ lang)."""
        lang = "fr" if request.args.get("lang") == "fr" else "en"
        name = "ecarts-valeur-stock" if lang == "fr" else "stock-value-variances"
        return Response(
            "\ufeff" + report_csv(variance_report(), lang),  # the BOM: Excel reads the accents as UTF-8
            mimetype="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{name}.csv"'},
        )

    @bp.route("/api/inventory/replenishment")
    def inventory_replenishment():
        rows = replenishment.rows()
        return jsonify(paginate_request(rows, ("cProduct", "cDescFR", "cDescEN", "cSupplierCode", "cSupplierName")))

    @bp.route("/api/inventory/replenishment/po", methods=["POST"])
    def replenishment_po():
        return jsonify({"purchaseOrders": replenishment.create_pos(json_payload())}), 201

    @bp.route("/api/stock-counts", methods=["GET", "POST"])
    def counts_collection():
        if request.method == "GET":
            rows = [{k: v for k, v in counts.view(c).items() if k != "lines"} for c in counts.list()]
            return jsonify(paginate_request(rows, ("cWarehouse", "cDescription", "cStatus")))
        return jsonify(counts.view(counts.create(json_payload()))), 201

    @bp.route("/api/stock-counts/<int:no>", methods=["GET", "PUT", "DELETE"])
    def counts_item(no):
        c = counts.get(no)
        if request.method == "GET":
            return jsonify(counts.view(c))
        counts.draft(no)  # 409 posted before reading the body
        if request.method == "DELETE":
            counts.delete(no)
            return jsonify({"ok": True})
        return jsonify(counts.view(counts.update(no, json_payload())))

    @bp.route("/api/stock-counts/<int:no>/generate", methods=["POST"])
    def counts_generate(no):
        return jsonify(counts.view(counts.regenerate(no)))

    @bp.route("/api/stock-counts/<int:no>/post", methods=["POST"])
    def counts_post(no):
        """{"lConfirm": true}: the quantities were counted after the movements entered since the sheet (else 409
        count_changed). The body is optional."""
        body = json_payload() if request.get_data() else {}
        return jsonify(counts.view(counts.post(no, confirmed=body.get("lConfirm") is True)))

    return bp


def register(app: Flask, c: Container, seed: dict) -> None:
    repos = {name: store(name) for name in ("warehouses", "locations", "products", "stock_params")}
    numbering = c.get("numbering")
    movements_repo, counts_repo = store("stock_movements"), store("stock_counts")
    ledger = DatabaseLedger(movements_repo)
    suppliers, pos = c.get("suppliers"), c.get("purchase_orders")
    refs = {
        "categories": c.get("categories").find,
        "uom": c.get("units").find,
        "tax_groups": c.get("tax_groups").find,
        "suppliers": suppliers.list,
        "unit_factor": c.get("unit_converter").factor,
        "projects": c.get("projects").find if "projects" in c else None,  # the project of a product (decision 0026)
        # the attribute and value a variant names (decision 0041 §3)
        "attribute_value": c.get("item_attributes").value if "item_attributes" in c else None,
    }
    s = build_services(repos, ledger, refs, on_order=pos.quantity_on_order)
    stock = c.register("stock", s["stock"])
    stock.variances = DatabaseVarianceLog()
    products = c.register("products", s["products"])
    products.references = c.get("references")
    products.can_see_cost = lambda: current_can("inv.items:cost")  # decision 0041 §3, QA-23
    variants = c.register("variants", VariantService(products, c.get("item_attributes").find))
    warehouses = c.register("warehouses", s["warehouses"])
    warehouses.references = c.get("references")
    c.register("locations", s["locations"])
    c.register("stock_params", s["params"])
    counts = c.register("counts", CountService(counts_repo, stock, repos["warehouses"], numbering, current_username))
    stock.counted_until = counts.last_posted  # no manual movement dated before the last count of its warehouse
    replenishment = c.register(
        "replenishment",
        ReplenishmentService(
            stock,
            repos["stock_params"],
            suppliers,
            pos,
            c.get("purchase_taxes"),
            current_username,
            c.get("unit_converter").factor,
        ),
    )
    app.register_blueprint(
        _blueprint(s, counts, replenishment, variants, ValueVarianceReport(stock.variances, stock.product))
    )

    # The products tell taxes, units and categories when a code is still used
    references = c.get("references")
    references.register("tax_group", lambda code: products.uses(("cSalesTaxGroup", "cPurchaseTaxGroup"), code))
    references.register("uom", products.uses_unit)
    references.register("category", lambda code: products.uses(("cCategory",), code))
    references.register("supplier", products.uses_supplier)  # a supplier line of a product
    references.register("item_attribute", products.uses_attribute)  # the values of a variant
    references.register("item_attribute_value", products.uses_attribute_value)

    lookups = c.get("lookups")
    lookups.register("products", label_lookup(products, DESC_FR, DESC_EN, limit=30))
    lookups.register(
        "stockproducts", label_lookup(products, DESC_FR, DESC_EN, keep=lambda r: r.get("lStocked"), limit=30)
    )
    warehouse_labels = label_lookup(s["warehouses"], ("cNameFR",), ("cNameEN", "cNameFR"))

    def warehouses_lookup(args: Any) -> tuple[list[dict], int]:
        """The warehouses, with lAllowNegative (the Lot of a movement out of such a warehouse may be typed)."""
        rows, limit = warehouse_labels(args)
        negative = {w["cCode"].upper() for w in s["warehouses"].repo.all(lines=False) if w.get("lAllowNegative")}
        for r in rows:
            r["lAllowNegative"] = r["code"].upper() in negative
        return rows, limit

    lookups.register("warehouses", warehouses_lookup)

    def sees_stock() -> bool:
        """The lookups that show what is in stock where (lots, quantities, what a location holds) answer only to a
        role that may see the stock: the Stock movements or the Stock on hand screen."""
        return current_can("inv.movements:view") or current_can("inv.stock:view")

    def locations_lookup(args: Any) -> tuple[list[dict], int]:
        """?wh= the locations of one warehouse; ?type= only that type (receiving, shipping...), and then only the
        locations that can be chosen (active, not blocked): the receiving / shipping location of a warehouse.
        ?product= (with wh, and ?lot=): a location that cannot receive that lot of the product (the rules of a save,
        StockService.destination_refusals) has "refusal" (the error code of the save) and "detail"."""
        wh = text(args.get("wh")).upper()
        kind = text(args.get("type")).lower()
        rows = [
            {
                "code": loc["cCode"],
                "label": " · ".join(
                    x for x in (loc["cWarehouse"], loc.get("cDescription") or loc.get("cType", "")) if x
                ),
            }
            for loc in repos["locations"].all()
            if (not wh or loc["cWarehouse"].upper() == wh)
            and (
                not kind or (text(loc.get("cType")).lower() == kind and loc.get("lActive") and not loc.get("lBlocked"))
            )
        ]
        if kind:  # the short list of one type: by code; the full list keeps the picking order (iPickSeq)
            rows.sort(key=lambda r: r["code"].upper())
        if wh and text(args.get("product")) and sees_stock():
            refused = stock.destination_refusals(text(args.get("product")), wh, text(args.get("lot")))
            for r in rows:
                if r["code"].upper() in refused:
                    r["refusal"], r["detail"] = refused[r["code"].upper()]
        return rows, 200

    lookups.register("locations", locations_lookup)

    def stock_lots_lookup(args: Any) -> tuple[list[dict], int]:
        """?product=&warehouse=&location= the lots with stock there (the Lot field of a manual movement); the
        quality status of a lot that is not released is in its label (quality module, when it is registered)."""
        if not sees_stock():
            return [], 200
        quality = c.get("lot_status") if "lot_status" in c else None
        lang = text(args.get("lang")) or "fr"
        statuses = quality.statuses() if quality is not None else {}

        def label(product: str, lot: str) -> str:
            status = statuses.get((product.upper(), lot.upper()), "")
            return quality.status_label(status, lang) if quality is not None and status else ""

        rows = stock.lots_at(text(args.get("product")), text(args.get("warehouse")), text(args.get("location")), label)
        return rows, 200

    lookups.register("stock_lots", stock_lots_lookup)

    def dashboard():
        return {
            "products": repos["products"].count(),
            "warehouses": repos["warehouses"].count(),
            "stockValue": float(round_half_up(sum(to_decimal(r["dValue"]) for r in stock.valuation_rows()), 2)),
            "reorderItems": len(replenishment.rows()),
        }

    c.get("dashboard").register(dashboard)

    # Demo data: prepared now (memory), loaded into the tables on an empty database (start-up seed), the onboarding demo and the tests
    demo = prepare_demo(seed, {**refs, "suppliers": lambda: seed.get("_suppliers", [])})
    lifecycle = c.get("lifecycle")
    for name in ("warehouses", "locations", "products", "stock_params"):
        lifecycle.add(repos[name], "inv_" + name, demo[name])
    lifecycle.add(movements_repo, "inv_movements", demo["movements"])
    lifecycle.add(counts_repo, "inv_counts", [])

    def after_load(data):
        """Balances and numbering follow the movements and counts that were loaded."""
        if "inv_movements" in data:
            ledger.rebuild()
            balances_table.set_next_movement_no(max((int(x["iNo"]) for x in data["inv_movements"]), default=0) + 1)
        if "inv_counts" in data:
            numbering.set_next("STOCK_COUNT", max((int(x["iNo"]) for x in data["inv_counts"]), default=0) + 1)

    lifecycle.after_load(after_load)
    lifecycle.on_clear(DatabaseLedger.clear_balances)
    lifecycle.on_clear(DatabaseVarianceLog.clear)
