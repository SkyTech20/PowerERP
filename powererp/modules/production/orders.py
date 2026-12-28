"""Production orders (M3a): what to make, how much, where and when, from an approved recipe.

An order is created as a draft: product, quantity (in the unit of the recipe), warehouse, start and due dates. Its
recipe is the version given (cRevision: approved and valid on the start date), else the one new orders use on the
start date (the default approved recipe valid that day, RecipeFlow.current). The materials (in stock units), the
operations (time on their resource), the co-products and by-products (coproducts, in their stock units) and the
estimated cost are the recipe exploded for the quantity (RecipeService.explode), and are calculated again on every
change while the order is a draft. A quantity below the minimum batch of the recipe is refused. Each material comes
from the warehouse of its recipe line, else the default warehouse of the component, else the order's warehouse
(docs/decisions/0028); the order's warehouse is always where the product goes in.

Life of an order:
    draft --release--> released --(first issue or report, floor.py)--> in_progress --complete--> completed --close--> closed
    draft / released --cancel--> cancelled     released --unrelease--> draft     completed --reopen--> in_progress
Only a draft is changed or deleted. Releasing checks the recipe again (still approved) and freezes the order; the
availability of each material in the warehouse is shown on the order (shortages warn, they do not block). Once the
stock has moved for the order it can no longer go back to draft or be cancelled. Completing needs a quantity made and
every required step of the recipe that applies done (docs/decisions/0011). Every change of status is written to the
order's history (who, when, comment). Every write reads the order locked first (SELECT ... FOR UPDATE,
docs/decisions/0003) and checks its status on that copy.

The stock moves on the shop floor (M3b, floor.py): the materials issued and the product made are stock movements
(document PROD, the order number). The actual cost (materials issued + the estimated operations for the quantity
made) is shown against the estimate for the quantity made (every output of the recipe, co-products included, so a
co-product's share is no false overrun), and kept on the order when it is closed.
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Iterable
from datetime import date
from typing import Any

from powererp import schemas as S
from powererp.core.errors import AppError, NotFound
from powererp.core.values import amount, now, number, quantity, text, today, unit_cost
from powererp.core.values import today as business_today
from powererp.core.versioning import bump, check, expected
from powererp.modules.common.forms import RecordForm
from powererp.modules.common.registry import ReferenceRegistry

from .costs import DONE, actuals, closed_figures, net_issued
from .recipe_flow import valid_on

Row = dict[str, Any]
Codes = list[str]
SEQUENCE = "PROD_ORDER"
EPS = 1e-9

# action -> (statuses it starts from, status it leads to)
MOVES = {
    "release": (("draft",), "released"),
    "unrelease": (("released",), "draft"),
    "cancel": (("draft", "released"), "cancelled"),
    "complete": (("in_progress",), "completed"),
    "reopen": (("completed",), "in_progress"),
    "close": (("completed",), "closed"),
}
UNMOVED = ("release", "unrelease", "cancel")  # only while the stock has not moved for the order


def with_output_products(order: Row) -> Row:
    """The order with the product and kind of each lot made filled in (a lot of a saved file or a seed written before
    0037 has none: it is the order's product, the main one). The traceability reads them by (product, lot)."""
    for out in order.get("outputs", []):
        out["cProduct"] = text(out.get("cProduct")) or order.get("cProduct", "")
        out["cKind"] = text(out.get("cKind")) or "main"
    return order


class LoadedOrders:
    """The orders repository as the data life cycle (demo seed, reset, older files) loads it: outputs completed."""

    def __init__(self, repo: Any):
        self.repo = repo

    def __getattr__(self, name: str) -> Any:
        return getattr(self.repo, name)

    def replace_all(self, rows: list[Row]) -> None:
        self.repo.replace_all([with_output_products(copy.deepcopy(r)) for r in rows])


class ProductionOrderService:
    def __init__(
        self,
        repo: Any,
        refs: dict[str, Any],
        numbering: Any,
        username: Callable[[], str],
        references: ReferenceRegistry,
    ):
        """refs: products (find), product_mfg (find), warehouses (find), recipes (RecipeService),
        current_recipe (RecipeFlow.current), stock (StockService, for the availability), held_lots (optional)."""
        self.repo = repo
        self.refs = refs
        self.numbering = numbering
        self.records: Any = None  # the StepRecordService (M4): the recipe steps recorded on the shop floor
        self.floor: Any = None  # the ShopFloorService (M3b): where a report of the product made goes
        self.username = username
        self.form = RecordForm(S.PRODUCTION_ORDER)
        references.register("product", self._uses_product)
        references.register("warehouse", lambda code: self._uses("cWarehouse", code))

    # ---------------------------------------------------------- references
    def _uses(self, field: str, code: str) -> bool:
        return any(text(r.get(field)).upper() == code.upper() for r in self.repo.all(lines=False))

    def _uses_product(self, code: str) -> bool:
        cu = code.upper()
        return any(
            r["cProduct"].upper() == cu
            or any(m["cComponent"].upper() == cu for m in r.get("materials", []))
            or any(text(x.get("cProduct")).upper() == cu for x in r.get("coproducts", []) + r.get("outputs", []))
            for r in self.repo.all()
        )

    # ---------------------------------------------------------- read
    def list(self) -> list[Row]:
        return self.repo.all()

    def get(self, no: int) -> Row:
        order = self.repo.get(no)
        if order is None:
            raise NotFound()
        return order

    def lock(self, no: int) -> Row:
        """The order read with its row locked until the end of the request (docs/decisions/0003): the first step of
        every write of an order (status change, edit, issue, return, report, step record). A second request on the
        same order waits here, then reads what the first one wrote."""
        get = getattr(self.repo, "get_for_update", None) or self.repo.get  # memory repositories: no lock needed
        order = get(no)
        if order is None:
            raise NotFound()
        for key in ("materials", "operations", "history", "issues", "outputs", "records", "coproducts"):
            order.setdefault(key, [])
        return order

    @staticmethod
    def summary(order: Row) -> Row:
        out = {
            k: v
            for k, v in order.items()
            if k not in ("materials", "operations", "history", "issues", "outputs", "records", "coproducts")
        }
        if order["cStatus"] in DONE:
            out["dVariance"] = {**actuals(order), **closed_figures(order)}.get("dVariance", "")
        out["iMaterials"] = len(order.get("materials", []))
        out["iOperations"] = len(order.get("operations", []))
        return out

    def view(self, order: Row) -> Row:
        """The order with the stock available for each material in its warehouse (dAvailable, dShort) and whether its
        product is stocked (lStocked: a material not stocked never goes out on the shop floor)."""
        out = copy.deepcopy(order)
        stocked = self._stocked(m["cComponent"] for m in out.get("materials", []))
        for m in out.get("materials", []):
            m["lStocked"] = text(m["cComponent"]).upper() in stocked
        if out["cStatus"] in ("draft", "released", "in_progress"):
            avail = self._available()
            for m in out.get("materials", []):
                wh = (m["cWarehouse"] or out["cWarehouse"]).upper()
                have = avail.get((m["cComponent"].upper(), wh), 0.0)
                left = max(number(m["dQtyRequired"]) - number(m["dQtyIssued"]), 0.0)
                m["dAvailable"] = quantity(have)
                m["dShort"] = quantity(max(left - have, 0.0))
        out["lShort"] = any(number(m.get("dShort")) > EPS for m in out.get("materials", []))
        out.update(closed_figures(out) if out["cStatus"] == "closed" else actuals(out))
        if self.records is not None and out["cStatus"] != "draft":
            out["shopSteps"] = self.records.board(out)
        if self.floor is not None and out["cStatus"] in ("released", "in_progress"):
            out["reportLocation"] = self.floor.report_location(out)  # where an "Automatic" report goes first
        return out

    def _stocked(self, codes: Iterable[str]) -> set[str]:
        """The codes (upper case) of these products that are followed in the stock, read at once when the products
        offer it (refs["stocked"]), else one by one (each code once)."""
        wanted = {text(c) for c in codes if text(c)}
        many = self.refs.get("stocked")
        if many is not None:
            return {c.upper() for c in many(wanted)}
        return {c.upper() for c in wanted if (self.refs["products"](c) or {}).get("lStocked")}

    def _available(self) -> dict[tuple[str, str], float]:
        """Available stock (on hand - reserved) by product and warehouse; expired lots and the lots that are not
        released (quality) do not count."""
        today = business_today()
        held = self.refs.get("held_lots", set)()
        out: dict[tuple[str, str], float] = {}
        for (p, w, _loc, lot, _serial), b in self.refs["stock"]().balances().items():
            if b.get("dExpiry") and str(b["dExpiry"])[:10] < today:
                continue
            if lot and (p, lot) in held:
                continue
            out[(p, w)] = out.get((p, w), 0.0) + b["qty"] - b["reserved"]
        return out

    # ---------------------------------------------------------- calculation
    def blank(self) -> Row:
        order = self.form.blank()
        order.update(
            {
                "iNo": 0,
                "cStatus": "draft",
                "cDescFR": "",
                "cDescEN": "",
                "cUOM": "",
                "dQtyDone": "0",
                "cLot": "",
                "dEstMaterialCost": "0.00",
                "dEstOperationCost": "0.00",
                "dEstCost": "0.00",
                "dEstUnitCost": "",
                "dTotalMin": "0",
                "cUser": "",
                "dCreated": "",
                "dReleased": "",
                "cReleasedBy": "",
                "materials": [],
                "operations": [],
                "history": [],
                "issues": [],
                "outputs": [],
                "coproducts": [],
                "dCompleted": "",
                "cCompletedBy": "",
                "dClosed": "",
                "cClosedBy": "",
                "dActMaterialCost": "",
                "dActOperationCost": "",
                "dActCost": "",
                "dActUnitCost": "",
                "dVariance": "",
                "dReportedCost": "",
                "dEstVariance": "",
                "iVersion": 0,
            }
        )
        return order

    def calc(self, order: Row, base_qty: bool = False) -> Row:
        """Check the header and fill the recipe, materials, operations and costs (see the module's docstring).
        base_qty: an empty quantity takes the base quantity of the recipe (the screen, as soon as a product is picked).
        """
        code = text(order["cProduct"])
        prod = self.refs["products"](code) if code else None
        if prod is None:
            raise AppError("required" if not code else "unknown_ref", "cProduct")
        order["cProduct"] = prod["cCode"]
        order["cDescFR"], order["cDescEN"] = text(prod.get("cDescFR")), text(prod.get("cDescEN"))
        mfg = self.refs["product_mfg"](prod["cCode"]) or {}
        if mfg.get("cMakeBuy", "make") == "buy":
            raise AppError("not_made", "cProduct")
        if not order["dStart"]:
            order["dStart"] = today()
        if order["dDue"] and order["dDue"] < order["dStart"]:
            raise AppError("end_before_start", "dDue")
        recipe = self._recipe(order)
        if base_qty and not text(order["dQty"]):
            order["dQty"] = text(recipe.get("dBaseQty")) or "1"
        qty = number(order["dQty"])
        if qty <= 0:
            raise AppError("positive" if text(order["dQty"]) else "required", "dQty")
        order["dQty"] = quantity(qty)
        min_batch = number(recipe.get("dMinBatch"))
        if min_batch > 0 and qty < min_batch - EPS:
            raise AppError(
                "below_min_batch", "dQty", detail=f"{quantity(min_batch)} {text(recipe.get('cUOM'))}".strip()
            )
        wh_code = text(order["cWarehouse"]) or text(prod.get("cDefaultWarehouse"))
        wh = self.refs["warehouses"](wh_code) if wh_code else None
        if wh is None:
            raise AppError("required" if not wh_code else "unknown_ref", "cWarehouse")
        order["cWarehouse"] = wh["cCode"]
        e = self.refs["recipes"].explode(recipe["cProduct"], recipe["cRevision"], qty)
        mats = {m["iSeq"]: m for m in recipe.get("materials", [])}
        issued = {m["iSeq"]: m["dQtyIssued"] for m in order.get("materials", [])}
        order["materials"] = [
            {
                "iSeq": m["iSeq"],
                "cComponent": m["cComponent"],
                "cDescFR": m["cDescFR"],
                "cDescEN": m["cDescEN"],
                "iOpSeq": m["iOpSeq"],
                "cIssueMethod": text(mats.get(m["iSeq"], {}).get("cIssueMethod")) or "manual",
                "cWarehouse": self._material_warehouse(mats.get(m["iSeq"], {}), m["cComponent"]),
                "dQtyRequired": quantity(m["dStockQty"]),
                "cUOM": m["cStockUOM"] or m["cUOM"],
                "dQtyIssued": issued.get(m["iSeq"]) or "0",
                "dUnitCost": unit_cost(m["dStockUnitCost"]),
                "dCost": amount(m["dCost"]),
            }
            for m in e["materials"]
        ]
        order["operations"] = [
            {
                "iOpSeq": op["iOpSeq"],
                "cOperation": op["cOperation"],
                "cDescFR": op["cDescFR"],
                "cDescEN": op["cDescEN"],
                "cWhere": op["cWhere"],
                "dSetupMin": quantity(op["dSetupMin"]),
                "dRunMin": quantity(op["dRunMin"]),
                "dWaitMin": quantity(op["dWaitMin"]),
                "dCost": amount(op["dCost"]),
            }
            for op in e["operations"]
        ]
        done = {text(c["cProduct"]).upper(): c.get("dQtyDone") for c in order.get("coproducts", [])}
        order["coproducts"] = [
            {
                "cProduct": o["cProduct"],
                "cKind": o["cKind"],
                "cDescFR": o["cDescFR"],
                "cDescEN": o["cDescEN"],
                "dQtyPlanned": quantity(o["dStockQty"]),
                "cUOM": o["cStockUOM"] or o["cUOM"],
                "dCostPct": text(o.get("dCostPct")) or "0",
                "dQtyDone": done.get(o["cProduct"].upper()) or "0",
            }
            for o in e["outputs"]
        ]
        order["cUOM"] = e["cUOM"]
        order["dEstMaterialCost"] = amount(e["dMaterialCost"])
        order["dEstOperationCost"] = amount(e["dOperationCost"])
        order["dEstCost"] = amount(e["dTotalCost"])
        order["dEstUnitCost"] = unit_cost(e["dUnitCost"])
        order["dTotalMin"] = quantity(e["dTotalMin"])
        return order

    def _material_warehouse(self, line: Row, component: str) -> str:
        """Where a material comes from (docs/decisions/0028): the warehouse of the recipe line, else the default
        warehouse of the component (Inventory > Items, Inventory tab) as the warehouse is coded, else "" = the order's
        warehouse (also when that default warehouse no longer exists). Written on the order when it is calculated
        (draft, release), so the availability, the issue and the backflush read it."""
        own = text(line.get("cWarehouse"))  # checked when the recipe was saved
        if own:
            return own
        default = text((self.refs["products"](component) or {}).get("cDefaultWarehouse"))
        wh = self.refs["warehouses"](default) if default else None
        return text(wh["cCode"]) if wh else ""

    def _recipe(self, order: Row) -> Row:
        """The recipe of the order: the revision given (approved), else the current one on the start date."""
        rev = text(order["cRevision"]).upper()
        if rev:
            recipe = self.refs["recipes"].repo.get(order["cProduct"], rev)
            if recipe is None:
                raise AppError("unknown_ref", "cRevision")
            if recipe["cStatus"] != "approved":
                raise AppError("no_approved_recipe", "cRevision", detail=f"{recipe['cRevision']}: {recipe['cStatus']}")
            if not valid_on(recipe, order["dStart"]):  # the same date test as the version chosen for the order
                span = f"{text(recipe.get('dEffectiveFrom')) or '...'} - {text(recipe.get('dEffectiveTo')) or '...'}"
                raise AppError("recipe_not_valid", "cRevision", detail=f"{recipe['cRevision']}: {span}")
        else:
            recipe = self.refs["current_recipe"](order["cProduct"], date.fromisoformat(order["dStart"]))
            if recipe is None:
                raise AppError("no_approved_recipe", "cProduct")
        order["cRevision"] = recipe["cRevision"]
        return recipe

    def preview(self, payload: Row, no: int | None = None) -> Row:
        """The draft calculated from a payload, without saving it (the screen shows materials and operations)."""
        order = copy.deepcopy(self.draft(no)) if no else self.blank()
        self.form.apply(order, payload)
        if not text(order["cProduct"]):
            return self.view(order)
        return self.view(self.calc(order, base_qty=True))

    # ---------------------------------------------------------- write
    def draft(self, no: int, lock: bool = False) -> Row:
        order = self.lock(no) if lock else self.get(no)
        if order["cStatus"] != "draft":
            raise AppError("invalid_status", status=409, detail=order["cStatus"])
        return order

    def create(self, payload: Row) -> Row:
        order = self.calc(self.form.apply(self.blank(), payload))
        order["iNo"] = self.numbering.next(SEQUENCE)
        order["cUser"] = self.username()
        order["dCreated"] = self._now()
        order["history"] = [self._event("created", "", "draft", "")]
        bump(order)
        self.repo.insert(order)
        return self.view(order)

    def update(self, no: int, payload: Row, if_match: str | None = None) -> Row:
        """Change a draft; made from another version than the stored one: 409 stale_version (core/versioning.py)."""
        current = self.draft(no, lock=True)
        check(current, expected(payload, if_match))
        order = self.calc(self.form.apply(copy.deepcopy(current), payload, skip=("iNo",)))
        bump(order)
        self.repo.update(order, [current["iNo"]])
        return self.view(order)

    def delete(self, no: int) -> None:
        self.repo.delete(self.draft(no, lock=True))

    def never_issued(self, order: Row) -> Codes:
        """The materials followed in the stock that the order needs and of which nothing was issued."""
        needed = [m for m in order["materials"] if number(m["dQtyRequired"]) > EPS]
        stocked = self._stocked(m["cComponent"] for m in needed)
        missing = [m for m in needed if net_issued(order, int(m["iSeq"])) <= 0]
        return list(dict.fromkeys(m["cComponent"] for m in missing if text(m["cComponent"]).upper() in stocked))

    def move(self, no: int, action: str, comment: str = "", confirm: bool = False) -> Row:
        """release / unrelease / cancel / complete / reopen / close (see the module's docstring).
        confirm: complete although materials were never issued (0049; else 409 materials_never_issued)."""
        if action not in MOVES:
            raise AppError("not_found", status=404)
        order = self.lock(no)  # the status is checked on the locked copy (docs/decisions/0003)
        sources, target = MOVES[action]
        if order["cStatus"] not in sources:
            raise AppError("invalid_status", status=409, detail=f"{order['cStatus']} -> {target}")
        moved = bool(order.get("issues") or order.get("outputs")) or number(order["dQtyDone"]) > EPS
        if action in UNMOVED and (moved or any(number(m["dQtyIssued"]) > EPS for m in order.get("materials", []))):
            raise AppError("invalid_status", status=409, detail="stock already moved")
        if action == "complete" and number(order["dQtyDone"]) <= EPS:
            raise AppError("nothing_made", status=409)
        if action == "complete" and self.records is not None:
            self.records.check_not_blocked(order)  # a critical "block" step out of its limits
            self.records.check_complete(order)  # every required step that applies is done (0011)
        if action == "complete" and not confirm:
            missing = self.never_issued(order)
            if missing:
                raise AppError("materials_never_issued", "materials", 409, detail=", ".join(missing))
        if action == "release":
            self.calc(order)  # the recipe is checked again (still approved) and the quantities recalculated
            order["dReleased"] = self._now()
            order["cReleasedBy"] = self.username()
        elif action == "unrelease":
            order["dReleased"] = ""
            order["cReleasedBy"] = ""
        elif action == "complete":
            if self.floor is not None:
                self.floor.settle(order)  # the cost not yet on the goods made (an order reported before 0049)
            order["dCompleted"], order["cCompletedBy"] = self._now(), self.username()
        elif action == "reopen":
            order["dCompleted"], order["cCompletedBy"] = "", ""
        elif action == "close":
            order.update(actuals(order))  # the actual cost is kept as it is on closing
            order.pop("dWip")  # 0 once completed: not stored
            order["dClosed"], order["cClosedBy"] = self._now(), self.username()
        order["history"] = order.get("history", []) + [self._event(action, order["cStatus"], target, comment)]
        order["cStatus"] = target
        bump(order)
        self.repo.update(order, [order["iNo"]])
        return self.view(order)

    # ---------------------------------------------------------- helpers
    def _event(self, action: str, src: str, dst: str, comment: str) -> Row:
        return {
            "dAt": self._now(),
            "cUser": self.username(),
            "cAction": action,
            "cFrom": src,
            "cTo": dst,
            "cComment": text(comment),
        }

    @staticmethod
    def _now() -> str:
        return now()
