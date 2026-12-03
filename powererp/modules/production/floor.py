"""The shop floor of a production order (M3b): issue the materials by lot, give them back, report the product made.

An order released (or in progress) moves the stock, one stock movement per lot, document PROD with the order number:
- issue: the materials go out of their warehouse (the one written on the order's material: the recipe line's, else
  the component's default warehouse, docs/decisions/0028; empty: the order's), lot by lot in the order of the
  product's pick policy (FEFO for a product with an expiry date, inventory/picking.py); an expired lot or a blocked
  location is never used; by default each material followed in the stock and not backflushed takes what is left to
  issue (required - issued). issue_check() shows the lots it would take, without moving anything;
- return: a quantity issued comes back into the lot and location it went out of, at the cost it went out at;
- report: the quantity made goes into the order's warehouse: lot = the one typed, else the order's, else MO<order>
  for a lot-controlled product; expiry = the one typed, else the day + the shelf life of the product; location = the
  one typed, else the default location of the product in the warehouse (Inventory > Replenishment parameters), else
  the warehouse's receiving location (also when the default location holds another lot: one lot per location).
  Before it, the backflushed materials go out for the quantity reported (required x reported / quantity of the
  order). The co-products and by-products of the recipe go in with it (docs/decisions/0010): their quantity for the
  quantity reported (in their stock unit), the same lot rules, their own shelf life and default location. The cost
  the report takes into the stock is the actual cost of the order (materials issued + the estimated operations for
  the quantity made) for the share of the order made, split by the cost share of each output (dCostPct, the main
  product the rest). A lot-controlled material that was not issued at all is a warning (the genealogy of the lot
  made misses it), refused when the recipe says so (lStrictIssue).
Every movement is checked by the stock service first; nothing moves while one problem is left. The first movement
puts a released order in progress. The order keeps what went out (issues: the lots used) and what came in (outputs:
the lots made, with their product): its genealogy.

Concurrency (docs/decisions/0003): every write reads the order locked first, checks its status and what is left on
that copy, then locks the products it moves (sorted, always in the same order), then reads the stock.
Posting date (docs/decisions/0012): dDate may be today or a day back down to the release of the order, never in the
future; the expiry of the lots taken is always checked on the real today.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from powererp.core.errors import AppError
from powererp.core.values import amount, number, quantity, round_half_up, text, to_decimal, today, unit_cost
from powererp.modules.inventory.picking import location_usable, pick_order, received_dates, shortage_code

from .orders import EPS, ProductionOrderService, main_share
from .recipes import stock_round

Row = dict[str, Any]
Rows = list[Row]
DOC_TYPE = "PROD"
FLOOR = ("released", "in_progress")
MIXED = ("location_mixed", "location_mixed_lots")


def _q(value: Any) -> float:
    """A stock quantity at the stock's precision (4 decimals, half up; a positive one never becomes 0)."""
    return float(stock_round(value)) if number(value) > 0 else 0.0


class ShopFloorService:
    def __init__(
        self, orders: ProductionOrderService, username: Callable[[], str], today_fn: Callable[[], str] = today
    ):
        self.orders = orders
        self.refs = orders.refs
        self.username = username
        self.today = today_fn  # the real today: expiry checks and the latest posting date

    @property
    def stock(self) -> Any:
        return self.refs["stock"]()

    # ---------------------------------------------------------- issue
    def issue_check(self, no: int, payload: Row) -> Row:
        """The lots an issue would take: {ok, problems, allocations}. Nothing moves (nothing is locked)."""
        order = self._floor(self.orders.get(no))
        rows, problems = self._issue_plan(order, payload, lock=False)
        return {"ok": not problems, "problems": problems, "allocations": rows}

    def issue(self, no: int, payload: Row) -> Row:
        order = self._floor(self.orders.lock(no))  # locked, then what is left is computed on this copy
        rows, problems = self._issue_plan(order, payload, lock=True)
        self._raise(problems)
        self._post(order, rows)
        return self._save(order)

    def _issue_plan(self, order: Row, payload: Row, lock: bool) -> tuple[Rows, Rows]:
        day = self._day(payload, order)
        wanted, problems = self._wanted(order, payload)
        if lock:
            self._lock_products(m["cComponent"] for m, _q in wanted)
        rows, more = self._allocate(order, wanted, day, "issue")
        problems += more
        if not rows and not problems:
            problems.append(self._problem(None, "nothing_to_issue", ""))
        return rows, problems

    def _stocked(self, code: str) -> bool:
        return bool((self.refs["products"](code) or {}).get("lStocked"))

    def _wanted(self, order: Row, payload: Row) -> tuple[list[tuple[Row, float]], Rows]:
        """(material, quantity to issue): the lines given ({iSeq, dQty}), else what is left of each material followed
        in the stock that is not backflushed (a material not stocked never goes out: it is never "left")."""
        lines = payload.get("lines")
        if lines is None:
            out = [
                (m, self._left(m))
                for m in order["materials"]
                if m["cIssueMethod"] != "backflush" and self._stocked(m["cComponent"])
            ]
            return [(m, q) for m, q in out if q > EPS], []
        mats = {int(m["iSeq"]): m for m in order["materials"]}
        wanted: list[tuple[Row, float]] = []
        problems: Rows = []
        for ln in lines:
            m = mats.get(int(number(ln.get("iSeq"))))
            if m is None:
                problems.append(self._problem(None, "unknown_ref", text(ln.get("iSeq"))))
                continue
            raw = number(ln.get("dQty"))
            if raw < 0:
                problems.append(self._problem(m, "positive", ""))
            elif raw > EPS:
                wanted.append((m, _q(raw)))
        return wanted, problems

    @staticmethod
    def _left(m: Row) -> float:
        return _q(to_decimal(m["dQtyRequired"]) - to_decimal(m["dQtyIssued"]))

    def _allocate(self, order: Row, wanted: list[tuple[Row, float]], day: str, kind: str) -> tuple[Rows, Rows]:
        """The lots each material takes, in the order of its pick policy, against the stock and what the previous
        materials already took. The expiry of the lots is checked on the real today, whatever the posting day."""
        stock = self.stock
        bal = {k: dict(v) for k, v in stock.balances().items()}
        received = received_dates(stock, {m["cComponent"].upper() for m, _q in wanted})
        held = self.refs.get("held_lots", set)()
        now = self.today()
        rows: Rows = []
        problems: Rows = []
        for m, need in wanted:
            prod = self.refs["products"](m["cComponent"]) or {}
            if not prod.get("lStocked"):
                continue  # not followed in the stock: nothing goes out
            wh_code = text(m.get("cWarehouse")) or order["cWarehouse"]
            wh = self.refs["warehouses"](wh_code) or {"cCode": wh_code}

            def usable(location: str, w: str = wh["cCode"]) -> bool:
                return location_usable(stock, w, location)

            left = Decimal(str(need))
            for b, free in pick_order(prod, wh["cCode"], bal, now, received, usable, held):
                if left <= 0:
                    break
                take = min(to_decimal(free), left)
                b["qty"] = float(to_decimal(b["qty"]) - take)
                left -= take
                rows.append(self._row(m, wh["cCode"], b, float(take), kind, day))
            if left > 0:
                lots = prod.get("lLotControl") or prod.get("lSerialControl")
                if wh.get("lAllowNegative") and not lots:
                    rows.append(self._row(m, wh["cCode"], {}, float(left), kind, day))
                    continue
                problems.append(
                    self._problem(
                        m,
                        shortage_code(prod, wh["cCode"], bal, held),
                        f"{quantity(need)} > {quantity(Decimal(str(need)) - left)} {m['cUOM']}",
                    )
                )
        return rows, problems

    def _row(self, m: Row, wh: str, b: Row, qty: float, kind: str, day: str) -> Row:
        return {
            "iMovement": 0,
            "dDate": day,
            "cUser": self.username(),
            "cKind": kind,
            "iSeq": m["iSeq"],
            "cComponent": m["cComponent"],
            "cWarehouse": wh,
            "cLocation": b.get("cLocation", ""),
            "cLot": b.get("cLot", ""),
            "cSerial": b.get("cSerial", ""),
            "dExpiry": text(b.get("dExpiry"))[:10],
            "dQty": quantity(qty),
            "cUOM": m["cUOM"],
            "dValue": "",
        }

    # ---------------------------------------------------------- return
    def give_back(self, no: int, payload: Row) -> Row:
        """A quantity issued comes back into its lot and location: {iSeq, cLot, cLocation, cSerial, dQty}."""
        order = self._floor(self.orders.lock(no))
        raw = number(payload.get("dQty"))
        if raw <= 0:
            raise AppError("positive" if text(payload.get("dQty")) else "required", "dQty")
        q = _q(raw)
        day = self._day(payload, order)
        same = [
            i
            for i in order["issues"]
            if int(i["iSeq"]) == int(number(payload.get("iSeq")))
            and all(text(i[f]).upper() == text(payload.get(f)).upper() for f in ("cLot", "cLocation", "cSerial"))
        ]
        net = sum((to_decimal(i["dQty"]) for i in same), Decimal(0))
        if not same or net <= 0:
            raise AppError("not_issued", "iSeq", status=409)
        if to_decimal(q) > net:
            raise AppError("over_return", "dQty", status=409, detail=quantity(net))
        value = sum((to_decimal(i["dValue"]) for i in same), Decimal(0))
        first = next(i for i in same if i["cKind"] != "return")
        self._lock_products([first["cComponent"]])
        row = {**first, "iMovement": 0, "dDate": day, "cUser": self.username(), "cKind": "return"}
        row["dQty"] = quantity(-q)
        row["_unit"] = value / net
        self._post(order, [row])
        return self._save(order)

    # ---------------------------------------------------------- report
    def report(self, no: int, payload: Row) -> Row:
        """The quantity made goes into the stock (see the module's docstring): {dQty, cLot, dExpiry, cLocation, dDate}.
        The order comes back with "warnings": the lot-controlled materials not issued (when the recipe allows it)."""
        order = self._floor(self.orders.lock(no))
        records = self.orders.records
        if records is not None:
            records.check_not_blocked(order)  # a critical "block" step out of its limits
        raw = number(payload.get("dQty"))
        if raw <= 0:
            raise AppError("positive" if text(payload.get("dQty")) else "required", "dQty")
        qty = _q(raw)
        day = self._day(payload, order)
        warnings = self._unissued(order)
        if warnings and self._strict(order):
            detail = ", ".join(w["cComponent"] for w in warnings)
            raise AppError("materials_not_issued", "materials", 409, detail=detail)
        share = to_decimal(qty) / to_decimal(order["dQty"]) if number(order["dQty"]) > EPS else Decimal(0)
        flush = [
            (m, _q(to_decimal(m["dQtyRequired"]) * share))
            for m in order["materials"]
            if m["cIssueMethod"] == "backflush"
        ]
        flush = [(m, q) for m, q in flush if q > EPS]
        lot = text(payload.get("cLot")) or order["cLot"] or f"MO{order['iNo']}"  # 0010: typed, order's, MO<no>
        outputs = [self._output(order, payload, qty, day, lot)]
        outputs += self._coproduct_outputs(order, payload, share, day, lot)
        self._lock_products([m["cComponent"] for m, _q in flush] + [o["cProduct"] for o in outputs])
        rows, problems = self._allocate(order, flush, day, "backflush")
        self._raise(problems)
        made = {(text(o.get("cProduct")).upper(), text(o.get("cLot")).upper()) for o in order["outputs"]}
        self._post(order, rows, outputs, qty)
        order["dQtyDone"] = quantity(to_decimal(order["dQtyDone"]) + to_decimal(qty))
        for c in order.get("coproducts", []):
            got = sum(
                (to_decimal(o["dQty"]) for o in outputs if o["cProduct"].upper() == c["cProduct"].upper()), Decimal(0)
            )
            c["dQtyDone"] = quantity(to_decimal(c.get("dQtyDone")) + got)
        if outputs[0]["cLot"] and not order["cLot"]:
            order["cLot"] = outputs[0]["cLot"]
        saved = self._save(order)
        if records is not None:
            for o in outputs:  # a lot made after a "hold the lot" deviation of the order is held too
                if o["cLot"] and (o["cProduct"].upper(), o["cLot"].upper()) not in made:
                    records.hold_new_lot(order, o["cLot"], o["cProduct"])
        saved["warnings"] = warnings
        return saved

    def _unissued(self, order: Row) -> Rows:
        """The lot-controlled materials (not backflushed) of which nothing was issued: a warning on the report."""
        out = []
        for m in order["materials"]:
            if m["cIssueMethod"] == "backflush" or number(m["dQtyIssued"]) > EPS:
                continue
            prod = self.refs["products"](m["cComponent"]) or {}
            if prod.get("lStocked") and (prod.get("lLotControl") or prod.get("lSerialControl")):
                out.append({"iSeq": m["iSeq"], "cComponent": m["cComponent"], "code": "material_not_issued"})
        return out

    def _strict(self, order: Row) -> bool:
        recipes = self.refs.get("recipes")
        recipe = recipes.find(order["cProduct"], order["cRevision"]) if recipes is not None else None
        return bool((recipe or {}).get("lStrictIssue"))

    def _output(self, order: Row, payload: Row, qty: float, day: str, lot: str) -> Row:
        """The main product reported, with the lot of the report."""
        prod = self.refs["products"](order["cProduct"]) or {}
        to_stock = self.refs["recipes"].stock_factor(order["cUOM"], prod)  # recipe unit -> stock unit
        made = _q(to_decimal(qty) * to_decimal(to_stock))
        return self._made(order, prod, "main", made, lot, text(payload.get("dExpiry")), payload, day)

    def _coproduct_outputs(self, order: Row, payload: Row, share: Decimal, day: str, lot: str) -> Rows:
        """The co-products and by-products for the share of the order reported, with the lot of the report. One that
        is not followed in the stock goes nowhere: its share of the cost stays an expense of the order (0010)."""
        out = []
        for c in order.get("coproducts", []):
            made = _q(to_decimal(c["dQtyPlanned"]) * share)
            if made <= EPS:
                continue
            prod = self.refs["products"](c["cProduct"]) or {}
            if not prod.get("lStocked"):
                continue  # not followed in the stock: nothing goes in
            out.append(self._made(order, prod, c["cKind"], made, lot, "", payload, day, c.get("dCostPct")))
        return out

    def _made(
        self,
        order: Row,
        prod: Row,
        kind: str,
        qty: float,
        lot: str,
        expiry: str,
        payload: Row,
        day: str,
        cost_pct: Any = None,
    ) -> Row:
        wh = self.refs["warehouses"](order["cWarehouse"]) or {"cCode": order["cWarehouse"]}
        if expiry:
            expiry = self._typed_expiry(expiry, day, prod)
        if prod.get("lExpiryControl") and not expiry:
            typed = text(payload.get("dExpiry")) if kind != "main" else ""
            expiry = self._expiry(day, prod) or (self._typed_expiry(typed, day, prod) if typed else "")
            if not expiry:
                raise AppError("required", "dExpiry", detail=prod.get("cCode") if kind != "main" else None)
        location = text(payload.get("cLocation")) if kind == "main" else ""
        return {
            "iMovement": 0,
            "dDate": day,
            "cUser": self.username(),
            "cProduct": prod.get("cCode") or order["cProduct"],
            "cKind": kind,
            "dQty": quantity(qty),
            "cUOM": text(prod.get("cStockUOM")) or order["cUOM"],
            "cWarehouse": wh["cCode"],
            "cLocation": location or self._location(prod, wh),
            "_auto": not location,
            "_receiving": text(wh.get("cReceivingLoc")),
            "_share": main_share(order) if kind == "main" else to_decimal(cost_pct) / 100,
            "cLot": lot if prod.get("lLotControl") else (text(payload.get("cLot")) if kind == "main" else ""),
            "dExpiry": expiry,
            "dUnitCost": "",
            "dValue": "",
        }

    def _typed_expiry(self, expiry: str, day: str, prod: Row) -> str:
        """A typed expiry (docs/decisions/0012): never before the day made, never after the day + the shelf life."""
        try:
            typed = date.fromisoformat(expiry[:10]).isoformat()
        except ValueError:
            raise AppError("invalid_date", "dExpiry") from None
        if typed < day:
            raise AppError("expiry_before_day", "dExpiry", detail=day)
        longest = self._expiry(day, prod)
        if longest and typed > longest:
            raise AppError("expiry_after_shelf_life", "dExpiry", detail=longest)
        return typed

    @staticmethod
    def _expiry(day: str, prod: Row) -> str:
        """The day made + the shelf life of the product (the day is never after today: docs/decisions/0012)."""
        days = int(number(prod.get("iShelfLifeDays")))
        if days <= 0:
            return ""
        return (date.fromisoformat(day) + timedelta(days=days)).isoformat()

    def _location(self, prod: Row, wh: Row) -> str:
        """The default location of the product in the warehouse, else the warehouse's receiving location."""
        return self._location_source(prod, wh)[0]

    def _location_source(self, prod: Row, wh: Row) -> tuple[str, str]:
        """(location, source) of an "Automatic" output: source "default" (the product's default location in the
        warehouse), "receiving" (the warehouse's receiving location) or "" (none). The replenishment parameters are
        read by their key (product, warehouse), ignoring case."""
        code, wh_code = text(prod.get("cCode")), text(wh.get("cCode"))
        par = self.stock.params_repo.get(code, wh_code) if code and wh_code else None
        default = text((par or {}).get("cDefaultLocation"))
        if default:
            return default, "default"
        receiving = text(wh.get("cReceivingLoc"))
        return receiving, "receiving" if receiving else ""

    def report_location(self, order: Row) -> Row:
        """Where a report of the main product left on "Automatic" goes first: {cLocation (spelled as the location
        record writes it, "" when none), cSource ("default" | "receiving" | ""), lRequired (no location while the
        warehouse uses locations: the report would be refused with required on cLocation)}. Read only, nothing is
        locked. At report time a default location holding another lot still falls back to the receiving one. A
        default location whose record no longer exists is still announced as it is written in the parameters: the
        report then fails with unknown_ref on cLocation (the parameters must be corrected)."""
        prod = self.refs["products"](order["cProduct"]) or {"cCode": order["cProduct"]}
        wh = self.refs["warehouses"](order["cWarehouse"]) or {"cCode": order["cWarehouse"]}
        code, source = self._location_source(prod, wh)
        locations = self.stock.locations
        if code:
            loc = locations.find_in(wh["cCode"], code)
            code = loc["cCode"] if loc else code
        required = not code and bool(wh.get("lUseLocations")) and bool(locations.has_locations(wh["cCode"]))
        return {"cLocation": code, "cSource": source, "lRequired": required}

    # ---------------------------------------------------------- cost of a report
    def _report_cost(self, order: Row, qty: float) -> Decimal:
        """The cost the quantity reported takes into the stock: the actual cost of the order so far (materials
        issued, net of returns, this report's backflush included + the estimated operations for the quantity made)
        for the share of the order made (done / quantity, at most 1), less what the earlier reports already took
        (dReportedCost: the whole cost of each report, the shares of the co-products not followed in the stock
        included, so they are never taken again by the main product). With nothing consumed yet (materials not
        followed in the stock), the estimate for the quantity reported."""
        order_qty = to_decimal(order["dQty"])
        done = to_decimal(order["dQtyDone"]) + to_decimal(qty)
        if order_qty <= 0:
            return Decimal(0)
        ratio = min(Decimal(1), done / order_qty)
        material = sum((to_decimal(i["dValue"]) for i in order["issues"]), Decimal(0))
        operation = to_decimal(order["dEstOperationCost"]) * done / order_qty
        target = material * ratio + operation
        if target <= 0:
            return to_decimal(order["dEstCost"]) * to_decimal(qty) / order_qty
        return max(target - self._taken(order), Decimal(0))

    @staticmethod
    def _taken(order: Row) -> Decimal:
        """What the earlier reports took (an order reported before 0037 kept only the values of its outputs)."""
        if text(order.get("dReportedCost")):
            return to_decimal(order["dReportedCost"])
        return sum((to_decimal(o["dValue"]) for o in order["outputs"]), Decimal(0))

    def _split(self, order: Row, outputs: Rows, cost: Decimal) -> list[Decimal]:
        """The value of each output of a report, in cents, rounded on the cumulative cost (0004, 0010): the reports so
        far took `before`, they take `after` with this one; a co-product gets round(after x share) - round(before x
        share), the same for a co-product not in the stock (its share is an expense of the order), and the main
        product the rest. After every report the outputs (and the expensed shares) add up to dReportedCost exactly."""
        before = round_half_up(self._taken(order), 2)
        after = round_half_up(before + cost, 2)
        order["dReportedCost"] = amount(after)

        def part(share: Decimal) -> Decimal:
            return round_half_up(after * share, 2) - round_half_up(before * share, 2)

        posted = {o["cProduct"].upper() for o in outputs if o["cKind"] != "main"}
        rest = after - before
        for c in order.get("coproducts", []):
            if c["cProduct"].upper() not in posted:  # not in the stock (or nothing of it this time): expensed
                rest -= part(to_decimal(c.get("dCostPct")) / 100)
        values: list[Decimal] = []
        for o in outputs:
            if o["cKind"] == "main":
                values.append(Decimal(0))
                continue
            v = part(o["_share"])
            rest -= v
            values.append(v)
        return [rest if o["cKind"] == "main" else v for o, v in zip(outputs, values, strict=True)]

    # ---------------------------------------------------------- posting
    def _lock_products(self, codes: Iterable[str]) -> None:
        """Lock the stock of these products, sorted (the same order in every request: no deadlock), before the
        stock is read; the order itself is locked before (docs/decisions/0003). Every product the step moves
        (materials, the product made, its co-products and by-products) in one call: StockService.lock_products."""
        stocked = sorted(
            {
                p["cCode"]
                for p in (self.refs["products"](c) for c in {text(c) for c in codes if text(c)})
                if p and p.get("lStocked")
            }
        )
        lock_all = getattr(self.stock, "lock_products", None)
        if lock_all is not None:
            lock_all(stocked)
            return
        ledger: Any = getattr(self.stock, "ledger", None)  # a stand-in stock of the unit tests
        if ledger is not None:
            for code in stocked:
                ledger.lock(code)

    def _check_output(self, order: Row, output: Row, staged: list[tuple[Row, Row]]) -> tuple[Row, Row]:
        stock = self.stock
        while True:
            m = stock.movement_from(self._out_payload(order, output))
            try:
                return m, stock.check(m, [s for s, _p in staged])
            except AppError as e:
                receiving = output["_receiving"]
                if (
                    output["_auto"]
                    and e.code in MIXED
                    and receiving
                    and output["cLocation"].upper() != receiving.upper()
                ):
                    output["cLocation"], output["_auto"] = receiving, False
                    continue
                raise AppError(
                    e.code, e.field, e.status, detail=f"{output['cProduct']} {e.detail or ''}".strip()
                ) from None

    def _post(self, order: Row, rows: Rows, outputs: Rows | None = None, qty: float = 0.0) -> None:
        """Check every movement (with the ones before it), then post them all and keep them on the order: the
        materials first, then the outputs at their share of the cost of the report."""
        stock = self.stock
        staged: list[tuple[Row, Row]] = []
        for r in rows:
            m = stock.movement_from(self._payload(order, r))
            try:
                staged.append((m, stock.check(m, [s for s, _p in staged])))
            except AppError as e:
                raise AppError(
                    e.code, e.field, e.status, detail=f"{r['cComponent']} {e.detail or ''}".strip()
                ) from None
        checked = list(staged)
        made: list[tuple[Row, Row]] = []
        for o in outputs or []:  # each output is checked with the materials and the outputs before it
            made.append(self._check_output(order, o, checked))
            checked.append(made[-1])
        for r, (m, prod) in zip(rows, staged, strict=True):
            d = stock.post(m, prod)
            r.pop("_unit", None)
            r["iMovement"] = d["iNo"]
            r["dValue"] = amount(-to_decimal(d["dValue"]))  # the cost taken by the order (negative for a return)
            order["issues"].append(r)
            for mat in order["materials"]:
                if int(mat["iSeq"]) == int(r["iSeq"]):
                    mat["dQtyIssued"] = quantity(to_decimal(mat["dQtyIssued"]) + to_decimal(r["dQty"]))
        if outputs:
            values = self._split(order, outputs, self._report_cost(order, qty))
            for o, (m, prod), value in zip(outputs, made, values, strict=True):
                o.pop("_share", None)
                q = to_decimal(o["dQty"])
                # the exact value of the share: a unit cost precise enough that qty x cost rounds to it (0004)
                m["dUnitCost"] = format(value / q, ".10f") if q > 0 else "0"
                d = stock.post(m, prod)
                o.pop("_auto", None)
                o.pop("_receiving", None)
                o["cLocation"] = d.get("cLocation", o["cLocation"])
                o["iMovement"] = d["iNo"]
                o["dUnitCost"] = unit_cost(value / q) if q > 0 else "0"
                o["dValue"] = amount(to_decimal(d["dValue"]))
                order["outputs"].append(o)
        if order["cStatus"] == "released":
            order["history"].append(self.orders._event("start", "released", "in_progress", ""))
            order["cStatus"] = "in_progress"

    @staticmethod
    def _payload(order: Row, r: Row) -> Row:
        q = number(r["dQty"])
        back = q < 0
        p = {
            "cType": "ADJ" if back else "OUT",  # a return comes back at the cost it went out at, into its lot
            "cProduct": r["cComponent"],
            "dQty": quantity(abs(q)),
            "cWarehouse": r["cWarehouse"],
            "cLocation": r["cLocation"],
            "cLot": r["cLot"],
            "cSerial": r["cSerial"],
            "cDocType": DOC_TYPE,
            "cDocNo": str(order["iNo"]),
            "cReason": order["cProduct"],
            "dDate": r["dDate"],
        }
        if back:
            p["dUnitCost"] = unit_cost(r.get("_unit", 0))
            p["dExpiry"] = r["dExpiry"]
        return p

    @staticmethod
    def _out_payload(order: Row, o: Row) -> Row:
        return {
            "cType": "IN",
            "cProduct": o["cProduct"],
            "dQty": o["dQty"],
            "dUnitCost": o["dUnitCost"],
            "cWarehouse": o["cWarehouse"],
            "cLocation": o["cLocation"],
            "cLot": o["cLot"],
            "dExpiry": o["dExpiry"],
            "cDocType": DOC_TYPE,
            "cDocNo": str(order["iNo"]),
            "cReason": order["cProduct"],
            "dDate": o["dDate"],
        }

    # ---------------------------------------------------------- helpers
    @staticmethod
    def _floor(order: Row) -> Row:
        if order["cStatus"] not in FLOOR:
            raise AppError("invalid_status", status=409, detail=order["cStatus"])
        for key in ("issues", "outputs", "coproducts", "history"):
            order.setdefault(key, [])
        return order

    def _save(self, order: Row) -> Row:
        self.orders.repo.update(order, [order["iNo"]])
        return self.orders.view(order)

    def _day(self, payload: Row, order: Row) -> str:
        """The posting date (docs/decisions/0012): today by default; never after today (a future date would let a
        lot past its expiry be used, or give the lot made a longer shelf life); never before the order was released."""
        now = self.today()
        day = text(payload.get("dDate"))[:10] or now
        try:
            day = date.fromisoformat(day).isoformat()  # compared as text below: one spelling
        except ValueError:
            raise AppError("invalid_date", "dDate") from None
        if day > now:
            raise AppError("future_date", "dDate", detail=now)
        released = text(order.get("dReleased"))[:10]
        if released and day < released:
            raise AppError("before_release", "dDate", detail=released)
        return day

    @staticmethod
    def _problem(m: Row | None, code: str, detail: str) -> Row:
        return {
            "iSeq": m["iSeq"] if m else 0,
            "cComponent": m["cComponent"] if m else "",
            "code": code,
            "detail": detail,
        }

    @staticmethod
    def _raise(problems: Rows) -> None:
        if problems:
            p = problems[0]
            detail = f"{p['cComponent']} {p['detail']}".strip()
            status = 409 if p["code"] in ("insufficient_stock", "nothing_to_issue") else 400
            raise AppError(p["code"], "materials", status, detail=detail or None)
