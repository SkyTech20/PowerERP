"""Unit tests of the rules of decision 0047 (purchasing/matching.py, services.py): what the invoices bill of the
receptions, a product ordered at several prices, the unit cost of an invoice line. No database, no Flask."""

import time
from decimal import Decimal

import pytest

from powererp.core.errors import AppError
from powererp.modules.purchasing import compute_invoice, matching
from powererp.modules.purchasing import cost_adjustment as ca
from powererp.modules.purchasing.matching import Billed
from powererp.modules.purchasing.services import check_rec_prices, currency_code

D = Decimal


def _rec(*lines):
    return {"Articles": [{"CodeArticle": c, "QuantiteRecue": q, "PrixUnitaire": p} for c, q, p in lines]}


def _left(settled):
    return {k: int(v) for k, v in settled.left.items()}


def test_lines_without_a_reception_take_what_the_named_ones_leave():
    recs = [("1", "PO", _rec(("A", "6", "5"))), ("2", "PO", _rec(("A", "4", "5")))]
    s = matching.settle(recs, [Billed("A", D(5), D(5), po="PO"), Billed("A", D(4), D(5), reception="1", po="PO")])
    assert _left(s) == {("1", 0): 0, ("2", 0): 1}  # 4 named + 2 on the first, 3 on the second
    assert s.taken == {("1", "A"): D(6), ("2", "A"): D(3)}
    # a line naming the second one: its 4 are not named yet, and 1 is left on the PO
    assert s.open_for("2", "PO", "A") == 1 and s.open_for("1", "PO", "A") == 1


def test_the_lines_received_at_the_price_come_first():
    recs = [("1", "PO", _rec(("A", "10", "10"), ("A", "100", "8")))]
    assert _left(matching.settle(recs, [Billed("A", D(100), D(8), po="PO")])) == {("1", 0): 10, ("1", 1): 0}
    assert _left(matching.settle(recs, [Billed("A", D(100), None, po="PO")])) == {("1", 0): 0, ("1", 1): 10}


def test_a_credit_gives_its_quantity_back_and_the_excess_bills_nothing_more():
    recs = [("1", "PO", _rec(("A", "10", "5"))), ("2", "PO", _rec(("B", "1", "5")))]
    s = matching.settle(recs, [Billed("A", D(8), D(5), po="PO"), Billed("A", D(-3), D(5), po="PO")])
    assert _left(s) == {("1", 0): 5, ("2", 0): 1}
    s = matching.settle(recs, [Billed("A", D(50), D(5), reception="1"), Billed("", D(1), D(9), po="PO")])
    assert _left(s) == {("1", 0): 0, ("2", 0): 1}  # freight and the excess bill no B
    assert _left(matching.settle(recs, [Billed("A", D(5), D(5), po="OTHER")])) == {("1", 0): 10, ("2", 0): 1}


def test_a_reception_that_cannot_be_measured():
    recs = [("1", "PO", {"Articles": [{"Description": "Service"}]}), ("2", "PO", None)]
    assert matching.settle(recs, [Billed("", D(1), po="PO")]).taken == {("1", ""): 0}  # a free line of its PO
    assert matching.settle(recs, [Billed("A", D(1), po="PO")]).taken == {("2", ""): 0}  # goods of its PO
    assert matching.settle(recs, [Billed("A", D(1), reception="1")]).taken == {("1", "A"): 0}
    assert matching.settle(recs, []).taken == {}


def test_price_tiers_by_quantity():
    po = {
        "ttPOdetail": [
            {"cProductcode": "a", "dQuantity": "10", "dUnitCost": "10"},
            {"cProductcode": "A", "dQuantity": "100", "dUnitCost": "8"},
            {"cProductcode": "B", "dQuantity": "1", "dUnitCost": "3"},
        ]
    }
    tiers = matching.price_tiers(po, {})
    assert set(tiers) == {"A"}  # B has one price
    a = tiers["A"]
    assert a.bill(D(4), D(10), D(2)) == (D(10), True)
    assert a.bill(D(7), D(10), D(2)) == (D(8), False)  # 6 left at 10: the seventh was ordered at 8
    assert a.bill(D(1), D(9), D(2))[1] is False  # neither price
    # 5 received over the 110 ordered: at any of the prices
    a = matching.price_tiers(po, {"A": D(115)})["A"]
    assert a.bill(D(15), D(10), D(2)) == (D(10), True)
    assert a.bill(D(1), D(10), D(2))[1] is False


def test_the_price_billed_is_the_amount_when_the_unit_cost_is_rounded():
    assert matching.billed_price(D(100000), D("0.0123"), D("1234.00")) == D("0.01234")
    assert matching.billed_price(D(3), D("0.3333"), D("1.00")) == D("0.3333")  # the same to the cent
    assert matching.billed_price(D(2), D(10), D(0)) == D(10)  # no amount: the unit cost
    assert ca.line_price({"dQuantite": "100", "dCoutUnitaire": "12.35", "dMontant": "1234.56"}) == D("12.3456")


def test_compute_invoice_keeps_the_amount_of_an_unchanged_line_once():
    def lines(*rows):
        return [{"cCodeProduit": "A", "dQuantite": q, "dCoutUnitaire": u} for q, u in rows]

    first = compute_invoice({"lines": lines(("100000", "0.01234"))}, lambda c: "")
    assert (first["lines"][0]["dCoutUnitaire"], first["lines"][0]["dMontant"]) == ("0.0123", "1234.00")
    again = compute_invoice({"lines": lines(("100000", "0.0123"))}, lambda c: "", first["lines"])
    assert again["lines"][0]["dMontant"] == "1234.00"
    two = compute_invoice({"lines": lines(("100000", "0.0123"), ("100000", "0.0123"))}, lambda c: "", first["lines"])
    assert [ln["dMontant"] for ln in two["lines"]] == ["1234.00", "1230.00"]  # a second line typed is a new one


def test_reception_prices_and_currency_codes():
    check_rec_prices([{"CodeArticle": "A", "PrixUnitaire": "0"}, {"PrixUnitaire": "-1"}])  # an empty line is dropped
    with pytest.raises(AppError) as e:
        check_rec_prices([{"CodeArticle": "A", "PrixUnitaire": "1"}, {"CodeArticle": "B", "PrixUnitaire": "-0.01"}])
    assert (e.value.code, e.value.detail) == ("negative", "line 2: PrixUnitaire")
    assert (currency_code(" usd ", "f"), currency_code(None, "f")) == ("USD", "")
    with pytest.raises(AppError):
        currency_code("DOLLAR", "f")


def test_thousands_of_receptions_are_settled_quickly():
    """One index of the lines, not a search of every line per invoice line (4,000 receptions took 27 s)."""
    n = 4000
    recs = [(str(i), f"P{i}", _rec(("A", "10", "5"), ("B", "10", "5"))) for i in range(n)]
    billed = [Billed("A", D(4), D(5), reception=str(i), po=f"P{i}") for i in range(n)]
    billed += [Billed("B", D(3), D(5), po=f"P{i}") for i in range(n)]
    start = time.monotonic()
    s = matching.settle(recs, billed)
    assert time.monotonic() - start < 4
    assert set(s.left.values()) == {D(6), D(7)}
