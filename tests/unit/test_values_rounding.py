"""Money rounding of powererp.core.values: Decimal, half away from zero (docs/decisions/0004)."""

from decimal import Decimal

import pytest

from powererp.core import values


@pytest.mark.parametrize(
    "raw, expected",
    [
        (0.125, "0.13"),
        (-0.125, "-0.13"),
        (2.345, "2.35"),
        (-2.345, "-2.35"),
        (2.675, "2.68"),  # 2.67499999... as a binary float
        (0.7 * 0.15, "0.11"),  # 0.10499999999999998: the binary error of a computed value is absorbed
        (-(0.7 * 0.15), "-0.11"),
        (1.005, "1.01"),
        (-0.001, "0.00"),  # never "-0.00"
        (0, "0.00"),
        (12, "12.00"),
        (Decimal("-1.235"), "-1.24"),
        ("-2.345", "-2.35"),
        ("1,5", "1.50"),  # comma as the decimal separator (Quebec / FR)
        ("", "0.00"),
        ("abc", "0.00"),
        (float("nan"), "0.00"),
        ("1000000000000000.125", "1000000000000000.13"),  # text keeps every digit (a float would not)
    ],
)
def test_amount_rounds_half_away_from_zero(raw, expected):
    assert values.amount(raw) == expected


@pytest.mark.parametrize(
    "raw, expected",
    [
        (1.23455, "1.2346"),
        (-1.23455, "-1.2346"),
        (2, "2.00"),
        (2.5, "2.50"),
        (0.00005, "0.0001"),
        (-0.00005, "-0.0001"),
        (0.00004, "0.00"),
        ("12,3456", "12.3456"),
    ],
)
def test_unit_cost(raw, expected):
    assert values.unit_cost(raw) == expected


@pytest.mark.parametrize(
    "raw, expected", [(12.0, "12"), (0.125, "0.125"), (0.12345, "0.1235"), (-0.12345, "-0.1235"), (-0.00001, "0")]
)
def test_quantity(raw, expected):
    assert values.quantity(raw) == expected


def test_money_and_qty_text_round_half_up():
    assert values.money("$0.125") == "0.13"
    assert values.money("-0,125 $") == "-0.13"
    assert values.qty_text("2.125") == "2.13"
    assert values.qty_text("2.999") == "3"


def test_round_half_up_gives_a_decimal():
    assert values.round_half_up("-0.125") == Decimal("-0.13")
    assert values.round_half_up(2.5, 0) == Decimal("3")
    assert values.round_half_up(-2.5, 0) == Decimal("-3")
    assert values.round_half_up(1.23456, 4) == Decimal("1.2346")


def test_to_decimal():
    assert values.to_decimal("1 234,50 $") == Decimal("1234.50")
    assert values.to_decimal(True) == 1
    assert values.to_decimal(None) == 0
    assert values.to_decimal(Decimal("Infinity")) == 0


@pytest.mark.parametrize("raw", [1e52, 1e300, Decimal("1E+70"), "9" * 59, -1e60])
def test_a_number_beyond_the_precision_is_invalid_value(raw):
    from powererp.core.errors import AppError

    with pytest.raises(AppError) as err:
        values.money(raw, "dPrice")
    assert (err.value.code, err.value.field) == ("invalid_value", "dPrice")
    with pytest.raises(AppError):
        values.amount(raw)


def test_large_numbers_within_the_precision_still_round():
    assert values.amount("9" * 50 + ".125") == "9" * 50 + ".13"
