"""The shop floor of a production order (M3b): issue the materials by lot, give them back, report the product made.

An order released (or in progress) moves the stock, one stock movement per lot, document PROD with the order number:
- issue: the materials go out of their warehouse (the one written on the order's material: the recipe line's, else
  the component's default warehouse, docs/decisions/0028; empty: the order's), lot by lot in the order of the
  product's pick policy (FEFO for a product with an expiry date, inventory/picking.py); an expired lot or a blocked
  location is never used; by default each material followed in the stock and not backflushed takes what is left to
  issue (required - issued). issue_check() shows the lots it would take, without moving anything;
- return: a quantity issued that the quantity made did not need comes back into the lot and location it went out of,
  at the cost it went out at (docs/decisions/0049; else material_used: the report is reversed first);
- report: the quantity made goes into the order's warehouse: lot = the one typed, else the order's, else MO<order>
  for a lot-controlled product; expiry = the one typed, else the day + the shelf life of the product; location = the
  one typed, else the default location of the product in the warehouse (Inventory > Replenishment parameters), else
  the warehouse's receiving location (also when the default location holds another lot: one lot per location).
  Before it, the backflushed materials go out for the quantity reported (required x reported / quantity of the
  order). The co-products and by-products of the recipe go in with it (docs/decisions/0010): their quantity for the
  quantity reported (in their stock unit), the same lot rules, their own shelf life and default location. The cost
  the report takes into the stock is what the quantity made has to carry (costs.py, 0049: the materials issued up to
  its need + its estimated operations), split by the cost share of each output (dCostPct, the main
  product the rest). A lot-controlled material that was not issued at all is a warning (the genealogy of the lot
  made misses it), refused when the recipe says so (lStrictIssue). More than what is left to make is confirmed
  (lConfirmOver), up to OVER_MAX_PCT;
- reverse: undoes one report (0049): what it made goes out, its backflushed materials come back;
- settle: after an issue or a return, and at completion, a cost that changed for goods already reported is put on
  those still in the stock; the part of the goods that are gone is the variance of the order (0049).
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
from powererp.core.values import (
    amount,
    boolean,
    number,
    quantity,
    round_half_up,
    text,
    to_decimal,
    today,
    unit_cost,
)
from powererp.core.versioning import bump
from powererp.modules.inventory.costing import Costing
from powererp.modules.inventory.picking import location_usable, pick_order, received_dates, shortage_code

from .costs import STEP, cost_due, live_outputs, main_share, place, reported_cost, return_value, returnable
from .orders import EPS, ProductionOrderService
from .recipes import stock_round

Row = dict[str, Any]
Rows = list[Row]
DOC_TYPE = "PROD"
FLOOR = ("released", "in_progress")
MIXED = ("location_mixed", "location_mixed_lots")
OVER_MAX_PCT = 25  # above the quantity of the order: confirmed up to this, refused after it (0049)
ZERO = Decimal(0)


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
        self.settle(order, rows[0]["dDate"])
        return self._save(order)

    def _issue_plan(self, order: Row, payload: Row, lock: bool) -> tuple[Rows, Rows]:
        day = self._day(payload, order)
        wanted, problems = self._wanted(order, payload)
        if lock:
            self._lock_products([m["cComponent"] for m, _q in wanted] + self._made_products(order))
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
            "iReport": 0,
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
        first = next(i for i in same if to_decimal(i["dQty"]) > 0)
        material = next(m for m in order["materials"] if int(m["iSeq"]) == int(first["iSeq"]))
        free = returnable(order, material)
        if to_decimal(q) > free:  # the quantity made needed it (0049): the report is reversed first
            raise AppError("material_used", "dQty", status=409, detail=quantity(free))
        self._lock_products([first["cComponent"], *self._made_products(order)])
        self._post(order, [self._back(order, first, to_decimal(q), day)])
        self.settle(order, day)
        return self._save(order)

    def _back(self, order: Row, taken: Row, qty: Decimal, day: str, report: int = 0) -> Row:
        """The row of a quantity of a material given back, at the cost it left the stock at."""
        value = return_value(order, int(taken["iSeq"]), place(taken), qty, report)
        row = {**taken, "iMovement": 0, "dDate": day, "cUser": self.username(), "cKind": "return", "iReport": report}
        return {**row, "dQty": quantity(-qty), "_unit": value / qty}

    # ---------------------------------------------------------- report
    def report(self, no: int, payload: Row) -> Row:
        """The quantity made goes into the stock (see the module's docstring): {dQty, cLot, dExpiry, cLocation, dDate}.
        The order comes back with "warnings": the lot-controlled materials not issued (when the recipe allows it), and
        those of the stock movements (a lot has one expiry date: lot_expiry_kept, lot_expiry_earlier)."""
        order = self._floor(self.orders.lock(no))
        records = self.orders.records
        if records is not None:
            records.check_not_blocked(order)  # a critical "block" step out of its limits
        raw = number(payload.get("dQty"))
        if raw <= 0:
            raise AppError("positive" if text(payload.get("dQty")) else "required", "dQty")
        qty = _q(raw)
        self._check_over(order, qty, payload)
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
        products = [m["cComponent"] for m, _q in flush] + [o["cProduct"] for o in outputs]
        self._lock_products(products + self._made_products(order))
        self.settle(order, day)  # an order reported before 0049: what its goods did not take yet is theirs
        rows, problems = self._allocate(order, flush, day, "backflush")
        self._raise(problems)
        number_ = 1 + max((int(r.get("iReport") or 0) for r in order["outputs"]), default=0)
        for r in rows + outputs:
            r["iReport"] = number_
        outputs[0]["dQtyReported"] = quantity(qty)
        made = {(text(o.get("cProduct")).upper(), text(o.get("cLot")).upper()) for o in order["outputs"]}
        warnings = warnings + self._post(order, rows, outputs, qty)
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

    @staticmethod
    def _check_over(order: Row, qty: float, payload: Row) -> None:
        """More than what is left to make (0049): refused until it is confirmed (lConfirmOver), and never more than
        OVER_MAX_PCT above the quantity of the order, whatever is confirmed (a typo: 5000 for 50.00)."""
        planned, done = to_decimal(order["dQty"]), to_decimal(order["dQtyDone"])
        if done + to_decimal(qty) <= planned:
            return
        most = max(planned * (100 + OVER_MAX_PCT) / 100 - done, ZERO)
        if to_decimal(qty) > most:
            raise AppError("over_production_limit", "dQty", detail=quantity(most))
        if not boolean(payload.get("lConfirmOver")):
            raise AppError("over_production", "dQty", 409, detail=quantity(max(planned - done, ZERO)))

    # ---------------------------------------------------------- reverse a report
    def reverse(self, no: int, payload: Row) -> Row:
        """Undo one report (0049): {iReport, cComment}. What it made goes out of its lot and location, its backflushed
        materials come back into theirs at the cost they left, and the quantity, the cost and the genealogy of the
        order are what they were. Refused when the goods are no longer there (report_not_on_hand)."""
        order = self._floor(self.orders.lock(no))
        report = int(number(payload.get("iReport")))
        if report <= 0:
            raise AppError("required", "iReport")
        made = [o for o in order["outputs"] if int(o.get("iReport") or 0) == report]
        if not made:
            raise AppError("unknown_ref", "iReport")
        if any(to_decimal(o["dQty"]) < 0 for o in made):
            raise AppError("report_reversed", "iReport", 409)
        used = [i for i in order["issues"] if int(i.get("iReport") or 0) == report]
        day = self.today()
        self._lock_products([r["cComponent"] for r in used] + self._made_products(order))
        self.settle(order, day)
        self._check_on_hand(made)
        before = cost_due(order)
        back = [(i, min(to_decimal(i["dQty"]), self._still_issued(order, i))) for i in used]
        self._post(order, [self._back(order, i, q, day, report) for i, q in back if q > 0])
        qty = to_decimal(next(o["dQtyReported"] for o in made if o["cKind"] == "main"))
        order["dQtyDone"] = quantity(to_decimal(order["dQtyDone"]) - qty)
        for c in order["coproducts"]:
            got = sum((to_decimal(o["dQty"]) for o in made if o["cProduct"].upper() == c["cProduct"].upper()), ZERO)
            c["dQtyDone"] = quantity(to_decimal(c.get("dQtyDone")) - got)
        self._take_out(order, made, before - cost_due(order), day, qty)
        order["cLot"] = next((o["cLot"] for o in live_outputs(order) if o["cKind"] == "main" and o["cLot"]), "")
        note = f"{report}: {quantity(qty)} {order['cUOM']} {text(payload.get('cComment'))}".strip()
        order["history"].append(self.orders._event("reverse", order["cStatus"], order["cStatus"], note))
        return self._save(order)

    @staticmethod
    def _still_issued(order: Row, taken: Row) -> Decimal:
        """What is issued and not given back of a material from the place (lot, location) of this issue: a part of it
        may have been returned by hand since (an extra issue from another lot stays issued)."""
        same = (i for i in order["issues"] if int(i["iSeq"]) == int(taken["iSeq"]) and place(i) == place(taken))
        return sum((to_decimal(i["dQty"]) for i in same), ZERO)

    def _check_on_hand(self, made: Rows) -> None:
        """Every output of the report is still in its lot and location, not reserved."""
        bal = self.stock.balances()
        for o in made:
            k = (text(o["cProduct"]).upper(), *place(o))
            b = bal.get(k, {"qty": 0.0, "reserved": 0.0})
            free = to_decimal(b["qty"]) - to_decimal(b["reserved"])
            if free < to_decimal(o["dQty"]):
                detail = f"{o['cProduct']} {o['cLot']}".strip() + f": {quantity(free)} < {o['dQty']} {o['cUOM']}"
                raise AppError("report_not_on_hand", "iReport", 409, detail=detail)

    def _take_out(self, order: Row, made: Rows, cost: Decimal, day: str, qty: Decimal) -> None:
        """The outputs of a report go out (a negative adjustment: they are not consumed) and take `cost` with them.
        The stock values them at its average: the difference is put on what is left of the product; with nothing left
        it stays in the variance of the order. A product at standard cost has its standard value in the stock, whatever
        the order cost: the order takes back `cost`, less the share of the quantity reversed (`qty`) in its variance
        (a cost that came after the reports: they never carried it)."""
        stock, before = self.stock, reported_cost(order)
        shares = self._shares(order, cost)
        posted = {o["cProduct"].upper() for o in made}
        taken = sum((v for product, _kind, v in shares if product not in posted), ZERO)
        standard = {p: v for p, _k, v in shares if p in posted and self._at_standard(self.refs["products"](p) or {})}
        late = to_decimal(order.get("dVariance")) * qty / (to_decimal(order["dQtyDone"]) + qty)
        whole = sum(standard.values(), ZERO)
        for product, kind, value in shares:
            for o in (x for x in made if x["cProduct"].upper() == product):
                q = to_decimal(o["dQty"])
                note = f"Report {o['iReport']} reversed"
                body = {"cType": "ADJ", "dQty": quantity(-q), "dUnitCost": ""}
                if product in standard:
                    out = max(value - round_half_up(late * value / whole, 2), ZERO) if whole else ZERO
                    body["dUnitCost"] = format(out / q, ".10f")
                m = stock.movement_from({**self._out_payload(order, o), **body, "cComment": note, "dDate": day})
                d = stock.post(m, stock.check(m))
                if product not in standard:
                    out = -to_decimal(d["dValue"])
                row = {**o, "iMovement": d["iNo"], "dDate": day, "cUser": self.username()}
                # the unit cost of what goes out, not the one it came in at: the stock values it at its average
                row.update(dQty=quantity(-q), dValue=amount(-out), dUnitCost=unit_cost(out / q))
                if o["cKind"] == "main":
                    row["dQtyReported"] = quantity(-to_decimal(o["dQtyReported"]))
                order["outputs"].append(row)
                taken += out
                if product not in standard:
                    taken -= self._revalue(order, product, kind, out - value, day, note)
        order["dReportedCost"] = amount(before - taken)
        order["dVariance"] = amount(cost_due(order) - before + taken)
        self._clear_rounding(order)

    @staticmethod
    def _clear_rounding(order: Row) -> None:
        """Nothing made is left on the order: what the rounding of the average cost (4 decimals) left goes too."""
        if to_decimal(order["dQtyDone"]) > 0:
            return
        gone = [-to_decimal(o["dQty"]) for o in order["outputs"] if to_decimal(o["dQty"]) < 0]
        if abs(reported_cost(order)) <= sum(gone, ZERO) * STEP + Decimal("0.01") * len(gone):
            order["dReportedCost"], order["dVariance"] = "0.00", "0.00"

    # ---------------------------------------------------------- settle
    def settle(self, order: Row, day: str = "") -> None:
        """Put on the goods made a cost that changed after they were reported (0049): materials issued late or given
        back. The part of the goods still on hand takes its share (a value adjustment of the stock); the rest, for the
        goods that are gone, is the variance of the order. Nothing to do: nothing is read nor locked."""
        delta = cost_due(order) - reported_cost(order) - to_decimal(order.get("dVariance"))
        if not delta:
            return
        self._lock_products(self._made_products(order))
        bal = self.stock.balances()
        before, placed = reported_cost(order), ZERO
        for product, kind, value in self._shares(order, delta):
            made = [o for o in live_outputs(order) if self._product_of(order, o).upper() == product]
            if not made:
                placed += value  # a co-product not in the stock: its share is an expense of the order
                continue
            part = value * self._on_hand_share(product, made, bal)
            placed += self._revalue(order, product, kind, part, day or self.today(), "Cost after the report")
        order["dVariance"] = amount(to_decimal(order.get("dVariance")) + delta - placed)
        order["dReportedCost"] = amount(before + placed)

    @staticmethod
    def _at_standard(prod: Row) -> bool:
        return prod.get("cCostMethod") == "std" and bool(text(prod.get("dStdCost")))

    @staticmethod
    def _product_of(order: Row, o: Row) -> str:
        return text(o.get("cProduct")) or order["cProduct"]

    def _made_products(self, order: Row) -> list[str]:
        return [self._product_of(order, o) for o in live_outputs(order)]

    def _shares(self, order: Row, cost: Decimal) -> list[tuple[str, str, Decimal]]:
        """A cost split between what the order makes, in cents: (product, kind, value), the main product the rest."""
        out: list[tuple[str, str, Decimal]] = []
        for c in order["coproducts"]:
            part = round_half_up(cost * to_decimal(c.get("dCostPct")) / 100, 2)
            out.append((c["cProduct"].upper(), c["cKind"], part))
        rest = cost - sum((v for _p, _k, v in out), ZERO)
        return [*out, (order["cProduct"].upper(), "main", rest)]

    @staticmethod
    def _on_hand_share(product: str, made: Rows, bal: Row) -> Decimal:
        """The part of the quantity made still in the stock, lot by lot (all the stock of a product without lots)."""
        by_lot: dict[str, Decimal] = {}
        for o in made:
            lot = text(o["cLot"]).upper()
            by_lot[lot] = by_lot.get(lot, ZERO) + to_decimal(o["dQty"])
        held = ZERO
        for lot, qty in by_lot.items():
            there = (to_decimal(b["qty"]) for k, b in bal.items() if k[0] == product and k[3] == lot)
            held += max(min(sum(there, ZERO), qty), ZERO)
        return held / sum(by_lot.values(), ZERO)

    def _revalue(self, order: Row, product: str, kind: str, value: Decimal, day: str, comment: str) -> Decimal:
        """Add a value to the stock of a product without a quantity, kept on the order as an output of quantity 0.
        Returns what the stock took: nothing without stock or at a standard cost, never below a value of 0."""
        prod = self.refs["products"](product) or {}
        on_hand = to_decimal(self.stock.product_totals(product)[0])
        if on_hand <= 0 or self._at_standard(prod):
            return ZERO
        avg = text(prod.get("dAvgCost"))
        value = max(round_half_up(value, 2), -round_half_up(on_hand * to_decimal(avg), 2))
        if not value:
            return ZERO
        new_avg = Costing.revalue(avg, on_hand, value)
        last, wh = text(prod.get("dLastCost")), order["cWarehouse"]
        doc = str(order["iNo"])
        d = self.stock.revalue(
            prod["cCode"], value, new_avg, last, doc, wh, order["cProduct"], comment, day, doc_type=DOC_TYPE
        )
        if not d or not to_decimal(d["dValue"]):
            return ZERO
        value = to_decimal(d["dValue"])  # what the stock absorbed
        order["outputs"].append(
            {
                "iMovement": d["iNo"],
                "dDate": day,
                "cUser": self.username(),
                "cProduct": prod["cCode"],
                "cKind": kind,
                "dQty": "0",
                "cUOM": text(prod.get("cStockUOM")),
                "cWarehouse": wh,
                "cLocation": "",
                "cLot": "",
                "dExpiry": "",
                "dUnitCost": "",
                "dValue": amount(value),
                "iReport": 0,
                "dQtyReported": "",
            }
        )
        return value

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
            "iReport": 0,
            "dQtyReported": "",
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
    def _split(self, order: Row, outputs: Rows) -> list[Decimal]:
        """The value of each output of a report, in cents, rounded on the cumulative cost (0004, 0010): the reports so
        far took `before`, they take `after` with this one; a co-product gets round(after x share) - round(before x
        share), the same for a co-product not in the stock (its share is an expense of the order), and the main
        product the rest. After every report the outputs (and the expensed shares) add up to dReportedCost exactly.
        The cost of the report is what the quantity made now has to carry (costs.cost_due, 0049) less what is carried
        already or recorded as variance."""
        before = reported_cost(order)
        after = max(cost_due(order) - to_decimal(order.get("dVariance")), before)
        order["dReportedCost"] = amount(after)
        order["dVariance"] = amount(cost_due(order) - after)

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

    def _post(self, order: Row, rows: Rows, outputs: Rows | None = None, qty: float = 0.0) -> Rows:
        """Check every movement (with the ones before it), then post them all and keep them on the order: the
        materials first, then the outputs at their share of the cost of the report. Returns their warnings."""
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
            r["dExpiry"] = text(d.get("dExpiry"))[:10] or r["dExpiry"]
            r["dValue"] = amount(-to_decimal(d["dValue"]))  # the cost taken by the order (negative for a return)
            order["issues"].append(r)
            for mat in order["materials"]:
                if int(mat["iSeq"]) == int(r["iSeq"]):
                    mat["dQtyIssued"] = quantity(to_decimal(mat["dQtyIssued"]) + to_decimal(r["dQty"]))
        if outputs:
            order["dQtyDone"] = quantity(to_decimal(order["dQtyDone"]) + to_decimal(qty))
            values = self._split(order, outputs)
            posted = ZERO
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
                o["dExpiry"] = text(d.get("dExpiry"))[:10] or o["dExpiry"]  # the lot keeps its earliest date
                posted += to_decimal(o["dValue"])
                order["outputs"].append(o)
            # the outputs carry what the stock took: a cent it did not take is variance
            drift = posted - sum(values, ZERO)
            order["dReportedCost"] = amount(reported_cost(order) + drift)
            order["dVariance"] = amount(to_decimal(order["dVariance"]) - drift)
        if order["cStatus"] == "released":
            order["history"].append(self.orders._event("start", "released", "in_progress", ""))
            order["cStatus"] = "in_progress"
        return [w for m, _prod in staged + made for w in m.get("warnings") or []]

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
            p["dUnitCost"] = format(r["_unit"], ".10f")  # the exact value: qty x cost rounds to it (0004)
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
        bump(order)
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
            status = 409 if p["code"] in ("insufficient_stock", "nothing_to_issue") else 422
            raise AppError(p["code"], "materials", status, detail=detail or None)
