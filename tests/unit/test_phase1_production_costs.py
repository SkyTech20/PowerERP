"""The cost of a production order (docs/decisions/0049), on memory repositories with the real stock service: the
examples of the decision, and random sequences of issue / report / return / reverse / sale / complete after which not
one cent is lost: value in = value out + work in progress + variance."""

import random
from decimal import Decimal as D

import pytest

from powererp.core.errors import AppError
from powererp.modules.common.registry import ReferenceRegistry
from powererp.modules.inventory import build_services
from powererp.modules.inventory.ledger import MemoryLedger
from powererp.modules.production.costs import cost_due, live_outputs, net_issued, reported_cost
from powererp.modules.production.floor import ShopFloorService
from powererp.modules.production.orders import ProductionOrderService
from tests.unit.helpers import Numbering, memory


class Recipes:
    """The two questions the shop floor asks to the recipes."""

    @staticmethod
    def stock_factor(_uom, _prod):
        return 1.0

    @staticmethod
    def find(*_key):
        return {}


def product(code, **over):
    base = {"cCode": code, "cDescFR": code, "cStockUOM": "UN", "lStocked": True, "cCostMethod": "avg"}
    return {**base, "dAvgCost": "", "dLastCost": "", "lines": [], **over}


class Floor:
    """One warehouse without locations, and orders written directly (their recipe is not the subject here)."""

    def __init__(self, products=()):
        repos = {
            "warehouses": memory([{"cCode": "W1", "lUseLocations": False, "lAllowNegative": False}]),
            "locations": memory([], keys=("cWarehouse", "cCode")),
            "products": memory(
                [product("MAT", lLotControl=True), product("BAG"), product("FIN", lLotControl=True), *products]
            ),
            "stock_params": memory([], keys=("cProduct", "cWarehouse")),
        }
        self.ledger = MemoryLedger()
        self.stock = build_services(repos, self.ledger, {}, username=lambda: "t")["stock"]
        self.products = repos["products"]
        refs = {
            "products": repos["products"].get,
            "warehouses": repos["warehouses"].get,
            "recipes": Recipes(),
            "stock": lambda: self.stock,
        }
        self.orders = ProductionOrderService(
            memory([], keys=("iNo",)), refs, Numbering(), lambda: "t", ReferenceRegistry()
        )
        self.floor = self.orders.floor = ShopFloorService(self.orders, lambda: "t")

    def receive(self, code, qty, cost, lot=""):
        body = {"cType": "IN", "cProduct": code, "dQty": str(qty), "dUnitCost": str(cost), "cWarehouse": "W1"}
        self.stock.add({**body, "cLot": lot})

    def sell(self, qty, lot="MO1", code="FIN"):
        body = {"cType": "OUT", "cProduct": code, "dQty": str(qty), "cWarehouse": "W1", "cLot": lot}
        self.stock.add({**body, "cDocType": "SO", "cDocNo": "F1"})

    def order(self, qty, materials, operation="0", est="0", coproducts=()):
        """materials: (code, quantity required, method)."""
        row = self.orders.blank()
        row.update(iNo=1, cStatus="released", cProduct="FIN", cUOM="UN", cWarehouse="W1", dQty=str(qty))
        row.update(dEstOperationCost=str(operation), dEstCost=str(est))
        row["materials"] = [
            {"iSeq": 10 * i, "cComponent": c, "cUOM": "UN", "cWarehouse": "", "cIssueMethod": method}
            | {"dQtyRequired": str(q), "dQtyIssued": "0"}
            for i, (c, q, method) in enumerate(materials, 1)
        ]
        row["coproducts"] = [
            {"cProduct": c, "cKind": "byproduct", "dQtyPlanned": str(q), "cUOM": "UN", "dCostPct": str(p)}
            | {"dQtyDone": "0"}
            for c, q, p in coproducts
        ]
        self.orders.repo.insert(row)
        return self

    # the steps
    def issue(self, qty=None, seq=10):
        return self.floor.issue(1, {} if qty is None else {"lines": [{"iSeq": seq, "dQty": str(qty)}]})

    def report(self, qty, **over):
        return self.floor.report(1, {"dQty": str(qty), **over})

    def give_back(self, qty, seq=10, lot="L1"):
        return self.floor.give_back(1, {"iSeq": seq, "cLot": lot, "dQty": str(qty)})

    def reverse(self, report):
        return self.floor.reverse(1, {"iReport": report})

    def complete(self):
        return self.orders.move(1, "complete", confirm=True)

    @property
    def row(self):
        return self.orders.repo.get(1)

    def on_hand(self, code="FIN"):
        return self.stock.product_totals(code)[0]

    def avg(self, code="FIN"):
        return self.products.get(code)["dAvgCost"]


def code_of(fn, *args, **kw):
    with pytest.raises(AppError) as e:
        fn(*args, **kw)
    return e.value.code, e.value.detail


def values(o):
    return [D(x["dValue"]) for x in o["outputs"]]


# ------------------------------------------------------------------ the numbers of the decision
def test_four_reports_with_backflush_cost_the_same():
    f = Floor()
    f.receive("BAG", 1000, 10)
    f.order(100, [("BAG", 100, "backflush")], operation="100")
    for _ in range(4):
        o = f.report(25)
    assert values(o) == [D("275.00")] * 4 and f.avg() == "11.00"
    assert (o["dReportedCost"], o["dVariance"], o["dWip"]) == ("1100.00", "0.00", "0.00")


@pytest.mark.parametrize("method", ["manual", "backflush"])
def test_half_an_order_made_with_the_materials_for_half_carries_them_all(method):
    f = Floor()
    f.receive("BAG", 1000, 10)
    f.order(100, [("BAG", 100, method)])
    if method == "manual":
        f.issue(50)
    o = f.report(50)
    assert values(o) == [D("500.00")]
    o = f.complete()
    assert (o["dActCost"], o["dVariance"]) == ("500.00", "0.00")


def test_materials_issued_in_full_first_a_partial_report_takes_its_share():
    f = Floor()
    f.receive("BAG", 1000, 10)
    f.order(100, [("BAG", 100, "manual")]).issue()
    o = f.report(50)
    assert (values(o), o["dWip"], o["dVariance"]) == ([D("500.00")], "500.00", "0.00")
    assert values(f.report(50)) == [D("500.00")] * 2


def test_an_order_completed_short_records_what_its_goods_did_not_need():
    f = Floor()
    f.receive("BAG", 1000, 10)
    f.order(100, [("BAG", 100, "manual")]).issue()
    f.report(50)
    o = f.complete()
    assert (o["dReportedCost"], o["dVariance"], o["dWip"]) == ("500.00", "500.00", "0.00")
    o = f.orders.move(1, "reopen")  # the work in progress is back: the rest can still be made
    assert (o["dVariance"], o["dWip"]) == ("0.00", "500.00")
    f.report(50)
    assert f.complete()["dVariance"] == "0.00"
    o = f.orders.move(1, "close")
    assert (o["dVariance"], f.row["dVariance"], "dWip" in f.row) == ("0.00", "0.00", False)


def test_materials_issued_above_the_recipe_are_spread_on_the_whole_order():
    f = Floor()
    f.receive("BAG", 1000, 10)
    f.order(100, [("BAG", 100, "manual")]).issue(120)
    assert values(f.report(50)) == [D("600.00")]
    assert values(f.report(50)) == [D("600.00")] * 2


def test_a_later_issue_at_another_cost_leaves_the_goods_already_made_alone():
    f = Floor()
    f.receive("BAG", 50, 10)
    f.order(100, [("BAG", 100, "manual")]).issue(50)
    f.report(50)
    f.sell(50)
    f.receive("BAG", 50, 20)
    f.issue(50)
    o = f.report(50)
    assert (values(o), o["dVariance"]) == ([D("500.00"), D("1000.00")], "0.00")


def test_materials_issued_after_the_report_reach_the_goods_on_hand():
    f = Floor()
    f.receive("BAG", 1000, 10)
    f.order(100, [("BAG", 100, "manual")], operation="100")
    assert values(f.report(100)) == [D("100.00")]
    o = f.issue()
    assert values(o) == [D("100.00"), D("1000.00")] and f.avg() == "11.00"
    assert (o["dReportedCost"], o["dVariance"]) == ("1100.00", "0.00")
    [val] = [m for m in f.ledger.all() if m["cType"] == "VAL"]
    assert (val["cProduct"], val["dValue"], val["iNo"]) == ("FIN", "1000.00", o["outputs"][1]["iMovement"])


def test_materials_issued_after_a_sale_are_a_variance_for_the_part_sold():
    f = Floor()
    f.receive("BAG", 1000, 10)
    f.order(100, [("BAG", 100, "manual")], operation="100").report(100)
    f.sell(40)
    o = f.issue()
    assert (values(o)[1], o["dVariance"]) == (D("600.00"), "400.00")
    assert f.complete()["dVariance"] == "400.00"


def test_late_materials_on_a_standard_cost_product_are_all_variance():
    f = Floor()
    f.products.update({**f.products.get("FIN"), "cCostMethod": "std", "dStdCost": "9"})
    f.receive("BAG", 1000, 10)
    f.order(100, [("BAG", 100, "manual")], operation="100").report(100)
    assert f.issue()["dVariance"] == "1000.00"


def test_nothing_consumed_takes_the_estimate_then_the_real_cost():
    f = Floor()
    f.receive("BAG", 1000, 10)
    f.order(100, [("BAG", 100, "manual")], est="800")
    assert values(f.report(50)) == [D("400.00")]
    o = f.issue(100)
    assert (sum(values(o)), o["dWip"]) == (D("500.00"), "500.00")


# ------------------------------------------------------------------ return
def test_a_return_takes_back_only_what_the_quantity_made_did_not_need():
    f = Floor()
    f.receive("MAT", 1000, 10, "L1")
    f.order(100, [("MAT", 100, "manual")]).issue()
    f.report(60)
    assert code_of(f.give_back, 41) == ("material_used", "40")
    o = f.give_back(40)
    assert (o["dActMaterialCost"], o["dReportedCost"], o["dWip"]) == ("600.00", "600.00", "0.00")
    assert code_of(f.give_back, 1) == ("material_used", "0")
    assert f.on_hand("MAT") == 940 and f.avg("MAT") == "10.00"


def test_a_return_leaves_the_stock_at_the_exact_cost():
    f = Floor()
    f.receive("MAT", 3, "0.3333", "L1")
    f.order(3, [("MAT", 3, "manual")]).issue()
    o = f.give_back(3)
    assert sum(D(i["dValue"]) for i in o["issues"]) == 0


# ------------------------------------------------------------------ over-production
def test_more_than_what_is_left_is_confirmed_and_never_absurd():
    f = Floor()
    f.receive("BAG", 1000, 10)
    f.order(100, [("BAG", 100, "backflush")]).report(90)
    assert code_of(f.report, 11) == ("over_production", "10")
    assert code_of(f.report, 1000, lConfirmOver=True) == ("over_production_limit", "35")
    assert code_of(f.report, "36", lConfirmOver=True) == ("over_production_limit", "35")
    o = f.report(11, lConfirmOver=True)
    assert (o["dQtyDone"], o["dReportedCost"]) == ("101", "1010.00")
    assert len(f.row["outputs"]) == 2


# ------------------------------------------------------------------ reverse
def test_a_report_reversed_leaves_no_trace_in_the_figures():
    f = Floor()
    f.receive("BAG", 1000, 10)
    f.receive("FIN", 100, 5, "OLD")  # other stock of the product: its value is not touched
    f.order(100, [("BAG", 100, "backflush")], operation="100")
    f.report(25)
    before = f.row
    f.report(75)
    o = f.reverse(2)
    assert (f.on_hand(), f.on_hand("BAG"), f.avg("BAG")) == (125, 975, "10.00")
    assert D(f.avg()) * 125 == D("775.00")  # 100 x 5 + 25 x 11
    for k in ("dQtyDone", "dReportedCost", "cLot"):
        assert o[k] == before[k], k
    assert (o["dVariance"], o["dWip"], o["materials"][0]["dQtyIssued"]) == ("0.00", "0.00", "25")
    assert [x["iReport"] for x in live_outputs(o)] == [1]
    assert o["history"][-1]["cAction"] == "reverse"
    assert code_of(f.reverse, 2)[0] == "report_reversed" and code_of(f.reverse, 9)[0] == "unknown_ref"
    o = f.reverse(1)
    assert (o["dQtyDone"], o["cLot"], o["dReportedCost"], o["dVariance"]) == ("0", "", "0.00", "")
    assert f.report(100)["outputs"][-1]["iReport"] == 3  # a number is never used again


def test_a_report_is_not_reversed_once_its_goods_are_gone_or_the_order_is_done():
    f = Floor()
    f.receive("BAG", 1000, 10)
    f.order(100, [("BAG", 100, "backflush")]).report(100)
    f.sell(1)
    code, detail = code_of(f.reverse, 1)
    assert code == "report_not_on_hand" and "99 < 100" in detail
    assert f.on_hand() == 99 and f.on_hand("BAG") == 900
    f.complete()
    assert code_of(f.reverse, 1) == ("invalid_status", "completed")


# ------------------------------------------------------------------ completion
def test_completing_with_a_material_never_issued_is_confirmed():
    f = Floor([product("EAU", lStocked=False)])
    f.receive("BAG", 1000, 10)
    f.order(10, [("MAT", 5, "manual"), ("BAG", 10, "backflush"), ("EAU", 3, "manual")]).report(10)
    assert code_of(f.orders.move, 1, "complete") == ("materials_never_issued", "MAT")
    assert f.row["cStatus"] == "in_progress"
    assert f.complete()["cStatus"] == "completed"


def test_an_order_reported_with_the_rule_before_0049_is_settled_on_its_next_step():
    """The old rule took 100 x 50/100 x 10 = 250 of the 500 backflushed: the goods still there get the rest."""
    f = Floor()
    f.receive("BAG", 1000, 10)
    f.order(100, [("BAG", 100, "backflush")]).report(50)
    old = f.row
    old.update(dReportedCost="250.00", dVariance="")
    old["outputs"][0].update(dValue="250.00", iReport=0)
    f.orders.repo.update(old)
    o = f.report(50)
    assert (o["dReportedCost"], o["dVariance"], values(o)) == ("1000.00", "0.00", [D(250), D(250), D(500)])


def test_a_closed_order_of_before_shows_both_variances_and_is_not_rewritten():
    f = Floor()
    f.order(10, [])
    old = {**f.row, "cStatus": "closed", "dQtyDone": "10", "dActCost": "90.00", "dReportedCost": "70.00"}
    f.orders.repo.update({**old, "dVariance": "-10.00", "dEstCost": "100", "dEstVariance": ""})
    o = f.orders.view(f.row)
    assert (o["dVariance"], o["dEstVariance"], o["dWip"]) == ("20.00", "-10.00", "0.00")
    assert f.orders.summary(f.row)["dVariance"] == "20.00" and f.row["dVariance"] == "-10.00"


def test_a_reversal_gives_back_only_what_is_still_issued_of_each_lot():
    f = Floor()
    f.receive("MAT", 25, 10, "L1")
    f.receive("MAT", 25, 20, "L2")
    f.order(100, [("MAT", 100, "backflush")]).report(25)  # all of L1
    f.issue(10)  # more, from L2: 10 of L1 can be given back
    f.give_back(10, lot="L1")
    o = f.reverse(1)
    stock = {k[3]: b["qty"] for k, b in f.stock.balances().items() if k[0] == "MAT"}
    assert stock == {"L1": 25, "L2": 15}
    assert (o["materials"][0]["dQtyIssued"], o["dActCost"], o["dWip"]) == ("10", "150.00", "150.00")
    f.give_back(10, lot="L2")
    assert f.on_hand("MAT") == 50


@pytest.mark.parametrize("standard", [9, 12])
def test_a_report_of_a_standard_cost_product_is_reversed_at_what_it_charged(standard):
    f = Floor([product("WASTE", lStocked=False)])
    f.receive("BAG", 1000, 10)
    f.products.update({**f.products.get("FIN"), "cCostMethod": "std", "dStdCost": str(standard)})
    f.order(100, [("BAG", 100, "backflush")], coproducts=(("WASTE", 5, 20),))
    for n in (1, 2, 3):
        f.report(100)
        o = f.reverse(n)
        assert (o["dReportedCost"], o["dVariance"], o["dWip"]) == ("0.00", "", "0.00")
    f.report(100)
    o = f.complete()
    assert (o["dReportedCost"], o["dVariance"]) == ("1000.00", "0.00")


def test_a_late_cost_of_a_standard_cost_product_leaves_with_its_report():
    f = Floor()
    f.receive("BAG", 1000, 10)
    f.products.update({**f.products.get("FIN"), "cCostMethod": "std", "dStdCost": "9"})
    f.order(100, [("BAG", 100, "manual")], operation="100").report(100)
    assert f.issue()["dVariance"] == "1000.00"
    o = f.reverse(1)
    assert (o["dReportedCost"], o["dVariance"], o["dWip"]) == ("0.00", "", "1000.00")


@pytest.mark.parametrize("method", ["manual", "backflush"])
def test_a_standard_cost_product_with_materials_at_different_costs(method):
    f = Floor()
    f.receive("MAT", 50, 10, "L1")
    f.products.update({**f.products.get("FIN"), "cCostMethod": "std", "dStdCost": "12"})
    f.order(100, [("MAT", 100, method)])
    if method == "manual":
        f.issue(50)  # at 10, then at 30
    else:
        f.report(50)
    f.receive("MAT", 50, 30, "L2")
    if method == "manual":
        f.issue(50)
        f.report(50)
    f.report(50)
    assert f.reverse(1)["dVariance"] in ("", "0.00")
    f.report(50)
    o = f.complete()
    assert (o["dActCost"], o["dReportedCost"], o["dVariance"]) == ("2000.00", "2000.00", "0.00")


@pytest.mark.parametrize("seed", range(20))
def test_reports_of_a_standard_cost_product_leave_no_variance(seed):
    """Every material issued at once, at three costs, then reports and reversals: nothing comes late."""
    rnd = random.Random(seed)
    f = Floor([product("WASTE", lStocked=False)])
    f.products.update({**f.products.get("FIN"), "cCostMethod": "std", "dStdCost": "9"})
    f.order(100, [("MAT", 90, "manual")], operation="50", coproducts=rnd.choice([(), (("WASTE", 2, "7.5"),)]))
    for lot, cost in (("L1", 1), ("L2", 12), ("L3", "40.07")):
        f.receive("MAT", 30, cost, lot)
        f.issue(30)
    for _ in range(20):
        try:
            if rnd.random() < 0.6:
                f.report(rnd.choice((7, "12.5", 33)))
            else:
                f.reverse(rnd.randint(1, 1 + max((x["iReport"] for x in f.row["outputs"]), default=0)))
        except AppError as e:
            assert e.code in {"over_production", "over_production_limit", "report_reversed", "unknown_ref"}
            continue
        check(f, 0)
        assert abs(D(f.row["dVariance"] or 0)) <= D("0.02"), seed


def test_the_rounding_cleared_counts_each_output():
    row = {"dQtyDone": "0", "dReportedCost": "0.03", "dVariance": "-0.03", "outputs": [{"dQty": "-1"}] * 3}
    ShopFloorService._clear_rounding(row)
    assert (row["dReportedCost"], row["dVariance"]) == ("0.00", "0.00")
    row.update(dReportedCost="0.04", dVariance="-0.04")
    ShopFloorService._clear_rounding(row)
    assert row["dReportedCost"] == "0.04"


def test_a_report_passes_on_the_warnings_of_the_stock():
    f = Floor()
    f.receive("BAG", 1000, 10)
    f.order(100, [("BAG", 100, "backflush")])
    warning = {"code": "lot_expiry_kept", "cProduct": "FIN", "cLot": "MO1", "detail": "2027-01-01"}
    check_movement = f.stock.check

    def with_warning(m, staged=()):
        prod = check_movement(m, staged)
        if m["cProduct"] == "FIN":
            m["warnings"] = [warning]
        return prod

    f.stock.check = with_warning
    assert f.report(10)["warnings"] == [warning]


def test_a_reversal_leaves_no_rounding_when_nothing_made_is_left():
    f = Floor()
    f.receive("BAG", 100000, "0.0123")
    f.order(100000, [("BAG", 100000, "backflush")], operation="4.56").report(100000)
    o = f.reverse(1)
    assert (o["dReportedCost"], o["dVariance"], o["dWip"]) == ("0.00", "", "0.00")


def test_a_report_reversed_is_an_adjustment_not_a_use():
    f = Floor()
    f.receive("BAG", 1000, 10)
    f.order(100, [("BAG", 100, "backflush")]).report(100)
    f.reverse(1)
    assert [(m["cType"], m["dQty"]) for m in f.ledger.all() if m["cProduct"] == "FIN"] == [
        ("IN", "100"),
        ("ADJ", "-100"),
    ]


def test_the_lot_of_the_order_is_the_one_of_a_report_that_stands():
    f = Floor()
    f.receive("BAG", 1000, 10)
    f.order(100, [("BAG", 100, "backflush")]).report(10, cLot="A")
    f.report(10, cLot="B")
    assert (f.reverse(1)["cLot"], f.reverse(2)["cLot"]) == ("B", "")


# ------------------------------------------------------------------ random sequences
MATERIALS = [("MAT", "73.4694", "manual"), ("BAG", "102.0408", "backflush"), ("GLUE", "0.0333", "backflush")]


ROUNDING = D("0.05")  # a few outputs valued at an average of 4 decimals


def check(f, sold):
    """Every cent of the order is somewhere."""
    row = f.row
    o = f.orders.view(row)
    ledger = f.ledger.all()
    mine = [m for m in ledger if (m["cDocType"], m["cDocNo"]) in (("PROD", "1"), ("INV", "MO1"))]

    def moved(*codes):
        return sum((D(m["dValue"]) for m in mine if m["cProduct"] in codes), D(0))

    materials, outputs = moved("MAT", "BAG", "GLUE"), moved("FIN", "CRUMB")
    act, reported, variance, wip = (D(o[k] or 0) for k in ("dActCost", "dReportedCost", "dVariance", "dWip"))
    assert -materials == D(o["dActMaterialCost"])  # what left the stock is the cost of the order
    standard = f.products.get("FIN")["cCostMethod"] == "std"
    if standard:  # its stock has the standard value: the order keeps what it charged and took back
        outputs = sum(values(o), D(0))
    assert outputs == sum(values(o), D(0))  # what the stock received is what the order says
    expensed = reported - outputs  # the share of the waste, which is not in the stock
    if not any(c["cProduct"] == "WASTE" for c in o["coproducts"]):
        reversed_ = any(D(x["dQty"]) < 0 for x in o["outputs"])  # their rounding is cleared once nothing made is left
        assert abs(expensed) <= (ROUNDING if reversed_ else 0)
    assert act == outputs + expensed + variance + wip
    assert D(o["dActOperationCost"]) - materials == act  # value in
    if o["cStatus"] in ("completed", "closed"):
        assert wip == 0
    else:
        assert cost_due(row) == reported_cost(row) + D(row["dVariance"] or 0)
    # quantities and genealogy
    assert D(str(f.on_hand())) == D(o["dQtyDone"]) - sold
    assert sum((D(x["dQty"]) for x in live_outputs(o) if x["cKind"] == "main"), D(0)) == D(o["dQtyDone"])
    for m in o["materials"]:
        need = D(m["dQtyRequired"]) * D(o["dQtyDone"]) / D(o["dQty"])
        if m["cIssueMethod"] == "backflush":
            assert net_issued(o, m["iSeq"]) >= need - D("0.001")
    # lot by lot: never more given back than issued, never more in the stock than received
    net = {}
    for i in o["issues"]:
        net[i["iSeq"], i["cLot"]] = net.get((i["iSeq"], i["cLot"]), D(0)) + D(i["dQty"])
    assert all(q >= 0 for q in net.values()), net
    for (code, _wh, _loc, lot, _sn), b in f.stock.balances().items():
        if code in ("MAT", "BAG", "GLUE"):
            entries = [m for m in ledger if (m["cProduct"], m["cLot"], m["cType"]) == (code, lot, "IN")]
            assert D(str(b["qty"])) <= sum(D(m["dQty"]) for m in entries), (code, lot)
    # the stock never holds a negative value
    assert all(D(p["dAvgCost"] or 0) >= 0 for p in f.products.all())


@pytest.mark.parametrize("standard", [False, True])
@pytest.mark.parametrize("seed", range(20))
def test_no_cent_is_lost_whatever_the_sequence(seed, standard):
    rnd = random.Random(seed)
    f = Floor([product("GLUE"), product("CRUMB", lLotControl=True), product("WASTE", lStocked=False)])
    for lot in ("L1", "L2", "L3"):
        f.receive("MAT", 100, rnd.choice(("0.8333", "1.07", "12.5")), lot)
    f.receive("BAG", 5000, "0.0517")
    f.receive("GLUE", 10, "17.3")
    if standard:
        f.products.update({**f.products.get("FIN"), "cCostMethod": "std", "dStdCost": "3.21"})
    # a backflushed material can also be issued by hand, from another lot, and given back
    materials = [("MAT", "73.4694", rnd.choice(("manual", "backflush"))), *MATERIALS[1:]]
    coproducts = rnd.choice([(), (("CRUMB", "8", "10"),), (("CRUMB", "8", "12.5"), ("WASTE", "2", "7.5"))])
    f.order(100, materials, operation=rnd.choice(("0", "137.77")), est="222.22", coproducts=coproducts)
    sold, sales = D(0), seed % 2 == 1
    done = []
    for _ in range(25):
        o = f.row
        step = rnd.choice(["issue", "report", "report", "return", "reverse", "receive", *(["sell"] if sales else [])])
        try:
            if step == "issue":
                f.issue(rnd.choice((5, 10, "12.3456", 40)))
            elif step == "report":
                f.report(rnd.choice((1, 7, "12.5", 33)), lConfirmOver=rnd.random() < 0.3)
            elif step == "return":
                f.give_back(rnd.choice((1, "2.5", 10)), lot=rnd.choice(("L1", "L2", "L3")))
            elif step == "reverse":
                f.reverse(rnd.randint(1, 1 + max((x["iReport"] for x in o["outputs"]), default=0)))
            elif step == "receive":
                f.receive("MAT", 5, rnd.choice(("0.5", "3")), "L3")
            elif step == "sell":
                f.sell(1)
                sold += 1
            done.append(step)
        except AppError as e:
            assert e.code in {
                "over_production",
                "over_production_limit",
                "insufficient_stock",
                "material_used",
                "over_return",
                "not_issued",
                "report_reversed",
                "report_not_on_hand",
                "unknown_ref",
            }, (step, e.code)
            continue
        check(f, sold)
        if not sales and not standard:  # the goods are all there: only cents of rounding may stay out of them
            assert abs(D(f.row["dVariance"] or 0)) <= D("0.02") * len(done), done
    if D(f.row["dQtyDone"]) > 0:
        f.complete()
        check(f, sold)
        assert D(f.orders.move(1, "close")["dVariance"]) == D(f.row["dVariance"])


def test_reversing_every_report_and_returning_everything_brings_the_materials_back():
    rnd = random.Random(7)
    f = Floor([product("GLUE")])
    f.receive("MAT", 100, "0.8333", "L1")
    f.receive("BAG", 5000, "0.0517")
    f.receive("GLUE", 10, "17.3")
    f.order(100, MATERIALS, operation="50").issue()
    for _ in range(5):
        f.report(rnd.choice((7, 13, "12.5")))
    for n in (3, 1, 5, 2, 4):
        f.reverse(n)
    o = f.give_back("73.4694")
    assert (o["dQtyDone"], o["dActCost"], f.on_hand()) == ("0", "0.00", 0)
    assert (f.on_hand("MAT"), f.on_hand("BAG"), f.on_hand("GLUE")) == (100, 5000, 10)
    # the averages to the rounding of the cents of what came back (0.0333 of GLUE is valued to the cent)
    for code, cost, off in (("MAT", "0.8333", "0.0001"), ("BAG", "0.0517", "0.0001"), ("GLUE", "17.3", "0.005")):
        assert abs(D(f.avg(code)) - D(cost)) <= D(off)


def test_a_step_changes_the_version_of_the_order():
    f = Floor()
    f.receive("BAG", 1000, 10)
    f.order(100, [("BAG", 100, "manual")])
    assert [f.issue()["iVersion"], f.report(10)["iVersion"], f.reverse(1)["iVersion"]] == [1, 2, 3]


def test_the_unit_cost_of_a_reversed_report_agrees_with_its_value():
    f = Floor()
    f.receive("BAG", 1000, 10)
    f.receive("FIN", 100, 5, "OLD")  # the average is not the cost of the report
    f.order(100, [("BAG", 100, "backflush")], operation="100")
    f.report(40)
    f.report(60)
    [row] = [x for x in f.reverse(1)["outputs"] if D(x["dQty"]) < 0]
    assert D(row["dQty"]) == -40
    assert abs(D(row["dUnitCost"]) * D(row["dQty"]) - D(row["dValue"])) <= D("0.01")
