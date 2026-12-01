"""Unit tests of the supplier invoice rules of decision 0024 (purchasing/matching.py): no database, no Flask."""

from decimal import Decimal

from powererp.modules.purchasing import matching

REC = {
    "NoReception": "7",
    "NoBonCommande": "5",
    "Articles": [
        {
            "CodeArticle": "a",
            "Description": "A",
            "QuantiteRecue": "2",
            "PrixUnitaire": "10",
            "cGL": "5960",
            "cCC1": "100",
        },
        {"CodeArticle": "A", "Description": "A lot 2", "QuantiteRecue": "3", "PrixUnitaire": ""},
        {"CodeArticle": "B", "QuantiteRecue": "1", "PrixUnitaire": "4"},
        {"CodeArticle": "", "Description": "Freight", "QuantiteRecue": "1", "PrixUnitaire": "15"},
    ],
}
PO = {"ttPOdetail": [{"cProductcode": "A", "dUnitCost": "9.50"}, {"cProductcode": "B", "dUnitCost": "4"}]}


def test_received_and_open_quantities_by_product():
    assert matching.received(REC) == {"A": Decimal(5), "B": Decimal(1)}
    invoiced = {("7", "A"): Decimal(4), ("8", "A"): Decimal(9)}
    assert matching.open_quantities(REC, invoiced, "7") == {"A": Decimal(1), "B": Decimal(1)}


def test_a_reception_is_billed_once_every_product_is_invoiced():
    assert not matching.fully_invoiced(REC, {}, "7")
    assert not matching.fully_invoiced(REC, {("7", "A"): Decimal(5)}, "7")  # B still open
    assert matching.fully_invoiced(REC, {("7", "A"): Decimal(5), ("7", "B"): Decimal(2)}, "7")
    # no product line: billed as soon as an invoice names it
    assert matching.fully_invoiced({"Articles": []}, {("9", ""): Decimal(1)}, "9")
    assert not matching.fully_invoiced({"Articles": []}, {}, "9")


def test_billable_lines_take_what_is_invoiced_from_the_first_lines():
    lines = matching.billable_lines("7", REC, {("7", "A"): Decimal(3)}, matching.po_prices(PO))
    assert [(ln["cCodeProduit"], ln["dQuantite"], ln["dCoutUnitaire"]) for ln in lines] == [
        ("A", "2", "9.50"),  # the second line of A (no price on the reception: the PO's)
        ("B", "1", "4"),
    ]
    assert lines[0]["iNoReception"] == "7"
    first = matching.billable_lines("7", REC, {}, {})[0]
    assert (first["cGL"], first["cCC1"], first["dCoutUnitaire"]) == ("5960", "100", "10")


def test_match_quantity_price_and_lines_without_product():
    prices = matching.po_prices(PO)
    open_rec = {("7", "A"): Decimal(5), ("7", "B"): Decimal(1)}
    lines = [
        {"cCodeProduit": "A", "dQuantite": "4", "dCoutUnitaire": "9.60", "iNoReception": "7"},  # 1.05 %: ok
        {"cCodeProduit": "a", "dQuantite": "2", "dCoutUnitaire": "9.50", "iNoReception": "7"},  # only 1 left
        {"cCodeProduit": "B", "dQuantite": "1", "dCoutUnitaire": "5", "iNoReception": "7"},  # 25 %
        {"cCodeProduit": "LINE", "dMontant": "3"},
        {"cCodeProduit": "Z", "dQuantite": "1", "dCoutUnitaire": "1"},  # not on the PO, nothing received
    ]
    m = matching.match_lines(lines, prices, open_rec, {"A": Decimal(5)}, Decimal(2))
    assert m[0]["ok"] and not m[0]["blocking"]
    assert m[1]["blocking"] and m[1]["issues"] == [{"code": "qty", "dOpen": "1", "dQty": "2"}]
    assert m[2]["issues"] == [{"code": "price", "dPOPrice": "4", "dPct": "25.00"}]
    assert m[3] is None
    assert [i["code"] for i in m[4]["issues"]] == ["qty", "not_on_po"]
    s = matching.summary(m, Decimal(2))
    assert s == {"iChecked": 4, "iOk": 1, "iBlocking": 3, "dTolerance": "2"}
    assert matching.blocking_detail(m).startswith("line 2: qty 2 > 1; line 3: price / PO 4 (25.00 %)")


def test_a_free_line_on_a_po_price_of_zero_is_a_price_issue():
    m = matching.match_lines(
        [{"cCodeProduit": "A", "dQuantite": "1", "dCoutUnitaire": "1"}],
        {"A": Decimal(0)},
        {},
        {"A": Decimal(1)},
        Decimal(2),
    )
    assert m[0]["issues"] == [{"code": "price", "dPOPrice": "0", "dPct": ""}]


def test_the_reception_price_is_information_only():
    m = matching.match_lines(
        [{"cCodeProduit": "A", "dQuantite": "1", "dCoutUnitaire": "9.50", "iNoReception": "7"}],
        {"A": Decimal("9.50")},
        {("7", "A"): Decimal(1)},
        {},
        Decimal(2),
        {("7", "A"): Decimal(10)},
    )
    assert m[0]["issues"] == [{"code": "rec_price", "dRecPrice": "10"}] and not m[0]["blocking"]


def test_a_tax_follows_the_calculation_until_typed_by_hand():
    calc = Decimal("15.00")
    assert matching.follow_tax("0.00", "", calc) == "15.00"  # before any calculation: 0 or empty follows
    assert matching.follow_tax("", None, calc) == "15.00"
    assert matching.follow_tax("10.00", "10.00", calc) == "15.00"  # still the last calculated value
    assert matching.follow_tax("12.00", "10.00", calc) == "12.00"  # typed: kept
    assert matching.follow_tax("0", "10.00", calc) == "0.00"  # typed 0 after a calculation: kept
    assert matching.follow_tax("7.50", "", calc) == "7.50"  # an invoice saved with its taxes: kept
    assert matching.tax_gap("15.03", calc) and not matching.tax_gap("15.02", calc)


def test_a_saved_invoice_keeps_a_zero_tax_before_any_calculation():
    calc = Decimal("15.00")
    assert matching.follow_tax("0.00", "", calc, new=False) == "0.00"  # a 0 saved (paper, SkyAI): kept
    assert matching.follow_tax("", "", calc, new=False) == "15.00"  # cleared: follows
    assert matching.follow_tax("15.00", "15.00", calc, new=False) == "15.00"


def test_invoiced_grouped_by_reception_once():
    grouped = matching.by_reception({("7", "A"): Decimal(4), ("7", "B"): Decimal(1), ("8", "A"): Decimal(2)})
    assert grouped == {"7": {"A": Decimal(4), "B": Decimal(1)}, "8": {"A": Decimal(2)}}
    assert matching.left_of(REC, grouped["7"]) == {"A": Decimal(1), "B": Decimal(0)}
