"""Phase 1, sales (decision 0050): another customer on a draft invoice / quote, the currency of the printed documents,
the payment term typed on an invoice, credits after a price adjustment, expired lots on a back-dated invoice, the
Idempotency-Key of a creation."""

from __future__ import annotations

import random
import re
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import text

from powererp import database
from powererp.container import container_of
from powererp.core.pdf import PdfRenderer
from powererp.modules.sales.printing import money

DAY = "2026-11-23"
INV, QUOTES = "/api/sales-invoices", "/api/v1/quotes"
QC, ON = "HOTEL-LAURIER", "MAPLE-FOODS"  # demo customers in CAD: QC, French, n30 / ON, English, n45


def ok(r, status=200):
    assert r.status_code == status, r.get_json()
    return r.get_json()


def refused(r):
    d = r.get_json()
    return r.status_code, d["error"], d.get("field")


@pytest.fixture
def usd(client):
    """US-1: a customer in USD, English, ON tax, with a USD price for the tubes only."""
    ok(
        client.post(
            "/api/price-lists",
            json={
                "cCode": "USD-1",
                "cDescFR": "Liste USD",
                "cCurrency": "USD",
                "lines": [{"cProduct": "TUBE-T8", "dPrice": "9.5", "dDiscountPct": "0"}],
            },
        ),
        201,
    )
    body = {"cCode": "US-1", "cName": "US buyer", "cCurrency": "USD", "cLang": "en", "cTaxGroup": "ON"}
    ok(client.post("/api/customers", json={**body, "cPriceList": "USD-1", "cTermCode": "n60"}), 201)
    return "US-1"


def draft(client, lines, customer=QC, **over):
    return ok(client.post(INV, json={"cCustomer": customer, "dDate": DAY, "lines": lines, **over}), 201)


def post(client, no):
    return ok(client.post(f"{INV}/{no}/post"))


TUBES = {"cProduct": "TUBE-T8", "dQty": "10"}
DOCK = {"cProduct": "DOCK-USBC", "dQty": "1"}


# ---------------------------------------------------------------- 1. another customer on a draft invoice


def test_customer_change_same_currency_reprices_lists_keeps_typed_and_moves_the_taxes(client):
    inv = draft(client, [TUBES, {**DOCK, "dPrice": "200", "dDiscountPct": "0"}])
    assert (inv["lines"][0]["dPrice"], inv["cTaxGroup"]) == ("15.75", "QC") and "customerChange" not in inv
    # the whole draft sent back with another customer only, as an API client does
    out = ok(client.put(f"{INV}/{inv['iNo']}", json={**inv, "cCustomer": ON}))
    want = ok(client.post(f"{INV}/calc", json={"cCustomer": ON, "dDate": DAY, "lines": [TUBES]}))
    assert (out["cCurrency"], out["cTaxGroup"], out["cLang"], out["cTermCode"]) == ("CAD", "ON", "en", "n45")
    assert out["cShipTo"] == want["cShipTo"] and [t["cTaxGroup"] for t in out["taxes"]] == ["ON"]
    assert [out["lines"][0][k] for k in ("dPrice", "dDiscountPct", "cPriceSource")] == [
        want["lines"][0][k] for k in ("dPrice", "dDiscountPct", "cPriceSource")
    ]
    assert out["lines"][0]["dPrice"] != "15.75" and out["lines"][1]["dPrice"] == "200.00"
    change = out["customerChange"]
    assert (change["cFrom"], change["cTo"], change["kept"]) == (QC, ON, [2])
    assert [(ln["iLine"], ln["cAction"], ln["before"]["dPrice"]) for ln in change["lines"]] == [
        (1, "repriced", "15.75"),
        (2, "kept", "200.00"),
    ]
    stored = ok(client.get(f"{INV}/{inv['iNo']}"))
    assert "customerChange" not in stored and stored["cPricedFor"] == ON  # the new customer's prices from now on
    assert (stored["dTotal"], stored["cTaxGroup"]) == (out["dTotal"], "ON")
    total = Decimal(out["dSubTotal"]) + sum(Decimal(t["dTax"]) for t in out["taxes"])
    assert Decimal(out["dTotal"]) == total


@pytest.mark.parametrize("body", ["customer only", "whole draft"])
def test_cad_to_usd_never_relabels_an_amount(client, usd, body):
    inv = draft(client, [TUBES])
    sent = {"cCustomer": usd} if body == "customer only" else {**inv, "cCustomer": usd}
    out = ok(client.put(f"{INV}/{inv['iNo']}", json=sent))
    assert (out["cCurrency"], out["lines"][0]["dPrice"], out["dSubTotal"]) == ("USD", "9.50", "95.00")
    assert (out["cTermCode"], out["cLang"], out["cTaxGroup"]) == ("n60", "en", "ON")
    assert (out["customerChange"]["cCurrencyFrom"], out["customerChange"]["cCurrencyTo"]) == ("CAD", "USD")


def test_a_typed_or_unpriced_line_is_refused_when_the_currency_changes(client, usd):
    inv = draft(client, [{**DOCK, "dPrice": "200"}])
    url = f"{INV}/{inv['iNo']}"
    preview = ok(client.post(f"{url}/calc", json={**inv, "cCustomer": usd}))
    assert (preview["lines"][0]["dPrice"], preview["cCurrency"]) == ("", "USD") and preview["warnings"]
    assert [ln["cAction"] for ln in preview["customerChange"]["lines"]] == ["no_price"]
    assert refused(client.put(url, json={**inv, "cCustomer": usd})) == (422, "required", "lines")
    assert ok(client.get(url)) == inv  # nothing saved
    # a price given with the new customer is a price in its currency
    lines = [{**DOCK, "dPrice": "150"}]
    out = ok(client.put(url, json={"cCustomer": usd, "lines": lines}))
    assert (out["cCurrency"], out["lines"][0]["dPrice"], out["customerChange"]["kept"]) == ("USD", "150.00", [1])


def test_usd_to_cad(client, usd):
    inv = draft(client, [TUBES, {**DOCK, "dPrice": "150"}], customer=usd)
    assert inv["cCurrency"] == "USD"
    out = ok(client.put(f"{INV}/{inv['iNo']}", json={**inv, "cCustomer": QC}))
    assert (out["cCurrency"], out["cTaxGroup"], out["cTermCode"]) == ("CAD", "QC", "n30")
    assert out["lines"][0]["dPrice"] == "15.75" and out["lines"][1]["dPrice"] != "150.00"  # both from the CAD prices
    assert [ln["cAction"] for ln in out["customerChange"]["lines"]] == ["repriced", "repriced"]


def test_the_screen_says_whose_prices_it_shows(client, usd):
    """A new invoice on the screen (nothing stored): cPricedFor is what tells the CAD prices from the USD ones."""
    calc = ok(client.post(f"{INV}/calc", json={"cCustomer": QC, "dDate": DAY, "lines": [TUBES]}))
    calc.update({"cShipTo": "", "cWarehouse": "", "cLang": "", "cTermCode": "", "cTermDesc": ""})  # prepareRecalc()
    moved = ok(client.post(f"{INV}/calc", json={**calc, "cCustomer": usd, "cPricedFor": QC}))
    assert (moved["cCurrency"], moved["lines"][0]["dPrice"]) == ("USD", "9.50")
    same = ok(client.post(f"{INV}/calc", json={**moved, "cPricedFor": usd}))
    assert "customerChange" not in same and same["lines"][0]["dPrice"] == "9.50"
    # saved while the calculation was still out
    out = ok(client.post(INV, json={**calc, "cCustomer": usd, "cPricedFor": QC}), 201)
    assert (out["cCurrency"], out["dSubTotal"], out["customerChange"]["cTo"]) == ("USD", "95.00", usd)


def test_header_values_given_with_the_new_customer_are_kept(client):
    inv = draft(client, [TUBES])
    out = ok(client.put(f"{INV}/{inv['iNo']}", json={"cCustomer": ON, "cTermCode": "n15", "cWarehouse": "ENT-02"}))
    assert (out["cTermCode"], out["cWarehouse"], out["cTaxGroup"]) == ("n15", "ENT-02", "ON")


# ---------------------------------------------------------------- 1. another customer on a quote


def quote(client, lines, customer=QC, **over):
    return ok(client.post(QUOTES, json={"cCustomer": customer, "dDate": DAY, "lines": lines, **over}), 201)


def put_quote(client, q, **body):
    return client.put(f"{QUOTES}/{q['id']}", json={"iVersion": q["iVersion"], **body})


def test_quote_customer_change_both_ways(client, usd):
    q = quote(client, [TUBES])
    lines = q["revision"]["lines"]
    preview = ok(client.post(f"{QUOTES}/calc", json={"id": q["id"], "cCustomer": usd, "dDate": DAY, "lines": lines}))
    assert (preview["cCurrency"], preview["lines"][0]["dPrice"], preview["dSubTotal"]) == ("USD", "9.50", "95.00")
    out = ok(put_quote(client, q, cCustomer=usd, lines=lines))
    rev = out["revision"]
    assert (out["cCurrency"], out["cLang"], rev["lines"][0]["dPrice"], rev["dSubTotal"]) == (
        "USD",
        "en",
        "9.50",
        "95.00",
    )
    assert (rev["cTermCode"], out["customerChange"]["cCurrencyTo"]) == ("n60", "USD")
    assert {ln["cTaxGroup"] for ln in rev["lines"]} == {"ON"}
    back = ok(put_quote(client, out, cCustomer=QC, lines=rev["lines"]))
    rev = back["revision"]
    assert (back["cCurrency"], rev["lines"][0]["dPrice"], rev["cTermCode"]) == ("CAD", "15.75", "n30")
    assert {ln["cTaxGroup"] for ln in rev["lines"]} == {"QC"}
    assert "customerChange" not in ok(client.get(f"{QUOTES}/{q['id']}"))


def test_quote_typed_price_kept_in_the_same_currency_dropped_in_another(client, usd):
    q = quote(client, [{**DOCK, "dPrice": "200", "dDiscountPct": "0"}])
    lines = q["revision"]["lines"]
    status, code, field = refused(put_quote(client, q, cCustomer=usd, lines=lines))
    assert (status, code, field) == (422, "required", "lines[0].dPrice")
    out = ok(put_quote(client, q, cCustomer=ON, lines=lines))
    assert out["revision"]["lines"][0]["dPrice"] == "200.00" and out["customerChange"]["kept"] == [1]


def test_the_preview_of_a_quote_from_an_opportunity_is_in_its_currency(client):
    """The screen saves the prices the preview gave: a CAD price shown would be stored as USD."""
    lead = ok(client.post("/api/v1/crm/leads", json={"cName": "US lead", "cCurrency": "USD"}), 201)
    ok(client.post(f"/api/v1/crm/leads/{lead['iNo']}/convert", json={"cCustomer": QC}))
    body = {"iOpportunity": lead["iNo"], "cCustomer": QC, "dDate": DAY, "lines": [TUBES]}
    preview = ok(client.post(f"{QUOTES}/calc", json=body))
    assert (preview["cCurrency"], preview["dSubTotal"]) == ("USD", "0.00") and preview["warnings"]
    assert refused(client.post(QUOTES, json=body)) == (422, "required", "lines[0].dPrice")


# ---------------------------------------------------------------- 1. a request that says the wrong customer


def test_priced_for_without_lines_does_not_relabel_the_stored_prices(client, usd):
    inv = draft(client, [TUBES])
    out = ok(client.put(f"{INV}/{inv['iNo']}", json={"cCustomer": usd, "cPricedFor": usd}))
    assert (out["cCurrency"], out["dSubTotal"], out["customerChange"]["cFrom"]) == ("USD", "95.00", QC)
    q = quote(client, [TUBES])
    out = ok(put_quote(client, q, cCustomer=usd, cPricedFor=usd))
    assert (out["cCurrency"], out["revision"]["dSubTotal"]) == ("USD", "95.00")
    assert out["customerChange"]["lines"][0]["cAction"] == "repriced"


def test_stored_prices_said_to_be_the_new_customers_are_priced_again(client, usd):
    inv = draft(client, [TUBES])
    sent = {**inv, "cCustomer": usd, "cPricedFor": usd, "cShipTo": ""}
    preview = ok(client.post(f"{INV}/{inv['iNo']}/calc", json=sent))
    assert (preview["lines"][0]["dPrice"], len(preview["customerChange"]["lines"])) == ("9.50", 1)
    out = ok(client.put(f"{INV}/{inv['iNo']}", json=sent))
    assert (out["cCurrency"], out["dSubTotal"]) == ("USD", "95.00")
    q = quote(client, [TUBES])
    out = ok(put_quote(client, q, cCustomer=usd, cPricedFor=usd, lines=q["revision"]["lines"]))
    assert (out["cCurrency"], out["revision"]["dSubTotal"]) == ("USD", "95.00") and "customerChange" in out


def test_the_same_number_typed_again_in_the_new_currency(client, usd):
    """No USD price for the dock: 200 typed again after the change is kept (and reported), 200 not typed is refused."""
    inv = draft(client, [{**DOCK, "dPrice": "200"}])
    url, body = f"{INV}/{inv['iNo']}", {"cCustomer": usd, "cPricedFor": usd}
    assert refused(client.put(url, json={**body, "lines": [{**DOCK, "dPrice": "200"}]}))[:2] == (422, "required")
    out = ok(client.put(url, json={**body, "lines": [{**DOCK, "dPrice": "200", "cPriceSource": "manual"}]}))
    assert (out["lines"][0]["dPrice"], out["customerChange"]["kept"]) == ("200.00", [1])
    # the same with a USD price in the list: 15.75 typed again is kept, 15.75 from the CAD list is priced again
    inv = draft(client, [TUBES])
    typed = {**inv["lines"][0], "cPriceSource": "manual"}
    sent = {**body, "lines": [typed, inv["lines"][0]]}
    out = ok(client.put(f"{INV}/{inv['iNo']}", json=sent))
    assert [ln["dPrice"] for ln in out["lines"]] == ["15.75", "9.50"] and out["customerChange"]["kept"] == [1]
    q = quote(client, [TUBES])
    out = ok(put_quote(client, q, **body, lines=[{**q["revision"]["lines"][0], "cPriceSource": "manual"}]))
    assert (out["revision"]["lines"][0]["dPrice"], out["customerChange"]["kept"]) == ("15.75", [1])


def test_a_price_typed_for_the_old_customer_never_becomes_usd(client, usd):
    """What the screen sends when the date changes before the answer to the change of customer: cPricedFor is still the
    old customer (or absent), the line is typed."""
    inv = draft(client, [{**TUBES, "dPrice": "12.34"}])
    assert inv["lines"][0]["cPriceSource"] == "manual"
    for prior in ({"cPricedFor": QC}, {}):
        body = {"cCustomer": usd, "dDate": "2026-11-24", "lines": inv["lines"], **prior}
        out = ok(client.post(f"{INV}/{inv['iNo']}/calc", json=body))
        assert (out["cCurrency"], out["lines"][0]["dPrice"]) == ("USD", "9.50")


def test_reprice_answers_whose_prices_the_draft_has(client):
    inv = draft(client, [TUBES])
    r = client.post(f"/api/v1{INV[4:]}/{inv['iNo']}/reprice", json={"confirm": True, "iVersion": inv["iVersion"]})
    assert ok(r)["invoice"]["cPricedFor"] == QC


def test_the_cost_kept_on_a_quote_line_is_rounded(client, app, monkeypatch):
    products = container_of(app).get("products")
    find = products.for_new_line
    monkeypatch.setattr(products, "for_new_line", lambda *a: {**find(*a), "dAvgCost": "3.3333333333"})
    q = quote(client, [TUBES])
    with database.engine.connect() as con:
        sql = "SELECT l.cost_snapshot FROM sales_quote_lines l JOIN sales_quote_revisions r ON r.id = l.revision_id"
        cost = con.execute(text(f"{sql} WHERE r.quote_id = :q"), {"q": q["id"]}).scalar_one()
    assert cost == Decimal("3.3333")


def test_the_header_fields_replaced_are_listed(client):
    inv = draft(client, [TUBES], cTermCode="n15")
    out = ok(client.put(f"{INV}/{inv['iNo']}", json={**inv, "cCustomer": ON}))
    header = {h["cField"]: (h["before"], h["after"]) for h in out["customerChange"]["header"]}
    assert header["cTermCode"] == ("n15", "n45") and header["cLang"] == ("fr", "en")
    assert header["cTaxGroup"] == ("QC", "ON") and "cWarehouse" not in header
    q = quote(client, [TUBES], cTermCode="n15")
    body = {"cCustomer": ON, "lines": q["revision"]["lines"]}
    preview = ok(client.post(f"{QUOTES}/calc", json={**body, "id": q["id"]}))
    for change in (preview["customerChange"], ok(put_quote(client, q, **body))["customerChange"]):
        header = {h["cField"]: (h["before"], h["after"]) for h in change["header"]}
        assert (
            header["cTermCode"][0] == "n15" and header["cLang"] == ("fr", "en") and header["cTaxGroup"] == ("QC", "ON")
        )


# ---------------------------------------------------------------- 2. the currency on the printed documents


def html_of(client, no, lang):
    r = client.get(f"{INV}/{no}/print?lang={lang}")
    assert r.status_code == 200
    return r.get_data(as_text=True).replace("\u00a0", " ")


def test_the_html_invoice_states_its_own_currency(client, usd):
    no = draft(client, [TUBES], customer=usd)["iNo"]
    en, fr = html_of(client, no, "en"), html_of(client, no, "fr")
    assert "Amounts in USD" in en and "US$95.00" in en and "Total (USD)" in en
    assert "Montants en USD" in fr and "95,00 $ US" in fr
    for page in (en, fr):
        assert "CAD" not in page and "anadien" not in page and "anadian" not in page
        assert not re.search(r"(?<!US)\$\d", page) and not re.search(r"\d \$(?! US)", page)
    cad = html_of(client, draft(client, [TUBES])["iNo"], "fr")
    assert "Montants en dollars canadiens (CAD)." in cad and "USD" not in cad


def test_amounts_with_the_sign_of_their_currency():
    assert money("95", "en", "USD") == "US$95.00" and money("95", "fr", "USD") == "95,00\u00a0$\u00a0US"
    assert money("95", "en", "CHF") == "CHF\u00a095.00" and money("1500", "en", "JPY", 0) == "JPY\u00a01,500"


@pytest.mark.parametrize("lang", ["en", "fr"])
def test_the_pdfs_state_their_own_currency(client, usd, monkeypatch, lang):
    pages = []
    html = PdfRenderer.html
    monkeypatch.setattr(PdfRenderer, "html", lambda *a: pages.append(html(*a)) or pages[-1])
    no = draft(client, [TUBES], customer=usd)["iNo"]
    assert client.get(f"{INV}/{no}/print?format=pdf&lang={lang}").status_code == 200
    q = quote(client, [TUBES], customer=usd, cLang=lang)
    assert client.get(f"{QUOTES}/{q['id']}/revisions/1/pdf?draft=1").status_code == 200
    assert len(pages) == 2
    for page in (re.sub(r"\s|&nbsp;", " ", p) for p in pages):
        assert ("US$95.00" if lang == "en" else "95,00 $ US") in page and "USD" in page and "CAD" not in page
        assert not re.search(r"(?<!US)\$\d", page) and not re.search(r"\d \$(?! US)", page)


def test_the_html_print_has_the_due_date_of_every_kind_of_term(client):
    term = {"cCode": "EOM10", "cDescFR": "Net 10 fin de mois", "iDays": 10, "cBasis": "end_of_month"}
    ok(client.post("/api/v1/payment-terms", json=term), 201)
    no = draft(client, [TUBES], cTermCode="EOM10")["iNo"]
    assert "2026-12-10" in html_of(client, no, "fr")  # a draft: what posting it stores
    assert post(client, no)["dDueDate"] == "2026-12-10"
    assert "2026-12-10" in html_of(client, no, "fr")


# ---------------------------------------------------------------- 3. the payment term of a new invoice


def test_a_term_typed_on_a_new_invoice_is_kept(client):
    inv = draft(client, [TUBES], cTermCode="n10", cTermDesc="Net 10, special")
    assert (inv["cTermCode"], inv["cTermDesc"]) == ("n10", "Net 10, special")
    assert post(client, inv["iNo"])["dDueDate"] == "2026-12-03"
    assert draft(client, [TUBES])["cTermCode"] == "n30"  # empty: the customer's
    assert draft(client, [TUBES], cTermCode="n15")["cTermDesc"]  # its text is filled


def test_an_unknown_term_is_refused(client):
    r = client.post(INV, json={"cCustomer": QC, "dDate": DAY, "lines": [TUBES], "cTermCode": "WHENEVER"})
    assert refused(r) == (422, "unknown_ref", "cTermCode")


def test_a_draft_whose_term_is_no_longer_known_can_be_edited_and_posted(client):
    customer = ok(client.get(f"/api/customers/{QC}"))
    ok(client.put(f"/api/customers/{QC}", json={**customer, "cTermCode": "SPECIAL", "cTermDesc": "Special"}))
    inv = draft(client, [TUBES])  # the customer's own code
    q = quote(client, [TUBES])
    ok(client.put(f"/api/customers/{QC}", json={"cTermCode": "n30", "cTermDesc": ""}))
    url = f"{INV}/{inv['iNo']}"
    assert ok(client.put(url, json={**inv, "cNotes": "x"}))["cTermCode"] == "SPECIAL"
    assert ok(put_quote(client, q, cNotes="x"))["revision"]["cTermCode"] == "SPECIAL"
    assert "unknown_ref: cTermCode (SPECIAL)" in ok(client.post(f"{url}/calc", json=inv))["warnings"]
    assert refused(client.put(url, json={"cTermCode": "OTHER"})) == (422, "unknown_ref", "cTermCode")
    assert post(client, inv["iNo"])["dDueDate"] == DAY  # nobody knows the term: due on the invoice's date


def test_a_quote_refuses_a_new_unknown_term(client):
    r = client.post(QUOTES, json={"cCustomer": QC, "dDate": DAY, "lines": [TUBES], "cTermCode": "WHENEVER"})
    assert refused(r) == (422, "unknown_ref", "cTermCode")
    q = quote(client, [TUBES])
    assert refused(put_quote(client, q, cTermCode="WHENEVER")) == (422, "unknown_ref", "cTermCode")
    body = {"cCustomer": QC, "lines": [TUBES], "cTermCode": "WHENEVER"}
    assert "unknown_ref: cTermCode (WHENEVER)" in ok(client.post(f"{QUOTES}/calc", json=body))["warnings"]


# ---------------------------------------------------------------- 4. credits after a price adjustment


def credit(client, orig, lines):
    body = {"cType": "credit", "cOrigInvoice": orig["cInvoiceNo"], "dDate": DAY, "lines": lines}
    return client.post(INV, json=body)


def add_up(notes):
    taxes: dict[str, Decimal] = {}
    for n in notes:
        for t in n["taxes"]:
            taxes[t["cTaxCode"]] = taxes.get(t["cTaxCode"], Decimal(0)) + Decimal(t["dTax"])
    return (
        sum(Decimal(n["dSubTotal"]) for n in notes),
        taxes,
        sum(Decimal(n["dTotal"]) for n in notes),
    )


def test_goods_come_back_after_a_price_adjustment(client):
    inv = post(client, draft(client, [{**TUBES, "dPrice": "10", "dDiscountPct": "0"}])["iNo"])
    adjust = {"iOrigLine": 1, "cProduct": "TUBE-T8", "dQty": "10", "dPrice": "1", "dDiscountPct": "0"}
    first = post(client, ok(credit(client, inv, [adjust]), 201)["iNo"])
    assert (first["dSubTotal"], first["allocations"]) == ("10.00", [])
    # the rest: every unit can still come back, at what is left of the price
    rest = ok(client.post(f"{INV}/{inv['iNo']}/credit"), 201)
    [ln] = rest["lines"]
    assert (ln["dQty"], ln["dPrice"], ln["dAmount"], ln["lReturn"]) == ("10", "9.00", "90.00", True)
    rest = post(client, rest["iNo"])
    assert sum(Decimal(a["dQty"]) for a in rest["allocations"]) == 10
    assert add_up([first, rest]) == add_up([inv])
    assert refused(client.post(f"{INV}/{inv['iNo']}/credit"))[:2] == (409, "fully_credited")


@pytest.mark.parametrize("own", ["0", "10"])
def test_an_empty_price_with_the_discount_sent_back(client, own):
    """An empty price: no discount, "0" (what a GET answers) or the line's own is the same credit."""
    inv = post(client, draft(client, [{**TUBES, "dPrice": "10", "dDiscountPct": own}])["iNo"])
    line = {"iOrigLine": 1, "cProduct": "TUBE-T8", "dQty": "10", "dPrice": "", "lReturn": True}
    sent = ("", "0", "0.00", own)

    def lines():
        notes = [ok(credit(client, inv, [{**line, "dDiscountPct": d}]), 201) for d in sent]
        return [[n["lines"][0][f] for f in ("dPrice", "dDiscountPct", "dAmount")] for n in notes]

    whole = "100.00" if own == "0" else "90.00"
    assert lines() == [["10.00", own, whole]] * 4
    adjust = {**line, "dPrice": "1", "dDiscountPct": "0", "lReturn": False}
    post(client, ok(credit(client, inv, [adjust]), 201)["iNo"])
    left = ["9.00", "0", "90.00"] if own == "0" else ["8.00", "0", "80.00"]
    assert lines() == [left] * 4
    # a price really typed is not changed
    typed = credit(client, inv, [{**line, "dPrice": "10", "dDiscountPct": own}])
    assert refused(typed)[1] == "over_credit_amount"


def test_never_more_than_the_invoice(client):
    inv = post(client, draft(client, [{**TUBES, "dPrice": "10", "dDiscountPct": "0"}])["iNo"])
    line = {"iOrigLine": 1, "cProduct": "TUBE-T8", "dQty": "10", "dDiscountPct": "0"}
    post(client, ok(credit(client, inv, [{**line, "dPrice": "6"}]), 201)["iNo"])
    assert refused(credit(client, inv, [{**line, "dPrice": "5"}])) == (422, "over_credit_amount", "lines")
    assert refused(credit(client, inv, [{**line, "dPrice": "10", "lReturn": True}]))[1] == "over_credit_amount"
    more = {**line, "dQty": "11", "dPrice": "1"}
    assert refused(credit(client, inv, [more])) == (422, "over_credit", "lines")
    # two lines of the same note count together
    two = [{**line, "dPrice": "3"}, {**line, "dPrice": "2"}]
    assert refused(credit(client, inv, two))[1] == "over_credit_amount"


def test_a_return_at_a_lower_price_leaves_an_amount(client):
    inv = post(client, draft(client, [{**TUBES, "dPrice": "10", "dDiscountPct": "0"}])["iNo"])
    line = {"iOrigLine": 1, "cProduct": "TUBE-T8", "dQty": "10", "dPrice": "8", "dDiscountPct": "0", "lReturn": True}
    first = post(client, ok(credit(client, inv, [line]), 201)["iNo"])  # a restocking fee of 2 a unit
    rest = ok(client.post(f"{INV}/{inv['iNo']}/credit"), 201)
    assert [(ln["lReturn"], ln["dAmount"]) for ln in rest["lines"]] == [(False, "20.00")]
    # its screen says that this amount was kept back; an ordinary credit note has nothing to say
    assert rest["keptBack"] == ok(client.get(f"{INV}/{rest['iNo']}"))["keptBack"] == [1]
    assert add_up([first, post(client, rest["iNo"])]) == add_up([inv])


@pytest.mark.parametrize("seed", range(6))
def test_random_credits_add_up_to_the_invoice_to_the_cent(client, seed):
    rnd = random.Random(seed)
    customer = (QC, ON)[seed % 2]
    lines = [
        {
            "cProduct": "TUBE-T8",
            "dQty": str(rnd.randint(3, 12)),
            "dPrice": f"{rnd.randint(1200, 3999) / 100:.2f}",
            "dDiscountPct": str(rnd.choice([0, 3, 7.5])),
        }
        for _ in range(2)
    ]
    inv = post(client, draft(client, lines, customer=customer)["iNo"])
    left = [int(Decimal(ln["dQty"])) for ln in inv["lines"]]
    notes = []
    for _ in range(6):
        n = rnd.randrange(2)
        net = Decimal(inv["lines"][n]["dNetPrice"])
        ln = {"iOrigLine": n + 1, "cProduct": "TUBE-T8"}
        if rnd.random() < 0.5 or not left[n]:
            price = (net * rnd.randint(1, 25) / 100).quantize(Decimal("0.0001"))
            qty = rnd.randint(1, int(Decimal(inv["lines"][n]["dQty"])))
            ln.update({"dQty": str(qty), "dPrice": str(price), "dDiscountPct": "0", "lReturn": False})
        else:
            qty = rnd.randint(1, left[n])
            ln.update({"dQty": str(qty), "lReturn": True})
        r = credit(client, inv, [ln])
        if r.status_code == 422:  # no amount left for it: refused, never lowered in silence
            assert r.get_json()["error"] in ("over_credit_amount", "over_credit")
            continue
        notes.append(post(client, ok(r, 201)["iNo"]))
        if ln["lReturn"]:
            left[n] -= qty
        sub, taxes, total = add_up(notes)
        assert sub <= Decimal(inv["dSubTotal"]) and total <= Decimal(inv["dTotal"])
        assert all(taxes[t["cTaxCode"]] <= sum_tax(inv, t["cTaxCode"]) for t in inv["taxes"])
    r = client.post(f"{INV}/{inv['iNo']}/credit")
    if r.status_code != 409:
        notes.append(post(client, ok(r, 201)["iNo"]))
    assert add_up(notes) == add_up([inv])
    back = sum(Decimal(a["dQty"]) for n in notes for a in n["allocations"])
    assert back == sum(Decimal(ln["dQty"]) for ln in inv["lines"])
    assert refused(client.post(f"{INV}/{inv['iNo']}/credit"))[:2] == (409, "fully_credited")


@pytest.mark.parametrize(("price", "qty"), [("33.5", 3), ("33.3333", 3), ("0.6", 7)])
@pytest.mark.parametrize("typed", [True, False])
def test_credits_in_yen_add_up(client, price, qty, typed):
    """A currency without decimals: each credit is rounded to the yen, more than a cent from its exact amount."""
    ok(client.post("/api/v1/currencies", json={"cCode": "JPY", "cDescFR": "Yen", "iDecimals": 0}), 201)
    body = {"cCode": "JP-1", "cName": "JP", "cCurrency": "JPY", "cLang": "en", "cTaxGroup": "ON", "cTermCode": "n30"}
    ok(client.post("/api/customers", json={**body, "cWarehouse": "ENT-01"}), 201)
    line = {"cProduct": "TUBE-T8", "dPrice": price, "dDiscountPct": "0"}
    inv = post(client, draft(client, [{**line, "dQty": str(qty)}], customer="JP-1")["iNo"])
    one = {**line} if typed else {"cProduct": "TUBE-T8"}
    notes = []
    for _ in range(qty):
        r = credit(client, inv, [{**one, "iOrigLine": 1, "dQty": "1", "lReturn": True}])
        notes.append(post(client, ok(r, 201)["iNo"]))
    r = client.post(f"{INV}/{inv['iNo']}/credit")
    if r.status_code != 409:
        notes.append(post(client, ok(r, 201)["iNo"]))
    assert add_up(notes) == add_up([inv])


def sum_tax(inv, code):
    return sum(Decimal(t["dTax"]) for t in inv["taxes"] if t["cTaxCode"] == code)


# ---------------------------------------------------------------- 5. an expired lot on a back-dated invoice


def test_a_back_dated_invoice_does_not_sell_a_lot_expired_since(client, clock):
    clock.set(datetime(2026, 12, 27, 15, 0, tzinfo=UTC))
    move = {"cType": "IN", "cProduct": "EXT-5LB", "dQty": "5", "cWarehouse": "ENT-01", "cLocation": "A-01-02-A"}
    move.update({"cLot": "GONE", "dExpiry": "2026-12-01", "dDate": "2026-11-01", "dUnitCost": "40"})
    ok(client.post("/api/stock-movements", json=move), 201)
    inv = draft(client, [{"cProduct": "EXT-5LB", "dQty": "1"}], dDate="2026-11-15")
    check = ok(client.post(f"{INV}/{inv['iNo']}/check"))
    assert check["ok"] and "GONE" not in {a["cLot"] for a in check["allocations"]}
    assert "GONE" not in {a["cLot"] for a in post(client, inv["iNo"])["allocations"]}


# ---------------------------------------------------------------- 6. the Idempotency-Key of a creation


@pytest.mark.parametrize("url", [INV, QUOTES])
def test_the_same_key_creates_one_draft(client, url):
    body = {"cCustomer": QC, "dDate": DAY, "lines": [TUBES]}
    key = {"Idempotency-Key": f"create-{url[-6:]}"}
    first = client.post(url, json=body, headers=key)
    again = client.post(url, json=body, headers=key)
    assert ok(first, 201) == ok(again, 201) and again.headers["Idempotent-Replayed"] == "true"
    r = client.post(url, json={**body, "dDate": "2026-11-24"}, headers=key)
    assert refused(r)[:2] == (422, "idempotency_mismatch")
    ident = "iNo" if url == INV else "id"
    other = ok(client.post(url, json=body), 201)  # without a key: as before
    assert other[ident] == first.get_json()[ident] + 1
    assert client.get(url).status_code == 200
