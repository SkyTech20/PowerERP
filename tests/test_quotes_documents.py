"""Quotes: what the documents show (wave 8, UI report B): the tax names in the document's language (B-08), the
payment term and the product's name following the language of a draft revision (B-11), the buyer's page on a phone
showing the discount (B-03), the colon of each language (B-12) and the customer's name printed once (B-30)."""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime

import pytest

from powererp.modules.sales import calc, quotes_api

NOW = datetime(2026, 12, 15, 15, 0, tzinfo=UTC)
DAY = "2026-12-15"
DISCOUNTED = [{"cProduct": "TUBE-T8", "dQty": "12", "dPrice": "100", "dDiscountPct": "10"}]


@pytest.fixture(autouse=True)
def _limits():
    quotes_api.LIMITS.clear()
    yield
    quotes_api.LIMITS.clear()


@pytest.fixture
def mails(tmp_path, monkeypatch):
    monkeypatch.setenv("ERP_MAIL_FILE_DIR", str(tmp_path))
    monkeypatch.setenv("ERP_ENV", "development")
    monkeypatch.setenv("ERP_PUBLIC_URL", "https://erp.example.test/")
    return tmp_path


def create(c, lines=None, **over):
    body = {"cCustomer": "HOTEL-LAURIER", "dDate": DAY, "lines": DISCOUNTED if lines is None else lines, **over}
    r = c.post("/api/v1/quotes", json=body)
    assert r.status_code == 201, r.get_json()
    return r.get_json()


def put(c, q, **body):
    r = c.put(f"/api/v1/quotes/{q['id']}", json={"iVersion": q["iVersion"], **body})
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def draft_pdf(c, q):
    r = c.get(f"/api/v1/quotes/{q['id']}/revisions/{q['iCurrentRevision']}/pdf?draft=1")
    assert r.status_code == 200
    return r.data.decode("utf-8", "replace")


def token_of(folder):
    raw = "".join(p.read_bytes().decode("utf-8", "replace") for p in folder.glob("*.eml"))
    raw = raw.replace("=\r\n", "").replace("=\n", "")
    return re.findall(r"/q/(q\d+_[A-Za-z0-9_\-]+)", raw)[-1]


# ---------------------------------------------------------------- B-08: the tax names


@pytest.mark.parametrize(
    ("code", "row", "fr", "en"),
    [
        ("TPS", None, "TPS", "GST"),
        ("TVQ", None, "TVQ", "QST"),
        ("GST", None, "TPS", "GST"),
        ("HST", None, "TVH", "HST"),
        ("X1", {"cKind": "pst", "cJurisdiction": "QC"}, "TVQ", "QST"),
        ("X2", {"cKind": "gst"}, "TPS", "GST"),
        ("ECO", {"cKind": "other", "cDescFR": "Écofrais", "cDescEN": "Eco fee"}, "Écofrais", "Eco fee"),
        ("ECO", {"cKind": "other"}, "ECO", "ECO"),
    ],
)
def test_the_name_of_a_tax_in_each_language(code, row, fr, en):
    assert (calc.tax_label(code, "fr", row), calc.tax_label(code, "en", row)) == (fr, en)


def test_the_taxes_of_a_revision_carry_their_names_in_both_languages(client, clock):
    clock.set(NOW)
    q = create(client)
    names = [(t["cTaxCode"], t["cLabelFR"], t["cLabelEN"]) for t in q["revision"]["taxes"]]
    assert names == [("TPS", "TPS", "GST"), ("TVQ", "TVQ", "QST")]
    calc_taxes = client.post("/api/v1/quotes/calc", json={"cCustomer": "HOTEL-LAURIER", "lines": DISCOUNTED})
    assert [t["cLabelEN"] for t in calc_taxes.get_json()["taxes"]] == ["GST", "QST"]


def test_an_english_pdf_names_the_taxes_in_english_and_a_french_one_in_french(client, clock):
    clock.set(NOW)
    q = create(client, cLang="en")
    html = draft_pdf(client, q)
    assert "GST 5 %" in html and "QST 9.975 %" in html
    assert "TPS" not in html and "TVQ" not in html  # the totals and the line notes ("Taxes: GST, QST")
    q = put(client, q, cLang="fr")
    html = draft_pdf(client, q)
    assert "TPS 5 %" in html and "TVQ 9,975 %" in html and "GST" not in html and "QST" not in html


# ---------------------------------------------------------------- B-11: the texts follow the language of a draft


def test_the_payment_term_and_the_products_name_follow_the_language_of_a_draft(client, clock):
    clock.set(NOW)
    prod = client.get("/api/products/TUBE-T8").get_json()
    assert prod["cDescFR"] and prod["cDescEN"] and prod["cDescFR"] != prod["cDescEN"]
    typed = {"cProduct": "TUBE-T8", "dQty": "1", "cDescription": "Tubes for the lobby"}
    q = create(client, [{"cProduct": "TUBE-T8", "dQty": "2"}, typed], cLang="en")
    rev = q["revision"]
    assert rev["cTermCode"] == "n30" and rev["cTermDesc"] == "Net 30 days"
    assert [ln["cDescription"] for ln in rev["lines"]] == [prod["cDescEN"], "Tubes for the lobby"]
    # the screen sends the lines back as they are; the language changes on the draft
    q = put(client, q, cLang="fr", lines=rev["lines"])
    rev = q["revision"]
    assert q["cLang"] == "fr" and rev["cTermDesc"] == "Net 30 jours"
    assert [ln["cDescription"] for ln in rev["lines"]] == [prod["cDescFR"], "Tubes for the lobby"]  # typed: kept
    html = draft_pdf(client, q)
    assert "Net 30 jours" in html and "30 days" not in html


def test_a_revision_switched_to_french_after_its_first_one_was_sent(client, clock, mails):
    clock.set(NOW)
    q = create(client, cLang="en")
    r = client.post(
        f"/api/v1/quotes/{q['id']}/send",
        json={"revision": 1, "iVersion": q["iVersion"], "recipients": [{"email": "a@hotel.test"}]},
        headers={"Idempotency-Key": str(uuid.uuid4())},
    )
    assert r.status_code == 200, r.get_json()
    r = client.post(
        f"/api/v1/quotes/{q['id']}/revise",
        json={"revision": 1, "iVersion": r.get_json()["iVersion"]},
        headers={"Idempotency-Key": str(uuid.uuid4())},
    )
    assert r.status_code == 201, r.get_json()
    r2 = r.get_json()
    q = put(client, r2, cLang="fr", lines=r2["revision"]["lines"])
    assert q["revision"]["cTermDesc"] == "Net 30 jours"


# ---------------------------------------------------------------- B-03, B-12, B-30: the buyer's page and the PDF


def test_the_buyers_page_keeps_the_discount_on_a_phone_and_writes_each_languages_colon(client, anon, clock, mails):
    clock.set(NOW)
    q = create(client)
    r = client.post(
        f"/api/v1/quotes/{q['id']}/send",
        json={"revision": 1, "iVersion": q["iVersion"], "recipients": [{"email": "a@hotel.test"}]},
        headers={"Idempotency-Key": str(uuid.uuid4())},
    )
    assert r.status_code == 200, r.get_json()
    token = token_of(mails)
    fr = anon.get(f"/q/{token}").get_data(as_text=True)
    # no column hidden on a phone: each line is a card whose cells carry their label (the discount included)
    assert 'class="opt"' not in fr and "th.opt" not in fr
    assert 'data-label="Esc. %">10</td>' in fr and "Escomptes accordés" in fr
    assert "Date\u00a0: 15 décembre 2026" in fr and "Paiement\u00a0:" in fr and "TPS (5&nbsp;%)" in fr
    assert "Refuser la soumission" in fr  # decline in its own card, under its own title
    en = anon.get(f"/q/{token}?lang=en").get_data(as_text=True)
    assert "Date: December 15, 2026" in en and "Valid until:" in en and " : " not in en
    assert "GST (5&nbsp;%)" in en and "QST (9.975&nbsp;%)" in en and "Payment:</strong> Net 30 days" in en


def test_the_pdf_prints_the_customers_name_once(client, clock):
    clock.set(NOW)
    html = draft_pdf(client, create(client))
    assert html.count("Hôtel Laurier Gatineau") == 1 + html.count("<title>")


# ---------------------------------------------------------------- wave 8 reality check: the company's names, once


def _send_link(client, mails):
    q = create(client)
    r = client.post(
        f"/api/v1/quotes/{q['id']}/send",
        json={"revision": 1, "iVersion": q["iVersion"], "recipients": [{"email": "a@hotel.test"}]},
        headers={"Idempotency-Key": str(uuid.uuid4())},
    )
    assert r.status_code == 200, r.get_json()
    return q, token_of(mails)


def _set_company(admin, name, legal):
    company = admin.get("/api/company").get_json()
    r = admin.put("/api/admin/company", json={**company, "cName": name, "cLegalName": legal})
    assert r.status_code == 200, r.get_json()


def test_the_buyers_page_and_the_pdf_print_the_company_name_once_when_the_legal_name_is_the_same(
    client, admin, anon, clock, mails
):
    clock.set(NOW)
    _set_company(admin, "Lumière Nord inc.", "Lumière Nord inc.")
    q, token = _send_link(client, mails)
    page = anon.get(f"/q/{token}").get_data(as_text=True)
    header = page.split("<header", 1)[1].split("</header>", 1)[0]
    assert re.sub(r'alt="[^"]*"', "", header).count("Lumière Nord inc.") == 1
    pdf_html = draft_pdf(client, q)
    assert re.sub(r'alt="[^"]*"', "", pdf_html).count("Lumière Nord inc.") == 1


def test_the_legal_name_is_printed_under_the_name_only_when_it_differs(client, admin, anon, clock, mails):
    clock.set(NOW)
    _set_company(admin, "Lumière Nord", "9123-4567 Québec inc.")
    q, token = _send_link(client, mails)
    header = anon.get(f"/q/{token}").get_data(as_text=True).split("<header", 1)[1].split("</header>", 1)[0]
    header = re.sub(r'alt="[^"]*"', "", header)
    assert header.count("Lumière Nord") == 1 and header.count("9123-4567 Québec inc.") == 1
    assert header.index("Lumière Nord") < header.index(
        "9123-4567 Québec inc."
    )  # the name first, the legal name under it
    pdf_html = re.sub(r'alt="[^"]*"', "", draft_pdf(client, q))
    assert pdf_html.count("Lumière Nord") == 1 and pdf_html.count("9123-4567 Québec inc.") == 1
