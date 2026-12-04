"""Inventory master files: products, warehouses, locations, replenishment parameters (CrudService subclasses)."""

from __future__ import annotations

import copy
from collections.abc import Callable, Iterable
from typing import Any

from sqlalchemy import func

from powererp import schemas as S
from powererp.core.errors import AppError, NotFound
from powererp.core.http import require
from powererp.core.values import number, quantity, text
from powererp.modules.common.crud import CrudService
from powererp.modules.common.forms import Row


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
            return bool(exists(lambda c: [func.lower(c["cWarehouse"]) == wh]))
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
        row = self._fill(copy.deepcopy(current), payload, False)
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


class ProductService(CrudService):
    """The item master. The full view (one product) adds its stock by warehouse, value, quantity on order, margin."""

    line_schema = S.PRODUCT_SUPPLIER
    children = {"conversions": S.PRODUCT_UOM}  # its own units: 1 BAG = 25 KG (the stock unit)
    readonly = ("dAvgCost", "dLastCost")

    def __init__(self, repo: Any, refs: dict[str, Any], stock: Any = None):
        super().__init__(repo, S.PRODUCT, S.DEFAULTS["products"])
        self.refs = refs  # finders of the other master files: categories, uom, tax_groups, warehouses, suppliers
        self.stock = stock
        # set by the module: other modules say whether a product is used (ReferenceRegistry, kind "product")
        # and what goes with it when it is deleted (e.g. its manufacturing data)
        self.references = None
        self.on_delete: list[Callable[[str], None]] = []

    def keep_line(self, line: Row) -> bool:
        return bool(line["cSupplierCode"])

    def keep_child(self, key: str, line: Row) -> bool:
        return bool(text(line["cUOM"]))

    def validate(self, row: Row, is_new: bool) -> None:
        require(row, "cDescFR")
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
        and writing the copy read before would bring back an older cost if a receipt was posted meanwhile."""
        current = self.get(*list(key_values))
        row = self._fill(copy.deepcopy(current), payload, False)
        self.repo.update({k: v for k, v in row.items() if k not in self.readonly}, [current[k] for k in self.keys])
        return row

    def missing_conversions(self, row: Row) -> list[str]:
        """The purchase / sales units of a product that do not convert to its stock unit (with its own conversions,
        then the general ones). Nothing to check without the unit converter (the demo data is prepared without)."""
        factor = self.refs.get("unit_factor")
        stock = text(row.get("cStockUOM"))
        if factor is None or not stock:
            return []
        return [f for f in ("cPurchaseUOM", "cSalesUOM") if text(row.get(f)) and factor(row[f], stock, row) is None]

    def view(self, row: Row, full: bool = True) -> Row:
        if self.stock is None:
            return row
        return self.stock.product_view(row, full)

    def before_delete(self, row: Row) -> None:
        in_use(self.stock is not None and self.stock.product_used(row["cCode"]))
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
        rows = self.repo.all(lines=False, where=lambda c: [func.lower(c["cCode"]).in_(sorted(wanted))])
        return {
            r["cCode"].upper(): text(r.get("cPurchaseTaxGroup")) for r in rows if text(r["cCode"]).lower() in wanted
        }

    def stocked(self, codes: Iterable[str]) -> set[str]:
        """The codes (as the products write them) of these products that are followed in the stock, read at once
        (the materials of a production order, decision 0030); an unknown code is not in the answer."""
        wanted = {text(c).lower() for c in codes if text(c)}
        if not wanted:
            return set()
        rows = self.repo.all(lines=False, where=lambda c: [func.lower(c["cCode"]).in_(sorted(wanted))])
        return {r["cCode"] for r in rows if text(r["cCode"]).lower() in wanted and r.get("lStocked")}

    def uses(self, fields: tuple[str, ...], code: str) -> bool:
        """Is `code` in one of these fields of a product (tax group, unit, category)?"""
        cu = code.upper()
        return any(text(p.get(f)).upper() == cu for p in self.repo.all(lines=False) for f in fields)

    def uses_supplier(self, code: str) -> bool:
        """Is the supplier on a supplier line of a product?"""
        cu = code.upper()
        return any(text(ln.get("cSupplierCode")).upper() == cu for p in self.repo.all() for ln in p.get("lines", []))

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
