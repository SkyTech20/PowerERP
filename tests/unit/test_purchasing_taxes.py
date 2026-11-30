"""Unit tests of the TPS / TVQ of a purchase (purchasing/taxes.py, decision 0023): memory repositories, no Flask."""

from __future__ import annotations

from decimal import Decimal

import pytest

from powererp.modules.common.registry import ReferenceRegistry
from powererp.modules.purchasing import PurchaseOrderService, ReceptionService
from powererp.modules.purchasing.taxes import PurchaseTaxes, purchase_taxes, supplier_taxes
from powererp.modules.taxes import TaxCalculator, TaxCodeService, TaxGroupService
from tests.unit.helpers import memory


def _code(code, kind, rate):
    return {
        "cCode": code,
        "cDescFR": code,
        "cKind": kind,
        "lines": [{"dStartDate": "2013-01-01", "dEndDate": "", "dRate": rate}],
    }


def _group(code, treatment, *taxes):
    return {
        "cCode": code,
        "cDescFR": code,
        "cTreatment": treatment,
        "lines": [{"iSeq": i, "cTaxCode": t, "lCompound": False} for i, t in enumerate(taxes, 1)],
    }


REGISTERED = {"cCode": "SUP", "cName": "Supplier", "cNoTPS": "123 RT0001", "cNoTVQ": "123 TQ0001"}
TPS_ONLY = {"cCode": "GST", "cName": "GST only", "cNoTPS": "123 RT0001", "cNoTVQ": ""}
UNREGISTERED = {"cCode": "NONE", "cName": "Small", "cNoTPS": "", "cNoTVQ": " "}
SUPPLIERS = {s["cCode"]: s for s in (REGISTERED, TPS_ONLY, UNREGISTERED)}
PRODUCTS = {
    "FRAISE-IQF": {"cCode": "FRAISE-IQF", "cPurchaseTaxGroup": "ZERO"},
    "VIS": {"cCode": "VIS", "cPurchaseTaxGroup": "QC"},
    "LAMPE": {"cCode": "LAMPE", "cPurchaseTaxGroup": "ON"},
    "SANS": {"cCode": "SANS", "cPurchaseTaxGroup": ""},
    "OLD": {"cCode": "OLD", "cPurchaseTaxGroup": "GONE"},  # a group deleted since
    "LEGACY": {"cCode": "LEGACY", "cPurchaseTaxGroup": "NORATE"},  # a tax without a rate at the date
    "COMPO": {"cCode": "COMPO", "cPurchaseTaxGroup": "COMP"},  # TVQ on the amount + the TPS
}
READS: list[list[str]] = []  # the reads of the purchase tax groups (one per document)


def groups_of(codes):
    codes = list(codes)
    READS.append(codes)
    return {c.upper(): PRODUCTS[c.upper()]["cPurchaseTaxGroup"] for c in codes if c.upper() in PRODUCTS}


@pytest.fixture
def calculator():
    refs = ReferenceRegistry()
    codes = TaxCodeService(
        memory(
            [
                _code("TPS", "gst", "5"),
                _code("TVQ", "pst", "9.975"),
                _code("TVH", "hst", "13"),
                {
                    **_code("OLDTAX", "pst", "8"),
                    "lines": [{"dStartDate": "2000-01-01", "dEndDate": "2010-12-31", "dRate": "8"}],
                },
            ]
        ),
        refs,
    )
    compound = _group("COMP", "taxable", "TPS", "TVQ")
    compound["lines"][1]["lCompound"] = True
    groups = TaxGroupService(
        memory(
            [
                _group("QC", "taxable", "TPS", "TVQ"),
                _group("ZERO", "zero"),
                _group("ON", "taxable", "TVH"),
                _group("NORATE", "taxable", "TPS", "OLDTAX"),
                compound,
            ]
        ),
        codes,
        refs,
    )
    return TaxCalculator(codes, groups)


@pytest.fixture
def taxes(calculator):
    return PurchaseTaxes(
        lambda: calculator,
        lambda code: SUPPLIERS.get(code.upper()),
        groups_of,
    )


def test_a_zero_rated_product_alone_has_no_tax(taxes):
    """The bug: FRAISE-IQF (ZERO) was charged 84.00 TPS + 167.58 TVQ on 1,680.00."""
    assert taxes.of_lines("SUP", [("FRAISE-IQF", "1680.00")], 0, "2026-11-30") == (Decimal(0), Decimal(0))


def test_a_qc_product_pays_tps_and_tvq(taxes):
    assert taxes.of_lines("SUP", [("VIS", "100.00")], 0, "2026-11-30") == (Decimal("5.00"), Decimal("9.98"))


def test_mixed_lines_only_the_taxable_part_is_taxed(taxes):
    gst, pst = taxes.of_lines("SUP", [("FRAISE-IQF", "1680.00"), ("VIS", "100.00")], 0, "2026-11-30")
    assert (gst, pst) == (Decimal("5.00"), Decimal("9.98"))


def test_a_group_is_rounded_once_on_the_total_of_its_lines(taxes):
    # 3 x 0.05 -> 0.15: 0.01 of TPS and of TVQ (line by line it would be 0.00 each)
    assert taxes.of_lines("SUP", [("VIS", "0.05")] * 3, 0, "2026-11-30") == (Decimal("0.01"), Decimal("0.01"))


def test_the_freight_is_taxed_by_the_supplier_numbers(taxes):
    # ZERO line: no tax; freight 100: 5 % / 9.975 %
    assert taxes.of_lines("SUP", [("FRAISE-IQF", "1680.00")], "100", "2026-11-30") == (
        Decimal("5.00"),
        Decimal("9.98"),
    )
    assert taxes.of_lines("GST", [("FRAISE-IQF", "1680.00")], "100", "2026-11-30") == (Decimal("5.00"), Decimal(0))


def test_a_supplier_without_numbers_charges_nothing_even_for_a_taxable_group(taxes):
    assert taxes.of_lines("NONE", [("VIS", "100"), ("SANS", "50")], "20", "2026-11-30") == (Decimal(0), Decimal(0))
    # only a TPS number: the TPS of the group, no TVQ
    assert taxes.of_lines("GST", [("VIS", "100")], 0, "2026-11-30") == (Decimal("5.00"), Decimal(0))
    # an unknown supplier has no number
    assert taxes.of_lines("NOBODY", [("VIS", "100")], 0, "2026-11-30") == (Decimal(0), Decimal(0))


def test_a_line_without_a_product_or_a_group_follows_the_supplier(taxes):
    for code in ("", "UNKNOWN-PRODUCT", "SANS", "OLD"):
        assert taxes.of_lines("SUP", [(code, "100")], 0, "2026-11-30") == (Decimal("5.00"), Decimal("9.98")), code
    # those lines and the freight are one amount, rounded once: (0.05 + 0.05 + 0.05) x 9.975 % = 0.01
    assert taxes.of_lines("SUP", [("", "0.05"), ("SANS", "0.05")], "0.05", "2026-11-30") == (
        Decimal("0.01"),
        Decimal("0.01"),
    )


def test_the_products_are_read_once_for_all_the_lines(taxes):
    READS.clear()
    taxes.of_lines("SUP", [("VIS", "1"), ("FRAISE-IQF", "2"), ("", "3"), ("vis", "4")], 0, "2026-11-30")
    assert len(READS) == 1 and sorted(READS[0]) == ["FRAISE-IQF", "VIS", "vis"]


def test_a_tax_without_a_rate_is_not_charged_and_is_reported(taxes):
    warnings: list[str] = []
    assert taxes.of_lines("SUP", [("LEGACY", "100")], 0, "2026-11-30", warnings) == (Decimal("5.00"), Decimal(0))
    assert warnings == ["NORATE: OLDTAX 2026-11-30"]
    # no warnings list given: still lenient (the save)
    assert taxes.of_lines("SUP", [("LEGACY", "100")], 0, "2026-11-30") == (Decimal("5.00"), Decimal(0))


def test_compound_group_with_a_supplier_without_tps_number(taxes):
    """The TVQ of a compound group stays calculated on the amount + the TPS, even when that TPS is not charged."""
    assert taxes.of_lines("SUP", [("COMPO", "100")], 0, "2026-11-30") == (Decimal("5.00"), Decimal("10.47"))
    no_tps = {"cCode": "TVQONLY", "cNoTPS": "", "cNoTVQ": "1"}
    assert purchase_taxes(taxes.calculator(), no_tps, [("COMP", "100")]) == (Decimal(0), Decimal("10.47"))


def test_hst_is_the_tps(taxes):
    assert taxes.of_lines("SUP", [("LAMPE", "100")], 0, "2026-11-30") == (Decimal("13.00"), Decimal(0))
    assert taxes.of_lines("NONE", [("LAMPE", "100")], 0, "2026-11-30") == (Decimal(0), Decimal(0))


def test_without_a_calculator_every_line_follows_the_supplier():
    assert purchase_taxes(None, REGISTERED, [("QC", "100")], "0") == (Decimal("5.00"), Decimal("9.98"))
    assert supplier_taxes(None, "100") == (Decimal(0), Decimal(0))


def test_po_with_taxes_replaces_what_the_client_sent(taxes):
    pos = PurchaseOrderService(lambda code: "", None)
    pos.taxes = taxes
    payload = {
        "cSupplierCode": "SUP",
        "dCreationDate": "2026-11-30",
        "dFreight": "10",
        "dGST": "84.00",
        "dPST": "167.58",
        "lines": [
            {"cProductcode": "FRAISE-IQF", "dQuantity": "120", "dUnitCost": "14"},
            {"cProductcode": "VIS", "dQuantity": "2", "dUnitCost": "50"},
            {"cProductcode": "", "cProductDesc": "", "dQuantity": "1"},  # an empty line: not counted
        ],
    }
    out = pos.calc(payload)
    # VIS (QC) 100: 5.00 / 9.98; the freight 10 by the supplier's numbers: 0.50 / 1.00; FRAISE-IQF (ZERO): nothing
    assert (out["dGST"], out["dPST"]) == ("5.50", "10.98")
    assert (out["dSubTotal"], out["dTotalAmount"]) == ("1780.00", "1806.48")
    assert out["taxWarnings"] == [] and out["dOrderDate"] == "2026-11-30"  # the date edited is the order date
    assert out["lines"] == payload["lines"]  # the lines as sent, in the same order (the screen merges them)
    assert payload["dGST"] == "84.00"  # the payload itself is not changed


def test_po_without_the_service_keeps_the_taxes_given():
    pos = PurchaseOrderService(lambda code: "", None)
    assert pos.with_taxes({"dGST": "1.00", "dPST": "2.00"}) == {"dGST": "1.00", "dPST": "2.00"}


def test_reception_with_taxes_from_the_quantities_received(taxes):
    recs = ReceptionService(lambda code: "")
    recs.taxes = taxes
    out = recs.calc(
        {
            "CodeFournisseur": "SUP",
            "DateReception": "2026-11-30",
            "Transport": "0",
            "TPS": "9.99",
            "TVQ": "9.99",
            "lines": [
                {"CodeArticle": "FRAISE-IQF", "QuantiteCommandee": "200", "QuantiteRecue": "120", "PrixUnitaire": "14"},
                {"CodeArticle": "VIS", "QuantiteCommandee": "5", "QuantiteRecue": "2", "PrixUnitaire": "50"},
            ],
        }
    )
    assert (out["TPS"], out["TVQ"], out["SousTotal"], out["MontantTotal"]) == ("5.00", "9.98", "1780.00", "1794.98")
    # without a supplier on the payload: the one given (the reception's, or its PO's)
    one = {"lines": [{"CodeArticle": "VIS", "QuantiteRecue": "1", "PrixUnitaire": "100"}]}
    assert recs.with_taxes(one, "SUP")["TPS"] == "5.00"
