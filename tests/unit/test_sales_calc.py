"""Unit tests of the sales calculator (decision 0041 §7.2, QA-06): per-line tax rounding half up to the currency's
decimals, discount before tax, Decimal money. No Flask, no database."""

from __future__ import annotations

from decimal import Decimal

from powererp.modules.sales import calc

GST = calc.TaxRate("TPS", Decimal("5"), "gst")
QST = calc.TaxRate("TVQ", Decimal("9.975"), "qst")
QC = {"QC": [GST, QST]}


def line(qty, price="100", discount="10", group="QC", decimals=2):
    return calc.CalcLine(qty, price, calc.line_amount(qty, price, discount, decimals), group)


def figures(totals: calc.Totals) -> tuple[str, ...]:
    return (
        calc.money_text(totals.sub_total),
        *(calc.money_text(t.tax) for t in totals.taxes),
        calc.money_text(totals.total),
    )


def test_the_fixture_of_the_client_12_x_100_less_10_percent():
    totals = calc.document_totals([line("12")], QC.__getitem__)
    assert figures(totals) == ("1080.00", "54.00", "107.73", "1241.73")
    assert [(t.group, t.code, t.base, t.tax) for t in totals.taxes] == [
        ("QC", "TPS", Decimal("1080.00"), Decimal("54.00")),
        ("QC", "TVQ", Decimal("1080.00"), Decimal("107.73")),
    ]
    assert calc.money_text(totals.discount_total) == "120.00"  # 1,200.00 before the discount


def test_deliveries_of_8_and_4_add_up_to_the_order():
    eight = calc.document_totals([line("8")], QC.__getitem__)
    four = calc.document_totals([line("4")], QC.__getitem__)
    assert figures(eight) == ("720.00", "36.00", "71.82", "827.82")
    assert figures(four) == ("360.00", "18.00", "35.91", "413.91")
    assert eight.total + four.total == Decimal("1241.73")


def test_credit_of_one_discounted_unit():
    credit = calc.document_totals([line("1")], QC.__getitem__)
    assert figures(credit) == ("90.00", "4.50", "8.98", "103.48")
    assert Decimal("1241.73") - credit.total == Decimal("1138.25")


def test_each_tax_of_each_line_is_rounded_then_summed():
    # two lines of 0.15: GST 0.0075 -> 0.01 and QST 0.0149625 -> 0.01 per line, 0.04 in all; rounded on the total
    # of the group (0.30, the rule before 0041) it would be 0.02 + 0.03 = 0.05
    two = calc.document_totals(
        [calc.CalcLine("1", "0.15", "0.15", "QC"), calc.CalcLine("1", "0.15", "0.15", "QC")], QC.__getitem__
    )
    assert [calc.money_text(t.tax) for t in two.taxes] == ["0.02", "0.02"]
    assert calc.money_text(two.tax_total) == "0.04"
    assert two.bases == {"QC": Decimal("0.30")}


def test_half_up_away_from_zero_and_the_discount_before_the_tax():
    assert calc.line_amount("1", "0.125", "0") == Decimal("0.13")
    assert calc.line_amount("-1", "0.125", "0") == Decimal("-0.13")
    assert calc.net_price("100", "10") == Decimal("90")
    assert calc.line_amount("3", "19.99", "15") == Decimal("50.97")  # 50.9745


def test_the_currency_decimals():
    yen = calc.document_totals([line("3", "333", "10", decimals=0)], QC.__getitem__, decimals=0)
    assert calc.money_text(yen.sub_total, 0) == "899"  # 899.1
    assert [calc.money_text(t.tax, 0) for t in yen.taxes] == ["45", "90"]  # 44.95, 89.67525
    assert calc.money_text(yen.total, 0) == "1034"


def test_a_compound_tax_is_on_the_amount_plus_the_taxes_before_it():
    rates = {"PQ": [GST, calc.TaxRate("TVQ", Decimal("7.5"), compound=True)]}
    totals = calc.document_totals([calc.CalcLine("1", "100", "100.00", "PQ")], rates.__getitem__)
    assert [(t.code, t.base, t.tax) for t in totals.taxes] == [
        ("TPS", Decimal("100.00"), Decimal("5.00")),
        ("TVQ", Decimal("105.00"), Decimal("7.88")),
    ]


def test_groups_lines_without_tax_and_the_order():
    rates = {"QC": [GST, QST], "ON": [calc.TaxRate("TVH", Decimal("13"))], "ZERO": []}
    asked: list[str] = []

    def rates_of(group: str):
        asked.append(group)
        return rates[group]

    totals = calc.document_totals(
        [
            calc.CalcLine("1", "10", "10.00", "QC"),
            calc.CalcLine("1", "5", "5.00", ""),
            calc.CalcLine("1", "20", "20.00", "ON"),
            calc.CalcLine("1", "2", "2.00", "QC"),
            calc.CalcLine("1", "7", "7.00", "ZERO"),
        ],
        rates_of,
    )
    assert sorted(asked) == ["ON", "QC", "ZERO"] and len(asked) == 3  # once per group
    assert [(t.group, t.code, calc.money_text(t.base), calc.money_text(t.tax)) for t in totals.taxes] == [
        ("ON", "TVH", "20.00", "2.60"),
        ("QC", "TPS", "12.00", "0.60"),
        ("QC", "TVQ", "12.00", "1.20"),  # 1.00 + 0.20 (0.995 and 0.1995 rounded per line)
    ]
    assert calc.money_text(totals.sub_total) == "44.00" and calc.money_text(totals.total) == "48.40"


def test_tax_rate_of_a_row_of_the_tax_calculator():
    r = calc.TaxRate.of({"cTaxCode": "TVQ", "dRate": Decimal("9.975"), "cKind": "qst", "lCompound": False})
    assert r == QST
