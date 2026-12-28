"""Stock rules: movements (checked, costed, posted), balances, stock and valuation lists, product figures.

Locks (docs/decisions/0003): a document that moves stock locks itself first, then all its products at once with
lock_products() (sorted, the same order for every request), then checks and posts its movements. check() still
locks the product of each movement (a lone movement, or a product the document did not announce).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from datetime import date
from typing import Any

from powererp import schemas as S
from powererp.core.errors import AppError
from powererp.core.security import current_username
from powererp.core.values import (
    amount,
    filter_day,
    now,
    number,
    quantity,
    text,
    to_decimal,
    today,
    today_date,
    unit_cost,
)
from powererp.modules.common.forms import RecordForm, Row

from .costing import ZERO, Costing, costing_of, exact_cost, split_value, stock_value
from .ledger import EPS, Balances, Change, Key, StockLedger, effects, with_staged
from .variances import MemoryVarianceLog, VarianceLog

PURCHASE_TYPES = ("IN",)


def increases_stock(m: Row) -> bool:
    return m["cType"] == "IN" or (m["cType"] in ("ADJ", "CNT") and number(m["dQty"]) > 0)


def location_closed(loc: Row) -> bool:
    """A blocked or inactive location: no movement may use it (blocked_location)."""
    return bool(loc.get("lBlocked") or not loc.get("lActive", True))


def mixing_refusal(product: str, lot: str, warehouse: str, loc: Row, bal: Balances) -> tuple[str, str] | None:
    """The mixing rules of a location that receives stock: why `loc` (of `warehouse`) cannot receive `lot` of
    `product` with the balances `bal`, as (error code, detail), or None when it can. The same rules for a save
    (StockService.check) and for the screen's check before it (StockService.destination_check):
    location_mixed: the location takes one product (lMixProducts false) and holds another one;
    location_mixed_lots: it holds another lot of the same product (one lot of a product per location), detail =
    that lot ("-" for the stock without a lot)."""
    p, w, at, lt = product.upper(), warehouse.upper(), text(loc.get("cCode")).upper(), text(lot).upper()
    others = [k for k, v in bal.items() if k[1] == w and k[2] == at and v["qty"] > EPS]
    if not loc.get("lMixProducts", True) and any(k[0] != p for k in others):
        return "location_mixed", ""
    other_lot = next((k[3] for k in others if k[0] == p and k[3] != lt), None)
    if other_lot is not None:
        return "location_mixed_lots", other_lot or "-"
    return None


class StockService:
    """Movements and balances of a ledger (database or memory), against the master files of these repositories."""

    def __init__(
        self,
        ledger: StockLedger,
        products_repo: Any,
        warehouses_repo: Any,
        locations: Any,
        params_repo: Any,
        on_order: Callable[[str], float] = lambda code: 0.0,
        username: Callable[[], str] = current_username,
    ):
        self.ledger = ledger
        self.products_repo = products_repo
        self.warehouses_repo = warehouses_repo
        self.locations = locations  # LocationService
        self.params_repo = params_repo
        self.on_order = on_order
        self.username = username
        self.form = RecordForm(S.MOVEMENT)
        # what the stock value does not take from the movements (decision 0048); the module sets the table
        self.variances: VarianceLog = MemoryVarianceLog()
        # Other modules tell how to open their documents: doc type -> {document number: record id} (e.g. "SO":
        # the invoice / credit note numbers of the sales invoices)
        self.document_ids: dict[str, Callable[[], dict[str, Any]]] = {}
        # set by the module: the date of the last posted count of a warehouse ("" = none); a manual movement may not
        # be dated before it (the count fixed the stock of that day)
        self.counted_until: Callable[[str], str] = lambda warehouse: ""

    # ---------------------------------------------------------- master files (for the other modules)
    def product(self, code: str) -> Row | None:
        return self.products_repo.get(text(code)) if text(code) else None

    def warehouse(self, code: str) -> Row | None:
        return self.warehouses_repo.get(text(code)) if text(code) else None

    def default_location(self, product: str, warehouse: str) -> str:
        """The default location of a product in a warehouse (replenishment parameters), "" when none."""
        par = self.params_repo.get(text(product), text(warehouse)) if text(product) and text(warehouse) else None
        return text((par or {}).get("cDefaultLocation"))

    def lock_products(self, codes: Iterable[str]) -> None:
        """Lock every product a document is about to move, in one order (sorted): call it after locking the
        document and before reading the stock (decision 0003: document, then products)."""
        self.ledger.lock_many(codes)

    def update_costs(self, code: str, avg: str, last: str | None = None) -> None:
        """Write only the average (and last) cost of a product: the rest of the product is not rewritten, so an edit
        of the product saved at the same time is not lost (and does not bring back an older cost)."""
        changes: Row = {"cCode": code, "dAvgCost": avg}
        if last is not None:
            changes["dLastCost"] = last
        self.products_repo.update(changes)

    # ---------------------------------------------------------- balances
    def balances(self, staged: Iterable[Row] = ()) -> Balances:
        return with_staged(self.ledger.balances(), staged)

    def changes_after(self, day: str, products: Iterable[str] | None = None, warehouse: str = "") -> list[Change]:
        """What the movements dated after a day changed, by day and stock line (see the ledger)."""
        return self.ledger.changes_after(day, products, warehouse)

    def balances_at(self, day: str, changes: list[Change] | None = None) -> Balances:
        """The balances at the end of `day` (YYYY-MM-DD): today's less the movements dated after it (decision 0048).
        The expiry dates are today's. `changes`: changes_after(day) already read (then only its products are right)."""
        now_ = self.balances()
        out = dict(now_)
        for _day, key, dq, dr in self.changes_after(day) if changes is None else changes:
            b = out.get(key)
            if b is None:
                fields = ("cProduct", "cWarehouse", "cLocation", "cLot", "cSerial")
                b = {**dict(zip(fields, key, strict=True)), "qty": 0.0, "reserved": 0.0, "dExpiry": ""}
            elif b is now_.get(key):
                b = dict(b)  # the balances are cached for the request: never changed here
            b["qty"], b["reserved"] = round(b["qty"] - dq, 6), round(b["reserved"] - dr, 6)
            out[key] = b
        return out

    @staticmethod
    def lowest_after(at: Balances, changes: list[Change]) -> dict[Key, float]:
        """The lowest quantity of each stock line at the end of a later day, starting from `at` (balances_at a day)
        and the changes made since; only the lines that moved."""
        running: dict[Key, float] = {}
        out: dict[Key, float] = {}
        for _day, key, dq, _dr in changes:  # one row per day and line, in date order
            start = running[key] if key in running else at.get(key, {"qty": 0.0})["qty"]
            running[key] = round(start + dq, 6)
            out[key] = min(out.get(key, running[key]), running[key])
        return out

    def product_totals(
        self, code: str, warehouse: str | None = None, bal: Balances | None = None
    ) -> tuple[float, float]:
        """(on hand, reserved) of a product, in a warehouse or in all of them."""
        if bal is not None:
            qty = res = 0.0
            for (p, w, *_rest), b in bal.items():
                if p == code.upper() and (warehouse is None or w == warehouse.upper()):
                    qty += b["qty"]
                    res += b["reserved"]
            return qty, res
        per = self.ledger.totals().get(code.upper(), {})
        if warehouse is not None:
            return per.get(warehouse.upper(), (0.0, 0.0))
        return sum(q for q, _r in per.values()), sum(r for _q, r in per.values())

    def quantity_at(self, warehouse: str, location: str) -> float:
        return sum(
            b["qty"]
            for (_p, w, loc, *_x), b in self.balances().items()
            if w == warehouse.upper() and loc == location.upper()
        )

    def has_stock_at(self, warehouse: str, location: str) -> bool:
        """Is there stock (any product) at this location of the warehouse ("" = no location)?"""
        return any(
            abs(b["qty"]) > EPS
            for (_p, w, loc, *_x), b in self.balances().items()
            if w == warehouse.upper() and loc == location.upper()
        )

    def lots_at(
        self,
        product: str,
        warehouse: str,
        location: str = "",
        status_label: Callable[[str, str], str] = lambda product, lot: "",
    ) -> list[Row]:
        """The lots of a product with stock on hand in a warehouse (in one location of it, or in all of them when
        location is ""): the list of the Lot field of a manual movement (lookup stock_lots).
        One row per lot (codes compared ignoring case): code = the lot, label = "available UOM · expiry · locations
        (when no location is given) · status (status_label(product, lot): "" for a released lot)"; the quantity shown
        is the available one (on hand - reserved: what a save checks), dQty is on hand, dAvailable available;
        dExpiry (the earliest of its balances), cSerial (when the lot has one serial with stock there) and cLocation
        (when it is in one location) fill the movement. Only the balances with a positive quantity on hand count. Sorted by expiry (first to expire first, none last), then
        by lot. Empty without a product or a warehouse."""
        p, w, loc = text(product).upper(), text(warehouse).upper(), text(location).upper()
        if not p or not w:
            return []
        lots: dict[str, Row] = {}
        for (bp, bw, bloc, blot, _bserial), b in self.balances().items():
            if bp != p or bw != w or not blot or (loc and bloc != loc) or b["qty"] <= EPS:
                continue
            r = lots.setdefault(
                blot, {"cLot": b["cLot"], "qty": 0.0, "free": 0.0, "dExpiry": "", "places": [], "serials": []}
            )
            r["qty"] += b["qty"]
            r["free"] += b["qty"] - b["reserved"]
            expiry = text(b.get("dExpiry"))[:10]
            if expiry and (not r["dExpiry"] or expiry < r["dExpiry"]):
                r["dExpiry"] = expiry
            if b["cLocation"] not in r["places"]:
                r["places"].append(b["cLocation"])
            if b["cSerial"] not in r["serials"]:
                r["serials"].append(b["cSerial"])  # "" too: stock without a serial makes the serial unknown
        uom = text((self.product(product) or {}).get("cStockUOM"))
        rows = []
        for r in lots.values():
            places = sorted(x for x in r["places"] if x)
            parts = [
                f"{quantity(r['free'])} {uom}".strip(),
                r["dExpiry"],
                "" if loc else ", ".join(places),
                status_label(product, r["cLot"]),
            ]
            rows.append(
                {
                    "code": r["cLot"],
                    "label": " · ".join(x for x in parts if x),
                    "dQty": quantity(r["qty"]),
                    "dAvailable": quantity(r["free"]),
                    "dExpiry": r["dExpiry"],
                    "cSerial": r["serials"][0] if len(r["serials"]) == 1 else "",  # "" when none
                    "cLocation": r["places"][0] if len(r["places"]) == 1 else "",
                }
            )
        rows.sort(key=lambda r: (not r["dExpiry"], r["dExpiry"], r["code"].upper()))
        return rows

    def destination_check(self, product: str, warehouse: str, location: str, lot: str = "") -> Row:
        """Can this location receive this lot of the product (an IN, a positive adjustment, the destination of a
        transfer)? Read only, the rules of a save (location_closed, mixing_refusal): {"ok": true} or {"ok": false,
        "error": unknown_ref | blocked_location | location_mixed | location_mixed_lots, "detail"}. Nothing to check
        (ok) without a product, a warehouse or a location."""
        if not (text(product) and text(warehouse) and text(location)):
            return {"ok": True}
        wh = self.warehouse(warehouse)
        loc = self.locations.find_in(wh["cCode"], location) if wh else None
        if wh is None or loc is None:
            return {"ok": False, "error": "unknown_ref", "detail": ""}
        refusal = self._refusal_at(product, lot, wh["cCode"], loc, self.balances())
        return {"ok": True} if refusal is None else {"ok": False, "error": refusal[0], "detail": refusal[1]}

    def expiry_warnings(self, product: str, lot: str, expiry: str) -> list[Row]:
        """What the entry of stock into this lot with this expiry date would answer in "warnings", before it is saved:
        the rule of a save (_set_expiry)."""
        m: Row = {"cType": "IN", "cProduct": text(product), "cLot": text(lot), "dExpiry": text(expiry)}
        self._set_expiry(m, self.balances(), (text(product).upper(), "", "", text(lot).upper(), ""))
        return m.get("warnings", [])

    def destination_refusals(self, product: str, warehouse: str, lot: str = "") -> dict[str, tuple[str, str]]:
        """The locations of a warehouse that cannot receive this lot of the product: LOCATION (upper case) ->
        (error code, detail), the rules of destination_check (one read of the balances)."""
        wh = self.warehouse(warehouse) if text(product) and text(warehouse) else None
        if wh is None:
            return {}
        bal = self.balances()
        out = {}
        for loc in self.locations.repo.all(lines=False):
            if loc["cWarehouse"].upper() == wh["cCode"].upper():
                refusal = self._refusal_at(product, lot, wh["cCode"], loc, bal)
                if refusal:
                    out[loc["cCode"].upper()] = refusal
        return out

    def _refusal_at(self, product: str, lot: str, warehouse: str, loc: Row, bal: Balances) -> tuple[str, str] | None:
        if location_closed(loc):
            return "blocked_location", ""
        prod = self.product(product)
        return mixing_refusal(prod["cCode"] if prod else text(product), text(lot), warehouse, loc, bal)

    # ---------------------------------------------------------- uses (before deleting a master record)
    def product_used(self, code: str) -> bool:
        return self.ledger.used(product=code)

    def warehouse_used(self, code: str) -> bool:
        return self.ledger.used(warehouse=code)

    def location_used(self, warehouse: str, code: str) -> bool:
        return self.ledger.used(warehouse=warehouse, location=code)

    def has_history(self, code: str) -> bool:
        """Did the product ever move, in any branch? A stock line stays in the balances once it was used, at 0 too."""
        p = text(code).upper()
        return any(k[0] == p for k in self.balances()) or self.product_used(code)

    def untracked(self, code: str, field: str) -> bool:
        """Is some stock of the product (on hand or reserved) kept without a lot (cLot) / a serial number (cSerial)?"""
        p = text(code).upper()
        return any(
            k[0] == p and not text(b[field]) and (abs(b["qty"]) > EPS or abs(b["reserved"]) > EPS)
            for k, b in self.balances().items()
        )

    def movements_of_document(self, doc_type: str, doc_no: str) -> list[Row]:
        """The movements a document posted (e.g. REC 900107), with the product's description."""
        return [self.view(m) for m in self.ledger.of_document(doc_type, doc_no)]

    # ---------------------------------------------------------- movements
    def movement_from(self, p: Row) -> Row:
        m = self.form.apply(self.form.blank(), p)
        m["cType"] = m["cType"] or "IN"
        m["cDocType"] = m["cDocType"] or "MAN"
        m["dDate"] = m["dDate"] or today()
        if m["dQty"] == "":
            raise AppError("required", "dQty")
        m["dQty"] = quantity(number(m["dQty"]))
        return m

    def _place(self, m: Row, wf: str, lf: str) -> tuple[Row, Row | None]:
        wh = self.warehouses_repo.get(m.get(wf)) if text(m.get(wf)) else None
        if wh is None:
            raise AppError("required" if not m.get(wf) else "unknown_ref", wf)
        m[wf] = wh["cCode"]
        has_locs = wh.get("lUseLocations") and self.locations.has_locations(wh["cCode"])
        if has_locs and not m.get(lf):
            raise AppError("required", lf)
        if m.get(lf):
            loc = self.locations.find_in(wh["cCode"], m[lf])
            if loc is None:
                raise AppError("unknown_ref", lf)
            m[lf] = loc["cCode"]
            if location_closed(loc):
                raise AppError("blocked_location", lf)
            return wh, loc
        return wh, None

    def check(self, m: Row, staged: Sequence[Row] = ()) -> Row:
        """Validate a movement against the master files and the stock (balances + `staged` movements).
        Fills the codes' spelling; returns the product. Locks the product until the end of the transaction."""
        prod = self.products_repo.get(m["cProduct"]) if text(m["cProduct"]) else None
        if prod is None:
            raise AppError("required" if not m["cProduct"] else "unknown_ref", "cProduct")
        m["cProduct"] = prod["cCode"]
        self.ledger.lock(prod["cCode"])
        prod = self.products_repo.get(m["cProduct"])
        if not prod.get("lStocked"):
            raise AppError("not_stocked", "cProduct")
        q = number(m["dQty"])
        if m["cType"] in ("IN", "OUT", "TRF") and q <= 0:
            raise AppError("positive", "dQty")
        if abs(q) < EPS:
            raise AppError("required", "dQty")

        wh, loc = self._place(m, "cWarehouse", "cLocation")
        dest = None
        if m["cType"] == "TRF":
            dest = self._place(m, "cWhTo", "cLocTo")
            if dest[0]["cCode"] == wh["cCode"] and (m.get("cLocTo") or "") == (m.get("cLocation") or ""):
                raise AppError("same_location", "cLocTo")
        else:
            m["cWhTo"], m["cLocTo"] = "", ""

        if prod.get("lLotControl") and not m.get("cLot"):
            raise AppError("lot_required", "cLot")
        if prod.get("lSerialControl"):
            if not m.get("cSerial"):
                raise AppError("serial_required", "cSerial")
            if abs(q) != 1 and m["cType"] != "RSV":
                raise AppError("serial_qty", "dQty")
        self._refuse_negative_cost(m)

        bal = self.balances(staged)
        key = (
            prod["cCode"].upper(),
            wh["cCode"].upper(),
            text(m.get("cLocation")).upper(),
            text(m.get("cLot")).upper(),
            text(m.get("cSerial")).upper(),
        )
        self._set_expiry(m, bal, key)
        if prod.get("lExpiryControl") and m["cType"] == "IN" and not m.get("dExpiry"):
            raise AppError("required", "dExpiry")
        b = bal.get(key, {"qty": 0.0, "reserved": 0.0})
        decrease = -q if m["cType"] in ("ADJ", "CNT") and q < 0 else q if m["cType"] in ("OUT", "TRF") else 0
        # A count states what is on the shelf: it may go below the reserved quantity (the reservations are then
        # over-committed, which the count reports), never below zero. The other decreases keep the reservations.
        free = b["qty"] if m["cType"] == "CNT" else b["qty"] - b["reserved"]
        if decrease and free - decrease < -EPS and not wh.get("lAllowNegative"):
            raise AppError("insufficient_stock", "dQty", detail=quantity(free))
        if m["cType"] == "RSV":
            if q > 0 and b["qty"] - b["reserved"] - q < -EPS:
                raise AppError("insufficient_stock", "dQty", detail=quantity(b["qty"] - b["reserved"]))
            if q < 0 and b["reserved"] + q < -EPS:
                raise AppError("insufficient_reserved", "dQty", detail=quantity(b["reserved"]))
        if (
            prod.get("lSerialControl")
            and increases_stock(m)
            and any(
                k[0] == prod["cCode"].upper() and k[4] == text(m.get("cSerial")).upper() and v["qty"] > EPS
                for k, v in bal.items()
            )
        ):
            raise AppError("duplicate", "cSerial", 409)  # a serial number is in stock once only

        # Mixing rules of the location that receives the stock
        incoming = dest if m["cType"] == "TRF" else (wh, loc) if increases_stock(m) or m["cType"] == "IN" else None
        if incoming and incoming[1] is not None:
            iw, il = incoming
            assert il is not None
            refusal = mixing_refusal(prod["cCode"], text(m.get("cLot")), iw["cCode"], il, bal)
            if refusal:
                field = "cLocTo" if m["cType"] == "TRF" else "cLocation"
                raise AppError(refusal[0], field, detail=refusal[1] or None)
        return prod

    @staticmethod
    def _set_expiry(m: Row, bal: Balances, key: Key) -> None:
        """The expiry date of stock that comes in or is transferred (decision 0048). A lot has one date:
        - a transfer keeps the one of the lot (or of the stock line, without a lot), whatever is given;
        - no date given: the lot's;
        - another date than the one of the stock on hand: the earliest of the two, for the whole lot, and the movement
          says so in "warnings" (not stored): lot_expiry_kept (detail: the date kept) when the date given was later,
          lot_expiry_earlier (detail: the date the lot had) when the lot now expires earlier."""
        moved = m["cType"] == "TRF"
        if not (moved or increases_stock(m)):
            return
        given = text(m.get("dExpiry"))[:10]
        if not key[3]:
            if moved:  # the date given counts only for stock that has none
                m["dExpiry"] = (bal[key]["dExpiry"] if key in bal else "") or given
            return
        rows = [b for k, b in bal.items() if k[0] == key[0] and k[3] == key[3] and b["dExpiry"]]
        held = min((b["dExpiry"] for b in rows if b["qty"] > EPS), default="")
        if moved or not given:
            m["dExpiry"] = held or min((b["dExpiry"] for b in rows), default="") or given
        elif held and held != given:
            m["dExpiry"] = min(held, given)
            code = "lot_expiry_kept" if held < given else "lot_expiry_earlier"
            m["warnings"] = [{"code": code, "cProduct": m["cProduct"], "cLot": m["cLot"], "detail": held}]

    def post(self, m: Row, prod: Row) -> Row:
        """Cost the movement (the product's costing) and add it to the ledger, with the variance of the stock value when
        there is one (decision 0048): the movement values and the variances of a product add up to its stock value.

        The product is read again: a document checks all its lines first, so two lines of the same product would
        otherwise cost the second one with the average before the first. Only its costs are written back
        (update_costs): the stock never rewrites the rest of the product."""
        prod = self.products_repo.get(prod["cCode"]) or prod
        self._refuse_negative_cost(m)
        q = to_decimal(m["dQty"])
        costing = costing_of(prod)
        before = to_decimal(self.product_totals(prod["cCode"])[0])
        unit_before = costing.unit_value(prod)
        cost, change = unit_before, {"OUT": -q, "TRF": ZERO, "RSV": ZERO}.get(m["cType"], q)
        if increases_stock(m):
            cost = costing.receipt_cost(prod, m)
            purchase = m["cType"] in PURCHASE_TYPES
            costing.receive(prod, before, q, cost, is_purchase=purchase)
            self.update_costs(prod["cCode"], prod["dAvgCost"], prod.get("dLastCost", "") if purchase else None)
        elif m["cType"] == "ADJ" and m.get("cDocType") == "PROD" and text(m.get("dUnitCost")):
            # a production report reversed: it goes out at the cost it came in, so its variance is taken back
            if not costing.by_average(prod):
                cost = to_decimal(m["dUnitCost"])
        unit_after = costing.unit_value(prod)
        stock_change = stock_value(before + change, unit_after) - stock_value(before, unit_before)
        # The movement is worth what it changes in the value of the stock: the cents of the roundings follow the goods,
        # and the last unit out takes what is left. A receipt at another cost than the one that values the stock (a
        # standard cost, a negative stock) is worth what it cost, and the difference is a variance.
        booked = stock_change
        if cost != unit_before and not (costing.by_average(prod) and before >= 0):
            booked = stock_value(q, cost)
        m["dUnitCost"] = unit_cost(cost)
        m["dValue"] = amount(booked)
        m["dAvgCostAfter"] = unit_cost(prod["dAvgCost"]) if text(prod.get("dAvgCost")) else ""
        m["cUser"] = m.get("cUser") or self.username()
        m["dCreated"] = now()
        posted = self.ledger.append(m)
        if booked != stock_change:
            self.variances.add(
                {
                    "kind": "negative_stock" if costing.by_average(prod) else "standard_price",
                    "day": date.fromisoformat(text(m["dDate"])[:10]),
                    "product": prod["cCode"],
                    "cost_method": prod.get("cCostMethod") or "avg",
                    "movement_no": posted["iNo"],
                    "doc_type": text(m.get("cDocType")),
                    "doc_no": text(m.get("cDocNo")),
                    "warehouse": m["cWarehouse"],
                    "qty": q,
                    "unit_cost": cost,
                    "stock_unit_cost": unit_after,
                    "movement_value": booked,
                    "stock_change": stock_change,
                    "amount": stock_change - booked,
                }
            )
        return posted

    @staticmethod
    def _refuse_negative_cost(m: Row) -> None:
        """No movement has a negative unit cost, whoever posts it: it would give the stock a negative value."""
        if text(m.get("dUnitCost")) and to_decimal(m["dUnitCost"]) < 0:
            raise AppError("negative", "dUnitCost")

    def cost_basis_changed(self, before: Row, after: Row) -> None:
        """The standard cost or the cost method of a product was changed (the caller holds the product's lock): with
        stock on hand its value changes without a movement, which is recorded as a variance."""
        old, new = costing_of(before).unit_value(before), costing_of(after).unit_value(after)
        on_hand = to_decimal(self.product_totals(after["cCode"])[0])
        change = stock_value(on_hand, new) - stock_value(on_hand, old)
        if change == 0:
            return
        method = after.get("cCostMethod") or "avg"
        self.variances.add(
            {
                "kind": "standard_change" if method == (before.get("cCostMethod") or "avg") else "method_change",
                "day": today_date(),
                "product": after["cCode"],
                "cost_method": method,
                "movement_no": None,
                "qty": on_hand,
                "unit_cost": old,
                "stock_unit_cost": new,
                "movement_value": ZERO,
                "stock_change": change,
                "amount": change,
            }
        )

    def add(self, payload: Row, user: str | None = None) -> Row:
        """Check, cost and post a movement from a payload (another module, the seed)."""
        m = self.movement_from(payload)
        prod = self.check(m)
        if user:
            m["cUser"] = user
        return self.post(m, prod)

    def add_manual(self, payload: Row, may_reserve: bool = False) -> Row:
        """A movement typed on the Stock movements screen (or sent to POST /api/stock-movements):
        - its document type is always MAN (the documents post their own movements: REC, SO, CNT...);
        - a reservation (RSV) only when the caller may reserve by hand (the sales and the production reserve
          through their documents);
        - not dated before the last posted count of its warehouse(s) (the count fixed the stock of that day: an
          older movement would change a balance that was counted)."""
        m = self.movement_from({**payload, "cDocType": "MAN"})
        if m["cType"] == "VAL":  # a value adjustment is posted by a supplier invoice only (revalue)
            raise AppError("invalid_choice", "cType")
        if m["cType"] == "RSV" and not may_reserve:
            raise AppError("forbidden", "cType", 403)
        day = text(m["dDate"])[:10]
        for wf in ("cWarehouse", "cWhTo") if m["cType"] == "TRF" else ("cWarehouse",):  # cWhTo: transfers only
            counted = self.counted_until(text(m.get(wf))) if text(m.get(wf)) else ""
            if counted and day < counted:
                raise AppError("before_count", "dDate", detail=counted)
        return self.post(m, self.check(m))

    def revalue(
        self,
        product: str,
        value: Any,
        avg: str,
        last: str,
        doc_no: str,
        warehouse: str,
        reason: str = "",
        comment: str = "",
        day: str = "",
        user: str | None = None,
        doc_type: str = "INV",
    ) -> Row | None:
        """A change of the stock value without a quantity (decision 0025: a supplier invoice posted at another price
        than its reception; doc_type "PROD": a cost of a production order known late). The caller holds the product's lock (stock.lock_products) and calculated the new average
        cost `avg` (Costing.revalue); `last` is the new last cost (the invoice's unit cost, company currency).
        Writes the costs (update_costs) and, when the stock value or the average changes, one VAL movement
        (dQty 0, dUnitCost = `last`, dValue = the value absorbed, dAvgCostAfter = `avg`; document `doc_type`
        `doc_no`), numbered like every movement (decision 0018). Never through post() / check(): it moves no quantity.
        `last` "": the last cost stays. `avg` "": the average is calculated here.

        Returns the movement: its dValue is **what the stock absorbed**; None: nothing was. The caller books the rest
        (`value` - dValue) as a variance. The stock absorbs nothing at standard cost or with nothing on hand, and never
        loses more than its value."""
        prod = self.products_repo.get(text(product))
        if prod is None:
            return None
        before = text(prod.get("dAvgCost"))
        on_hand = to_decimal(self.product_totals(prod["cCode"])[0])
        by_average = costing_of(prod).by_average(prod)
        val = ZERO
        if by_average and on_hand > 0:
            # the average with all its decimals, so that the stock takes exactly this value (decision 0048)
            val = max(to_decimal(amount(value)), -stock_value(on_hand, before))
            exact = exact_cost(Costing.average_after(before, on_hand, val))
        else:  # the average given is for information (standard cost)
            exact = before if by_average or not text(avg) or unit_cost(before) == unit_cost(avg) else avg
        # a credit can bill a negative cost: it is no cost for a later receipt without a price
        self.update_costs(prod["cCode"], exact, last if text(last) and to_decimal(last) >= 0 else None)
        if val == 0 and to_decimal(exact) == to_decimal(before):
            return None
        m = self.form.blank()
        m.update(
            {
                "cType": "VAL",
                "cProduct": prod["cCode"],
                "dQty": "0",
                "dUnitCost": last,
                "cWarehouse": text(warehouse),
                "cLocation": "",
                "cWhTo": "",
                "cLocTo": "",
                "cLot": "",
                "cSerial": "",
                "cDocType": doc_type,
                "cDocNo": text(doc_no),
                "cReason": text(reason),
                "cComment": text(comment),
                "dDate": text(day)[:10] or today(),
                "dValue": amount(val),
                "dAvgCostAfter": text(avg) or unit_cost(exact),
                "cUser": user or self.username(),
                "dCreated": now(),
            }
        )
        return self.ledger.append(m)

    def view(self, m: Row, products: dict[str, Row] | None = None) -> Row:
        prod = (products or {}).get(m["cProduct"].upper()) if products is not None else None
        if prod is None:
            prod = self.products_repo.get(m["cProduct"]) or {}
        return {
            **m,
            "cDescFR": prod.get("cDescFR", ""),
            "cDescEN": prod.get("cDescEN", ""),
            "cUOM": prod.get("cStockUOM", ""),
        }

    def movements_view(self) -> list[Row]:
        products = {p["cCode"].upper(): p for p in self.products_repo.all(lines=False)}
        return [self.view(m, products) for m in self.ledger.all()]

    def get_movement(self, no: int) -> Row:
        m = self.ledger.get(no)
        if m is None:
            raise AppError("not_found", status=404)
        return self.view(m)

    # ---------------------------------------------------------- lists
    @staticmethod
    def unit_cost(prod: Row) -> float:
        return costing_of(prod).unit_cost(prod)

    def stock_rows(self, include_zero: bool = False, bal: Balances | None = None) -> list[Row]:
        """The stock lines (today's, or those of the balances given: balances_at)."""
        rows = []
        products = {p["cCode"].upper(): p for p in self.products_repo.all(lines=False)}
        places = self.locations.index()
        for b in (self.balances() if bal is None else bal).values():
            if not include_zero and abs(b["qty"]) < EPS and abs(b["reserved"]) < EPS:
                continue
            prod = products.get(b["cProduct"].upper(), {})
            loc = places.get((b["cWarehouse"].upper(), b["cLocation"].upper())) if b["cLocation"] else None
            rows.append(
                {
                    "cProduct": b["cProduct"],
                    "cDescFR": prod.get("cDescFR", ""),
                    "cDescEN": prod.get("cDescEN", ""),
                    "cCategory": prod.get("cCategory", ""),
                    "cWarehouse": b["cWarehouse"],
                    "cLocation": b["cLocation"],
                    "cZone": (loc or {}).get("cZone", ""),
                    "cLocationType": (loc or {}).get("cType", ""),
                    "cLot": b["cLot"],
                    "cSerial": b["cSerial"],
                    "dExpiry": b["dExpiry"],
                    "dQtyOnHand": quantity(b["qty"]),
                    "dQtyReserved": quantity(b["reserved"]),
                    "dQtyAvailable": quantity(b["qty"] - b["reserved"]),
                    "cUOM": prod.get("cStockUOM", ""),
                    "dValue": amount(stock_value(b["qty"], costing_of(prod).unit_value(prod))) if prod else "0.00",
                }
            )
        rows.sort(key=lambda r: (r["cProduct"], r["cWarehouse"], r["cLocation"], r["cLot"], r["cSerial"]))
        return rows

    def statement(
        self,
        product: str,
        warehouse: str,
        location: str = "",
        lot: str = "",
        serial: str = "",
        date_from: str = "",
        date_to: str = "",
        types: Sequence[str] = (),
    ) -> Row:
        """The stock card of one stock line (product + warehouse + location + lot + serial): every movement that
        changed it, in date order, with what came in, what went out and the balance after each one. Movements
        before `date_from` make the opening balance; reservations change the reserved quantity, not the balance.
        `types` (movement codes) only hides rows: the balances always count every movement (decision 0001).
        The figures (on hand, reserved, available, expiry) are those at the end of the period: every movement up
        to `date_to` (all of them without `date_to`), decision 0009. The product and the warehouse are required
        (422 required/product, /warehouse); the dates are YYYY-MM-DD (422 invalid_date/from, /to); an unknown product is
        404 not_found."""
        if not text(product):
            raise AppError("required", "product")
        if not text(warehouse):
            raise AppError("required", "warehouse")
        date_from, date_to = filter_day(date_from, "from"), filter_day(date_to, "to")
        wanted = list(dict.fromkeys(c for c in (text(t).upper() for t in types) if c))
        if any(c not in S.MOVE_TYPES for c in wanted):
            raise AppError("invalid_choice", "type")
        prod = self.products_repo.get(product)
        if prod is None:
            raise AppError("not_found", status=404)
        key = (prod["cCode"].upper(), text(warehouse).upper(), text(location).upper())
        hits: list[tuple[Row, float, float]] = []
        for m in self.ledger.of_product(prod["cCode"], lot=text(lot), serial=text(serial)):
            for wh, loc, dq, dr in effects(m):
                if (wh.upper(), text(loc).upper()) == key[1:]:
                    hits.append((m, dq, dr))
        hits.sort(key=lambda h: (text(h[0].get("dDate")), int(h[0].get("iNo") or 0)))
        ids = {t: fn() for t, fn in self.document_ids.items() if any(h[0].get("cDocType") == t for h in hits)}
        balance = reserved = opening = opening_res = closing = end_qty = end_res = 0.0
        expiry = ""
        rows: list[Row] = []
        for m, dq, dr in hits:
            day = text(m.get("dDate"))
            balance = round(balance + dq, 6)
            reserved = round(reserved + dr, 6)
            if not date_to or day <= date_to:  # the figures at the end of the period
                end_qty, end_res = balance, reserved
                if dq > 0 and m.get("dExpiry"):
                    expiry = text(m["dExpiry"])
            if date_from and day < date_from:
                opening, opening_res, closing = balance, reserved, balance
                continue
            if date_to and day > date_to:
                continue
            closing = balance  # the real balance after the last movement of the period, shown or not
            if wanted and m["cType"] not in wanted:
                continue
            doc_id = ids.get(text(m.get("cDocType")), {}).get(text(m.get("cDocNo")))
            rows.append(
                {
                    "iNo": m["iNo"],
                    "dDate": day,
                    "cType": m["cType"],
                    "cDocType": text(m.get("cDocType")),
                    "cDocNo": text(m.get("cDocNo")),
                    "iDocId": doc_id if doc_id is not None else "",
                    "cReason": text(m.get("cReason")),
                    "cUser": text(m.get("cUser")),
                    "dQtyIn": quantity(dq) if dq > 0 else "",
                    "dQtyOut": quantity(-dq) if dq < 0 else "",
                    "dQtyReserved": quantity(dr) if dr else "",
                    "dBalance": quantity(balance),
                    "dUnitCost": m.get("dUnitCost", ""),
                    "dValue": self._line_value(m, dq),
                    "lTransfer": m["cType"] == "TRF",
                    "cFrom": (
                        (m["cWarehouse"] + (" / " + m["cLocation"] if m.get("cLocation") else ""))
                        if m["cType"] == "TRF"
                        else ""
                    ),
                    "cTo": (
                        (m["cWhTo"] + (" / " + m["cLocTo"] if m.get("cLocTo") else "")) if m["cType"] == "TRF" else ""
                    ),
                }
            )
        if not date_to:  # today's: another place of the lot may have given it an earlier date
            line = self.balances().get((*key, text(lot).upper(), text(serial).upper()))
            expiry = line["dExpiry"] if line else expiry
        place: Row = (self.locations.find_in(warehouse, location) if text(location) else None) or {}
        house: Row = (self.warehouses_repo.get(warehouse) if text(warehouse) else None) or {}
        return {
            "cProduct": prod["cCode"],
            "cDescFR": prod.get("cDescFR", ""),
            "cDescEN": prod.get("cDescEN", ""),
            "cUOM": prod.get("cStockUOM", ""),
            "cWarehouse": house.get("cCode", text(warehouse)),
            "cWarehouseName": house.get("cNameFR", ""),
            "cLocation": place.get("cCode", text(location)),
            "cLot": text(lot),
            "cSerial": text(serial),
            "dExpiry": expiry,
            "lLotControl": bool(prod.get("lLotControl")),
            "dFrom": date_from,
            "dTo": date_to,
            "cTypes": wanted,
            "dOpening": quantity(opening),
            "dOpeningReserved": quantity(opening_res),
            "dQtyOnHand": quantity(end_qty),
            "dQtyReserved": quantity(end_res),
            "dQtyAvailable": quantity(end_qty - end_res),
            "dClosing": quantity(closing),
            "items": rows,
        }

    @staticmethod
    def _line_value(m: Row, dq: float) -> str:
        """What a movement is worth on a stock card: its own value. A transfer changes no value of the stock: what the
        goods moved cost, out of one place and into the other."""
        if not dq:
            return ""
        if m["cType"] != "TRF" and text(m.get("dValue")):
            return amount(m["dValue"])
        return amount(to_decimal(dq) * to_decimal(m.get("dUnitCost")))

    def valuation_rows(self) -> list[Row]:
        per: dict[tuple[str, str], dict[str, Any]] = {}
        for b in self.balances().values():
            k = (b["cProduct"].upper(), b["cWarehouse"].upper())
            per.setdefault(k, {"cProduct": b["cProduct"], "cWarehouse": b["cWarehouse"], "qty": 0.0})["qty"] += b["qty"]
        products = {p["cCode"].upper(): p for p in self.products_repo.all(lines=False)}
        houses: dict[str, list[dict[str, Any]]] = {}
        for v in per.values():
            if abs(v["qty"]) >= EPS:
                houses.setdefault(v["cProduct"].upper(), []).append(v)
        for code, stock in houses.items():  # the warehouses of a product add up to the value of the product
            prod = products.get(code, {})
            for v, value in zip(
                stock, split_value([v["qty"] for v in stock], costing_of(prod).unit_value(prod)), strict=True
            ):
                v["value"] = value
        rows = []
        for v in per.values():
            if "value" not in v:
                continue
            prod = products.get(v["cProduct"].upper(), {})
            rows.append(
                {
                    "cProduct": v["cProduct"],
                    "cDescFR": prod.get("cDescFR", ""),
                    "cDescEN": prod.get("cDescEN", ""),
                    "cCategory": prod.get("cCategory", ""),
                    "cWarehouse": v["cWarehouse"],
                    "cCostMethod": prod.get("cCostMethod", "avg"),
                    "dQtyOnHand": quantity(v["qty"]),
                    "cUOM": prod.get("cStockUOM", ""),
                    "dUnitCost": unit_cost(costing_of(prod).unit_value(prod)),
                    "dValue": amount(v["value"]),
                    "cGLInventory": prod.get("cGLInventory", ""),
                }
            )
        rows.sort(key=lambda r: (r["cProduct"], r["cWarehouse"]))
        return rows

    def product_view(self, r: Row, full: bool = True) -> Row:
        """A product with its stock: totals in lists; by warehouse, value, on order and margin for one product."""
        out = dict(r)
        if text(out.get("dAvgCost")):
            out["dAvgCost"] = unit_cost(out["dAvgCost"])  # kept with more decimals (decision 0048)
        if not full:
            qty, res = self.product_totals(r["cCode"])
            out.update({"dQtyOnHand": quantity(qty), "dQtyAvailable": quantity(qty - res)})
            return out
        rows: dict[str, dict[str, Any]] = {}
        for (p, w, *_rest), b in self.balances().items():
            if p != r["cCode"].upper():
                continue
            s = rows.setdefault(w, {"cWarehouse": b["cWarehouse"], "qty": 0.0, "reserved": 0.0})
            s["qty"] += b["qty"]
            s["reserved"] += b["reserved"]
        cost = self.unit_cost(r)
        unit = costing_of(r).unit_value(r)
        stock = []
        for s, value in zip(rows.values(), split_value([s["qty"] for s in rows.values()], unit), strict=True):
            wh = self.warehouses_repo.get(s["cWarehouse"])
            par = self.params_repo.get(r["cCode"], s["cWarehouse"])
            stock.append(
                {
                    "cWarehouse": s["cWarehouse"],
                    "cWarehouseName": (wh or {}).get("cNameFR", ""),
                    "dQtyOnHand": quantity(s["qty"]),
                    "dQtyReserved": quantity(s["reserved"]),
                    "dQtyAvailable": quantity(s["qty"] - s["reserved"]),
                    "dValue": amount(value),
                    "dReorderPoint": (par or {}).get("dReorderPoint", ""),
                }
            )
        qty = sum(s["qty"] for s in rows.values())
        res = sum(s["reserved"] for s in rows.values())
        price = number(r.get("dPrice1"))
        out.update(
            {
                "stock": sorted(stock, key=lambda s: s["cWarehouse"]),
                "dQtyOnHand": quantity(qty),
                "dQtyReserved": quantity(res),
                "dQtyAvailable": quantity(qty - res),
                "dQtyOnOrder": quantity(self.on_order(r["cCode"])),
                "dStockValue": amount(stock_value(qty, unit)),
                "dMarginPct": f"{(price - cost) / price * 100:.1f}" if price and cost else "",
            }
        )
        return out
