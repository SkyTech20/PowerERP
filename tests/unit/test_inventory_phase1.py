"""Phase 1 of the improvement plan, stock (docs/decisions/0048), on memory repositories: the movement values and the
variances add up to the stock value, the precision of the average, no negative cost, one expiry date per lot, counts at
their date, the stock unit and the lot control of a product in stock."""

import random
from decimal import Decimal as D

import pytest

from powererp.core.errors import AppError
from powererp.core.values import today
from powererp.modules.inventory.costing import exact_cost, split_value, stock_value
from powererp.modules.inventory.counts import CountService
from powererp.modules.inventory.ledger import replay
from tests.unit.helpers import Numbering, memory

AT = {"cWarehouse": "W1", "cLocation": "A-1"}


def _add(inventory, kind, qty, cost="", product="P1", **over):
    return inventory["stock"].add({"cType": kind, "cProduct": product, "dQty": qty, "dUnitCost": cost, **AT, **over})


def _set(inventory, product="P1", **values):
    inventory["repos"]["products"].update({"cCode": product, **values})


def _negative_allowed(inventory):
    inventory["repos"]["warehouses"].update({"cCode": "W1", "lAllowNegative": True})


def _value(inventory):
    return sum((D(r["dValue"]) for r in inventory["stock"].valuation_rows()), D(0))


def _booked(inventory):
    stock = inventory["stock"]
    moves = sum((D(m["dValue"]) for m in stock.ledger.all()), D(0))
    return moves + sum((v["amount"] for v in stock.variances.items), D(0))


# ------------------------------------------------------------------ the average (bout-en-bout C3)


def test_the_average_keeps_its_decimals_and_the_last_unit_takes_what_is_left(inventory):
    _add(inventory, "IN", "100000", "0.0123")
    _add(inventory, "IN", "50000", "0.0131")
    assert _value(inventory) == D("1885.00")
    shown = inventory["stock"].product_view(inventory["stock"].product("P1"))
    assert (shown["dAvgCost"], shown["dStockValue"]) == ("0.0126", "1885.00")
    first, last = _add(inventory, "OUT", "149999"), _add(inventory, "OUT", "1")
    assert D(first["dValue"]) + D(last["dValue"]) == D("-1885.00")
    assert _value(inventory) == 0 and _booked(inventory) == 0


def test_the_parts_of_a_stock_add_up_to_its_value():
    assert exact_cost("12.7400") == "12.74" and exact_cost(D(1) / 3) == "0.3333333333"
    assert stock_value(7, exact_cost(D("16.665") / 7)) == D("16.67")  # 16.6649999999 kept
    parts = split_value([1, 1, 1], exact_cost(D(10) / 3))
    assert sum(parts) == D("10.00") and sorted(parts) == [D("3.33"), D("3.33"), D("3.34")]
    assert split_value([], 5) == []


# ------------------------------------------------------------------ variances (C6, M6)


def test_a_receipt_at_standard_cost_records_the_difference_with_the_price_paid(inventory):
    _set(inventory, cCostMethod="std", dStdCost="5")
    m = _add(inventory, "IN", "100", "8", cDocType="REC", cDocNo="R1")
    assert m["dValue"] == "800.00" and _value(inventory) == D("500.00")
    [v] = inventory["stock"].variances.items
    assert (v["kind"], v["movement_no"], v["doc_no"], v["amount"]) == ("standard_price", m["iNo"], "R1", D("-300.00"))
    _add(inventory, "OUT", "100")
    assert _value(inventory) == 0 == _booked(inventory)


def test_a_gain_without_a_cost_at_standard_cost_has_no_variance(inventory):
    _add(inventory, "IN", "10", "8")
    _set(inventory, cCostMethod="std", dStdCost="5")
    assert _add(inventory, "ADJ", "2")["dValue"] == "10.00"
    assert inventory["stock"].variances.items == []


def test_a_receipt_into_a_negative_stock_records_what_the_units_gone_cost_more(inventory):
    _negative_allowed(inventory)
    _add(inventory, "IN", "10", "5")
    _add(inventory, "OUT", "30")
    m = _add(inventory, "IN", "40", "8")
    assert m["dValue"] == "320.00" and _value(inventory) == D("160.00")
    [v] = inventory["stock"].variances.items
    assert (v["kind"], v["amount"]) == ("negative_stock", D("-60.00")) and _booked(inventory) == D("160.00")


def test_changing_the_standard_cost_or_the_method_records_the_new_value(inventory):
    products, stock = inventory["products"], inventory["stock"]
    products.refs = {k: (lambda *a: {"cCode": a[0]}) for k in ("categories", "uom", "tax_groups", "warehouses")}
    products.refs["suppliers"] = list
    row = {
        **products.form.blank(),
        "cCode": "P9",
        "cDescFR": "Boulon",
        "cStockUOM": "UN",
        "cStockType": "physical",
        "lStocked": True,
        "lines": [],
        "conversions": [],
        "variant_values": [],
        "dAvgCost": "",
        "dLastCost": "",
    }
    inventory["repos"]["products"].insert(row)
    _add(inventory, "IN", "100", "5", product="P9")
    products.update(["P9"], {"cCostMethod": "std", "dStdCost": "50"})
    products.update(["P9"], {"dStdCost": "40"})
    products.update(["P9"], {"cDescFR": "Boulon M8"})
    found = [(v["kind"], v["amount"], v["movement_no"]) for v in stock.variances.items]
    assert found == [("method_change", D("4500.00"), None), ("standard_change", D("-1000.00"), None)]
    assert _value(inventory) == D("4000.00") == _booked(inventory)


@pytest.mark.parametrize("seed", range(6))
@pytest.mark.parametrize("method", ["avg", "std"])
def test_the_movements_and_the_variances_always_add_up_to_the_stock_value(inventory, seed, method):
    """Random receipts, issues, gains, losses, transfers and invoice adjustments, negative stock included."""
    rnd = random.Random(seed)
    _negative_allowed(inventory)
    _set(inventory, cCostMethod=method, dStdCost="3.337" if method == "std" else "")
    stock = inventory["stock"]
    for _ in range(80):
        qty = str(D(rnd.randint(1, 90000)) / rnd.choice([1, 10, 1000]))
        cost = str(D(rnd.randint(0, 90000)) / 10000)
        kind = rnd.choice(["IN", "IN", "OUT", "OUT", "ADJ+", "ADJ-", "TRF", "VAL"])
        if kind == "VAL":
            on_hand = D(str(stock.product_totals("P1")[0]))
            value = D(rnd.randint(1, 500)) / 100 if on_hand > 0 and method == "avg" else D(0)
            stock.revalue("P1", value, stock.product("P1")["dAvgCost"], cost, "1", "W1")
        elif kind == "TRF":
            _add(inventory, "TRF", qty, cWhTo="W1", cLocTo="A-2")
        else:
            _add(inventory, kind[:3], ("-" if kind == "ADJ-" else "") + qty, cost if kind in ("IN", "ADJ+") else "")
        assert _booked(inventory) == _value(inventory)
    left = stock.product_totals("P1", "W1")[0]
    for loc in ("A-1", "A-2"):
        at = stock.quantity_at("W1", loc)
        if at:
            _add(inventory, "ADJ", str(-round(at, 4)), cLocation=loc)
    assert left is not None and _value(inventory) == 0 == _booked(inventory)


def test_a_production_report_reversed_at_standard_cost_takes_its_variance_back(inventory):
    _set(inventory, cCostMethod="std", dStdCost="5")
    _add(inventory, "IN", "10", "8", cDocType="PROD", cDocNo="MO-1")
    back = _add(inventory, "ADJ", "-10", "8", cDocType="PROD", cDocNo="MO-1")
    assert (back["dUnitCost"], back["dValue"]) == ("8.00", "-80.00")
    assert [v["amount"] for v in inventory["stock"].variances.items] == [D("-30.00"), D("30.00")]
    moves = sum(D(m["dValue"]) for m in inventory["stock"].ledger.all())
    assert (moves, _booked(inventory), _value(inventory)) == (0, 0, 0)
    # a loss that is not a report reversed, and a product at the average, go out at the cost of the stock
    _add(inventory, "IN", "10", "5")
    assert _add(inventory, "ADJ", "-1", "8")["dValue"] == "-5.00"
    _set(inventory, cCostMethod="avg")
    _add(inventory, "ADJ", "-1", "8", cDocType="PROD")
    assert _booked(inventory) == _value(inventory)


# ------------------------------------------------------------------ a negative cost (C7)


def test_no_caller_can_post_a_negative_cost(inventory):
    stock = inventory["stock"]
    _add(inventory, "IN", "10", "5")
    with pytest.raises(AppError) as e:
        _add(inventory, "IN", "10", "-50")
    assert (e.value.code, e.value.field, e.value.status) == ("negative", "dUnitCost", 422)
    m = stock.movement_from({"cType": "IN", "cProduct": "P1", "dQty": "1", **AT})
    prod = stock.check(m)
    m["dUnitCost"] = "-1"  # set after the check, as a document could
    with pytest.raises(AppError):
        stock.post(m, prod)
    assert _value(inventory) == D("50.00")
    stock.revalue("P1", D("-50.00"), "0.00", "-9.00", "7", "W1")  # a credit: never the cost of a later receipt
    p = stock.product("P1")
    assert (p["dAvgCost"], p["dLastCost"]) == ("0.00", "5.00")


def test_a_revaluation_answers_what_the_stock_absorbed(inventory):
    """The value of the movement returned; None: nothing. The caller books the rest."""
    stock = inventory["stock"]
    assert stock.revalue("P1", D("30"), "", "", "MO-1", "W1", doc_type="PROD") is None  # nothing on hand
    _add(inventory, "IN", "10", "5")
    m = stock.revalue("P1", D("30"), "", "", "MO-1", "W1", doc_type="PROD")
    assert (m["cType"], m["cDocType"], m["cDocNo"], m["dValue"], m["dAvgCostAfter"]) == (
        ("VAL", "PROD", "MO-1", "30.00", "8.00")
    )
    assert (stock.product("P1")["dLastCost"], _value(inventory)) == ("5.00", D("80.00"))
    m = stock.revalue("P1", D("-100"), "", "", "MO-1", "W1", doc_type="PROD")
    assert m["dValue"] == "-80.00" and _value(inventory) == 0 == _booked(inventory)  # never more than its value
    assert stock.revalue("P1", D("10"), "", "6", "7", "W1")["cDocType"] == "INV"
    _set(inventory, cCostMethod="std", dStdCost="5", dAvgCost="5.00")
    before = _booked(inventory)
    assert stock.revalue("P1", D("30"), "", "", "MO-1", "W1", doc_type="PROD") is None  # at standard cost
    assert _booked(inventory) == before and stock.product("P1")["dAvgCost"] == "5.00"


# ------------------------------------------------------------------ the expiry of a lot (M5, production M2)


def _expiries(inventory):
    return {k[2]: b["dExpiry"] for k, b in inventory["stock"].balances().items() if abs(b["qty"]) > 0}


def test_a_transfer_keeps_the_expiry_of_the_lot(inventory):
    _add(inventory, "IN", "10", "5", cLot="L1", dExpiry="2026-12-01")
    m = _add(inventory, "TRF", "4", cLot="l1", cWhTo="W1", cLocTo="A-2")
    assert m["dExpiry"] == "2026-12-01"
    _add(inventory, "TRF", "4", cLot="L1", cWhTo="W1", cLocTo="A-2", dExpiry="2030-01-01")
    assert _expiries(inventory) == {"A-1": "2026-12-01", "A-2": "2026-12-01"}


def test_a_transfer_of_stock_without_a_lot_keeps_its_expiry_too(inventory):
    _add(inventory, "IN", "10", "5", dExpiry="2026-12-01")
    m = _add(inventory, "TRF", "4", cWhTo="W1", cLocTo="A-2", dExpiry="2030-01-01")
    assert m["dExpiry"] == "2026-12-01"
    assert _expiries(inventory) == {"A-1": "2026-12-01", "A-2": "2026-12-01"}


def test_an_entry_never_makes_a_lot_in_stock_expire_later(inventory):
    _add(inventory, "IN", "50", "5", cLot="MO1", dExpiry="2026-12-30")
    later = _add(inventory, "IN", "50", "5", cLot="MO1", dExpiry="2027-01-06")
    assert later["dExpiry"] == "2026-12-30"
    assert [(w["code"], w["detail"]) for w in later["warnings"]] == [("lot_expiry_kept", "2026-12-30")]
    elsewhere = _add(inventory, "IN", "5", "5", cLot="MO1", cLocation="A-2")  # no date: the lot's
    assert elsewhere["dExpiry"] == "2026-12-30" and "warnings" not in elsewhere
    earlier = _add(inventory, "IN", "5", "5", cLot="MO1", cLocation="A-2", dExpiry="2026-12-20")
    assert [(w["code"], w["detail"]) for w in earlier["warnings"]] == [("lot_expiry_earlier", "2026-12-30")]
    assert _expiries(inventory) == {"A-1": "2026-12-20", "A-2": "2026-12-20"}


def test_a_lot_used_up_takes_the_date_of_its_new_entry_or_keeps_its_own(inventory):
    _add(inventory, "IN", "5", "5", cLot="L1", dExpiry="2026-12-01")
    _add(inventory, "OUT", "5", cLot="L1")
    assert _add(inventory, "ADJ", "1", cLot="L1", cLocation="A-2")["dExpiry"] == "2026-12-01"  # a return
    _add(inventory, "OUT", "1", cLot="L1", cLocation="A-2")
    assert _add(inventory, "IN", "5", "5", cLot="L1", dExpiry="2027-06-01")["dExpiry"] == "2027-06-01"


def test_the_expiry_asked_for_is_not_asked_again_for_a_known_lot(inventory):
    _set(inventory, lExpiryControl=True, lLotControl=True)
    with pytest.raises(AppError) as e:
        _add(inventory, "IN", "5", "5", cLot="L1")
    assert (e.value.code, e.value.field) == ("required", "dExpiry")
    _add(inventory, "IN", "5", "5", cLot="L1", dExpiry="2026-12-01")
    assert _add(inventory, "IN", "5", "5", cLot="L1")["dExpiry"] == "2026-12-01"


# ------------------------------------------------------------------ counts at their date (C4)


@pytest.fixture
def counts(inventory):
    return CountService(
        memory([], keys=("iNo",)), inventory["stock"], inventory["repos"]["warehouses"], Numbering(), lambda: "tester"
    )


def _count(counts, day, *lines):
    rows = [{"cProduct": "P1", "cLocation": "A-1", "cLot": "", "cSerial": "", "dQtyCounted": q} for q in lines]
    return counts.create({"cWarehouse": "W1", "dDate": day, "lines": rows})


def _on_hand(inventory):
    return inventory["stock"].product_totals("P1")[0]


def test_a_count_of_the_past_keeps_the_movements_made_since(inventory, counts):
    _add(inventory, "IN", "100", "5", dDate="2026-11-01")
    _add(inventory, "OUT", "30", dDate="2026-12-15")
    c = _count(counts, "2026-11-30", "100")
    assert c["lines"][0]["dQtyExpected"] == "100"
    assert counts.post(c["iNo"])["movements"] == [] and _on_hand(inventory) == 70
    done = counts.post(_count(counts, "2026-11-30", "95")["iNo"])
    assert (done["lines"][0]["dQtyExpected"], done["lines"][0]["dDiff"]) == ("100", "-5")
    assert _on_hand(inventory) == 65
    card = inventory["stock"].statement("P1", "W1", "A-1", date_to="2026-11-30")
    assert card["dQtyOnHand"] == "95"


def test_the_movements_of_the_day_of_the_count_are_in_the_book_quantity(inventory, counts):
    _add(inventory, "IN", "100", "5", dDate="2026-11-01")
    _add(inventory, "OUT", "10", dDate="2026-11-30")
    _add(inventory, "IN", "7", "5", dDate="2026-12-01")
    done = counts.post(_count(counts, "2026-11-30", "90")["iNo"])
    assert done["lines"][0]["dDiff"] == "0" and _on_hand(inventory) == 97


def test_a_count_before_a_later_count_of_the_same_line_is_refused(inventory, counts):
    _add(inventory, "IN", "100", "5", dDate="2026-11-01")
    counts.post(_count(counts, "2026-12-10", "80")["iNo"])
    with pytest.raises(AppError) as e:
        counts.post(_count(counts, "2026-11-30", "100")["iNo"])
    assert (e.value.code, e.value.field) == ("before_count", "dDate") and "2026-12-10" in e.value.detail
    other = counts.create(
        {"cWarehouse": "W1", "dDate": "2026-11-30", "lines": [{"cProduct": "P2", "cLocation": "A-2", "dQtyCounted": 3}]}
    )
    assert len(counts.post(other["iNo"])["movements"]) == 1  # another line: a cycle count of another aisle


def test_a_count_that_leaves_a_negative_stock_since_is_refused(inventory, counts):
    _add(inventory, "IN", "100", "5", dDate="2026-11-01")
    _add(inventory, "OUT", "80", dDate="2026-12-05")
    _add(inventory, "IN", "500", "5", dDate="2026-12-10")  # today there is enough, on 12-05 there was not
    c = _count(counts, "2026-11-30", "60")
    with pytest.raises(AppError) as e:
        counts.post(c["iNo"])
    assert (e.value.code, e.value.field) == ("insufficient_stock", "lines") and _on_hand(inventory) == 520
    _negative_allowed(inventory)
    counts.post(c["iNo"])
    assert _on_hand(inventory) == 480


def test_a_count_in_the_future_is_refused(inventory, counts):
    _add(inventory, "IN", "10", "5")
    with pytest.raises(AppError) as e:
        _count(counts, "2099-01-01", "10")
    assert (e.value.code, e.value.field) == ("future_date", "dDate")
    c = _count(counts, today(), "10")
    counts.repo.update({**c, "dDate": "2099-01-01"})  # a draft made before the rule
    with pytest.raises(AppError):
        counts.post(c["iNo"])


def test_the_sheet_shows_the_stock_of_its_date_and_follows_it(inventory, counts):
    _add(inventory, "IN", "100", "5", dDate="2026-11-01")
    _add(inventory, "OUT", "100", dDate="2026-12-15")
    c = counts.create({"cWarehouse": "W1", "dDate": "2026-11-30"})
    assert [(ln["cProduct"], ln["dQtyExpected"]) for ln in c["lines"]] == [("P1", "100")]
    moved = counts.update(c["iNo"], {"dDate": "2026-12-20", "lines": c["lines"]})
    assert moved["lines"][0]["dQtyExpected"] == "0"
    assert counts.update(c["iNo"], {"dDate": "2026-12-01"})["lines"][0]["dQtyExpected"] == "100"


def test_a_movement_of_the_day_entered_after_the_sheet_stops_the_count(inventory, counts):
    _add(inventory, "IN", "100", "5", dDate="2026-11-01")
    c = _count(counts, today(), "100")
    _add(inventory, "OUT", "30")
    with pytest.raises(AppError) as e:
        counts.post(c["iNo"])
    assert (e.value.code, e.value.field, e.value.status) == ("count_changed", "lines", 409)
    place = {"cProduct": "P1", "cLocation": "A-1", "cLot": "", "cSerial": ""}
    assert e.value.detail == [{"iLine": 1, **place, "dQtyExpected": "100", "dQtyNow": "70"}]
    assert _on_hand(inventory) == 70 and counts.get(c["iNo"])["cStatus"] == "Draft"
    # refreshed, and the counted quantity corrected
    assert counts.regenerate(c["iNo"])["lines"][0]["dQtyExpected"] == "70"
    lines = [{**counts.get(c["iNo"])["lines"][0], "dQtyCounted": "70"}]
    counts.update(c["iNo"], {"lines": lines})
    assert counts.post(c["iNo"])["movements"] == [] and _on_hand(inventory) == 70


def test_a_count_made_after_the_movements_is_confirmed(inventory, counts):
    _add(inventory, "IN", "100", "5", dDate="2026-11-01")
    c = _count(counts, today(), "100")
    _add(inventory, "OUT", "30")
    done = counts.post(c["iNo"], confirmed=True)
    assert done["lines"][0]["dDiff"] == "30" and _on_hand(inventory) == 100
    # a movement after the day of the count changes nothing to its sheet
    past = _count(counts, "2026-11-30", "100")
    _set(inventory, "P2")
    _add(inventory, "IN", "3", "5", product="P2")
    with pytest.raises(AppError) as e:
        counts.post(past["iNo"])
    assert e.value.code == "before_count"  # the later count of the line is said first: a confirmation cannot help


def test_a_refreshed_sheet_keeps_a_counted_line_that_has_no_more_stock(inventory, counts):
    _add(inventory, "IN", "10", "5")
    c = _count(counts, today(), "4")
    _add(inventory, "OUT", "10")
    lines = counts.regenerate(c["iNo"])["lines"]
    assert [(ln["cProduct"], ln["dQtyExpected"], ln["dQtyCounted"]) for ln in lines] == [("P1", "0", "4")]


def test_posting_a_count_reads_the_later_movements_once_and_of_its_products_only(inventory, counts):
    _add(inventory, "IN", "100", "5", dDate="2026-11-01")
    _add(inventory, "IN", "5", "5", product="P2", dDate="2026-12-05")
    c = _count(counts, "2026-11-30", "90")
    asked, read = [], inventory["stock"].ledger.changes_after
    inventory["stock"].ledger.changes_after = lambda *a: asked.append(a) or read(*a)
    counts.post(c["iNo"])
    assert asked == [("2026-11-30", ["P1"], "W1")]


def test_undoing_movements_gives_the_balances_before_them(inventory):
    _add(inventory, "IN", "10", "5", cLot="L1", dDate="2026-11-01")
    before = {k: b["qty"] for k, b in inventory["stock"].balances().items()}
    _add(inventory, "TRF", "4", cLot="L1", cWhTo="W1", cLocTo="A-2", dDate="2026-11-05")
    _add(inventory, "OUT", "3", cLot="L1", dDate="2026-11-06")
    at = inventory["stock"].balances_at("2026-11-04")
    assert {k: b["qty"] for k, b in at.items() if b["qty"]} == before
    assert replay([]) == {}
