"""Unit tests of the sales invoice service (credit notes, taxes, printed snapshot): memory repositories, no Flask,
no database (docs/decisions/0013, 0017)."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest

from powererp.core.errors import AppError
from powererp.modules.common.registry import ReferenceRegistry
from powererp.modules.sales.invoices import SalesInvoiceService
from powererp.modules.sales.repository import MemoryInvoiceRepository
from powererp.modules.taxes import TaxCalculator, TaxCodeService, TaxGroupService
from tests.unit.helpers import memory

TPS = {"cCode": "TPS", "cDescFR": "TPS", "cDescEN": "GST", "cRegistrationNo": "R1", "lines": [{"dRate": "5"}]}
QC = {"cCode": "QC", "cDescFR": "Québec", "cTreatment": "taxable", "lines": [{"iSeq": 1, "cTaxCode": "TPS"}]}
ORIG = {
    "iNo": 1,
    "cType": "invoice",
    "cStatus": "posted",
    "cInvoiceNo": "100",
    "cOrigInvoice": "",
    "cCustomer": "C1",
    "cCustomerName": "Client",
    "cShipTo": "",
    "cWarehouse": "W1",
    "cLang": "fr",
    "cTaxGroup": "QC",
    "cCustomerPO": "",
    "dDate": "2026-11-23",
    "lines": [
        {
            "cProduct": "P1",
            "cDescription": "Vis",
            "dQty": "3",
            "cUOM": "UN",
            "dPrice": "15.3333",
            "dDiscountPct": "0",
            "dNetPrice": "15.3333",
            "dAmount": "46.00",
            "cTaxGroup": "QC",
            "iOrigLine": 0,
            "lReturn": False,
        }
    ],
    "taxes": [{"cTaxGroup": "QC", "cTaxCode": "TPS", "cKind": "", "dRate": "5", "dBase": "46.00", "dTax": "2.30"}],
    "allocations": [],
}


class Sequences:
    """The numbering: the drafts go on after the invoice of ORIG."""

    def __init__(self) -> None:
        self.last = {"SALES_INVOICE_DRAFT": 1}

    def next(self, kind, start=1, minimum=1):
        self.last[kind] = max(self.last.get(kind, start - 1) + 1, minimum)
        return self.last[kind]

    def prefix(self, branch_id=None):
        return ""  # the branch has no doc_prefix


class Customers:
    def __init__(self) -> None:
        self.row = {"cCode": "C1", "cName": "Client", "cLegalName": "Client inc.", "cCity": "Laval", "addresses": []}

    def find(self, code):
        return self.row if code.upper() == "C1" else None

    def ship_to(self, customer, code=""):
        return None


@pytest.fixture
def service():
    refs = ReferenceRegistry()
    codes = TaxCodeService(memory([TPS]), refs)
    groups = TaxGroupService(memory([QC]), codes, refs)
    repo = MemoryInvoiceRepository([dict(ORIG)])
    company = {"cName": "Co", "cLegalName": "Co inc.", "cLogo": "data:...", "taxNumbers": []}
    s = SalesInvoiceService(
        repo,
        {
            "customers": Customers(),
            "products": SimpleNamespace(find=lambda code: {"cCode": "P1", "lStocked": False}),
            "tax_groups": groups,
            "tax_calculator": TaxCalculator(codes, groups),
            "company": lambda: dict(company),
            "tax_codes": codes.list,
            "invoice_start": lambda: 1,
        },
        Sequences(),
        lambda: "tester",
        ReferenceRegistry(),
    )
    return s


def credit(service, qty="1", **line):
    return service.create(
        {
            "cType": "credit",
            "cOrigInvoice": "100",
            "dDate": "2026-11-24",
            "lines": [{"iOrigLine": 1, "cProduct": "P1", "dQty": qty, **line}],
        }
    )


def post(service, inv, events=None):
    events = [] if events is None else events
    service.refs["stock"] = SimpleNamespace(lock_products=lambda codes: events.append(("products", list(codes))))
    return service.post(inv["iNo"])


def test_credit_rules(service):
    def code(**over):
        with pytest.raises(AppError) as e:
            credit(service, **over)
        return e.value.code, e.value.field

    assert code(dPrice="-1") == ("negative", "lines")
    assert code(dPrice="16") == ("above_invoice_price", "lines")
    assert code(qty="4") == ("over_credit", "lines")
    with pytest.raises(AppError) as e:
        service.create({"cType": "credit", "cOrigInvoice": "100", "dDate": "2026-11-01", "lines": []})
    assert (e.value.code, e.value.field) == ("before_invoice", "dDate")
    empty = service.create({"cType": "credit", "cOrigInvoice": "100", "lines": []})
    assert empty["dDate"] >= ORIG["dDate"]  # an empty date is never before the invoice


def test_the_last_credit_note_takes_what_is_left(service):
    amounts, taxes = [], []
    for _ in range(3):
        cn = post(service, credit(service))
        amounts.append(cn["lines"][0]["dAmount"])
        taxes.append(cn["taxes"][0]["dTax"])
    assert amounts == ["15.33", "15.33", "15.34"]
    assert taxes == ["0.77", "0.77", "0.76"]  # 2.30 in all, as on the invoice
    with pytest.raises(AppError) as e:
        credit(service)
    assert e.value.code == "over_credit"


def test_a_missing_tax_rate_is_an_error_and_a_warning_in_the_preview(service):
    service.refs["tax_groups"].find("QC")  # exists
    codes = service.refs["tax_calculator"].codes
    codes.repo.rows[0]["lines"] = [{"dRate": "5", "dStartDate": "2099-01-01", "dEndDate": ""}]
    with pytest.raises(AppError) as e:
        credit(service)
    assert (e.value.code, e.value.field) == ("no_tax_rate", "lines")
    preview = service.preview(
        {"cType": "credit", "cOrigInvoice": "100", "lines": [{"iOrigLine": 1, "cProduct": "P1", "dQty": "1"}]}
    )
    assert preview["taxes"] == [] and preview["warnings"] == ["QC: TPS 2026-11-23"]  # the invoice's date


def test_a_posted_invoice_prints_its_snapshot(service):
    cn = post(service, credit(service))
    snap = cn["snapshot"]
    assert snap["customer"]["cLegalName"] == "Client inc." and "cLogo" not in snap["company"]
    assert snap["taxCodes"] == {"TPS": {"cCode": "TPS", "cDescFR": "TPS", "cDescEN": "GST", "cRegistrationNo": "R1"}}
    service.refs["customers"].row["cLegalName"] = "Renamed"
    company, customer, _ship, codes = service.print_sources(service.get(cn["iNo"]))
    assert customer["cLegalName"] == "Client inc." and company["cName"] == "Co" and "TPS" in codes
    draft = credit(service)
    assert service.print_sources(draft)[1]["cLegalName"] == "Renamed"  # a draft: today's data


def test_posting_locks_the_document_then_the_invoice_credited_then_the_products(service):
    """Decision 0018: the draft, the invoice it credits, then stock.lock_products(sorted codes), before the stock is
    read; the same order as receptions, counts and the shop floor (no deadlock)."""
    events: list = []
    repo = service.repo
    get_for_update, posted_invoice = repo.get_for_update, repo.posted_invoice

    def lock_draft(*values, **kw):
        events.append(("draft", values[0]))
        return get_for_update(*values, **kw)

    def lock_orig(number, lock=False):
        events.append(("invoice", number, lock))
        return posted_invoice(number, lock=lock)

    repo.get_for_update, repo.posted_invoice = lock_draft, lock_orig
    cn = credit(service, cProduct="p1")
    events.clear()
    post(service, cn, events)
    assert events[:3] == [("draft", cn["iNo"]), ("invoice", "100", True), ("products", ["P1"])]


def test_the_monthly_sales_cover_six_months_across_the_year(service, monkeypatch):
    """docs/decisions/0046 D3: every month is there, an amount without a currency goes with the company's."""
    asked = []

    def by_month(start, end, scope):
        asked.append((start, end, scope))
        return [
            {"month": "2026-12", "currency": "", "amount": "1.005"},
            {"month": "2026-12", "currency": "CAD", "amount": "2"},
            {"month": "2027-01", "currency": "USD", "amount": "-4"},
        ]

    monkeypatch.setattr(service.repo, "sales_by_month", by_month, raising=False)
    monkeypatch.setattr(service.refs["customers"], "scope", lambda: "the scope", raising=False)
    monkeypatch.setattr("powererp.core.clock.today", lambda: date(2027, 1, 31))
    months = service.monthly_sales()["months"]
    assert asked == [(date(2026, 8, 1), date(2027, 2, 1), "the scope")]
    assert [m["cMonth"] for m in months] == ["2026-08", "2026-09", "2026-10", "2026-11", "2026-12", "2027-01"]
    assert [m["totals"] for m in months[3:]] == [
        [],
        [{"cCurrency": "CAD", "dAmount": "3.01"}],
        [{"cCurrency": "USD", "dAmount": "-4.00"}],
    ]
