"""Unit tests of the inventory review fixes on memory repositories: manual movements (L18), a count below the
reservations (M8), costs written alone (H3), the standard cost of what goes out (L17), the ledger queries (M12)."""

import pytest

from powererp.core.errors import AppError
from tests.unit.helpers import Numbering, memory, receive


def test_a_manual_movement_is_man_and_a_reservation_needs_the_right(inventory):
    stock = inventory["stock"]
    receive(stock, "P1", "10")
    m = stock.add_manual({"cType": "OUT", "cProduct": "P1", "dQty": "1", "cWarehouse": "W1", "cLocation": "A-1"})
    assert m["cDocType"] == "MAN"
    rsv = {"cType": "RSV", "cProduct": "P1", "dQty": "1", "cWarehouse": "W1", "cLocation": "A-1"}
    with pytest.raises(AppError) as e:
        stock.add_manual(rsv)
    assert (e.value.code, e.value.field, e.value.status) == ("forbidden", "cType", 403)
    assert stock.add_manual(rsv, may_reserve=True)["cType"] == "RSV"


def test_a_manual_movement_is_not_dated_before_the_last_count(inventory):
    stock = inventory["stock"]
    receive(stock, "P1", "10")
    stock.counted_until = lambda wh: "2026-10-15" if wh.upper() == "W1" else ""
    body = {"cType": "OUT", "cProduct": "P1", "dQty": "1", "cWarehouse": "W1", "cLocation": "A-1"}
    with pytest.raises(AppError) as e:
        stock.add_manual({**body, "dDate": "2026-10-14"})
    assert (e.value.code, e.value.detail) == ("before_count", "2026-10-15")
    assert stock.add_manual({**body, "dDate": "2026-10-15"})["dDate"] == "2026-10-15"


def test_a_count_may_go_below_the_reservations_and_says_so(inventory):
    from powererp.modules.inventory.counts import CountService

    stock = inventory["stock"]
    receive(stock, "P1", "10")
    stock.add({"cType": "RSV", "cProduct": "P1", "dQty": "6", "cWarehouse": "W1", "cLocation": "A-1"})
    counts = CountService(memory([], keys=("iNo",)), stock, inventory["repos"]["warehouses"], Numbering(), lambda: "t")
    sheet = counts.create({"cWarehouse": "W1"})
    counts.update(sheet["iNo"], {"lines": [{**sheet["lines"][0], "dQtyCounted": "4"}]})
    posted = counts.post(sheet["iNo"])
    assert stock.product_totals("P1") == (4.0, 6.0)
    assert [(w["code"], w["detail"]) for w in posted["warnings"]] == [("reserved_above_stock", "6")]
    # an OUT still keeps the reservations
    with pytest.raises(AppError) as e:
        stock.add({"cType": "OUT", "cProduct": "P1", "dQty": "1", "cWarehouse": "W1", "cLocation": "A-1"})
    assert e.value.code == "insufficient_stock"


def test_a_receipt_writes_only_the_costs_and_a_product_edit_never_writes_them(inventory):
    stock, products = inventory["stock"], inventory["products"]
    stale = products.get("P1")
    products.validate = lambda row, is_new: None  # only what is written matters here
    receive(stock, "P1", "10", cost="3")
    products.update(["P1"], {**stale, "cDescFR": "Vis inox", "dAvgCost": "1", "dLastCost": "1"})
    now = inventory["repos"]["products"].get("P1")
    assert (now["cDescFR"], now["dAvgCost"], now["dLastCost"]) == ("Vis inox", "3.00", "3.00")


def test_what_goes_out_of_a_standard_cost_product_is_valued_at_its_standard_cost(inventory):
    repo = inventory["repos"]["products"]
    repo.update({**repo.get("P1"), "cCostMethod": "std", "dStdCost": "5"})
    receive(inventory["stock"], "P1", "10", cost="3")
    out = inventory["stock"].add(
        {"cType": "OUT", "cProduct": "P1", "dQty": "2", "cWarehouse": "W1", "cLocation": "A-1"}
    )
    assert (out["dUnitCost"], out["dValue"]) == ("5.00", "-10.00")


def test_the_ledger_answers_by_product_document_and_lot(inventory):
    stock = inventory["stock"]
    receive(stock, "P1", "10")
    stock.add(
        {"cType": "IN", "cProduct": "P2", "dQty": "1", "cWarehouse": "W1", "cLocation": "A-2", "cLot": "L1"}
        | {"cDocType": "REC", "cDocNo": "9"}
    )
    ledger = stock.ledger
    assert [m["cProduct"] for m in ledger.of_product("p2", lot="l1")] == ["P2"]
    assert [m["cProduct"] for m in stock.movements_of_document("REC", "9")] == ["P2"]
    assert [m["cLot"] for m in ledger.with_lots()] == ["L1"]
    assert stock.product_used("p1") and stock.location_used("w1", "a-2") and not stock.location_used("W1", "Z")
    assert stock.warehouse_used("W1") and not stock.product_used("SVC")


def test_only_a_transfer_checks_the_count_of_its_destination(inventory):
    stock = inventory["stock"]
    receive(stock, "P1", "10")
    stock.counted_until = lambda wh: "2026-10-15" if wh.upper() == "W2" else ""
    out = {"cType": "OUT", "cProduct": "P1", "dQty": "1", "cWarehouse": "W1", "cLocation": "A-1", "cWhTo": "W2"}
    assert stock.add_manual({**out, "dDate": "2026-10-01"})["cWhTo"] == ""  # not a transfer: W2 is not checked
