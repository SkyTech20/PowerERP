"""Unit tests of the stock rules on memory repositories and a memory ledger (no Flask, no database)."""

import pytest

from powererp.core.errors import AppError
from powererp.modules.common.memory import MemoryRepository
from powererp.modules.inventory import build_services
from powererp.modules.inventory.costing import StandardCosting, costing_of


@pytest.fixture
def svc():
    from powererp.modules.inventory.ledger import MemoryLedger

    repos = {
        "warehouses": MemoryRepository([{"cCode": "W1", "lUseLocations": True, "lAllowNegative": False}]),
        "locations": MemoryRepository(
            [
                {"cWarehouse": "W1", "cCode": "A-1", "lActive": True, "lMixProducts": True},
                {"cWarehouse": "W1", "cCode": "B-1", "lActive": True, "lMixProducts": False},
                {"cWarehouse": "W1", "cCode": "X-1", "lActive": True, "lBlocked": True},
            ],
            keys=("cWarehouse", "cCode"),
        ),
        "products": MemoryRepository(
            [
                {
                    "cCode": "P1",
                    "lStocked": True,
                    "cCostMethod": "avg",
                    "dAvgCost": "",
                    "dLastCost": "",
                    "cStockUOM": "UN",
                    "lines": [],
                },
                {"cCode": "P2", "lStocked": True, "cCostMethod": "avg", "dAvgCost": "", "lines": []},
                {"cCode": "SVC", "lStocked": False},
            ]
        ),
        "stock_params": MemoryRepository([], keys=("cProduct", "cWarehouse")),
    }
    return build_services(repos, MemoryLedger(), {}, username=lambda: "tester")["stock"]


def move(svc, **kw):
    return svc.add({"cType": "IN", "cProduct": "P1", "dQty": "1", "cWarehouse": "W1", "cLocation": "A-1", **kw})


def test_moving_average_cost(svc):
    move(svc, dQty="10", dUnitCost="2")
    move(svc, dQty="10", dUnitCost="4")
    p1 = svc.products_repo.get("P1")
    assert (p1["dAvgCost"], p1["dLastCost"]) == ("3.00", "4.00")
    out = move(svc, cType="OUT", dQty="5")
    assert (out["dUnitCost"], out["dValue"], out["cUser"]) == ("3.00", "-15.00", "tester")
    assert svc.product_totals("P1") == (15.0, 0.0)


def test_no_negative_stock_and_reservations(svc):
    move(svc, dQty="3")
    with pytest.raises(AppError) as e:
        move(svc, cType="OUT", dQty="4")
    assert (e.value.code, e.value.detail) == ("insufficient_stock", "3")
    move(svc, cType="RSV", dQty="2")
    with pytest.raises(AppError):
        move(svc, cType="OUT", dQty="2")  # only 1 available
    with pytest.raises(AppError) as e:
        move(svc, cType="RSV", dQty="-3")
    assert e.value.code == "insufficient_reserved"


def test_location_rules(svc):
    with pytest.raises(AppError) as e:
        move(svc, cLocation="")
    assert (e.value.code, e.value.field) == ("required", "cLocation")
    with pytest.raises(AppError) as e:
        move(svc, cLocation="X-1")
    assert e.value.code == "blocked_location"
    move(svc, cLocation="B-1")
    with pytest.raises(AppError) as e:
        move(svc, cProduct="P2", cLocation="B-1")
    assert e.value.code == "location_mixed"
    with pytest.raises(AppError) as e:
        move(svc, cProduct="SVC")
    assert e.value.code == "not_stocked"


def test_one_lot_of_a_product_per_location(svc):
    move(svc, dQty="5", cLot="L1")
    move(svc, dQty="2", cLot="l1")  # the same lot (case does not matter)
    move(svc, cProduct="P2", cLot="K9")  # another product, with its own lot: fine
    for kw in ({"cLot": "L2"}, {"cType": "ADJ", "cLot": "L2"}, {"cType": "CNT", "cLot": ""}):
        with pytest.raises(AppError) as e:
            move(svc, **kw)
        assert (e.value.code, e.value.field, e.value.detail) == ("location_mixed_lots", "cLocation", "L1")
    move(svc, cLot="L2", cLocation="B-1")  # another location
    with pytest.raises(AppError) as e:
        move(svc, cType="TRF", cLot="L2", cLocation="B-1", cWhTo="W1", cLocTo="A-1")
    assert (e.value.code, e.value.field) == ("location_mixed_lots", "cLocTo")
    move(svc, cType="OUT", dQty="7", cLot="L1")  # A-1 has no more L1: L2 can come in
    move(svc, cType="TRF", cLot="L2", cLocation="B-1", cWhTo="W1", cLocTo="A-1")
    assert svc.quantity_at("W1", "A-1") == 2


def test_lots_at_a_place(svc):
    move(svc, dQty="5", cLot="L1", dExpiry="2027-05-01", cSerial="S1")
    move(svc, dQty="2", cLot="L2", cLocation="B-1")
    move(svc, dQty="1", cLot="L3", cLocation="A-1", cProduct="P2")  # another product
    rows = svc.lots_at("p1", "w1", status_label=lambda p, lot: "On hold" if lot == "L2" else "")
    assert [r["code"] for r in rows] == ["L1", "L2"]  # with an expiry first
    assert rows[0] == {
        "code": "L1",
        "label": "5 UN · 2027-05-01 · A-1",
        "dQty": "5",
        "dAvailable": "5",
        "dExpiry": "2027-05-01",
        "cSerial": "S1",
        "cLocation": "A-1",
    }
    assert rows[1]["label"] == "2 UN · B-1 · On hold"
    assert [r["label"] for r in svc.lots_at("P1", "W1", "a-1")] == ["5 UN · 2027-05-01"]  # no location named
    move(svc, cType="OUT", dQty="2", cLot="L2", cLocation="B-1")
    assert [r["code"] for r in svc.lots_at("P1", "W1")] == ["L1"]  # used up: not listed
    assert svc.lots_at("", "W1") == [] and svc.lots_at("P1", "") == []


def test_lots_at_show_the_available_quantity_and_the_earliest_expiry(svc):
    move(svc, dQty="5", cLot="L1", dExpiry="2027-05-01")
    move(svc, dQty="2", cLot="L1", cLocation="B-1", dExpiry="2027-03-01")  # the same lot elsewhere, older
    move(svc, cType="RSV", dQty="3", cLot="L1")
    (row,) = svc.lots_at("P1", "W1")
    assert (row["dQty"], row["dAvailable"], row["dExpiry"], row["cLocation"]) == ("7", "4", "2027-03-01", "")
    assert row["label"] == "4 UN · 2027-03-01 · A-1, B-1"  # what a save can still take out


def test_destination_check_follows_the_rules_of_a_save(svc):
    move(svc, dQty="5", cLot="L1")
    move(svc, cProduct="P2", cLocation="B-1")  # B-1 takes one product
    cases = [
        ("P1", "A-1", "L2", "location_mixed_lots", "L1"),
        ("P1", "B-1", "", "location_mixed", ""),
        ("P1", "X-1", "", "blocked_location", ""),
    ]
    for product, loc, lot, code, detail in cases:
        assert svc.destination_check(product, "W1", loc, lot) == {"ok": False, "error": code, "detail": detail}
        with pytest.raises(AppError) as e:
            move(svc, cProduct=product, cLocation=loc, cLot=lot)
        assert (e.value.code, e.value.detail or "") == (code, detail)
    assert svc.destination_check("P1", "W1", "a-1", "l1") == {"ok": True}
    assert svc.destination_check("P1", "W1", "NOPE")["error"] == "unknown_ref"
    assert svc.destination_check("P1", "W1", "") == {"ok": True}
    assert svc.destination_refusals("P1", "W1", "L2") == {
        "A-1": ("location_mixed_lots", "L1"),
        "B-1": ("location_mixed", ""),
        "X-1": ("blocked_location", ""),
    }


def test_transfer_moves_quantity_without_value(svc):
    move(svc, dQty="5", dUnitCost="1")
    t = move(svc, cType="TRF", dQty="2", cWhTo="W1", cLocTo="B-1")
    assert t["dValue"] == "0.00"
    assert svc.quantity_at("W1", "A-1") == 3 and svc.quantity_at("W1", "B-1") == 2


def test_costing_strategies():
    assert isinstance(costing_of({"cCostMethod": "std"}), StandardCosting)
    assert costing_of({"cCostMethod": "std", "dStdCost": "9", "dAvgCost": "3"}).unit_cost({"dStdCost": "9"}) == 9
    assert costing_of({"cCostMethod": "avg", "dAvgCost": "3"}).unit_cost({"dAvgCost": "3"}) == 3


def test_stock_card_of_a_line(svc):
    """The stock card: the movements of one product + warehouse + location + lot, with in, out and the balance."""
    svc.products_repo.get("P1")["lLotControl"] = True
    move(svc, dQty="10", dUnitCost="2", cLot="L1", dDate="2026-10-01", cDocType="REC", cDocNo="R1")
    move(svc, dQty="5", cProduct="P2", dDate="2026-10-02")  # another product in the same place: not on the card
    move(svc, cType="OUT", dQty="3", cLot="L1", dDate="2026-10-05", cDocType="SO", cDocNo="F-9", cReason="CUST")
    move(svc, cType="RSV", dQty="2", cLot="L1", dDate="2026-10-06")
    move(svc, cType="TRF", dQty="1", cLot="L1", cWhTo="W1", cLocTo="B-1", dDate="2026-10-07")
    move(svc, dQty="1", cLot="L1", dDate="2026-09-30")  # back-dated: first on the card
    svc.document_ids["SO"] = lambda: {"F-9": 42}

    card = svc.statement("p1", "w1", "a-1", "l1")
    assert card["cProduct"] == "P1" and card["cLocation"] == "A-1"
    got = [(m["dDate"], m["cType"], m["dQtyIn"], m["dQtyOut"], m["dQtyReserved"], m["dBalance"]) for m in card["items"]]
    assert got == [
        ("2026-09-30", "IN", "1", "", "", "1"),
        ("2026-10-01", "IN", "10", "", "", "11"),
        ("2026-10-05", "OUT", "", "3", "", "8"),
        ("2026-10-06", "RSV", "", "", "2", "8"),
        ("2026-10-07", "TRF", "", "1", "", "7"),
    ]
    assert (card["dClosing"], card["dQtyOnHand"], card["dQtyReserved"], card["dQtyAvailable"]) == ("7", "7", "2", "5")
    sale = card["items"][2]
    assert (sale["cDocNo"], sale["iDocId"], sale["cReason"]) == ("F-9", 42, "CUST")
    assert card["items"][1]["iDocId"] == ""  # no link known for a reception number: the screen opens it by number
    assert card["items"][4]["cTo"] == "W1 / B-1"

    # the place the transfer went to has its own card
    dest = svc.statement("P1", "W1", "B-1", "L1")
    assert [(m["cType"], m["dQtyIn"], m["dBalance"], m["cFrom"]) for m in dest["items"]] == [
        ("TRF", "1", "1", "W1 / A-1")
    ]

    # a period: the movements before it make the opening balance
    part = svc.statement("P1", "W1", "A-1", "L1", date_from="2026-10-02", date_to="2026-10-05")
    assert (part["dOpening"], [m["dBalance"] for m in part["items"]], part["dClosing"]) == ("11", ["8"], "8")
    empty = svc.statement("P1", "W1", "A-1", "L1", date_from="2026-12-01")
    assert (empty["items"], empty["dOpening"], empty["dClosing"]) == ([], "7", "7")
    assert card["cTypes"] == []

    with pytest.raises(AppError) as e:
        svc.statement("NOPE", "W1")
    assert e.value.status == 404


@pytest.fixture
def card_line(svc):
    """One stock line: in 10, out 3, adjustment +2, out 4, reservation 1, in 5 (after the period of the tests)."""
    move(svc, dQty="10", dDate="2026-10-01")
    move(svc, cType="OUT", dQty="3", dDate="2026-10-05")
    move(svc, cType="ADJ", dQty="2", dDate="2026-10-08")
    move(svc, cType="OUT", dQty="4", dDate="2026-10-12")
    move(svc, cType="RSV", dQty="1", dDate="2026-10-15")
    move(svc, dQty="5", dDate="2026-10-20")
    return svc


def rows(card):
    return [(m["dDate"], m["cType"], m["dBalance"]) for m in card["items"]]


def test_stock_card_type_filter_keeps_the_real_balance(card_line):
    full = card_line.statement("P1", "W1", "A-1")
    card = card_line.statement("P1", "W1", "A-1", types=["OUT"])
    assert rows(card) == [("2026-10-05", "OUT", "7"), ("2026-10-12", "OUT", "5")]
    assert card["cTypes"] == ["OUT"]
    for f in ("dOpening", "dOpeningReserved", "dClosing", "dQtyOnHand", "dQtyReserved", "dQtyAvailable"):
        assert card[f] == full[f], f
    assert (card["dClosing"], card["dQtyOnHand"], card["dQtyAvailable"]) == ("10", "10", "9")


def test_stock_card_closing_when_the_last_movement_is_hidden(card_line):
    card = card_line.statement("P1", "W1", "A-1", date_to="2026-10-14", types=["IN"])
    assert rows(card) == [("2026-10-01", "IN", "10")]
    assert card["dClosing"] == "5"  # after the hidden out of 2026-10-12, not the 10 of the last row shown
    none = card_line.statement("P1", "W1", "A-1", date_to="2026-10-14", types=["TRF"])
    assert (none["items"], none["dOpening"], none["dClosing"]) == ([], "0", "5")


def test_stock_card_type_filter_with_a_period(card_line):
    card = card_line.statement("P1", "W1", "A-1", date_from="2026-10-06", date_to="2026-10-16", types=["OUT"])
    assert rows(card) == [("2026-10-12", "OUT", "5")]
    assert (card["dOpening"], card["dOpeningReserved"], card["dClosing"]) == ("7", "0", "5")
    assert (card["dFrom"], card["dTo"], card["cTypes"]) == ("2026-10-06", "2026-10-16", ["OUT"])


def test_stock_card_several_types_normalized(card_line):
    card = card_line.statement("P1", "W1", "A-1", types=[" adj", "", "RSV "])
    assert card["cTypes"] == ["ADJ", "RSV"]
    assert rows(card) == [("2026-10-08", "ADJ", "9"), ("2026-10-15", "RSV", "5")]
    assert card["items"][1]["dQtyReserved"] == "1"


def test_stock_card_hidden_movement_on_the_period_bounds(card_line):
    # the out of 2026-10-12 is on the date_to day: in the period, so in the closing balance, even hidden
    card = card_line.statement("P1", "W1", "A-1", date_to="2026-10-12", types=["IN"])
    assert (rows(card), card["dClosing"]) == ([("2026-10-01", "IN", "10")], "5")
    # the out of 2026-10-05 is on the date_from day: in the period, so not in the opening
    card = card_line.statement("P1", "W1", "A-1", date_from="2026-10-05", date_to="2026-10-10", types=["ADJ"])
    assert rows(card) == [("2026-10-08", "ADJ", "9")]
    assert (card["dOpening"], card["dClosing"]) == ("10", "9")


def test_stock_card_type_with_from_after_to(card_line):
    card = card_line.statement("P1", "W1", "A-1", date_from="2026-10-13", date_to="2026-10-06", types=["OUT"])
    assert card["items"] == []
    assert card["dOpening"] == card["dClosing"] == "5"


def test_stock_card_duplicate_types(card_line):
    card = card_line.statement("P1", "W1", "A-1", types=["IN", "in", " IN"])
    assert card["cTypes"] == ["IN"]
    assert rows(card) == [("2026-10-01", "IN", "10"), ("2026-10-20", "IN", "10")]


def test_stock_card_invalid_type(card_line):
    with pytest.raises(AppError) as e:
        card_line.statement("P1", "W1", "A-1", types=["OUT", "XX"])
    assert (e.value.code, e.value.field, e.value.status) == ("invalid_choice", "type", 400)
