"""The PDF of the sales documents (decision 0041 §4.6): the renderer interface, the shared print templates (quote,
invoice, credit note, statement) in FR / EN, and the sales invoice printed as a PDF.

The tests use the fake renderer (ERP_PDF=fake). The real one (WeasyPrint) renders only where it and Pango are
installed (the Docker image, the CI job that installs Pango): skipped elsewhere, unless ERP_PDF_REQUIRE_REAL=1 (CI),
which makes a missing WeasyPrint a failure instead of a skip.
"""

import copy
import io
import os
import re
import sys

import pytest

from powererp.core import pdf
from powererp.core.errors import AppError

# The client's money fixture: net 1,080.00, GST 5 % 54.00, QST 9.975 % 107.73, total 1,241.73
QUOTE_FR = {
    "company": {
        "name": "Érablière Laurier inc.",
        "address": ["123, rue Principale", "Québec QC G1R 2B5"],
        "phone": "418 555-0100",
        "email": "ventes@laurier.example",
        "website": "laurier.example",
        "taxNumbers": [{"code": "GST", "number": "123456789 RT0001"}, {"code": "QST", "number": "1234567890 TQ0001"}],
        "logoUrl": "",
    },
    "doc": {
        "kind": "quote",
        "number": "Q-000123-R2",
        "revision": 2,
        "date": "2026-12-23",
        "validUntil": "2027-01-22",
        "reference": "Projet cabane",
        "lang": "fr",
        "currency": "CAD",
        "draft": False,
    },
    "customer": {
        "code": "HOTEL-LAURIER",
        "name": "Hôtel Laurier",
        "billTo": ["1, boul. Laurier", "Québec QC G1V 4M6"],
        "shipTo": ["Quai 3", "Québec QC G1K 1A1"],
        "contactName": "Hélène Côté",
    },
    "salesperson": "Marie Tremblay",
    "lines": [
        {"seq": 1, "type": "section", "description": "Équipement"},
        {
            "seq": 2,
            "type": "product",
            "product": "TUBE-T8",
            "description": "Tube DEL T8",
            "qty": "100",
            "uom": "UN",
            "price": "10,00",
            "discountPct": "",
            "netPrice": "10,00",
            "amount": "1 000,00 $",
            "taxes": [
                {"code": "GST", "rate": "5", "tax": "50,00 $"},
                {"code": "QST", "rate": "9,975", "tax": "99,75 $"},
            ],
        },
        {
            "seq": 3,
            "type": "service",
            "product": "INSTALL",
            "description": "Installation",
            "qty": "1",
            "uom": "H",
            "price": "80,00",
            "discountPct": "",
            "netPrice": "80,00",
            "amount": "80,00 $",
            "taxes": [{"code": "GST", "rate": "5", "tax": "4,00 $"}, {"code": "QST", "rate": "9,975", "tax": "7,98 $"}],
        },
        {"seq": 4, "type": "note", "description": "Livraison le matin seulement."},
    ],
    "totals": {
        "subTotal": "1 080,00 $",
        "discountTotal": "",
        "taxes": [
            {"code": "GST", "label": "TPS", "base": "1 080,00 $", "tax": "54,00 $"},
            {"code": "QST", "label": "TVQ", "base": "1 080,00 $", "tax": "107,73 $"},
        ],
        "taxTotal": "161,73 $",
        "total": "1 241,73 $",
    },
    "terms": {
        "paymentTerm": "Net 30 jours",
        "deliveryTerms": "FAB Québec",
        "termsText": "Prix valides 30 jours.",
        "customerNotes": "Merci de votre confiance.",
    },
    "acceptance": {"url": "https://erp.example/q/abc123"},
}


def quote_en():
    ctx = copy.deepcopy(QUOTE_FR)
    ctx["doc"]["lang"] = "en"
    ctx["lines"][1]["amount"] = "$1,000.00"
    ctx["lines"][2]["amount"] = "$80.00"
    ctx["totals"] = {
        "subTotal": "$1,080.00",
        "discountTotal": "",
        "taxes": [
            {"code": "GST", "label": "GST", "base": "$1,080.00", "tax": "$54.00"},
            {"code": "QST", "label": "QST", "base": "$1,080.00", "tax": "$107.73"},
        ],
        "taxTotal": "$161.73",
        "total": "$1,241.73",
    }
    return ctx


@pytest.fixture
def fake(monkeypatch):
    monkeypatch.setenv("ERP_PDF", "fake")
    renderer = pdf.get_renderer()
    renderer.calls.clear()
    return renderer


def html_of(body: bytes) -> str:
    assert body.startswith(pdf.FAKE_HEADER)
    return body[len(pdf.FAKE_HEADER) :].decode("utf-8")


# ---------------------------------------------------------------- the renderer interface
def test_the_renderer_is_chosen_by_erp_pdf(monkeypatch):
    monkeypatch.delenv("ERP_PDF", raising=False)
    assert isinstance(pdf.get_renderer(), pdf.WeasyPrintRenderer)  # the default
    monkeypatch.setenv("ERP_PDF", "fake")
    assert isinstance(pdf.get_renderer(), pdf.FakeRenderer) and pdf.get_renderer() is pdf.get_renderer()
    monkeypatch.setenv("ERP_PDF", "chromium")
    with pytest.raises(ValueError):
        pdf.get_renderer()


def test_the_fake_renderer_renders_the_template_and_keeps_the_call(fake):
    body = fake.render("quote", QUOTE_FR, "fr")
    assert body.startswith(b"%PDF")
    html = html_of(body)
    assert '<html lang="fr">' in html and "Soumission" in html and "Q-000123-R2" in html
    assert "23 décembre 2026" in html and "22 janvier 2027" in html  # dates written in the language
    assert "1 241,73 $" in html and "1 080,00 $" in html and "54,00 $" in html and "107,73 $" in html
    assert "TPS (GST)" in html and "TVQ (QST)" in html and "Total des taxes" in html
    assert "123456789 RT0001" in html and "1234567890 TQ0001" in html
    assert "https://erp.example/q/abc123" in html and "Pour accepter cette soumission en ligne" in html
    assert 'counter(page) " / " counter(pages)' in html and "size: letter" in html
    assert "Équipement" in html and "Livraison le matin seulement." in html  # a section and a note
    assert "BROUILLON" not in html
    assert fake.calls[-1][0] == "quote" and fake.calls[-1][2] == "fr"


def test_unknown_template_and_language(fake):
    with pytest.raises(ValueError):
        fake.render("order", QUOTE_FR, "fr")
    assert '<html lang="fr">' in html_of(fake.render("quote.html", QUOTE_FR, "de"))  # unknown language: French


def test_french_and_english(fake):
    fr = html_of(fake.render("quote", QUOTE_FR, "fr"))
    en = html_of(fake.render("quote", quote_en(), "en"))
    assert '<html lang="en">' in en and "Quote no." in en and "Subtotal" in en and "Valid until" in en
    assert "December 23, 2026" in en and "$1,241.73" in en and "To accept this quote online:" in en
    assert "Sous-total" not in en and "Subtotal" not in fr
    assert "Conditions de paiement\u00a0:" in fr and "Payment terms:" in en


def test_a_draft_has_the_watermark_in_its_language(fake):
    ctx = copy.deepcopy(QUOTE_FR)
    ctx["doc"]["draft"] = True
    assert 'class="watermark">BROUILLON' in html_of(fake.render("quote", ctx, "fr"))
    en = quote_en()
    en["doc"]["draft"] = True
    assert 'class="watermark">DRAFT' in html_of(fake.render("quote", en, "en"))


def test_the_customer_text_stays_text(fake):
    ctx = copy.deepcopy(QUOTE_FR)
    ctx["customer"]["name"] = "<script>alert(1)</script>"
    ctx["lines"][1]["description"] = '<img src="https://evil.example/x.png">'
    ctx["terms"]["customerNotes"] = "</style><b>bold</b>"
    html = html_of(fake.render("quote", ctx, "fr"))
    assert "<script>" not in html and "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert '<img src="https://evil' not in html and "&lt;img" in html
    assert "<b>bold</b>" not in html


def test_lines_with_other_taxes_show_their_codes_and_the_discount_column(fake):
    ctx = copy.deepcopy(QUOTE_FR)
    html = html_of(fake.render("quote", ctx, "fr"))
    assert "Esc. %" not in html and "Taxes\u00a0: GST" not in html  # every line alike, no discount
    ctx["lines"][2]["taxes"] = [{"code": "GST", "rate": "5", "tax": "4,00 $"}]
    ctx["lines"][2]["discountPct"] = "10"
    html = html_of(fake.render("quote", ctx, "fr"))
    assert "Esc. %" in html and "Taxes\u00a0: GST, QST" in html and "Taxes\u00a0: GST</div>" in html


def test_the_invoice_credit_and_statement_templates(fake):
    inv = copy.deepcopy(QUOTE_FR)
    inv["doc"] = {**inv["doc"], "kind": "invoice", "number": "1042", "dueDate": "2027-01-22", "draft": False}
    inv["totals"] = {**inv["totals"], "amountPaid": "241,73 $", "balance": "1 000,00 $"}
    inv["acceptance"] = {"url": None}
    html = html_of(fake.render("invoice", inv, "fr"))
    assert "Facture" in html and "No de facture" in html and "Échéance" in html and "22 janvier 2027" in html
    assert "Montant payé" in html and "Solde dû" in html and "1 000,00 $" in html
    assert "Pour accepter" not in html

    credit = copy.deepcopy(inv)
    credit["doc"].update(kind="credit", number="NC-7", origInvoice="1042")
    html = html_of(fake.render("credit", credit, "en"))
    assert "Credit note no." in html and "Invoice credited" in html and "1042" in html

    statement = {
        "company": QUOTE_FR["company"],
        "doc": {"kind": "statement", "date": "2026-12-31", "lang": "fr", "currency": "CAD"},
        "customer": QUOTE_FR["customer"],
        "entries": [
            {
                "date": "2026-11-01",
                "type": "invoice",
                "number": "1042",
                "dueDate": "2026-12-01",
                "amount": "1 241,73 $",
                "balance": "1 241,73 $",
            },
            {"date": "2026-11-15", "type": "payment", "number": "P-9", "amount": "-241,73 $", "balance": "-241,73 $"},
        ],
        "aging": [
            {"key": "current", "amount": "0,00 $"},
            {"key": "1_30", "amount": "1 000,00 $"},
            {"key": "31_60", "amount": "0,00 $"},
            {"key": "61_90", "amount": "0,00 $"},
            {"key": "over_90", "amount": "0,00 $"},
        ],
        "totals": {"total": "1 000,00 $"},
    }
    html = html_of(fake.render("statement", statement, "fr"))
    assert "Relevé de compte" in html and "31 décembre 2026" in html and "Paiement" in html
    assert "1 à 30 jours" in html and "Plus de 90 jours" in html and "Solde dû" in html
    assert "Sous-total" not in html
    statement["entries"] = []
    assert "Aucun document ouvert." in html_of(fake.render("statement", statement, "fr"))


def test_a4_or_letter(fake, monkeypatch):
    assert "size: letter" in html_of(fake.render("quote", QUOTE_FR, "fr"))
    assert "size: A4" in html_of(fake.render("quote", {**QUOTE_FR, "paper": "a4"}, "fr"))
    monkeypatch.setenv("ERP_PDF_PAPER", "A4")
    assert "size: A4" in html_of(fake.render("quote", QUOTE_FR, "fr"))
    assert "size: letter" in html_of(fake.render("quote", {**QUOTE_FR, "paper": "Letter"}, "fr"))
    monkeypatch.setenv("ERP_PDF_PAPER", "legal; } body { color: red")  # not a size: letter
    assert "size: letter;" in html_of(fake.render("quote", QUOTE_FR, "fr"))


def test_formats():
    assert pdf.format_money("1241.73", "fr") == "1 241,73 $" and pdf.format_money("1241.73", "en") == "$1,241.73"
    assert pdf.format_money("107.725", "fr") == "107,73 $"  # half up
    assert pdf.format_money(-3, "en") == "-$3.00" and pdf.format_money(-3, "fr") == "-3,00 $"
    assert pdf.format_money("10", "fr", "USD") == "10,00 $ US" and pdf.format_money("10", "en", "USD") == "US$10.00"
    assert pdf.format_money("10", "en", "EUR") == "€10.00" and pdf.format_money("10", "en", "CHF") == "CHF 10.00"
    assert pdf.format_number("9.975", "fr") == "9,975" and pdf.format_number("1000", "en") == "1,000"
    assert pdf.format_number("2.5", "fr", 2) == "2,50"
    assert pdf.format_date("2026-12-01", "fr") == "1er décembre 2026"
    assert pdf.format_date("2026-12-23T10:00:00", "en") == "December 23, 2026"
    assert pdf.format_date("not a date", "fr") == "not a date" and pdf.format_date(None, "fr") == ""
    assert pdf.language("EN") == "en" and pdf.language("") == "fr" and pdf.language("es") == "fr"
    assert pdf.file_name("credit", "NC 7/é") == "credit-NC-7"  # ASCII only (a header value)
    company = pdf.company_identity(
        {
            "cName": "Laurier",
            "cLegalName": "Laurier inc.",
            "cAddress1": "1 rue A",
            "cCity": "Québec",
            "cProvince": "QC",
            "cZipCode": "G1R 2B5",
            "cCountry": "CA",
            "cNEQ": "1170000001",
        },
        [{"cTaxCode": "GST", "cRegistrationNo": "123"}],
        "data:image/png;base64,AA==",
    )
    assert company["name"] == "Laurier inc." and company["address"] == ["1 rue A", "Québec QC G1R 2B5"]
    assert company["taxNumbers"] == [{"code": "GST", "number": "123"}] and company["neq"] == "1170000001"


def test_without_weasyprint_the_answer_is_503(monkeypatch):
    monkeypatch.setitem(sys.modules, "weasyprint", None)  # import weasyprint -> ImportError
    with pytest.raises(AppError) as err:
        pdf.WeasyPrintRenderer().render("quote", QUOTE_FR, "fr")
    assert err.value.status == 503 and err.value.to_dict() == {"error": "pdf_unavailable"}
    assert not pdf.weasyprint_available()


# ---------------------------------------------------------------- the real renderer (WeasyPrint + Pango)
LOGO = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="


def _real_or_skip():
    if pdf.weasyprint_available():
        return
    if os.environ.get("ERP_PDF_REQUIRE_REAL") == "1":
        pytest.fail("ERP_PDF_REQUIRE_REAL=1 but WeasyPrint or Pango cannot be loaded")
    pytest.skip("WeasyPrint / Pango not installed here (the Docker image and the CI job have them)")


def test_a_real_pdf_in_french():
    _real_or_skip()
    ctx = copy.deepcopy(QUOTE_FR)
    ctx["company"]["logoUrl"] = LOGO
    ctx["customer"]["name"] = "<script>alert(1)</script>"
    ctx["lines"][1]["description"] = '<img src="https://evil.example/x.png">'  # escaped, never fetched
    filler = copy.deepcopy(ctx["lines"][2])
    ctx["lines"][3:3] = [{**filler, "seq": 10 + i, "description": f"Ligne {i}"} for i in range(40)]
    ctx["doc"]["draft"] = True
    body = pdf.WeasyPrintRenderer().render("quote", ctx, "fr")
    assert body.startswith(b"%PDF-") and body.rstrip().endswith(b"%%EOF")
    pypdf = pytest.importorskip("pypdf")  # the pages are in compressed object streams: read them with pypdf
    reader = pypdf.PdfReader(io.BytesIO(body))
    pages = len(reader.pages)
    assert pages >= 2  # 43 lines do not fit on one letter page
    text = " ".join(" ".join((p.extract_text() or "").split()) for p in reader.pages).replace("\u00a0", " ")
    assert "1 241,73" in text and "SOUMISSION" in text
    assert f"Page 1 / {pages}" in text and f"Page {pages} / {pages}" in text
    assert "BROUILLON" in text and "<script>alert(1)</script>" in text  # the customer's text printed as text


def test_a_real_pdf_in_english_on_a4():
    _real_or_skip()
    body = pdf.WeasyPrintRenderer().render("quote", {**quote_en(), "paper": "A4"}, "en")
    assert body.startswith(b"%PDF-")
    pypdf = pytest.importorskip("pypdf")
    page = pypdf.PdfReader(io.BytesIO(body)).pages[0]
    width, height = float(page.mediabox.width), float(page.mediabox.height)
    assert round(width) == 595 and round(height) == 842  # A4 in points
    assert "$1,241.73" in " ".join((page.extract_text() or "").split())


def _with_numbers(ctx):
    """The totals' taxes with their rate and registration number (the longest label: two lines in the cell)."""
    ctx = copy.deepcopy(ctx)
    for tax, rate, number in zip(
        ctx["totals"]["taxes"], ("5", "9,975"), ("123456789 RT0001", "1234567890 TQ0001"), strict=False
    ):
        tax.update(rate=rate, number=number)
    return ctx


@pytest.mark.parametrize("lang", ["fr", "en"])
def test_each_tax_label_and_its_amount_share_a_row(fake, lang):
    ctx = _with_numbers(QUOTE_FR if lang == "fr" else quote_en())
    html = html_of(fake.render("quote", ctx, lang))
    rows = re.findall(r'<tr class="tax">(.*?)</tr>', html, re.S)
    assert len(rows) == 2
    for row, tax in zip(rows, ctx["totals"]["taxes"], strict=False):
        assert tax["tax"] in row and tax["number"] in row and tax["code"] in row
    assert "vertical-align: baseline" in html  # the amount sits on the first line of a two-line label


@pytest.mark.parametrize("lang", ["fr", "en"])
def test_a_real_pdf_prints_each_tax_amount_on_its_label_line(lang):
    _real_or_skip()
    pypdf = pytest.importorskip("pypdf")
    ctx = _with_numbers(QUOTE_FR if lang == "fr" else quote_en())
    body = pdf.WeasyPrintRenderer().render("quote", ctx, lang)
    page = pypdf.PdfReader(io.BytesIO(body)).pages[-1]
    lines = [" ".join(x.split()) for x in page.extract_text(extraction_mode="layout").splitlines()]
    for tax in ctx["totals"]["taxes"]:
        label = (tax["label"] + (f" ({tax['code']})" if tax["label"] != tax["code"] else "")).replace("\u00a0", " ")
        found = [x for x in lines if f"{label} {tax['rate']} %" in x]
        assert len(found) == 1 and tax["tax"].replace("\u00a0", " ") in found[0], (label, lines)


# ---------------------------------------------------------------- the sales invoice as a PDF
def invoice(client, customer="HOTEL-LAURIER", post=False, lines=None):
    lines = lines or [{"cProduct": "TUBE-T8", "dQty": "10"}, {"cProduct": "EXT-5LB", "dQty": "1"}]
    body = {"cCustomer": customer, "dDate": "2026-11-23", "lines": lines}
    no = client.post("/api/sales-invoices", json=body).get_json()["iNo"]
    if post:
        assert client.post(f"/api/sales-invoices/{no}/post").status_code == 200
    return no


def test_the_sales_invoice_as_a_pdf(client, fake):
    no = invoice(client, post=True)
    r = client.get(f"/api/sales-invoices/{no}/print?format=pdf")
    assert r.status_code == 200 and r.mimetype == "application/pdf"
    assert r.headers["Content-Disposition"].startswith('inline; filename="invoice-')
    html = html_of(r.get_data())
    assert '<html lang="fr">' in html and "No de facture" in html and "BROUILLON" not in html
    assert "123456789 RT0001" in html and "Hôtel Laurier" in html and "Tube DEL" in html
    assert "152,78 $" in html and "Lot L2026-09" in html and "Merci de votre confiance" in html
    assert fake.calls[-1][0] == "invoice" and fake.calls[-1][1]["doc"]["kind"] == "invoice"
    en = html_of(client.get(f"/api/v1/sales-invoices/{no}/print?format=pdf&lang=en").get_data())  # the v1 alias
    assert '<html lang="en">' in en and "Invoice no." in en and "$152.78" in en and "Due date" in en


def test_a_draft_invoice_pdf_and_the_html_print_unchanged(client, fake):
    no = invoice(client, customer="MAPLE-FOODS", lines=[{"cProduct": "DOCK-USBC", "dQty": "1"}])
    html = html_of(client.get(f"/api/sales-invoices/{no}/print?format=pdf").get_data())
    assert 'class="watermark">DRAFT' in html and "Draft no." in html
    page = client.get(f"/api/sales-invoices/{no}/print")
    assert page.status_code == 200 and page.mimetype == "text/html" and "window.print()" in page.get_data(as_text=True)
    assert client.get(f"/api/sales-invoices/{no}/print?format=html").mimetype == "text/html"
    r = client.get(f"/api/sales-invoices/{no}/print?format=xml")
    assert r.status_code == 422 and r.get_json() == {
        "error": "invalid_choice",
        "field": "format",
        "detail": "html, pdf",
    }


def test_a_credit_note_pdf(client, fake):
    no = invoice(client, post=True)
    cn = client.post(f"/api/sales-invoices/{no}/credit").get_json()
    html = html_of(client.get(f"/api/sales-invoices/{cn['iNo']}/print?format=pdf").get_data())
    assert "Note de crédit" in html and fake.calls[-1][0] == "credit"


def test_the_invoice_pdf_without_weasyprint_is_503(client, monkeypatch):
    monkeypatch.setenv("ERP_PDF", "weasyprint")
    monkeypatch.setitem(sys.modules, "weasyprint", None)
    no = invoice(client)
    r = client.get(f"/api/sales-invoices/{no}/print?format=pdf")
    assert r.status_code == 503 and r.get_json() == {"error": "pdf_unavailable"}
    assert client.get(f"/api/sales-invoices/{no}/print").status_code == 200  # the HTML print still works
