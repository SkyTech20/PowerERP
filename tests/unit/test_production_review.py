"""Unit tests of the production review fixes (memory repositories): locking of every write, posting dates, units,
yields, minimum batch, validity of a revision, per-lot steps, completion needs the required steps, four eyes on the
approval, precision, non-stocked materials, calendars, traceability (co-products, memoized trees, errors)."""

from datetime import date, timedelta

import pytest

from powererp.core import permissions as P
from powererp.core.errors import AppError
from powererp.core.values import today_date
from powererp.modules.common.registry import ReferenceRegistry
from powererp.modules.production.calendar import CalendarExceptionService, CalendarService
from powererp.modules.production.floor import ShopFloorService
from powererp.modules.production.orders import ProductionOrderService, actuals
from powererp.modules.production.recipe_flow import RecipeFlow
from powererp.modules.production.recipes import RecipeService, stock_round
from powererp.modules.production.records import StepRecordService
from powererp.modules.production.trace import TraceService
from tests.unit.helpers import Numbering, memory
from tests.unit.test_production_orders import MFG, PRODUCTS, WAREHOUSES, Stock
from tests.unit.test_production_recipes import BREAD, LISTS

TODAY = today_date()  # the business day (docs/decisions/0019), not the machine's


def day(n: int = 0) -> str:
    return (TODAY + timedelta(days=n)).isoformat()


class LockingRepo:
    """A memory repository that counts the locked reads (get_for_update)."""

    def __init__(self, keys):
        self.inner = memory([], keys=keys)
        self.locked: list = []

    def __getattr__(self, name):
        return getattr(self.inner, name)

    def get_for_update(self, *key):
        self.locked.append(key)
        return self.inner.get(*key)


def error_of(fn, *args):
    with pytest.raises(AppError) as e:
        fn(*args)
    return e.value.code, e.value.field


@pytest.fixture
def world():
    keys = {"product_mfg": ("cProduct",)}
    lists = {**LISTS, "products": PRODUCTS, "product_mfg": MFG}
    refs = {k: memory(v, keys=keys.get(k, ("cCode",))).get for k, v in lists.items()}
    recipes = RecipeService(memory([], keys=("cProduct", "cRevision")), refs, ReferenceRegistry())
    flow = RecipeFlow(recipes, lambda: "marie", lambda: True, lambda: True)
    recipes.create(BREAD)
    flow.submit("PAIN", "A")
    flow.approve("PAIN", "A")
    order_refs = {
        "products": refs["products"],
        "product_mfg": refs["product_mfg"],
        "warehouses": memory(WAREHOUSES).get,
        "recipes": recipes,
        "current_recipe": flow.current,
        "stock": lambda: Stock({}),
    }
    repo = LockingRepo(("iNo",))
    svc = ProductionOrderService(repo, order_refs, Numbering(), lambda: "paul", ReferenceRegistry())
    return svc, recipes, flow, repo


# ------------------------------------------------------------------ H1: lock, then re-check
def test_every_status_change_and_edit_reads_the_order_locked(world):
    svc, _recipes, _flow, repo = world
    no = svc.create({"cProduct": "PAIN", "dQty": "200", "cWarehouse": "W1"})["iNo"]
    svc.update(no, {"dQty": "400"})
    svc.move(no, "release")
    svc.move(no, "unrelease")
    svc.delete(no)
    assert repo.locked == [(no,)] * 4


def test_a_step_record_reads_the_order_locked(world):
    svc, _recipes, _flow, repo = world
    no = svc.create({"cProduct": "PAIN", "dQty": "200", "cWarehouse": "W1"})["iNo"]
    svc.move(no, "release")
    records = StepRecordService(svc, {"operator": lambda: {"username": "op", "role": "", "is_admin": False}})
    repo.locked.clear()
    with pytest.raises(AppError):  # no step of that number: refused, after the lock
        records.record(no, {"iOpSeq": 99, "iStep": 1})
    assert repo.locked == [(no,)]


# ------------------------------------------------------------------ H2: posting dates
def test_the_posting_date_is_never_in_the_future_nor_before_the_release():
    floor = ShopFloorService.__new__(ShopFloorService)
    floor.today = lambda: day(0)
    order = {"dReleased": day(-2) + "T08:00:00"}
    assert floor._day({}, order) == day(0)
    assert floor._day({"dDate": day(-1)}, order) == day(-1)
    with pytest.raises(AppError) as e:
        floor._day({"dDate": day(1)}, order)
    assert (e.value.code, e.value.field) == ("future_date", "dDate")
    with pytest.raises(AppError) as e:
        floor._day({"dDate": day(-3)}, order)
    assert e.value.code == "before_release"


# ------------------------------------------------------------------ M8, M9, M11, M13: recipes and orders
def test_a_unit_without_conversion_is_an_error_not_one_for_one(world):
    _svc, recipes, _flow, _repo = world
    assert recipes.stock_factor("UN", {"cStockUOM": "UN"}) == 1.0
    assert error_of(recipes.stock_factor, "G", {"cStockUOM": "KG"}) == ("no_conversion", "cUOM")


def test_operation_yields_add_up_from_the_operation_to_the_last_one(world):
    _svc, recipes, _flow, _repo = world
    ops = [
        {"iOpSeq": 10, "cOperation": "petris", "cResource": "pet1", "dYieldPct": "50"},
        {"iOpSeq": 20, "cOperation": "emb", "dYieldPct": "80"},
    ]
    recipes.create({**BREAD, "cRevision": "Y", "operations": ops})
    e = recipes.explode("PAIN", "Y", 200)
    flour, bags = e["materials"]
    assert flour["dQty"] == pytest.approx(85 / 0.5 / 0.8)  # used at op 10: both losses after it
    assert bags["dQty"] == pytest.approx(200 / 0.8 * 1.01)  # used at op 20: its own loss only
    pack = e["operations"][1]
    assert pack["dRunMin"] == pytest.approx(250 / 600 * 60, abs=0.01)  # the units started at packing


def test_a_quantity_below_the_minimum_batch_is_refused(world):
    svc, recipes, flow, _repo = world
    recipes.create({**BREAD, "cRevision": "M", "dMinBatch": "100"})
    flow.submit("PAIN", "M")
    flow.approve("PAIN", "M")
    payload = {"cProduct": "PAIN", "cRevision": "M", "dQty": "50", "cWarehouse": "W1"}
    assert error_of(svc.create, payload) == ("below_min_batch", "dQty")
    assert svc.create({**payload, "dQty": "100"})["dQty"] == "100"


def test_a_revision_chosen_by_hand_must_be_valid_on_the_start_date(world):
    svc, recipes, flow, _repo = world
    recipes.create({**BREAD, "cRevision": "V", "dEffectiveFrom": "2030-01-01"})
    flow.submit("PAIN", "V")
    flow.approve("PAIN", "V")
    payload = {"cProduct": "PAIN", "cRevision": "V", "dQty": "200", "cWarehouse": "W1", "dStart": "2029-12-31"}
    assert error_of(svc.create, payload) == ("recipe_not_valid", "cRevision")
    assert svc.create({**payload, "dStart": "2030-01-02"})["cRevision"] == "V"


def test_stock_quantities_keep_four_decimals_and_a_pinch_is_never_zero():
    assert str(stock_round(0.123456)) == "0.1235"
    assert str(stock_round(0.00001)) == "0.0001"  # positive: the smallest quantity the stock keeps
    assert str(stock_round(0)) == "0.0000"


# ------------------------------------------------------------------ H3: co-products in the order and its cost
def test_the_order_takes_the_co_products_and_the_variance_counts_them(world):
    svc, recipes, flow, _repo = world
    outputs = [{"cProduct": "MIETTES", "cKind": "byproduct", "dQtyPer": "4", "cUOM": "KG", "dCostPct": "10"}]
    recipes.create({**BREAD, "cRevision": "C", "outputs": outputs})
    flow.submit("PAIN", "C")
    flow.approve("PAIN", "C")
    o = svc.create({"cProduct": "PAIN", "cRevision": "C", "dQty": "400", "cWarehouse": "W1"})
    [c] = o["coproducts"]
    assert (c["cProduct"], c["cKind"], c["dQtyPlanned"], c["cUOM"], c["dCostPct"]) == (
        "MIETTES",
        "byproduct",
        "8",
        "KG",
        "10",
    )
    # made exactly as estimated: no variance (the by-product's 10 % is no overrun)
    est = float(o["dEstCost"])
    done = {
        **o,
        "dQtyDone": "400",
        "issues": [{"dValue": str(round(float(o["dEstMaterialCost"]), 2))}],
    }
    a = actuals(done)
    assert float(a["dVariance"]) == pytest.approx(0, abs=0.02)
    assert float(a["dActUnitCost"]) == pytest.approx(est * 0.9 / 400, abs=1e-3)


# ------------------------------------------------------------------ M5, M6: steps
STEP = {"iOpSeq": 10, "iStep": 10, "cKind": "measure", "cTitleEN": "Core", "lRequired": True, "cFrequency": "per_lot"}


class Orders:
    def __init__(self, steps):
        self.refs = {"recipes": type("R", (), {"find": staticmethod(lambda *_a: {"steps": steps})})()}


def rec(lot, ok):
    return {"iOpSeq": 10, "iStep": 10, "cLot": lot, "lOk": ok, "cParam": "", "cValue": "1"}


def test_per_lot_the_last_record_of_each_lot_counts():
    records = StepRecordService(Orders([STEP]), {})
    order = {"cRevision": "A", "cProduct": "P", "outputs": [{"cLot": "L1"}, {"cLot": "L2"}], "records": []}
    order["records"] = [rec("L1", True), rec("L2", False), rec("L1", True)]
    s = records.board(order)["steps"][0]
    assert (s["cState"], s["iGood"], s["iNeeded"]) == ("deviation", 1, 2)  # L2 is still out of its limits
    order["records"].append(rec("L2", True))
    assert records.board(order)["steps"][0]["cState"] == "done"
    order["records"].append(rec("L1", False))
    assert records.board(order)["steps"][0]["cState"] == "deviation"  # the last record of L1 is out


def test_complete_needs_the_required_steps_done():
    records = StepRecordService(Orders([STEP]), {})
    order = {"cRevision": "A", "cProduct": "P", "outputs": [{"cLot": "L1"}], "records": []}
    with pytest.raises(AppError) as e:
        records.check_complete(order)
    assert (e.value.code, e.value.status) == ("steps_missing", 409)
    order["records"] = [rec("L1", True)]
    records.check_complete(order)


# ------------------------------------------------------------------ L15: four eyes
def test_nobody_approves_what_they_submitted_but_an_administrator(world):
    _svc, recipes, _flow, _repo = world
    who = {"name": "marie", "admin": False}
    flow = RecipeFlow(recipes, lambda: who["name"], lambda: True, lambda: who["admin"])
    recipes.create({**BREAD, "cRevision": "F"})
    flow.submit("PAIN", "F")
    with pytest.raises(AppError) as e:
        flow.approve("PAIN", "F")
    assert (e.value.code, e.value.status) == ("self_approval", 403)
    who["name"] = "chef"
    assert flow.approve("PAIN", "F")["cApprovedBy"] == "chef"
    recipes.create({**BREAD, "cRevision": "G"})
    flow.submit("PAIN", "G")
    who["admin"] = True
    assert flow.approve("PAIN", "G")["cStatus"] == "approved"  # an administrator may


# ------------------------------------------------------------------ L14: permissions
def test_complete_close_and_reopen_are_actions_of_their_own():
    ep = "production.production_order_action"
    assert P.required(ep, "POST", {"action": "release"}) == ["prod.orders:release"]
    assert P.required(ep, "POST", {"action": "cancel"}) == ["prod.orders:release"]
    assert P.required(ep, "POST", {"action": "complete"}) == ["prod.orders:complete"]
    assert P.required(ep, "POST", {"action": "close"}) == ["prod.orders:close"]
    assert P.required(ep, "POST", {"action": "reopen"}) == ["prod.orders:reopen"]
    assert not P.allowed(ep, "POST", {"action": "close"}, ["prod.orders:release"], False)
    assert {"prod.orders:complete", "prod.orders:close", "prod.orders:reopen"} <= set(P.all_permissions())
    # a nonconformance is reopened with the right that closes it (documented in permissions.py)
    assert P.required("quality.nonconformance_action", "POST", {"action": "reopen"}) == ["qa.nc:close"]


# ------------------------------------------------------------------ L16: materials not followed in the stock
class FloorStock:
    params_repo = memory([], keys=("cProduct", "cWarehouse"))

    class ledger:  # noqa: N801
        @staticmethod
        def all():
            return []

        @staticmethod
        def lock(_code):
            return None

        @staticmethod
        def of_products(_codes):
            return []

    @staticmethod
    def balances():
        return {}


def test_a_material_not_stocked_is_never_left_to_issue():
    products = memory([{"cCode": "EAU", "lStocked": False}, {"cCode": "SEL", "lStocked": True}]).get
    orders = type("O", (), {})()
    orders.refs = {"products": products, "warehouses": memory([{"cCode": "W1"}]).get, "stock": lambda: FloorStock}
    floor = ShopFloorService(orders, lambda: "op", lambda: day(0))
    water = {"iSeq": 10, "cComponent": "EAU", "cIssueMethod": "manual", "dQtyRequired": "5", "dQtyIssued": "0"}
    order = {"cWarehouse": "W1", "materials": [water], "dReleased": ""}
    wanted, problems = floor._wanted(order, {})
    assert (wanted, problems) == ([], [])
    rows, problems = floor._issue_plan(order, {"lines": [{"iSeq": 10, "dQty": "5"}]}, lock=False)
    assert rows == [] and [p["code"] for p in problems] == ["nothing_to_issue"]


# ------------------------------------------------------------------ L17: calendars
@pytest.fixture
def calendars():
    cal = CalendarService(memory([]), memory([], keys=("cCalendar", "dDate")), ReferenceRegistry())
    exc = CalendarExceptionService(cal.exceptions_repo, cal)
    lines = [{"iWeekday": d, "cShift": "N", "cStart": "22:00", "cEnd": "06:00", "iBreakMin": 0} for d in range(1, 6)]
    cal.create({"cCode": "NUIT", "cDescFR": "Nuit", "lines": lines})
    return cal, exc


def test_a_closed_day_cuts_the_night_shift_of_the_day_before(calendars):
    cal, exc = calendars
    mon, tue = date(2026, 11, 23), date(2026, 11, 24)
    exc.create({"cCalendar": "NUIT", "dDate": tue.isoformat(), "cDescFR": "Férié", "lClosed": True})
    [iv] = cal.intervals("NUIT", mon, mon)
    assert (iv.start.hour, iv.end.day, iv.end.hour, iv.minutes) == (22, 24, 0, 120)  # until midnight only


def test_the_hours_of_an_exception_are_not_counted_twice(calendars):
    cal, exc = calendars
    mon, tue = date(2026, 11, 23), date(2026, 11, 24)
    early = {
        "cCalendar": "NUIT",
        "dDate": tue.isoformat(),
        "cDescFR": "Tôt",
        "lClosed": False,
        "cStart": "04:00",
        "cEnd": "12:00",
    }
    exc.create(early)
    ivs = cal.intervals("NUIT", mon, tue)
    night, early = ivs[0], ivs[1]
    assert (night.end.hour, night.minutes) == (4, 360)  # the night shift stops where the exception starts
    assert (early.start.hour, early.minutes) == (4, 480)
    assert sum(iv.minutes for iv in ivs) == 360 + 480


# ------------------------------------------------------------------ H3, H4, M7, L18: traceability
class Repo:
    def __init__(self, rows):
        self.rows = rows

    def all(self, **_):
        return self.rows


class TStock:
    def __init__(self, moves):
        self.ledger = Repo(moves)

    @staticmethod
    def balances():
        return {}


def mv(no, prod, lot, kind, doc, qty, docno=""):
    return {
        "iNo": no,
        "cProduct": prod,
        "cLot": lot,
        "cType": kind,
        "cDocType": doc,
        "dQty": qty,
        "cDocNo": docno,
        "cReason": "",
        "dDate": "2026-12-01",
        "cWarehouse": "W",
        "cLocation": "L",
        "dExpiry": "",
        "cUser": "u",
    }


def trace_service(moves, orders, receptions=None):
    holder = type("H", (), {"repo": Repo(orders)})()
    return TraceService(
        {
            "stock": lambda: TStock(moves),
            "orders": lambda: holder,
            "receptions": lambda: receptions,
            "invoices": lambda: type("I", (), {"repo": Repo([])})(),
            "products": lambda: (lambda code: {"cCode": code, "cStockUOM": "KG"}),
        }
    )


def test_a_co_product_lot_is_traced_back_and_forward():
    moves = [
        mv(1, "A", "A1", "IN", "MAN", "10"),
        mv(2, "A", "A1", "OUT", "PROD", "10", "1"),
        mv(3, "B", "M1", "IN", "PROD", "8", "1"),
        mv(4, "CRUMB", "M1", "IN", "PROD", "2", "1"),
    ]
    order = {
        "iNo": 1,
        "cProduct": "B",
        "cStatus": "in_progress",
        "issues": [{"cComponent": "A", "cLot": "A1", "dQty": "10"}],
        "outputs": [
            {"cProduct": "B", "cKind": "main", "cLot": "M1", "dQty": "8", "dDate": "2026-12-01"},
            {"cProduct": "CRUMB", "cKind": "byproduct", "cLot": "M1", "dQty": "2", "dDate": "2026-12-01"},
        ],
    }
    s = trace_service(moves, [order])
    t = s.trace("CRUMB", "M1")
    [src] = t["origin"]["sources"]
    assert (src["cKind"], src["cOutputKind"], src["iOrder"]) == ("production", "byproduct", 1)
    assert [(i["cProduct"], i["cLot"]) for i in t["origin"]["inputs"]] == [("A", "A1")]
    fwd = s.trace("A", "A1")
    made = {(o["cProduct"], o["cLot"], o["cOutputKind"]) for o in fwd["uses"]["orders"][0]["outputs"]}
    assert made == {("B", "M1", "main"), ("CRUMB", "M1", "byproduct")}
    assert {(n["cProduct"], n["cLot"]) for n in fwd["recall"]["lots"]} == {("A", "A1"), ("B", "M1"), ("CRUMB", "M1")}


def test_a_lot_reached_twice_is_shown_once_then_as_a_reference():
    # A1 goes into B1 and C1, both go into D1: D1's origin reaches A1 twice
    moves = [mv(1, "A", "A1", "IN", "MAN", "10")] + [
        mv(i, p, f"{p}1", "IN", "PROD", "1", str(i)) for i, p in ((2, "B"), (3, "C"), (4, "D"))
    ]

    def order(no, product, uses):
        issues = [{"cComponent": c, "cLot": f"{c}1", "dQty": "1"} for c in uses]
        outs = [{"cProduct": product, "cLot": f"{product}1", "dQty": "1", "dDate": ""}]
        return {"iNo": no, "cProduct": product, "cStatus": "closed", "issues": issues, "outputs": outs}

    s = trace_service(moves, [order(2, "B", ["A"]), order(3, "C", ["A"]), order(4, "D", ["B", "C"])])
    t = s.trace("D", "D1")
    b, c = t["origin"]["inputs"]
    assert b["inputs"][0]["cLot"] == "A1" and not b["inputs"][0].get("lRef")
    assert c["inputs"][0]["cLot"] == "A1" and c["inputs"][0]["lRef"] is True and c["inputs"][0]["sources"] == []


def test_only_a_missing_reception_is_ignored():
    class Broken:
        def get(self, _no):
            raise RuntimeError("database down")

    s = trace_service([mv(1, "A", "A1", "IN", "REC", "10", "R1")], [], Broken())
    with pytest.raises(RuntimeError):
        s.trace("A", "A1")


def test_the_export_never_writes_a_typed_text_as_a_formula():
    import io

    from openpyxl import load_workbook

    s = trace_service([mv(1, "A", "=HYPERLINK(1)", "IN", "MAN", "10", "@cmd")], [])
    ws = load_workbook(io.BytesIO(s.export("A", "=hyperlink(1)")))["Summary"]
    values = [c.value for row in ws.iter_rows() for c in row]
    assert "'=HYPERLINK(1)" in values and "=HYPERLINK(1)" not in values


# ------------------------------------------------------------------ final review: business clock, lots, outputs
def test_the_business_day_is_the_local_one_not_the_utc_one(monkeypatch):
    from datetime import UTC, datetime

    from powererp.core import values

    monkeypatch.setenv("ERP_TIMEZONE", "America/Toronto")
    monkeypatch.setattr(values, "_clock", lambda: datetime(2026, 11, 30, 1, 30, tzinfo=UTC))  # 20:30 in Toronto
    assert values.today() == "2026-11-29" and values.now() == "2026-11-29T20:30:00"
    floor = ShopFloorService.__new__(ShopFloorService)
    floor.today = values.today
    order = {"dReleased": values.now()}  # released this evening (local wall time)
    assert floor._day({"dDate": "2026-11-29"}, order) == "2026-11-29"  # an evening post is not "before release"
    with pytest.raises(AppError) as e:
        floor._day({"dDate": "2026-11-30"}, order)  # UTC's date is tomorrow here
    assert e.value.code == "future_date"
    monkeypatch.setenv("ERP_TIMEZONE", "Not/AZone")
    assert values.today() == "2026-11-29"  # an unknown zone falls back to the default


def test_a_posting_date_is_compared_in_one_spelling():
    floor = ShopFloorService.__new__(ShopFloorService)
    floor.today = lambda: "2026-11-29"
    assert floor._day({"dDate": "2026-11-29T23:59"}, {"dReleased": "2026-11-29T08:00:00"}) == "2026-11-29"


def test_a_co_product_is_once_per_recipe_and_never_the_product(world):
    _svc, recipes, _flow, _repo = world
    crumbs = {"cProduct": "MIETTES", "cKind": "byproduct", "dQtyPer": "1", "cUOM": "KG", "dCostPct": "5"}
    with pytest.raises(AppError) as e:
        recipes.create({**BREAD, "cRevision": "D", "outputs": [crumbs, {**crumbs, "cProduct": "miettes"}]})
    assert (e.value.code, e.value.field) == ("duplicate", "outputs")
    with pytest.raises(AppError) as e:
        recipes.create({**BREAD, "cRevision": "E", "outputs": [{**crumbs, "cProduct": "PAIN", "cUOM": "UN"}]})
    assert e.value.code == "component_is_product"


def test_a_record_of_a_lot_the_order_did_not_make_counts_for_none():
    records = StepRecordService(Orders([STEP]), {})
    order = {"cRevision": "A", "cProduct": "P", "outputs": [{"cLot": "L1"}], "records": [rec("L1", True)]}
    order["records"].append(rec("TYPO", False))  # not a lot of the order
    s = records.board(order)["steps"][0]
    assert (s["cState"], s["iGood"], s["iNeeded"]) == ("done", 1, 1)


def test_the_status_of_a_version_is_checked_on_the_locked_row(world):
    _svc, recipes, _flow, _repo = world
    locked: list = []
    get = recipes.repo.get
    recipes.repo.get_for_update = lambda *k: locked.append(k) or get(*k)
    flow = RecipeFlow(recipes, lambda: "x", lambda: True, lambda: True)
    recipes.create({**BREAD, "cRevision": "L"})
    flow.submit("PAIN", "L")
    assert locked == [("PAIN", "L")]


def test_several_reports_of_a_lot_list_the_materials_of_the_order_once():
    moves = [mv(1, "A", "A1", "IN", "MAN", "10"), mv(2, "B", "B1", "IN", "PROD", "4", "1")]
    order = {
        "iNo": 1,
        "cProduct": "B",
        "cStatus": "closed",
        "issues": [{"cComponent": "A", "cLot": "A1", "dQty": "10"}],
        "outputs": [{"cProduct": "B", "cLot": "B1", "dQty": "2", "dDate": ""}] * 2,
    }
    t = trace_service(moves, [order]).trace("B", "B1")
    assert len(t["origin"]["sources"]) == 2 and [i["cLot"] for i in t["origin"]["inputs"]] == ["A1"]


def test_a_seed_without_the_product_of_its_lots_is_completed_when_loaded():
    from powererp.modules.production.orders import LoadedOrders

    repo = memory([], keys=("iNo",))
    LoadedOrders(repo).replace_all([{"iNo": 1, "cProduct": "SIROP", "outputs": [{"cLot": "L1"}]}])
    [o] = repo.all()
    assert o["outputs"] == [{"cLot": "L1", "cProduct": "SIROP", "cKind": "main"}]
