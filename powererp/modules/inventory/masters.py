"""Inventory master files: products, warehouses, locations, replenishment parameters (CrudService subclasses)."""

from __future__ import annotations

import copy
from collections.abc import Callable, Iterable
from typing import Any

from powererp import schemas as S
from powererp.core import versioning
from powererp.core.errors import AppError, NotFound
from powererp.core.http import require
from powererp.core.values import number, quantity, text
from powererp.modules.common.crud import CrudService
from powererp.modules.common.forms import Row
from powererp.store import ci

from . import barcodes


def must_exist(finder, row: Row, field: str, required: bool = False) -> Row | None:
    """A reference to another master file must exist (empty is fine unless required)."""
    v = text(row.get(field))
    if not v:
        if required:
            raise AppError("required", field)
        return None
    found = finder(v)
    if found is None:
        raise AppError("unknown_ref", field)
    return found


def in_use(used: bool) -> None:
    if used:
        raise AppError("in_use", status=409)


# the locations a warehouse names, with the type each must have
WAREHOUSE_LOCATIONS = {"cReceivingLoc": "receiving", "cShippingLoc": "shipping"}

GENERATE_MAX = 2000  # locations made by one Generate locations


def expand_range(first: str, last: str, field: str) -> list[str]:
    """The values from `first` to `last`: numbers (01 to 12 keeps the zeros: 01, 02 … 12) or letters (A to D).
    Only `first`: that value alone. Both empty: [""] (the level is not used)."""
    first, last = text(first).upper(), text(last).upper()
    if not first and not last:
        return [""]
    if not first or not last or first == last:
        return [first or last]
    if first.isdigit() and last.isdigit():
        a, b = int(first), int(last)
        width = max(len(first), len(last)) if first.startswith("0") or last.startswith("0") else 0
        if a > b or b - a >= GENERATE_MAX:
            raise AppError("bad_range", field)
        return [str(n).zfill(width) for n in range(a, b + 1)]
    if len(first) == 1 and len(last) == 1 and first.isalpha() and last.isalpha() and first <= last:
        return [chr(c) for c in range(ord(first), ord(last) + 1)]
    raise AppError("bad_range", field)


class LocationService(CrudService):
    """Locations of a warehouse: zone > aisle > rack > level > bin; the code is built from them when empty."""

    keys = ("cWarehouse", "cCode")
    full_view_on_create = False

    def __init__(self, repo: Any, warehouses_repo: Any, stock: Any = None):
        super().__init__(repo, S.LOCATION, S.DEFAULTS["locations"])
        self.warehouses_repo = warehouses_repo
        self.stock = stock  # StockService (quantities on the location's screen), set by the module

    def find_in(self, warehouse: str, code: str) -> Row | None:
        return self.repo.get(text(warehouse), text(code)) if text(code) else None

    def index(self) -> dict[tuple[str, str], Row]:
        """Every location by (WAREHOUSE, CODE) in capitals: one read for a list of the stock."""
        return {(loc["cWarehouse"].upper(), loc["cCode"].upper()): loc for loc in self.repo.all(lines=False)}

    def has_locations(self, warehouse: str) -> bool:
        """Does the warehouse have a location? One EXISTS on the table (a scan of the rows in memory)."""
        wh = text(warehouse).lower()
        exists = getattr(self.repo, "exists", None)
        if callable(exists):
            return bool(exists(lambda c: [ci(c["cWarehouse"]) == wh]))
        return any(loc["cWarehouse"].lower() == wh for loc in self.repo.all(lines=False))

    def validate(self, row: Row, is_new: bool) -> None:
        if is_new:
            wh = must_exist(self.warehouses_repo.get, row, "cWarehouse", required=True)
            assert wh is not None
            row["cWarehouse"] = wh["cCode"]
            # the first location of a warehouse that uses locations: its stock without a location would be stuck
            # (every movement there needs a location from then on)
            if (
                wh.get("lUseLocations")
                and self.stock is not None
                and not self.has_locations(wh["cCode"])
                and self.stock.has_stock_at(wh["cCode"], "")
            ):
                raise AppError("stock_without_location", "cWarehouse", 409)
            if not row["cCode"]:
                row["cCode"] = "-".join(
                    x for x in (row["cZone"], row["cAisle"], row["cRack"], row["cLevel"], row["cBin"]) if x
                )
            if not row["cCode"]:
                raise AppError("required", "cCode")
            row["cCode"] = row["cCode"].upper()

    def view(self, row: Row, full: bool = True) -> Row:
        if not full or self.stock is None:
            return row
        return {**row, "dQtyOnHand": quantity(self.stock.quantity_at(row["cWarehouse"], row["cCode"]))}

    def before_delete(self, row: Row) -> None:
        if self.default_of(row):
            raise AppError("warehouse_default_location", "cCode", 409)
        in_use(self.stock is not None and self.stock.location_used(row["cWarehouse"], row["cCode"]))

    def default_of(self, row: Row) -> list[str]:
        """The fields of its warehouse (cReceivingLoc / cShippingLoc) that name this location (ignoring case)."""
        wh = self.warehouses_repo.get(text(row.get("cWarehouse"))) or {}
        code = text(row.get("cCode")).upper()
        return [f for f in WAREHOUSE_LOCATIONS if code and text(wh.get(f)).upper() == code]

    def _lock_warehouse(self, warehouse: str) -> None:
        """Lock the warehouse row before the location (lock order: warehouse, then location; docs/decisions/0021):
        a save of the warehouse that checks its receiving / shipping locations waits for this change, and the
        other way round."""
        lock = getattr(self.warehouses_repo, "get_for_update", None)
        if callable(lock):
            lock(text(warehouse))

    def update(self, key_values: Iterable[str], payload: Row) -> Row:
        """A location named as the receiving or shipping location of its warehouse keeps its type (receiving /
        shipping) and stays active and not blocked: 409 warehouse_default_location."""
        keys = list(key_values)
        self._lock_warehouse(keys[0])
        lock = getattr(self.repo, "get_for_update", None) or self.repo.get
        current = lock(*keys)
        if current is None:
            raise NotFound()
        row = self._fill(copy.deepcopy(current), payload, False)
        # only a change is refused: a warehouse of older data may name a location already of another type (or
        # blocked); the location can still be edited, and the warehouse's next save shows the error
        for f in self.default_of(current):
            kind = WAREHOUSE_LOCATIONS[f]
            if text(current.get("cType")).lower() == kind and text(row.get("cType")).lower() != kind:
                raise AppError("warehouse_default_location", "cType", 409)
            if not current.get("lBlocked") and row.get("lBlocked"):
                raise AppError("warehouse_default_location", "lBlocked", 409)
            if current.get("lActive") and not row.get("lActive"):
                raise AppError("warehouse_default_location", "lActive", 409)
        self.repo.update(row, [current[k] for k in self.keys])
        return row

    def delete(self, key_values: Iterable[str]) -> None:
        keys = list(key_values)
        self._lock_warehouse(keys[0])
        super().delete(keys)

    def generate(self, warehouse: str, p: Row, preview: bool = False) -> Row:
        """Generate locations: every aisle x rack x level (x bin) of the ranges, coded zone-aisle-rack-level-bin.
        The ones that already exist are skipped. preview: what would be created, nothing is saved."""
        wh = self.warehouses_repo.get(text(warehouse))
        if wh is None:
            raise NotFound()
        zone = text(p.get("cZone")).upper()
        parts = [
            expand_range(p.get(f"{f}From", ""), p.get(f"{f}To", ""), f"{f}From")
            for f in ("cAisle", "cRack", "cLevel", "cBin")
        ]
        if parts[0] == [""]:
            raise AppError("required", "cAisleFrom")
        total = len(parts[0]) * len(parts[1]) * len(parts[2]) * len(parts[3])
        if total > GENERATE_MAX:
            raise AppError("too_many_locations", "cAisleFrom", detail=str(GENERATE_MAX))
        kind = text(p.get("cType")) or "picking"
        if kind not in S.LOCATION_TYPES:
            raise AppError("invalid_choice", "cType")
        mine = [loc for loc in self.repo.all(lines=False) if loc["cWarehouse"].upper() == wh["cCode"].upper()]
        existing = {loc["cCode"].upper() for loc in mine}
        seq = max([int(loc.get("iPickSeq") or 0) for loc in mine] + [0])
        rows: list[Row] = []
        skipped: list[str] = []
        for aisle in parts[0]:
            for rack in parts[1]:
                for level in parts[2]:
                    for bin_ in parts[3]:
                        code = "-".join(x for x in (zone, aisle, rack, level, bin_) if x)
                        if code in existing:
                            skipped.append(code)
                            continue
                        seq += 10
                        rows.append(
                            {
                                "cWarehouse": wh["cCode"],
                                "cCode": code,
                                "cZone": zone,
                                "cAisle": aisle,
                                "cRack": rack,
                                "cLevel": level,
                                "cBin": bin_,
                                "cType": kind,
                                "iPickSeq": seq,
                                "lMixProducts": bool(p.get("lMixProducts", True)),
                                "lActive": True,
                            }
                        )
        if not preview:
            for r in rows:
                self.create(r)
        return {
            "iCreated": 0 if preview else len(rows),
            "iToCreate": len(rows),
            "iSkipped": len(skipped),
            "codes": [r["cCode"] for r in rows],
            "skipped": skipped,
        }


class WarehouseService(CrudService):
    def __init__(self, repo: Any, locations: LocationService, params_repo: Any, stock: Any = None):
        super().__init__(repo, S.WAREHOUSE, S.DEFAULTS["warehouses"])
        self.locations = locations
        self.params_repo = params_repo
        self.stock = stock
        # set by the module: other modules say whether a warehouse is used (ReferenceRegistry, kind "warehouse":
        # the material lines of the recipes and the production orders, docs/decisions/0028)
        self.references: Any = None

    def _fill(self, row: Row, payload: Row, is_new: bool) -> Row:
        super()._fill(row, payload, is_new)
        if is_new:
            versioning.bump(row)
        return row

    def validate(self, row: Row, is_new: bool) -> None:
        require(row, "cNameFR")
        for f, kind in WAREHOUSE_LOCATIONS.items():
            if not row[f]:
                continue
            loc = self.locations.find_in(row["cCode"], row[f])
            if loc is None:
                raise AppError("unknown_ref", f)
            if text(loc.get("cType")).lower() != kind:
                raise AppError("wrong_location_type", f)
            if loc.get("lBlocked") or not loc.get("lActive"):
                raise AppError("blocked_location", f)
            row[f] = loc["cCode"]
        # Turning "use locations" on while stock is kept without a location: every movement there would then need
        # a location, and that stock could no longer be moved or counted. Move it to a location first.
        if not is_new and row.get("lUseLocations") and self.stock is not None:
            before = self.repo.get(row["cCode"]) or {}
            if (
                not before.get("lUseLocations")
                and self.locations.has_locations(row["cCode"])
                and self.stock.has_stock_at(row["cCode"], "")
            ):
                raise AppError("stock_without_location", "lUseLocations", 409)

    def update(self, key_values: Iterable[str], payload: Row) -> Row:
        """The warehouse row is read locked (decision 0003): a change of one of its locations (LocationService
        locks the warehouse first) waits until this save that checked them is committed."""
        keys = list(key_values)
        lock = getattr(self.repo, "get_for_update", None) or self.repo.get
        current = lock(*keys)
        if current is None:
            raise NotFound()
        versioning.check(current, versioning.expected(payload))
        row = self._fill(copy.deepcopy(current), payload, False)
        versioning.bump(row)
        self.repo.update(row, [current[k] for k in self.keys])
        return row

    def delete(self, key_values: Iterable[str]) -> None:
        """The warehouse row is locked before its locations are deleted (lock order: warehouse, then location;
        docs/decisions/0021), like a change of one of its locations."""
        keys = list(key_values)
        lock = getattr(self.repo, "get_for_update", None) or self.repo.get
        row = lock(*keys)
        if row is None:
            raise NotFound()
        self.before_delete(row)
        self.repo.delete(row)

    def before_delete(self, row: Row) -> None:
        in_use(self.stock is not None and self.stock.warehouse_used(row["cCode"]))
        if self.references is not None:
            self.references.check("warehouse", row["cCode"])
        code = row["cCode"].upper()
        for loc in self.locations.repo.all(lines=False):
            if loc["cWarehouse"].upper() == code:
                self.locations.repo.delete(loc)
        for par in self.params_repo.all(lines=False):
            if par["cWarehouse"].upper() == code:
                self.params_repo.delete(par)


# Cost and margin (decision 0041 §3, QA-23): without "inv.items:cost" a product is answered without them (an
# allow-list of the serializer, not a hidden field of the screen) and a save keeps the stored ones
COST_FIELDS = ("dStdCost", "dAvgCost", "dLastCost", "dCost", "dMargin", "dMarginPct", "dStockValue")
LINE_COST_FIELDS = ("dPurchasePrice",)  # the price of a supplier line (lines)
STOCK_COST_FIELDS = ("dValue",)  # the value of the stock of a warehouse (stock)
COST_INPUTS = ("dStdCost",)  # the cost fields a save takes (dAvgCost / dLastCost are the stock's)
# the only status a new document line takes; any other (inactive, discontinued) is an archived product: it stays on
# the documents made before, no new line takes it
ACTIVE = "active"


def without_costs(row: Row) -> Row:
    """A product (or its list row) without its cost and margin fields, nor the prices of its supplier lines and the
    value of its stock by warehouse."""
    out = {k: v for k, v in row.items() if k not in COST_FIELDS}
    if isinstance(row.get("lines"), list):
        out["lines"] = [{k: v for k, v in ln.items() if k not in LINE_COST_FIELDS} for ln in row["lines"]]
    if isinstance(row.get("stock"), list):
        out["stock"] = [{k: v for k, v in s.items() if k not in STOCK_COST_FIELDS} for s in row["stock"]]
    return out


def combination_key(values: Iterable[Row]) -> str:
    """The key of a combination of values of a variant: "attr=value" sorted by attribute, joined by ";"."""
    pairs = sorted(((text(v["cAttribute"]), text(v["cValue"])) for v in values), key=lambda p: p[0].upper())
    return ";".join(f"{a}={v}" for a, v in pairs)


class ProductService(CrudService):
    """The item master. The full view (one product) adds its stock by warehouse, value, quantity on order, margin.

    Catalog v2 (decision 0041 §3): a template (lTemplate) is not sold, stocked or bought itself; a variant (cTemplate)
    is an ordinary product with its own code, stock, prices and barcode, and one value of each attribute
    (variant_values). A barcode (cUPC) is a GTIN with its check digit, unique in the company."""

    line_schema = S.PRODUCT_SUPPLIER
    # its own units: 1 BAG = 25 KG (the stock unit); the values of the attributes of a variant
    children = {"conversions": S.PRODUCT_UOM, "variant_values": S.PRODUCT_VARIANT_VALUE}
    readonly = ("dAvgCost", "dLastCost")

    def __init__(self, repo: Any, refs: dict[str, Any], stock: Any = None):
        super().__init__(repo, S.PRODUCT, S.DEFAULTS["products"])
        self.refs = refs  # finders of the other master files: categories, uom, tax_groups, warehouses, suppliers
        self.stock = stock
        # set by the module: other modules say whether a product is used (ReferenceRegistry, kind "product")
        # and what goes with it when it is deleted (e.g. its manufacturing data)
        self.references = None
        self.on_delete: list[Callable[[str], None]] = []
        # set by the module: may the caller see costs and margins ("inv.items:cost")? Everything, outside a request
        self.can_see_cost: Callable[[], bool] = lambda: True

    def keep_line(self, line: Row) -> bool:
        return bool(line["cSupplierCode"])

    def keep_child(self, key: str, line: Row) -> bool:
        if key == "variant_values":
            return bool(text(line["cAttribute"]))
        return bool(text(line["cUOM"]))

    def create(self, payload: Row) -> Row:
        return super().create(self._costs_kept(payload, None))

    def _fill(self, row: Row, payload: Row, is_new: bool) -> Row:
        super()._fill(row, payload, is_new)
        if is_new:
            versioning.bump(row)
        return row

    def create_variant(self, payload: Row) -> Row:
        """A variant made by VariantService.generate: a copy of its template, cost and supplier prices included."""
        return super().create(payload)

    def _costs_kept(self, payload: Row, current: Row | None) -> Row:
        """The payload of a caller without "inv.items:cost": its cost fields left out (a new product has none, an edit
        keeps the stored ones), and each supplier line keeps the price stored for the same supplier and item."""
        if self.can_see_cost() or not isinstance(payload, dict):
            return payload
        out = {k: v for k, v in payload.items() if k not in COST_INPUTS}
        if isinstance(payload.get("lines"), list):
            before = {
                (text(ln.get("cSupplierCode")).upper(), text(ln.get("cSupplierItem")).upper()): ln
                for ln in (current or {}).get("lines", [])
            }
            lines = []
            for ln in payload["lines"]:
                if isinstance(ln, dict):
                    old = before.get((text(ln.get("cSupplierCode")).upper(), text(ln.get("cSupplierItem")).upper()))
                    ln = {k: v for k, v in ln.items() if k not in LINE_COST_FIELDS}
                    if old is not None:
                        ln.update({k: old.get(k, "") for k in LINE_COST_FIELDS})
                lines.append(ln)
            out["lines"] = lines
        return out

    def _check_barcode(self, row: Row, is_new: bool) -> None:
        """cUPC: a GTIN-8/12/13/14 with its check digit (422 invalid_value), held by no other product of the company
        (409 duplicate). A barcode stored before the rule is only checked when it is changed."""
        upc = barcodes.normalize(row.get("cUPC"))
        row["cUPC"] = upc
        if not upc:
            return
        before = "" if is_new else barcodes.normalize((self.repo.get(row["cCode"]) or {}).get("cUPC"))
        if upc == before:
            return
        if not barcodes.is_gtin(upc):
            raise AppError("invalid_value", "cUPC")
        other = self.barcode_owner(upc)
        if other is not None and other["cCode"].upper() != text(row["cCode"]).upper():
            raise AppError("duplicate", "cUPC", 409, detail=other["cCode"])

    def barcode_owner(self, upc: str) -> Row | None:
        """The product of this barcode (as stored), or None."""
        upc = barcodes.normalize(upc)
        if not upc:
            return None
        rows = self.repo.all(lines=False, where=lambda c: [c["cUPC"] == upc])
        return next((r for r in rows if text(r.get("cUPC")) == upc), None)

    def by_barcode(self, code: str) -> Row:
        """The product of a barcode (GET /api/v1/items/by-barcode/<code>): 404 when no product has it."""
        found = self.barcode_owner(code)
        if found is None:
            raise NotFound()
        return self.get(found["cCode"])

    def variants_of(self, template: str) -> list[Row]:
        """The variants of a template (each with its variant_values)."""
        code = text(template)
        return [r for r in self.repo.all(where=lambda c: [c["cTemplate"] == code]) if r.get("cTemplate") == code]

    def _check_template(self, row: Row, is_new: bool) -> None:
        """A template is not stocked, sold or bought itself and is no variant; a variant names a template of the
        company and one known value of each attribute it lists, a combination no other variant of it has."""
        if row.get("lTemplate"):
            if text(row.get("cTemplate")):
                raise AppError("invalid_value", "lTemplate", detail="a variant cannot be a template")
            row["lStocked"] = row["lSellable"] = row["lPurchasable"] = False
            row["variant_values"], row["cCombinationKey"] = [], ""
            return
        if not is_new and (self.repo.get(row["cCode"]) or {}).get("lTemplate") and self.variants_of(row["cCode"]):
            raise AppError("in_use", "lTemplate", status=409)  # a template with variants stays one
        code = text(row.get("cTemplate"))
        if not code:
            row["cTemplate"], row["variant_values"], row["cCombinationKey"] = "", [], ""
            return
        template = self.repo.get(code)
        if template is None:
            raise AppError("unknown_ref", "cTemplate")
        if not template.get("lTemplate") or template["cCode"].upper() == text(row["cCode"]).upper():
            raise AppError("invalid_value", "cTemplate")
        row["cTemplate"] = template["cCode"]
        find = self.refs.get("attribute_value")
        seen: set[str] = set()
        for i, v in enumerate(row.get("variant_values", []), 1):
            if find is not None:
                found = find(v["cAttribute"], v["cValue"])
                if found is None:
                    raise AppError("unknown_ref", "variant_values", detail=f"line {i}: {v['cAttribute']}={v['cValue']}")
                v["cAttribute"], v["cValue"] = found[0]["cCode"], found[1]["cCode"]
            if v["cAttribute"].upper() in seen:
                raise AppError("duplicate", "variant_values", detail=f"line {i}: {v['cAttribute']}")
            seen.add(v["cAttribute"].upper())
        if not seen:
            raise AppError("required", "variant_values")
        row["cCombinationKey"] = combination_key(row["variant_values"])
        twin = next(
            (
                r
                for r in self.variants_of(template["cCode"])
                if r.get("cCombinationKey") == row["cCombinationKey"] and r["cCode"].upper() != row["cCode"].upper()
            ),
            None,
        )
        if twin is not None:
            raise AppError("duplicate", "variant_values", 409, detail=twin["cCode"])

    def for_new_line(self, code: str, field: str = "cProduct") -> Row:
        """The product of a new document line (quotes, orders: decision 0041 §3, QA-04): 422 unknown_ref when unknown,
        422 inactive when archived (inactive or discontinued: it stays on the documents made before, a new line does
        not take it), 422 invalid_value for a template (its variants are sold)."""
        prod = self.find(text(code)) if text(code) else None
        if prod is None:
            raise AppError("unknown_ref" if text(code) else "required", field)
        if prod.get("cStatus", ACTIVE) != ACTIVE:
            raise AppError("inactive", field, detail=prod["cCode"])
        if prod.get("lTemplate"):
            raise AppError("invalid_value", field, detail=f"{prod['cCode']}: template")
        return prod

    def validate(self, row: Row, is_new: bool) -> None:
        require(row, "cDescFR")
        self._check_barcode(row, is_new)
        must_exist(self.refs["categories"], row, "cCategory")
        for f in ("cStockUOM", "cPurchaseUOM", "cSalesUOM"):
            must_exist(self.refs["uom"], row, f, required=(f == "cStockUOM"))
        for f in ("cSalesTaxGroup", "cPurchaseTaxGroup"):
            must_exist(self.refs["tax_groups"], row, f)
        must_exist(self.refs["warehouses"], row, "cDefaultWarehouse")
        if self.refs.get("projects") is not None:  # a project of the list (decision 0026), as it is written there
            project = must_exist(self.refs["projects"], row, "cProject")
            if project is not None:
                row["cProject"] = project["cCode"]
        if row["cNature"] == "service":  # a service is never physical and has no class
            row["cStockType"], row["cClass"] = "nonphysical", ""
        if row["cStockType"] != "physical":  # only a physical product can have its stock controlled
            row["lStocked"] = False
        if number(row["dStdCost"]) < 0:  # it values the stock
            raise AppError("negative", "dStdCost")
        self._check_template(row, is_new)
        if not is_new and not row["lStocked"] and self.stock is not None:
            in_use(abs(self.stock.product_totals(row["cCode"])[0]) > 1e-9)  # still has stock
        codes = {s["cCode"].upper(): s["cCode"] for s in self.refs["suppliers"]()}
        for i, ln in enumerate(row.get("lines", []), 1):
            if ln["cSupplierCode"].upper() not in codes:
                raise AppError("unknown_ref", "lines", detail=f"line {i}: {ln['cSupplierCode']}")
            ln["cSupplierCode"] = codes[ln["cSupplierCode"].upper()]
            ln["cCurrency"] = ln["cCurrency"] or row.get("cCurrency") or "CAD"
        seen = set()
        for i, cv in enumerate(row.get("conversions", []), 1):
            unit = self.refs["uom"](cv["cUOM"])
            if unit is None:
                raise AppError("unknown_ref", "conversions", detail=f"line {i}: {cv['cUOM']}")
            cv["cUOM"] = unit["cCode"]
            if cv["cUOM"].upper() == text(row["cStockUOM"]).upper():
                raise AppError("same_unit", "conversions", detail=f"line {i}")
            if cv["cUOM"].upper() in seen:
                raise AppError("duplicate", "conversions", detail=f"line {i}: {cv['cUOM']}")
            seen.add(cv["cUOM"].upper())
            if number(cv["dFactor"]) <= 0:
                raise AppError("positive", "conversions", detail=f"line {i}")
        for f in self.missing_conversions(row):
            raise AppError("no_conversion", f, detail=f"{row[f]} -> {row['cStockUOM']}")
        for f in ("dAvgCost", "dLastCost"):
            row.setdefault(f, "")

    def update(self, key_values: Iterable[str], payload: Row) -> Row:
        """Save an edit of the product without its costs: dAvgCost / dLastCost belong to the stock (update_costs),
        and writing the copy read before would bring back an older cost if a receipt was posted meanwhile.
        The product's stock is locked, then its row (the order of a movement): the stock the checks read does not move
        until the edit is saved. 409 stale_version when the caller read an older version (iVersion)."""
        keys = list(key_values)
        code = self.get(*keys)["cCode"]
        if self.stock is not None:
            self.stock.lock_products([code])
        lock = getattr(self.repo, "get_for_update", None) or self.repo.get
        current = lock(*keys)
        if current is None:
            raise NotFound()
        versioning.check(current, versioning.expected(payload))
        row = self._fill(copy.deepcopy(current), self._costs_kept(payload, current), False)
        if self.stock is not None:
            self._check_stock_basis(current, row)
        versioning.bump(row)
        self.repo.update({k: v for k, v in row.items() if k not in self.readonly}, [current[k] for k in self.keys])
        if self.stock is not None:
            self.stock.cost_basis_changed(current, row)
        return row

    def _check_stock_basis(self, before: Row, row: Row) -> None:
        """What the quantities already in the stock mean cannot change under them (decision 0048): 409 unit_in_use when
        the stock unit changes and the product ever moved (100 KG would become 100 G); 409 stock_without_lot /
        stock_without_serial when lot / serial control is turned on over stock kept without one (it could no longer be
        issued, moved or counted)."""
        if text(before.get("cStockUOM")).upper() != text(row.get("cStockUOM")).upper():
            if self.stock.has_history(row["cCode"]):
                raise AppError("unit_in_use", "cStockUOM", 409, detail=text(before.get("cStockUOM")))
        controls = (
            ("lLotControl", "cLot", "stock_without_lot"),
            ("lSerialControl", "cSerial", "stock_without_serial"),
        )
        for control, field, code in controls:
            if row.get(control) and not before.get(control) and self.stock.untracked(row["cCode"], field):
                raise AppError(code, control, 409)

    def missing_conversions(self, row: Row) -> list[str]:
        """The purchase / sales units of a product that do not convert to its stock unit (with its own conversions,
        then the general ones). Nothing to check without the unit converter (the demo data is prepared without)."""
        factor = self.refs.get("unit_factor")
        stock = text(row.get("cStockUOM"))
        if factor is None or not stock:
            return []
        return [f for f in ("cPurchaseUOM", "cSalesUOM") if text(row.get(f)) and factor(row[f], stock, row) is None]

    def view(self, row: Row, full: bool = True) -> Row:
        out = row if self.stock is None else self.stock.product_view(row, full)
        return out if self.can_see_cost() else without_costs(out)

    def before_delete(self, row: Row) -> None:
        in_use(self.stock is not None and self.stock.product_used(row["cCode"]))
        in_use(bool(row.get("lTemplate")) and bool(self.variants_of(row["cCode"])))
        if self.references is not None:
            self.references.check("product", row["cCode"])
        for fn in self.on_delete:
            fn(row["cCode"])
        code = row["cCode"].upper()
        for par in self.stock.params_repo.all(lines=False) if self.stock else []:
            if par["cProduct"].upper() == code:
                self.stock.params_repo.delete(par)

    def purchase_tax_groups(self, codes: Iterable[str]) -> dict[str, str]:
        """CODE (upper case) -> purchase tax group of these products, read at once (the taxes of a PO / a reception,
        decision 0023); an unknown code is not in the answer."""
        wanted = {text(c).lower() for c in codes if text(c)}
        if not wanted:
            return {}
        rows = self.repo.all(lines=False, where=lambda c: [ci(c["cCode"]).in_(sorted(wanted))])
        return {
            r["cCode"].upper(): text(r.get("cPurchaseTaxGroup")) for r in rows if text(r["cCode"]).lower() in wanted
        }

    def stocked(self, codes: Iterable[str]) -> set[str]:
        """The codes (as the products write them) of these products that are followed in the stock, read at once
        (the materials of a production order, decision 0030); an unknown code is not in the answer."""
        wanted = {text(c).lower() for c in codes if text(c)}
        if not wanted:
            return set()
        rows = self.repo.all(lines=False, where=lambda c: [ci(c["cCode"]).in_(sorted(wanted))])
        return {r["cCode"] for r in rows if text(r["cCode"]).lower() in wanted and r.get("lStocked")}

    def uses(self, fields: tuple[str, ...], code: str) -> bool:
        """Is `code` in one of these fields of a product (tax group, unit, category)?"""
        cu = code.upper()
        return any(text(p.get(f)).upper() == cu for p in self.repo.all(lines=False) for f in fields)

    def uses_supplier(self, code: str) -> bool:
        """Is the supplier on a supplier line of a product?"""
        cu = code.upper()
        return any(text(ln.get("cSupplierCode")).upper() == cu for p in self.repo.all() for ln in p.get("lines", []))

    def uses_attribute(self, code: str) -> bool:
        """Does a variant name this attribute?"""
        cu = code.upper()
        return any(
            text(v.get("cAttribute")).upper() == cu for p in self.repo.all() for v in p.get("variant_values", [])
        )

    def uses_attribute_value(self, pair: str) -> bool:
        """Does a variant name this value ("ATTR=VALUE") of an attribute?"""
        attr, _sep, value = pair.upper().partition("=")
        return any(
            text(v.get("cAttribute")).upper() == attr and text(v.get("cValue")).upper() == value
            for p in self.repo.all()
            for v in p.get("variant_values", [])
        )

    def uses_unit(self, code: str) -> bool:
        """Is the unit a stock, purchase or sales unit, or a conversion, of a product?"""
        cu = code.upper()
        fields = ("cStockUOM", "cPurchaseUOM", "cSalesUOM")
        return self.uses(fields, code) or any(
            c["cUOM"].upper() == cu for p in self.repo.all() for c in p.get("conversions", [])
        )


class StockParamService(CrudService):
    """Replenishment parameters per product and warehouse: reorder point, min / max, order quantity."""

    keys = ("cProduct", "cWarehouse")

    def __init__(
        self, repo: Any, products_repo: Any, warehouses_repo: Any, locations: LocationService, stock: Any = None
    ):
        super().__init__(repo, S.STOCK_PARAM, S.DEFAULTS["stock_params"])
        self.products_repo = products_repo
        self.warehouses_repo = warehouses_repo
        self.locations = locations
        self.stock = stock

    def validate(self, row: Row, is_new: bool) -> None:
        if is_new:
            prod = must_exist(self.products_repo.get, row, "cProduct", required=True)
            wh = must_exist(self.warehouses_repo.get, row, "cWarehouse", required=True)
            assert prod is not None and wh is not None
            row["cProduct"], row["cWarehouse"] = prod["cCode"], wh["cCode"]
        if row["cDefaultLocation"] and not self.locations.find_in(row["cWarehouse"], row["cDefaultLocation"]):
            raise AppError("unknown_ref", "cDefaultLocation")
        if text(row["dMaxQty"]) and text(row["dMinQty"]) and number(row["dMaxQty"]) < number(row["dMinQty"]):
            raise AppError("max_below_min", "dMaxQty")

    def view(self, row: Row, full: bool = True) -> Row:
        prod = self.products_repo.get(row["cProduct"]) or {}
        qty, res = self.stock.product_totals(row["cProduct"], row["cWarehouse"]) if self.stock else (0.0, 0.0)
        return {
            **row,
            "cDescFR": prod.get("cDescFR", ""),
            "cDescEN": prod.get("cDescEN", ""),
            "dQtyAvailable": quantity(qty - res),
        }
