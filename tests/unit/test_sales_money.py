"""Unit tests of the money masters (currencies, payment terms; decision 0041 §7) and of the sales invoice service with
them: per-line taxes, the currency, the due date and the version. Memory repositories, no Flask, no database."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from powererp.core.errors import AppError
from powererp.modules.common.registry import ReferenceRegistry
from powererp.modules.sales.invoices import SalesInvoiceService
from powererp.modules.sales.money import CurrencyService, PaymentTermService, due_date
from powererp.modules.sales.repository import MemoryInvoiceRepository
from powererp.modules.taxes import TaxCalculator, TaxCodeService, TaxGroupService
from tests.unit.helpers import memory

TPS = {"cCode": "TPS", "cDescFR": "TPS", "lines": [{"dRate": "5"}]}
TVQ = {"cCode": "TVQ", "cDescFR": "TVQ", "lines": [{"dRate": "9.975"}]}
QC = {
    "cCode": "QC",
    "cDescFR": "Québec",
    "cTreatment": "taxable",
    "lines": [{"iSeq": 1, "cTaxCode": "TPS"}, {"iSeq": 2, "cTaxCode": "TVQ"}],
}


def error(fn, *args):
    with pytest.raises(AppError) as e:
        fn(*args)
    return e.value.code, e.value.field, e.value.status


# ---------------------------------------------------------------- the masters
def test_due_dates():
    assert due_date("2026-01-15", 30) == "2026-02-14"
    assert due_date("2026-01-15", 0) == "2026-01-15"
    assert due_date("2026-01-15", 30, "end_of_month") == "2026-03-02"  # 31 Jan + 30
    assert due_date("2028-02-10", 0, "end_of_month") == "2028-02-29"


def test_payment_terms_with_the_standard_ones_and_net_days():
    terms = PaymentTermService(memory([{"cCode": "N10", "cDescFR": "Net 10", "iDays": 10}]), ReferenceRegistry())
    assert terms.due_date("n10", "2026-03-01") == "2026-03-11"  # the company's row, ignoring case
    assert terms.due_date("N30", "2026-03-01") == "2026-03-31"  # a standard term the company has no row for
    assert terms.due_date("EOM30", "2026-03-10") == "2026-04-30"
    assert terms.due_date("net 45", "2026-03-01") == "2026-04-15"  # read as days
    assert terms.due_date("", "2026-03-01") == "2026-03-01"  # no term: due on the invoice date
    assert terms.due_date("CASH?", "2026-03-01") == "2026-03-01"


def test_currency_decimals_and_rules():
    refs = ReferenceRegistry()
    currencies = CurrencyService(memory([{"cCode": "JPY", "cDescFR": "Yen", "iDecimals": 0}]), refs)
    assert (currencies.decimals("jpy"), currencies.decimals("CAD"), currencies.decimals("XXX")) == (0, 2, 2)
    row = {"cCode": "usd", "cDescFR": "Dollar", "iDecimals": 2}
    currencies.validate(row, True)
    assert row["cCode"] == "USD"
    assert error(currencies.validate, {"cCode": "US", "cDescFR": "x"}, True)[:2] == ("invalid_value", "cCode")
    assert error(currencies.validate, {"cCode": "USD", "cDescFR": ""}, True)[:2] == ("required", "cDescFR")
    bad = {"cCode": "USD", "cDescFR": "x", "iDecimals": 5}
    assert error(currencies.validate, bad, True)[:2] == ("out_of_range", "iDecimals")
    refs.register("currency", lambda code: code.upper() == "JPY")
    assert error(currencies.before_delete, {"cCode": "JPY"}) == ("in_use", None, 409)


# ---------------------------------------------------------------- the invoices
class Sequences:
    def __init__(self) -> None:
        self.last: dict[str, int] = {}

    def next(self, kind, start=1, minimum=1):
        self.last[kind] = max(self.last.get(kind, start - 1) + 1, minimum)
        return self.last[kind]

    def prefix(self, branch_id=None):
        return ""


class Customers:
    rows = {
        "C1": {"cCode": "C1", "cName": "Client", "lActive": True, "cTaxGroup": "QC", "cTermCode": "N30"},
        "US1": {"cCode": "US1", "cName": "US client", "lActive": True, "cTaxGroup": "QC", "cCurrency": "usd"},
    }

    def find(self, code):
        return self.rows.get(code.upper())

    def ship_to(self, customer, code=""):
        return None

    def tax_group_for(self, customer, ship_to):
        return customer["cTaxGroup"]


class Pricing:
    def price(self, customer, product, qty, uom, on, currency=None):
        return {"cUOM": "UN", "dPrice": "100", "cPriceSource": "base", "dDiscountPct": "", "dMinPrice": ""}


@pytest.fixture
def service():
    refs = ReferenceRegistry()
    codes = TaxCodeService(memory([TPS, TVQ]), refs)
    groups = TaxGroupService(memory([QC]), codes, refs)
    product = {"cCode": "P1", "lSellable": True, "cStatus": "active", "lStocked": False, "cDescFR": "Produit"}
    s = SalesInvoiceService(
        MemoryInvoiceRepository([]),
        {
            "customers": Customers(),
            "products": SimpleNamespace(find=lambda code: product if code.upper() == "P1" else None),
            "warehouses": SimpleNamespace(find=lambda code: {"cCode": code.upper()}),
            "tax_groups": groups,
            "pricing": Pricing(),
            "tax_calculator": TaxCalculator(codes, groups),
            "invoice_start": lambda: 1,
            # a service product: nothing goes out of the stock
            "stock": SimpleNamespace(
                lock_products=lambda codes: None,
                balances=dict,
                ledger=SimpleNamespace(of_products=lambda products: []),
            ),
            "currency_decimals": CurrencyService(memory([]), refs).decimals,
            "company_currency": lambda: "cad",
            "payment_terms": PaymentTermService(memory([]), refs),
        },
        Sequences(),
        lambda: "tester",
        ReferenceRegistry(),
    )
    return s


def invoice(service, customer="C1", qty="12", **over):
    body = {"cCustomer": customer, "dDate": "2026-01-15", "cWarehouse": "W1", **over}
    body.setdefault("lines", [{"cProduct": "P1", "dQty": qty, "dDiscountPct": "10"}])
    return service.create(body)


def test_the_fixture_through_the_invoice_service(service):
    inv = invoice(service)
    assert (inv["dSubTotal"], inv["dTaxTotal"], inv["dTotal"], inv["dDiscountTotal"]) == (
        "1080.00",
        "161.73",
        "1241.73",
        "120.00",
    )
    assert [(t["cTaxCode"], t["dBase"], t["dTax"]) for t in inv["taxes"]] == [
        ("TPS", "1080.00", "54.00"),
        ("TVQ", "1080.00", "107.73"),
    ]
    assert (inv["cCurrency"], inv["iVersion"], inv["dDueDate"]) == ("CAD", 1, "")


def test_taxes_are_rounded_per_line(service):
    lines = [{"cProduct": "P1", "dQty": "1", "dPrice": "0.15", "dDiscountPct": "0"}] * 2
    inv = invoice(service, lines=lines)
    # per line: GST 0.0075 -> 0.01, QST 0.0149625 -> 0.01; on the total (0.30) it was 0.02 + 0.03
    assert [(t["dBase"], t["dTax"]) for t in inv["taxes"]] == [("0.30", "0.02"), ("0.30", "0.02")]
    assert (inv["dTaxTotal"], inv["dTotal"]) == ("0.04", "0.34")


def test_the_currency_of_the_customer_else_the_company(service):
    assert invoice(service, customer="US1")["cCurrency"] == "USD"
    inv = invoice(service)
    assert inv["cCurrency"] == "CAD"
    inv = service.update(inv["iNo"], {"cCustomer": "US1"})  # another customer: its currency
    assert inv["cCurrency"] == "USD"


def test_versions_and_the_stale_check(service):
    inv = invoice(service)
    no = inv["iNo"]
    inv = service.update(no, {"cNotes": "a", "iVersion": 1})
    assert inv["iVersion"] == 2
    assert service.update(no, {"cNotes": "b"})["iVersion"] == 3  # not sent: not checked
    assert error(service.update, no, {"cNotes": "c", "iVersion": 2}) == ("stale_version", "iVersion", 409)
    assert error(service.update, no, {"cNotes": "c"}, '"1"') == ("stale_version", "iVersion", 409)
    assert service.get(no)["cNotes"] == "b"
    assert error(service.delete, no, '"2"') == ("stale_version", "iVersion", 409)
    assert error(service.post, no, '"9"') == ("stale_version", "iVersion", 409)
    posted = service.post(no, '"3"')
    assert (posted["cStatus"], posted["iVersion"], posted["dDueDate"]) == ("posted", 4, "2026-02-14")  # N30


def test_a_credit_note_takes_its_invoice_currency_and_has_no_due_date(service):
    inv = service.post(invoice(service, customer="US1")["iNo"])
    assert (inv["cCurrency"], inv["dDueDate"]) == ("USD", "2026-01-15")  # no term: due on its date
    credit = service.create(
        {
            "cType": "credit",
            "cOrigInvoice": inv["cInvoiceNo"],
            "lines": [{"iOrigLine": 1, "cProduct": "P1", "dQty": "1"}],
        }
    )
    assert credit["cCurrency"] == "USD"
    assert (credit["dSubTotal"], credit["dTaxTotal"], credit["dTotal"]) == ("90.00", "13.48", "103.48")
    credit = service.post(credit["iNo"])
    assert credit["dDueDate"] == ""
