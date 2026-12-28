"""Purchasing integrity, phase 1 (docs/decisions/0047): the price kept with 4 decimals and an amount that never moves on
a new save, billing by quantity with or without reception numbers, the quantity on order, the currency of a purchase
order and of the invoices, a product ordered at two prices, the price of a reception, the invoice of a reception without
its PO, and the versions (iVersion)."""

import importlib.util
import random
import re
import time
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import pytest
from conftest import PW, new_po, new_reception
from sqlalchemy import text as sql

PO = "991001"
R1, R2 = "991011", "991012"


def _product(client, code, **over):
    body = {"cCode": code, "cDescFR": code, "cStockUOM": "UN", "cCategory": "PAP", "lStocked": True, **over}
    r = client.post("/api/products", json=body)
    assert r.status_code == 201, r.get_json()


def _po_line(code, qty, cost, n=1):
    return {"cUnique": str(n), "cProductcode": code, "cProductDesc": code, "dQuantity": qty, "dUnitCost": cost}


def _rec_line(code, qty, price):
    return {
        "CodeArticle": code,
        "Description": code,
        "QuantiteCommandee": qty,
        "QuantiteRecue": qty,
        "PrixUnitaire": price,
    }


def _po(client, *lines, cpo=PO, **over):
    body = [_po_line(*ln, n) for n, ln in enumerate(lines, 1)]
    r = new_po(client, cpo=cpo, cSupplierCode="PAPCEN", lines=body, **over)
    assert r.status_code == 201, r.get_json()
    return r.get_json()


def _rec(client, no, *lines, po=PO, post=False, **over):
    body = [_rec_line(*ln) for ln in lines]
    r = new_reception(client, no=no, po=po, Entrepot="ENT-01", lines=body, **over)
    assert r.status_code == 201, r.get_json()
    if post:
        _post(client, no)
    return r.get_json()


def _post(client, no):
    r = client.post(f"/api/receptions/{no}/post")
    assert r.status_code == 200, r.get_json()


def _ln(code, qty, cost, rec=""):
    return {"cCodeProduit": code, "dQuantite": qty, "dCoutUnitaire": cost, "iNoReception": rec}


def _send(client, lines, number="P1-1", status="Draft", po=PO, **over):
    body = {
        "cNoFourn": "PAPCEN",
        "cNoFacture": number,
        "dDateFacture": "2026-11-20",
        "cNoCommAch": po,
        "cStatut": status,
        "dTransport": "0",
        "dTotalTPS": "0",
        "dTotalTVP": "0",
        "lines": lines,
        **over,
    }
    return client.post("/api/invoices", json=body)


def _invoice(client, lines, number="P1-1", status="Draft", **over):
    r = _send(client, lines, number, status, **over)
    assert r.status_code == 201, r.get_json()
    return r.get_json()


def _status(client, inv, status):
    form = client.get(f"/api/invoices/{inv['id']}").get_json()
    return client.put(f"/api/invoices/{inv['id']}", json={**form, "cStatut": status})


def _billable(client, **args):
    query = "&".join(f"{k}={v}" for k, v in args.items())
    return client.get(f"/api/invoices/billable?{query}").get_json()


def _left(client, **args):
    lines = _billable(client, **args)["lines"]
    return [(ln["iNoReception"], ln["cCodeProduit"], ln["dQuantite"], ln["dCoutUnitaire"]) for ln in lines]


def _feed(client, name, tag):
    r = client.get(f"{PW}/{name}.p?COMPANY=MA2")
    assert r.status_code == 200
    return set(re.findall(rf"<{tag}>([^<]*)</{tag}>", r.get_data(as_text=True)))


def _waiting(client):
    """(PO waits for an invoice, receptions of it that do), on SkyAI's feeds."""
    recs = _feed(client, "getUnbilledReceiving", "iReceiving")
    return PO in _feed(client, "getUnbilledPO", "cPO"), sorted(recs & {R1, R2})


def _on_order(app, code):
    from powererp import database
    from powererp.container import container_of

    with database.unit_of_work():
        pos = container_of(app).get("purchase_orders")
        one, every = pos.quantity_on_order(code), pos.quantities_on_order().get(code.upper(), 0.0)
    assert one == every
    return one


def _sky(client, number, lines, po=PO, **hd):
    head = "".join(f"<{k}>{v}</{k}>" for k, v in hd.items())
    rows = "".join(
        f"<ttInputDT><cCodeProduit>{c}</cCodeProduit><dQteFacturee>{q}</dQteFacturee>"
        f"<dCoutUnitaire>{u}</dCoutUnitaire><iNoReception>{r}</iNoReception></ttInputDT>"
        for c, q, u, r in lines
    )
    body = f"""<?xml version="1.0"?><dsInput><ttInputHD><cNoFourn>PAPCEN</cNoFourn><cNoFacture>{number}</cNoFacture>
        <dDateFacture>2026-11-20</dDateFacture><cNoCommAch>{po}</cNoCommAch>{head}</ttInputHD>{rows}</dsInput>"""
    r = client.post(f"{PW}/apInvoiceWithPO.p", data=body, content_type="application/xml")
    assert r.status_code == 200 and b"ttError" not in r.get_data(), r.get_data(as_text=True)
    found = client.get(f"/api/invoices?q={number}").get_json()["items"][0]
    return client.get(f"/api/invoices/{found['id']}").get_json()


# ------------------------------------------------------------------ 1. the unit cost and the amount


def test_a_sub_cent_invoice_posts_and_keeps_its_price(client):
    _product(client, "P1-SUB")
    _po(client, ("P1-SUB", "10000", "0.0125"))
    _rec(client, R1, ("P1-SUB", "10000", "0.0125"))
    inv = _invoice(client, [_ln("P1-SUB", "10000", "0.0125", R1)])
    line = inv["lines"][0]
    assert (line["dCoutUnitaire"], line["dMontant"], line["match"]["ok"]) == ("0.0125", "125.00", True)
    r = _status(client, inv, "Posted")
    assert r.status_code == 200, r.get_json()
    assert (r.get_json()["lines"][0]["dMontant"], r.get_json()["dSousTotal"]) == ("125.00", "125.00")


def test_a_price_of_five_decimals_never_changes_the_amount(client):
    _product(client, "P1-SUB")
    _po(client, ("P1-SUB", "100000", "0.01234"))
    _rec(client, R1, ("P1-SUB", "100000", "0.01234"))
    inv = _invoice(client, [_ln("P1-SUB", "100000", "0.01234", R1)])
    assert (inv["lines"][0]["dMontant"], inv["lines"][0]["dCoutUnitaire"]) == ("1234.00", "0.0123")
    for _ in range(2):  # the form saved again, as it is shown
        form = client.get(f"/api/invoices/{inv['id']}").get_json()
        calc = client.post("/api/invoices/calc", json=form).get_json()
        assert (calc["dSousTotal"], calc["lines"][0]["dMontantCalc"]) == ("1234.00", "1234.00")
        saved = client.put(f"/api/invoices/{inv['id']}", json=calc).get_json()
        assert (saved["lines"][0]["dMontant"], saved["dTotalFacture"]) == ("1234.00", inv["dTotalFacture"])
    r = _status(client, inv, "Posted")
    assert r.status_code == 200 and r.get_json()["dSousTotal"] == "1234.00", r.get_json()


def test_a_changed_quantity_or_price_is_computed_again(client):
    inv = _invoice(client, [_ln("P1-FREE", "3", "0.33333"), _ln("P1-FREE", "3", "0.33333")], po="")
    assert [ln["dMontant"] for ln in inv["lines"]] == ["1.00", "1.00"]
    form = client.get(f"/api/invoices/{inv['id']}").get_json()
    form["lines"][1]["dQuantite"] = "6"
    saved = client.put(f"/api/invoices/{inv['id']}", json=form).get_json()
    assert [ln["dMontant"] for ln in saved["lines"]] == ["1.00", "2.00"]


# ------------------------------------------------------------------ 2. billing by quantity


@pytest.fixture
def two_receptions(client):
    """PO 991001: 10 P1-A at 5; reception 991011 brought 6, 991012 the last 4."""
    _product(client, "P1-A")
    _po(client, ("P1-A", "10", "5"))
    _rec(client, R1, ("P1-A", "6", "5"))
    _rec(client, R2, ("P1-A", "4", "5"))


def test_a_partial_invoice_without_reception_number_leaves_the_rest(client, two_receptions):
    first = _invoice(client, [_ln("P1-A", "3", "5")], status="Posted")
    assert first["matchSummary"]["iOk"] == 1
    assert _waiting(client) == (True, [R1, R2])
    assert _left(client, po=PO) == [(R1, "P1-A", "3", "5"), (R2, "P1-A", "4", "5")]
    # the rest, with its reception numbers as the ERP proposes it
    rest = _invoice(client, _billable(client, po=PO)["lines"], "P1-2", "Posted")
    assert rest["matchSummary"]["iOk"] == 2
    assert _waiting(client) == (False, [])
    assert _left(client, po=PO) == []


def test_several_invoices_without_reception_numbers(client, two_receptions):
    _invoice(client, [_ln("P1-A", "7", "5")], status="Posted")
    assert _waiting(client) == (True, [R2])
    r = _send(client, [_ln("P1-A", "4", "5")], "P1-2", "Posted")
    assert (r.status_code, r.get_json()["error"], r.get_json()["detail"]) == (409, "match_failed", "line 1: qty 4 > 3")
    _invoice(client, [_ln("P1-A", "3", "5")], "P1-3", "Posted")
    assert _waiting(client) == (False, [])


def test_a_freight_only_invoice_bills_no_goods(client, two_receptions):
    _invoice(client, [{"cDescription": "Freight", "dMontant": "40"}], status="Posted")
    assert _waiting(client) == (True, [R1, R2])
    assert _left(client, po=PO) == [(R1, "P1-A", "6", "5"), (R2, "P1-A", "4", "5")]


def test_deleting_or_changing_the_invoice_gives_the_quantities_back(client, two_receptions):
    inv = _invoice(client, [_ln("P1-A", "10", "5")])
    assert _waiting(client) == (False, [])
    form = client.get(f"/api/invoices/{inv['id']}").get_json()
    form["lines"][0]["dQuantite"] = "6"
    assert client.put(f"/api/invoices/{inv['id']}", json=form).status_code == 200
    assert _waiting(client) == (True, [R2])
    assert client.delete(f"/api/invoices/{inv['id']}").status_code == 200
    assert _waiting(client) == (True, [R1, R2])


def test_a_named_reception_comes_before_the_lines_without_a_number(client, two_receptions):
    blank = _invoice(client, [_ln("P1-A", "4", "5")])  # taken on the first reception
    assert _left(client, po=PO) == [(R1, "P1-A", "2", "5"), (R2, "P1-A", "4", "5")]
    named = _invoice(client, [_ln("P1-A", "6", "5", R1)], "P1-2")  # names it: the other 4 go to the second one
    assert _waiting(client) == (False, [])
    r = _send(client, [_ln("P1-A", "1", "5", R2)], "P1-3")
    assert (r.status_code, r.get_json()["error"]) == (409, "reception_invoiced")
    client.delete(f"/api/invoices/{named['id']}")
    assert _waiting(client) == (True, [R1, R2])
    client.delete(f"/api/invoices/{blank['id']}")
    assert _left(client, po=PO) == [(R1, "P1-A", "6", "5"), (R2, "P1-A", "4", "5")]


def test_changing_an_invoice_of_receptions_of_two_pos_moves_the_lines_without_a_number(client, two_receptions):
    """An invoice without a PO (its receptions are of two POs) gives a quantity back: the lines of another invoice
    without reception numbers take it, and the last reception waits for an invoice again."""
    _po(client, ("P1-A", "1", "5"), cpo="991002")
    _rec(client, "991013", ("P1-A", "1", "5"), po="991002")
    named = _invoice(client, [_ln("P1-A", "6", "5", R1), _ln("P1-A", "1", "5", "991013")], po="")
    assert named["cNoCommAch"] == ""
    _invoice(client, [_ln("P1-A", "4", "5")], "P1-2")
    assert _waiting(client) == (False, [])
    form = client.get(f"/api/invoices/{named['id']}").get_json()
    form["lines"][0]["dQuantite"] = "2"
    assert client.put(f"/api/invoices/{named['id']}", json=form).status_code == 200
    assert _left(client, po=PO) == [(R2, "P1-A", "4", "5")]
    assert _waiting(client) == (True, [R2])


def test_an_invoice_entered_before_its_goods_bills_them_when_they_come(client):
    _product(client, "P1-A")
    _po(client, ("P1-A", "10", "5"))
    _invoice(client, [_ln("P1-A", "6", "5")])
    assert _waiting(client) == (True, [])
    _rec(client, R1, ("P1-A", "6", "5"))
    assert _waiting(client) == (False, [])
    _rec(client, R2, ("P1-A", "4", "5"))  # the PO waits for an invoice again
    assert _waiting(client) == (True, [R2])


def test_a_reception_billed_before_the_rule_is_not_reopened_by_another_invoice(client, app, two_receptions):
    from powererp import database

    with database.unit_of_work() as s:  # as an older whole invoice, or the data of the start, left it
        s.execute(
            sql("UPDATE receptions SET unbilled = false, unbilled_order = NULL WHERE reception_no = :n"), {"n": R2}
        )
    _invoice(client, [_ln("P1-A", "2", "5")])
    assert _waiting(client) == (True, [R1])


def test_skyai_partial_invoice_without_reception_leaves_the_po_open(client, two_receptions):
    inv = _sky(client, "SKY-P1", [("P1-A", "6", "5", "0")])
    assert inv["cStatut"] == "Posted"
    assert _waiting(client) == (True, [R2])


# ------------------------------------------------------------------ 3. on order


def test_on_order_is_what_is_still_to_receive_whatever_the_invoices(client, app):
    _product(client, "P1-A")
    _po(client, ("P1-A", "10", "5"))
    assert _on_order(app, "P1-A") == 10
    _rec(client, R1, ("P1-A", "6", "5"))
    assert _on_order(app, "P1-A") == 10  # a draft reception: the goods are not in the stock
    _post(client, R1)
    assert _on_order(app, "P1-A") == 4
    _invoice(client, [_ln("P1-A", "6", "5", R1)], status="Posted")
    assert _waiting(client) == (False, [])
    assert _on_order(app, "P1-A") == 4  # invoiced in full so far, and still 4 to come
    _rec(client, R2, ("P1-A", "4", "5"), post=True)
    assert _on_order(app, "P1-A") == 0


def test_an_over_delivery_does_not_hide_another_po(client, app):
    _product(client, "P1-A")
    _po(client, ("P1-A", "10", "5"))
    _po(client, ("P1-A", "7", "5"), cpo="991002")
    _rec(client, R1, ("P1-A", "15", "5"), post=True)
    assert _on_order(app, "P1-A") == 7


def test_closing_the_remainder_of_a_po(client, app):
    _product(client, "P1-A")
    _po(client, ("P1-A", "10", "5"), dFreight="12.00")
    _rec(client, R1, ("P1-A", "6", "5"), post=True)
    before = client.get(f"/api/purchase-orders/{PO}").get_json()
    assert before["lToReceive"] is True and before["lClosed"] is False
    r = client.put(f"/api/purchase-orders/{PO}", json={"lClosed": True, "iVersion": before["iVersion"]})
    assert r.status_code == 200, r.get_json()
    closed = r.get_json()
    changed = {k for k in before if before[k] != closed[k]}
    assert changed == {"lClosed", "cClosedReason", "lToReceive", "iVersion"} and closed["lClosed"] is True
    assert _on_order(app, "P1-A") == 0
    # a save of the form keeps it closed, and it can still be received
    form = {k: v for k, v in closed.items() if k != "lClosed"}
    assert client.put(f"/api/purchase-orders/{PO}", json=form).get_json()["lClosed"] is True
    _rec(client, R2, ("P1-A", "1", "5"), post=True)
    assert client.put(f"/api/purchase-orders/{PO}", json={"lClosed": False}).get_json()["lClosed"] is False
    assert _on_order(app, "P1-A") == 3


# ------------------------------------------------------------------ 4. the currency of a purchase order


def test_a_po_keeps_its_currency_and_its_reception_takes_it(client):
    _product(client, "P1-A")
    assert _po(client, ("P1-A", "10", "8"))["cDevise"] == "CAD"  # the company's
    usd = _po(client, ("P1-A", "10", "8"), cpo="991002", cDevise="usd")
    assert usd["cDevise"] == "USD"
    r = new_po(client, cpo="991003", cSupplierCode="PAPCEN", cDevise="US$")
    assert (r.status_code, r.get_json()["error"], r.get_json()["field"]) == (422, "invalid_value", "cDevise")
    rec = _rec(client, R1, ("P1-A", "10", "8"), po="991002", Devise="")
    assert rec["Devise"] == "USD"
    # decision 0007: not in the stock without its rate, so 8 USD is never a cost of 8 CAD
    r = client.post(f"/api/receptions/{R1}/post")
    assert (r.status_code, r.get_json()["error"]) == (422, "exchange_rate_required")
    rec = client.get(f"/api/receptions/{R1}").get_json()
    assert client.put(f"/api/receptions/{R1}", json={**rec, "dTauxChange": "1.25"}).status_code == 200
    _post(client, R1)
    assert client.get("/api/products/P1-A").get_json()["dAvgCost"] == "10.00"
    form = client.get("/api/purchase-orders/991002").get_json()
    r = client.put("/api/purchase-orders/991002", json={**form, "cDevise": "CAD"})
    assert (r.status_code, r.get_json()["error"], r.get_json()["field"]) == (409, "po_in_use", "cDevise")


def test_the_check_warns_of_another_currency_than_the_po(client):
    _product(client, "P1-A")
    _po(client, ("P1-A", "10", "8"), cDevise="USD")
    _rec(client, R1, ("P1-A", "10", "8"), Devise="CAD")
    warnings = client.post(f"/api/receptions/{R1}/check").get_json()["warnings"]
    assert [(w["code"], w["detail"]) for w in warnings] == [("po_currency", "CAD / USD")]


def test_the_replenishment_makes_one_po_per_currency(client):
    sup = {"cSupplierCode": "PAPCEN", "lPreferred": True}
    _product(client, "P1-CAD", lines=[{**sup, "dPurchasePrice": "4"}])
    _product(client, "P1-USD", lines=[{**sup, "dPurchasePrice": "8", "cCurrency": "USD"}])
    for code in ("P1-CAD", "P1-USD"):
        par = {"cProduct": code, "cWarehouse": "ENT-01", "dReorderPoint": "5", "dMaxQty": "20"}
        assert client.post("/api/stock-params", json=par).status_code == 201
    rows = {r["cProduct"]: r for r in client.get("/api/inventory/replenishment?size=500").get_json()["items"]}
    assert (rows["P1-CAD"]["cCurrency"], rows["P1-USD"]["cCurrency"]) == ("CAD", "USD")
    lines = [{"cProduct": c, "dPurchaseQty": "10", "dUnitCost": rows[c]["dUnitCost"]} for c in ("P1-CAD", "P1-USD")]
    r = client.post("/api/inventory/replenishment/po", json={"cWarehouse": "ENT-01", "lines": lines})
    assert r.status_code == 201, r.get_json()
    created = r.get_json()["purchaseOrders"]
    assert sorted((p["cDevise"], p["lineCount"]) for p in created) == [("CAD", 1), ("USD", 1)]
    for p in created:
        assert client.get(f"/api/purchase-orders/{p['cPO']}").get_json()["cDevise"] == p["cDevise"]


# ------------------------------------------------------------------ 5. the currency of an invoice


def _usd_reception(client):
    _product(client, "P1-A")
    _po(client, ("P1-A", "10", "8"), cDevise="USD")
    _rec(client, R1, ("P1-A", "10", "8"), Devise="USD", dTauxChange="1.25", post=True)
    assert client.get("/api/products/P1-A").get_json()["dAvgCost"] == "10.00"


@pytest.mark.parametrize("rec", [R1, ""])
def test_an_invoice_in_another_currency_is_not_posted(client, rec):
    _usd_reception(client)
    r = _send(client, [_ln("P1-A", "10", "8", rec)], status="Posted", cDevise="CAD")
    assert (r.status_code, r.get_json()) == (
        409,
        {"error": "currency_mismatch", "field": "cDevise", "detail": "CAD / USD"},
    )
    draft = _invoice(client, [_ln("P1-A", "10", "8", rec)], cDevise="CAD")  # saved, with a warning
    assert draft["currencyGap"] == {"cDevise": "CAD", "cExpected": "USD"}
    assert _status(client, draft, "Posted").status_code == 409
    client.put(f"/api/invoices/{draft['id']}", json={**draft, "cDevise": "USD"})
    r = _status(client, draft, "Posted")
    assert r.status_code == 200 and r.get_json()["currencyGap"] is None
    assert client.get("/api/products/P1-A").get_json()["dAvgCost"] == "10.00"


def test_an_invoice_before_the_reception_is_in_the_currency_of_the_po(client):
    _product(client, "P1-A")
    _po(client, ("P1-A", "10", "8"), cDevise="USD")
    r = _send(client, [{"cDescription": "Deposit", "dMontant": "80"}], status="Posted", cDevise="CAD")
    assert (r.status_code, r.get_json()["error"]) == (409, "currency_mismatch")


def test_skyai_invoice_of_a_usd_reception_moves_no_cost(client):
    _usd_reception(client)
    # no reception number, or a code that is not on the reception: the currency is still the reception's
    for n, line in enumerate([("P1-A", "4", "8", "0"), ("p1-a", "6", "8", R1)]):
        inv = _sky(client, f"SKY-U{n}", [line])
        assert (inv["cStatut"], inv["cDevise"]) == ("Posted", "USD")
    p = client.get("/api/products/P1-A").get_json()
    assert (p["dAvgCost"], p["dLastCost"]) == ("10.00", "10.00")


def test_an_older_posted_invoice_in_cad_does_not_adjust_a_usd_reception(client, app):
    """Posted before its USD reception was put in the stock: the price in CAD is not compared with the converted one."""
    from powererp import database

    _product(client, "P1-A")
    _po(client, ("P1-A", "10", "8"), cDevise="USD")
    _rec(client, R1, ("P1-A", "10", "8"), Devise="USD", dTauxChange="1.25")
    inv = _sky(client, "SKY-OLD", [("P1-A", "10", "8", R1)])
    with database.unit_of_work() as s:
        s.execute(sql("UPDATE ap_invoices SET currency = 'CAD' WHERE invoice_no = :n"), {"n": inv["id"]})
    _post(client, R1)
    shown = client.get(f"/api/invoices/{inv['id']}").get_json()
    assert shown["costAdjustments"] == []
    assert [(w["code"], w["detail"]) for w in shown["costWarnings"]] == [("currency_mismatch", "CAD / USD")]
    assert client.get("/api/products/P1-A").get_json()["dAvgCost"] == "10.00"


# ------------------------------------------------------------------ 6. a product at two prices


@pytest.fixture
def two_prices(client):
    _product(client, "P1-A")
    _po(client, ("P1-A", "10", "10"), ("P1-A", "100", "8"))
    _rec(client, R1, ("P1-A", "10", "10"), ("P1-A", "100", "8"), post=True)


def test_the_invoice_proposed_for_two_prices_posts(client, two_prices):
    lines = _billable(client, po=PO)["lines"]
    assert [(ln["dQuantite"], ln["dCoutUnitaire"]) for ln in lines] == [("10", "10"), ("100", "8")]
    inv = _invoice(client, lines[::-1], status="Posted")  # in any order
    assert inv["matchSummary"]["iOk"] == 2
    assert {a["dTotalDiff"] for a in inv["costAdjustments"]} == {"0.00"}


def test_the_second_price_invoiced_first_leaves_the_first_one(client, two_prices):
    _invoice(client, [_ln("P1-A", "100", "8")], status="Posted")
    assert _left(client, po=PO) == [(R1, "P1-A", "10", "10")]
    _invoice(client, [_ln("P1-A", "10", "10", R1)], "P1-2", "Posted")
    assert _waiting(client) == (False, [])


def test_the_quantity_of_one_price_is_not_invoiced_at_the_other(client, two_prices):
    r = _send(client, [_ln("P1-A", "50", "10", R1)], status="Posted")
    assert (r.status_code, r.get_json()["error"]) == (409, "match_failed")
    assert "price / PO 8 (25.00 %)" in r.get_json()["detail"]


# ------------------------------------------------------------------ 7. the price of a reception


def test_a_negative_reception_price_is_refused(client):
    _product(client, "P1-A")
    _po(client, ("P1-A", "10", "5"))
    r = new_reception(client, no=R1, po=PO, Entrepot="ENT-01", lines=[_rec_line("P1-A", "10", "-5")])
    assert (r.status_code, r.get_json()) == (
        422,
        {"error": "negative", "field": "lines", "detail": "line 1: PrixUnitaire"},
    )
    rec = _rec(client, R1, ("P1-A", "10", "5"))
    rec["lines"][0]["PrixUnitaire"] = "-1"
    r = client.put(f"/api/receptions/{R1}", json=rec)
    assert (r.status_code, r.get_json()["error"]) == (422, "negative")


def test_an_older_negative_price_does_not_go_into_the_stock(client, app):
    from powererp import database

    _product(client, "P1-A")
    _po(client, ("P1-A", "10", "5"))
    _rec(client, R1, ("P1-A", "10", "5"))
    with database.unit_of_work() as s:
        s.execute(sql("UPDATE reception_lines SET unit_price = -5 WHERE item_code = 'P1-A'"))
    r = client.post(f"/api/receptions/{R1}/post")
    assert (r.status_code, r.get_json()["error"], r.get_json()["field"]) == (422, "negative", "PrixUnitaire")


@pytest.mark.parametrize("price", ["0", ""])
def test_the_check_warns_of_a_reception_without_a_price(client, price):
    _product(client, "P1-A")
    _po(client, ("P1-A", "10", "5"))
    _rec(client, R1, ("P1-A", "10", price))
    res = client.post(f"/api/receptions/{R1}/check").get_json()
    assert res["ok"] is True
    assert [(w["iLine"], w["code"]) for w in res["warnings"]] == [(1, "zero_price")]


# ------------------------------------------------------------------ 8. the invoice of a reception without its PO


def test_an_invoice_of_a_reception_takes_its_po_and_is_matched(client, two_receptions):
    r = _send(client, [_ln("P1-A", "60", "5", R1)], status="Posted", po="")
    assert (r.status_code, r.get_json()["error"], r.get_json()["detail"]) == (409, "match_failed", "line 1: qty 60 > 6")
    r = _send(client, [_ln("P1-A", "6", "9", R1)], status="Posted", po="")
    assert (r.status_code, r.get_json()["error"]) == (409, "match_failed")
    inv = _invoice(client, [_ln("P1-A", "6", "5", R1)], status="Posted", po="")
    assert inv["cNoCommAch"] == PO and inv["matchSummary"]["iOk"] == 1


def test_an_invoice_of_receptions_of_two_pos_is_matched_with_each(client):
    _product(client, "P1-A")
    _po(client, ("P1-A", "6", "5"))
    _po(client, ("P1-A", "4", "7"), cpo="991002")
    _rec(client, R1, ("P1-A", "6", "5"))
    _rec(client, R2, ("P1-A", "4", "7"), po="991002")
    r = _send(client, [_ln("P1-A", "6", "5", R1), _ln("P1-A", "5", "7", R2)], status="Posted", po="")
    assert (r.status_code, r.get_json()["detail"]) == (409, "line 2: qty 5 > 4")
    inv = _invoice(client, [_ln("P1-A", "6", "5", R1), _ln("P1-A", "4", "7", R2)], status="Posted", po="")
    assert inv["cNoCommAch"] == "" and inv["matchSummary"]["iOk"] == 2


# ------------------------------------------------------------------ 9. the versions


def _documents(client):
    _product(client, "P1-A")
    _po(client, ("P1-A", "10", "5"))
    _rec(client, R1, ("P1-A", "6", "5"))
    inv = _invoice(client, [_ln("P1-A", "1", "5", R1)])
    return {
        "/api/purchase-orders/" + PO: "cReference",
        "/api/receptions/" + R1: "Commentaires",
        f"/api/invoices/{inv['id']}": "cNoFacture",
        "/api/suppliers/PAPCEN": "cCity",
    }


def test_an_older_form_does_not_overwrite_a_document(client):
    for url, field in _documents(client).items():
        r = client.get(url)
        old = r.get_json()
        n = old["iVersion"]
        assert n >= 1 and r.headers["ETag"] == f'"{n}"', url
        saved = client.put(url, json={**old, field: "V2"})
        assert saved.status_code == 200 and saved.get_json()["iVersion"] == n + 1, (url, saved.get_json())
        stale = client.put(url, json={**old, field: "V1"})
        want = {"error": "stale_version", "field": "iVersion", "detail": str(n + 1)}
        assert (stale.status_code, stale.get_json()) == (409, want), url
        body = {k: v for k, v in old.items() if k != "iVersion"}
        assert client.put(url, json=body, headers={"If-Match": f'"{n}"'}).status_code == 409, url
        # without a version: accepted, as before
        assert client.put(url, json={**body, field: "V3"}).get_json()["iVersion"] == n + 2, url


def test_an_approved_invoice_does_not_go_back_to_draft_by_an_old_form(client):
    inv = _invoice(client, [_ln("P1-FREE", "1", "5")], po="")
    old = client.get(f"/api/invoices/{inv['id']}").get_json()
    assert _status(client, inv, "Approved").status_code == 200
    r = client.put(f"/api/invoices/{inv['id']}", json=old)  # cStatut: Draft
    assert (r.status_code, r.get_json()["error"]) == (409, "stale_version")
    assert client.get(f"/api/invoices/{inv['id']}").get_json()["cStatut"] == "Approved"


def test_the_billing_and_the_stock_and_the_version(client):
    """An invoice of the PO and its reception does not make their open forms stale; the entry into the stock does."""
    _product(client, "P1-A")
    _po(client, ("P1-A", "6", "5"))
    _rec(client, R1, ("P1-A", "6", "5"))
    forms = {u: client.get(u).get_json() for u in (f"/api/purchase-orders/{PO}", f"/api/receptions/{R1}")}
    _invoice(client, [_ln("P1-A", "6", "5", R1)])
    for url, form in forms.items():
        assert client.put(url, json=form).status_code == 200, url
    before = client.get(f"/api/receptions/{R1}").get_json()["iVersion"]
    _post(client, R1)
    assert client.get(f"/api/receptions/{R1}").get_json()["iVersion"] == before + 1


# ------------------------------------------------------------------ 10. the feeds


def test_the_feeds_have_no_new_key(client):
    _product(client, "P1-A")
    _po(client, ("P1-A", "10", "5"), cDevise="USD")
    _rec(client, R1, ("P1-A", "6", "5"), Devise="USD", dTauxChange="1.25")
    client.put(f"/api/purchase-orders/{PO}", json={"lClosed": True})
    for path in (
        "getUnbilledPO.p?COMPANY=MA2",
        "getUnbilledReceiving.p?COMPANY=MA2",
        f"getPODetails.p?COMPANY=MA2&PO={PO}",
        f"getReceivingDetails.p?COMPANY=MA2&NoReception={R1}",
        "getSupplierTerm.p?COMPANY=MA2",
    ):
        r = client.get(f"{PW}/{path}")
        assert r.status_code == 200, path
        xml = r.get_data(as_text=True)
        for key in ("iVersion", "lClosed", "cClosedReason", "cDevise", "lToReceive", "version"):
            assert f"<{key}>" not in xml, (path, key)


# ------------------------------------------------------------------ after the review: currency, closing, charges


def test_a_save_without_a_currency_keeps_the_one_of_the_reception(client):
    _product(client, "P1-A")
    _po(client, ("P1-A", "10", "8"), cDevise="USD")
    _po(client, ("P1-A", "10", "8"), cpo="991002", cDevise="CAD")
    rec = _rec(client, R1, ("P1-A", "10", "8"), Devise="USD", dTauxChange="1.25")
    body = {k: v for k, v in rec.items() if k not in ("Devise", "iVersion", "dTauxChange")}
    kept = client.put(f"/api/receptions/{R1}", json=body).get_json()
    assert (kept["Devise"], kept["dTauxChange"]) == ("USD", "1.25")
    moved = client.put(f"/api/receptions/{R1}", json={**body, "NoBonCommande": "991002"}).get_json()
    assert (moved["Devise"], moved["dTauxChange"]) == ("CAD", "")


def _migration():
    path = Path(__file__).parent.parent / "migrations/versions/0069_purchasing_versions_currency_closed.py"
    spec = importlib.util.spec_from_file_location("m0069", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# The rule written the plain way (one sub-query per order), to compare the grouped one with
PLAIN_CLOSE = """
SELECT p.po_no FROM purchase_orders p
WHERE p.has_detail
  AND NOT EXISTS (
    SELECT 1 FROM receptions r WHERE r.company_id = p.company_id AND r.po_no = p.po_no AND r.stock_posted)
  AND (NOT p.unbilled OR (
    EXISTS (SELECT 1 FROM receptions r WHERE r.company_id = p.company_id AND r.po_no = p.po_no)
    AND NOT EXISTS (
      SELECT 1
      FROM (SELECT upper(l.product_code) AS product, sum(l.quantity) AS qty FROM purchase_order_lines l
            WHERE l.parent_id = p.id AND l.product_code <> '' GROUP BY 1) o
      WHERE o.qty > (
        SELECT coalesce(sum(rl.qty_received), 0) FROM reception_lines rl JOIN receptions r ON r.id = rl.parent_id
        WHERE r.company_id = p.company_id AND r.po_no = p.po_no AND upper(rl.item_code) = o.product))))
"""


def _load(rng, count, day):
    """`count` POs with lines, receptions (posted or not) and flags at random; {PO: its latest date}."""
    from powererp.modules.purchasing import repository as repo

    details, unbilled, recs, last = [], [], [], {}
    for i in range(count):
        cpo, on = f"7{i:06d}", day(rng)
        lines = [_po_line(rng.choice("AaBC"), str(rng.randint(1, 3)), "5", n) for n in range(rng.randint(0, 3))]
        head = {"cSupplierCode": "PAPCEN", "dOrderDate": on}
        details.append({"COMPANY": "MA2", "cPO": cpo, "ttPOheader": head, "ttPOdetail": lines})
        last[cpo] = on
        if rng.random() < 0.7:
            unbilled.append({"COMPANY": "MA2", "cPO": cpo, "cSupplierCode": "PAPCEN"})
        for n in range(rng.randint(0, 2)):
            arts = [{"CodeArticle": rng.choice("ABbC"), "QuantiteRecue": str(rng.randint(1, 4))} for _ in range(3)]
            rec = {"NoReception": f"{7 + n}{i:06d}", "NoBonCommande": cpo, "COMPANY": "MA2", "DateReception": day(rng)}
            recs.append({**rec, "lStockPosted": rng.random() < 0.2, "Articles": arts})
            last[cpo] = max(last[cpo], rec["DateReception"])
    repo.po_replace_all(details, unbilled)
    repo.rec_replace_all(recs, [])
    return last


def _closed(session, reason):
    q = sql("SELECT po_no FROM purchase_orders WHERE closed AND closed_reason = :r")
    return set(session.execute(q, {"r": reason}).scalars())


def test_the_migration_closes_what_is_received_or_invoiced_and_older_than_90_days(client, app):
    from powererp import database

    with database.unit_of_work() as s:
        today = s.execute(sql("SELECT current_date")).scalar_one()  # the day of the database, not of this computer
        limit = (today - timedelta(days=90)).isoformat()
        last = _load(random.Random(7), 400, lambda r: (today - timedelta(days=r.randint(60, 200))).isoformat())
        plain = set(s.execute(sql(PLAIN_CLOSE)).scalars())
        assert _closed(s, "import") == plain  # the start-up data: no limit of age
        s.execute(sql("UPDATE purchase_orders SET closed = NULL, closed_reason = NULL"))
        s.execute(sql(_migration().CLOSE))
        old = {cpo for cpo in plain if last[cpo] < limit}
        assert _closed(s, "migration") == old
        assert 20 < len(old) < len(plain)


def test_a_recent_invoice_keeps_an_old_po_open(client, app, two_receptions):
    from powererp import database

    _invoice(client, [_ln("P1-A", "10", "5")], dDateFacture=date.today().isoformat())
    old = {"d": date.today() - timedelta(days=200)}
    with database.unit_of_work() as s:
        s.execute(sql("UPDATE purchase_orders SET order_date = :d, creation_date = :d"), old)
        s.execute(sql("UPDATE receptions SET reception_date = :d, unb_reception_date = :d"), old)
        s.execute(sql(_migration().CLOSE))
        assert PO not in _closed(s, "migration")
        s.execute(sql("UPDATE ap_invoices SET invoice_date = :d, po_no = '' "), old)  # known by its lines only
        s.execute(sql(f"UPDATE ap_invoice_lines SET reception_no = '{R1}' WHERE product_code = 'P1-A'"))
        s.execute(sql(_migration().CLOSE))
        assert PO in _closed(s, "migration")


def test_closing_thousands_of_orders_is_not_quadratic(client, app):
    from powererp import database

    with database.unit_of_work() as s:
        for q in (  # 6,000 orders of 3 lines, received in full on paper
            """INSERT INTO purchase_orders (company_id, branch_id, po_no, has_detail, unbilled, order_date)
               SELECT company_id, branch_id, 'T' || i, true, true, '2020-01-01'
               FROM (SELECT company_id, branch_id FROM purchase_orders LIMIT 1) one, generate_series(1, 6000) i""",
            """INSERT INTO purchase_order_lines (parent_id, line_no, product_code, quantity)
               SELECT id, n, 'P' || n, 10 FROM purchase_orders, generate_series(1, 3) n WHERE po_no LIKE 'T%'""",
            """INSERT INTO receptions (company_id, branch_id, reception_no, po_no, has_detail, reception_date)
               SELECT company_id, branch_id, po_no, po_no, true, '2020-01-01' FROM purchase_orders WHERE po_no LIKE 'T%'""",
            """INSERT INTO reception_lines (parent_id, line_no, item_code, qty_received)
               SELECT id, n, 'P' || n, 10 FROM receptions, generate_series(1, 3) n WHERE po_no LIKE 'T%'""",
        ):
            s.execute(sql(q))
        assert s.execute(sql("SELECT 1 FROM pg_indexes WHERE indexname = 'ix_receptions_po'")).first()
        s.execute(sql("DROP INDEX ix_receptions_po"))  # until the rollback: the query must not depend on it
        s.execute(sql("ANALYZE"))
        start = time.monotonic()
        s.execute(sql(_migration().CLOSE))
        took = time.monotonic() - start
        closed = len(_closed(s, "migration"))
        s.rollback()
        print("CLOSE", took)
        assert took < 3
        assert closed >= 6000


def _close_by_migration(cpo=PO):
    from powererp import database

    with database.unit_of_work() as s:
        s.execute(sql("UPDATE purchase_orders SET order_date = '2020-01-01', creation_date = '2020-01-01'"))
        s.execute(sql("UPDATE receptions SET reception_date = '2020-01-01', unb_reception_date = '2020-01-01'"))
        s.execute(sql(_migration().CLOSE))
        assert cpo in _closed(s, "migration")


@pytest.fixture
def received_on_paper(client):
    """PO 991001: 100 P1-A, received in full on a reception never put in the stock; closed by the migration."""
    _product(client, "P1-A")
    _po(client, ("P1-A", "100", "5"))
    _rec(client, R1, ("P1-A", "100", "5"))
    _close_by_migration()


def _po_now(client):
    po = client.get(f"/api/purchase-orders/{PO}").get_json()
    return po["lClosed"], po["cClosedReason"]


def test_a_reception_corrected_then_posted_gives_the_right_quantity_on_order(client, app, received_on_paper):
    assert _on_order(app, "P1-A") == 0
    form = client.get(f"/api/receptions/{R1}").get_json()
    form = client.put(f"/api/receptions/{R1}", json={**form, "Commentaires": "x"}).get_json()
    assert _po_now(client) == (True, "migration")  # nothing received changed
    form["lines"][0]["QuantiteRecue"] = "60"
    assert client.put(f"/api/receptions/{R1}", json=form).status_code == 200
    assert _po_now(client) == (False, "")
    _post(client, R1)
    assert _on_order(app, "P1-A") == 40


def test_posting_the_reception_of_a_po_closed_by_the_migration(client, app, received_on_paper):
    _post(client, R1)
    assert _po_now(client) == (False, "") and _on_order(app, "P1-A") == 0


def test_deleting_the_reception_of_a_po_closed_by_the_migration(client, app, received_on_paper):
    assert client.delete(f"/api/receptions/{R1}").status_code == 200
    assert _po_now(client) == (False, "") and _on_order(app, "P1-A") == 100


def test_a_new_reception_of_a_po_closed_by_the_migration(client, app, received_on_paper):
    _rec(client, R2, ("P1-A", "1", "5"))
    assert _po_now(client) == (False, "")


def test_a_po_closed_by_a_person_stays_closed(client, app, received_on_paper):
    # a save of the form keeps the reason; the button makes it the person's
    form = client.get(f"/api/purchase-orders/{PO}").get_json()
    assert client.put(f"/api/purchase-orders/{PO}", json=form).get_json()["cClosedReason"] == "migration"
    client.put(f"/api/purchase-orders/{PO}", json={"lClosed": False})
    client.put(f"/api/purchase-orders/{PO}", json={"lClosed": True})
    assert _po_now(client) == (True, "user")
    _post(client, R1)
    assert _po_now(client) == (True, "user")
    rows = client.get("/api/purchase-orders?f_lClosed=true&size=500").get_json()["items"]
    assert PO in {r["cPO"] for r in rows} and all(r["lClosed"] for r in rows)


def test_a_reception_a_posted_invoice_names_is_not_deleted(client):
    _product(client, "P1-A")
    _po(client, ("P1-A", "10", "5"))
    _rec(client, R1, ("P1-A", "10", "5"))
    inv = _invoice(client, [_ln("P1-A", "10", "5", R1)])
    assert _status(client, inv, "Posted").status_code == 200
    r = client.delete(f"/api/receptions/{R1}")
    assert (r.status_code, r.get_json()["error"], r.get_json()["detail"]) == (409, "in_use", "P1-1")
    assert client.get(f"/api/receptions/{R1}").status_code == 200


def test_a_reception_a_draft_invoice_names_is_deleted(client):
    _product(client, "P1-A")
    _po(client, ("P1-A", "10", "5"))
    _rec(client, R1, ("P1-A", "10", "5"))
    _invoice(client, [_ln("P1-A", "10", "5", R1)])
    assert client.delete(f"/api/receptions/{R1}").status_code == 200


@pytest.mark.parametrize("rec", [R1, ""])
@pytest.mark.parametrize("po", ["", PO])
def test_a_charge_that_is_not_on_the_po_is_not_checked(client, two_receptions, rec, po):
    _product(client, "P1-FRT", lStocked=False)
    _product(client, "P1-B")
    lines = [_ln("P1-A", "6", "5", R1), _ln("P1-FRT", "1", "30", rec)]
    draft = _invoice(client, lines, po=po)
    assert draft["cNoCommAch"] == PO
    assert [i["code"] for i in draft["lines"][1]["match"]["issues"]] == ["not_checked", "not_on_po"]
    assert (draft["matchSummary"]["iChecked"], draft["matchSummary"]["iOk"]) == (1, 1)
    form = client.get(f"/api/invoices/{draft['id']}").get_json()
    assert client.post("/api/invoices/calc", json=form).get_json()["matchSummary"]["iBlocking"] == 0
    assert _status(client, draft, "Posted").status_code == 200
    # goods that were not received, and an unknown code, are still refused
    r = _send(client, [_ln("P1-A", "1", "5", R2), _ln("P1-B", "1", "30", R2)], "P1-2", "Posted", po="")
    assert (r.status_code, r.get_json()["error"]) == (409, "match_failed")
    r = _send(client, [_ln("P1-A", "1", "5", R2), _ln("P1-NOPE", "1", "30")], "P1-3", "Posted")
    assert (r.status_code, r.get_json()["error"]) == (409, "match_failed")


def test_a_charge_that_is_ordered_stays_matched(client):
    _product(client, "P1-A")
    _product(client, "P1-FRT", lStocked=False)
    _po(client, ("P1-A", "10", "5"), ("P1-FRT", "1", "30"))
    _rec(client, R1, ("P1-A", "10", "5"))
    # ordered, not received: refused; the price of the PO counts
    r = _send(client, [_ln("P1-FRT", "1", "30")], "P1-2", "Posted")
    assert (r.status_code, r.get_json()["error"], r.get_json()["detail"]) == (409, "match_failed", "line 1: qty 1 > 0")


def test_the_average_cost_of_an_adjustment_is_shown_with_4_decimals():
    from powererp.modules.purchasing.cost_adjustment import row_view

    row = dict.fromkeys(
        ("invoice_no", "invoice_line", "reception_no", "reception_line", "product", "cost_method"), "1"
    ) | dict.fromkeys(
        ("qty", "invoice_price", "exchange_rate", "invoice_unit_cost", "booked_unit_cost", "unit_diff", "total_diff"), 1
    )
    view = row_view({**row, "stock_qty": 1, "stock_amount": 1, "amount": 1, "avg_before": "3.3333333333"})
    assert (view["dAvgBefore"], view["dAvgAfter"]) == ("3.3333", "")


@pytest.mark.parametrize(
    ("given", "code", "kept"),
    [("2037-06-30", "lot_expiry_kept", "2037-03-31"), ("2037-01-31", "lot_expiry_earlier", "2037-01-31")],
)
def test_the_expiry_date_the_stock_keeps_is_the_one_of_the_line(client, given, code, kept):
    """A lot already in stock with another expiry date (decision 0048): the earlier date is on the reception line and on
    its movement, and the check and the entry into the stock say so."""
    _product(client, "P1-LOT", lLotControl=True, lExpiryControl=True, iShelfLifeDays=10)
    _po(client, ("P1-LOT", "10", "5"))
    for no, expiry in ((R1, "2037-03-31"), (R2, given)):
        lines = [{**_rec_line("P1-LOT", "5", "5"), "cLot": "L1", "dExpiry": expiry}]
        assert new_reception(client, no=no, po=PO, Entrepot="ENT-01", lines=lines).status_code == 201
        if no == R1:
            _post(client, R1)
    told = [{"iLine": 1, "cProduct": "P1-LOT", "code": code, "detail": "2037-03-31"}]
    assert client.post(f"/api/receptions/{R2}/check").get_json()["warnings"] == told
    r = client.post(f"/api/receptions/{R2}/post")
    assert r.status_code == 200, r.get_json()
    done = r.get_json()
    assert (done["warnings"], done["entries"][0]["dExpiry"]) == (told, kept)
    saved = client.get(f"/api/receptions/{R2}").get_json()
    assert (saved["lines"][0]["dExpiry"], saved["movements"][0]["dExpiry"]) == (kept, kept)


def _save_rec(client, no, **over):
    form = client.get(f"/api/receptions/{no}").get_json()
    qty = over.pop("qty", None)
    if qty is not None:
        form["lines"][0]["QuantiteRecue"] = qty
    return client.put(f"/api/receptions/{no}", json={**form, **over})


@pytest.mark.parametrize("status", ["Posted", "Paid"])
def test_a_reception_keeps_what_a_posted_invoice_bills_of_it(client, status):
    """10 received and invoiced, corrected to 1, then 9 received again: 19 were invoiced for 10."""
    _product(client, "P1-A")
    _po(client, ("P1-A", "10", "5"))
    _po(client, ("P1-A", "10", "5"), cpo="991002")
    _rec(client, R1, ("P1-A", "10", "5"))
    inv = _invoice(client, [_ln("P1-A", "8", "5", R1)], status="Posted")
    if status == "Paid":
        assert _status(client, inv, "Paid").status_code == 200
    for change in (
        {"qty": "7"},
        {"lines": [_rec_line("P1-FREE", "10", "5")]},
        {"NoBonCommande": "991002"},
    ):
        r = _save_rec(client, R1, **change)
        assert (r.status_code, r.get_json().get("error"), r.get_json().get("detail")) == (409, "in_use", "P1-1")
    assert client.get(f"/api/receptions/{R1}").get_json()["lines"][0]["QuantiteRecue"] == "10"
    for change in ({"qty": "8"}, {"qty": "12"}, {"Commentaires": "x"}):  # not below what is invoiced
        r = _save_rec(client, R1, **change)
        assert r.status_code == 200, r.get_json()


def test_a_reception_invoiced_above_what_it_received_can_still_be_corrected(client):
    """SkyAI's invoices are not refused: the quantity may be raised or left, not lowered."""
    _product(client, "P1-A")
    _po(client, ("P1-A", "10", "5"))
    _rec(client, R1, ("P1-A", "4", "5"))
    _sky(client, "SKY-OVER", [("P1-A", "10", "5", R1)])
    assert _save_rec(client, R1, Commentaires="x").status_code == 200
    assert _save_rec(client, R1, qty="6").status_code == 200
    assert _save_rec(client, R1, qty="5").status_code == 409


def test_a_draft_invoice_does_not_hold_the_reception(client, two_receptions):
    _invoice(client, [_ln("P1-A", "6", "5", R1)])
    assert _save_rec(client, R1, qty="1").status_code == 200


def test_a_reception_moved_to_another_po_meanwhile_is_a_conflict(client, two_receptions, monkeypatch):
    """Another request moves the reception between the lock of its PO and its own: that PO is not locked."""
    from powererp import database
    from powererp.modules.purchasing import repository as repo

    _po(client, ("P1-A", "10", "5"), cpo="991002")
    form = client.get(f"/api/receptions/{R1}").get_json()
    form.pop("iVersion")
    lock = repo.rec_lock

    def moved_first(no):
        move = sql("UPDATE receptions SET po_no = '991002', unb_po_no = '991002' WHERE reception_no = :n")
        database.current().execute(move, {"n": str(no)})
        return lock(no)

    monkeypatch.setattr(repo, "rec_lock", moved_first)
    r = client.put(f"/api/receptions/{R1}", json=form)
    assert (r.status_code, r.get_json().get("error"), r.get_json().get("field")) == (409, "conflict", "NoBonCommande")


# ------------------------------------------------------------------ very cheap goods in a foreign currency (0048)

USD = {"Devise": "USD", "dTauxChange": "1.3719"}


def _total(rows, field):
    return sum((Decimal(r[field]) for r in rows), Decimal(0))


def _movements(client, code):
    rows = client.get(f"/api/stock-movements?q={code}&size=500").get_json()["items"]
    return [m for m in rows if m["cProduct"] == code]


def _stock_value(client, code):
    """The value of the stock, once checked: it is the sum of the movements and of the variances of the product."""
    rows = client.get(f"/api/inventory/valuation?q={code}").get_json()["items"]
    value = _total([r for r in rows if r["cProduct"] == code], "dValue")
    found = client.get(f"/api/v1/inventory/value-variances?product={code}&size=500").get_json()["items"]
    assert _total(_movements(client, code), "dValue") - _total(found, "dVariance") == value
    return value


def _usd_invoice(client, lines, number="P1-1"):
    return _invoice(client, lines, number, "Posted", cDevise="USD")["costAdjustments"]


def _cents(value):
    return Decimal(value).quantize(Decimal("0.01"), ROUND_HALF_UP)


@pytest.mark.parametrize("method", ["avg", "std"])
def test_cheap_goods_in_usd_keep_their_value(client, method):
    """1,000,000 at 0.0012 USD x 1.3719 = 1,646.28, not 1,000,000 x 0.0016."""
    _product(client, "P1-USD", cCostMethod=method, dStdCost="0.0015" if method == "std" else "")
    _po(client, ("P1-USD", "1000000", "0.0012"), cDevise="USD")
    _rec(client, R1, ("P1-USD", "1000000", "0.0012"), **USD)
    assert client.post(f"/api/receptions/{R1}/check").get_json()["entries"][0]["dUnitCost"] == "0.0016"
    _post(client, R1)
    [mv] = _movements(client, "P1-USD")
    assert (mv["dUnitCost"], mv["dValue"]) == ("0.0016", "1646.28")
    assert _stock_value(client, "P1-USD") == Decimal("1646.28" if method == "avg" else "1500")
    [a] = _usd_invoice(client, [_ln("P1-USD", "400000", "0.0012", R1)])
    assert (a["dTotalDiff"], a["dInvoiceUnitCost"], a["dBookedUnitCost"], a["iMovement"]) == (
        "0.00",
        "0.0016",
        "0.0016",
        "",
    )
    assert len(_movements(client, "P1-USD")) == 1
    # the rest at another price: 600,000 x 0.00121 x 1.3719 = 996.00, booked 987.77
    [a] = _usd_invoice(client, [_ln("P1-USD", "600000", "0.00121", R1)], "P1-2")
    assert a["dTotalDiff"] == "8.23"
    assert (a["dStockAmount"], a["dAmount"]) == (("8.23", "0.00") if method == "avg" else ("0.00", "8.23"))
    assert _stock_value(client, "P1-USD") == Decimal("1654.51" if method == "avg" else "1500")


def test_partial_invoices_at_another_price_share_the_value_booked(client):
    _product(client, "P1-USD")
    _po(client, ("P1-USD", "1000000", "0.0012"), cDevise="USD")
    _rec(client, R1, ("P1-USD", "1000000", "0.0012"), post=True, **USD)
    found, billed = [], Decimal(0)
    for n, qty in enumerate(("333333", "333333", "333334")):
        found += _usd_invoice(client, [_ln("P1-USD", qty, "0.00121", R1)], f"P1-{n}")
        billed += _cents(_cents(Decimal(qty) * Decimal("0.00121")) * Decimal("1.3719"))
    assert _total(found, "dTotalDiff") == billed - Decimal("1646.28")
    assert _stock_value(client, "P1-USD") == billed


def test_a_price_of_more_than_4_decimals_is_booked_and_billed_whole(client):
    _product(client, "P1-USD")
    _po(client, ("P1-USD", "1000000", "0.00123"), cDevise="USD")
    _rec(client, R1, ("P1-USD", "1000000", "0.00123"), post=True, **USD)
    assert _stock_value(client, "P1-USD") == Decimal("1687.44")
    [a] = _usd_invoice(client, [_ln("P1-USD", "1000000", "0.00123", R1)])
    assert (a["dTotalDiff"], a["iMovement"]) == ("0.00", "")


@pytest.fixture
def booked_at_4_decimals(monkeypatch):
    """The receptions of the test enter the stock at a cost rounded to 4 decimals, as before decision 0048."""
    from powererp.core.values import unit_cost
    from powererp.modules.purchasing.receiving import ReceptionStockService

    exact = ReceptionStockService._payload

    def rounded(self, rec, e):
        payload = exact(self, rec, e)
        return {**payload, "dUnitCost": unit_cost(payload["dUnitCost"])}

    monkeypatch.setattr(ReceptionStockService, "_payload", rounded)


def test_an_old_reception_at_two_prices_is_matched_to_the_line_of_the_price(client, booked_at_4_decimals):
    """The rounding of both lines is over one cent: the invoice at 10.01 still goes to the line at 10.01."""
    lines = (("P1-TWO", "1000", "1.00"), ("P1-TWO", "1000", "10.01"))
    _product(client, "P1-TWO")
    _po(client, *lines, cDevise="USD")
    _rec(client, R1, *lines, post=True, **USD)
    out = {"cType": "OUT", "cProduct": "P1-TWO", "dQty": "1900", "cWarehouse": "ENT-01", "cLocation": "REC-01"}
    assert client.post("/api/stock-movements", json=out).status_code == 201
    [dear] = _usd_invoice(client, [_ln("P1-TWO", "1000", "10.01", R1)], "P1-1")
    [cheap] = _usd_invoice(client, [_ln("P1-TWO", "1000", "1.00", R1)], "P1-2")
    assert (dear["iReceptionLine"], cheap["iReceptionLine"]) == (2, 1)
    assert abs(Decimal(dear["dTotalDiff"])) <= Decimal("0.05") and abs(Decimal(cheap["dTotalDiff"])) <= Decimal("0.05")
    _stock_value(client, "P1-TWO")


def test_a_reception_booked_at_4_decimals_gets_back_what_the_rounding_took(client, booked_at_4_decimals):
    """Receptions put in the stock before decision 0048: compared with the value of their movement. Nothing for an
    ordinary quantity; for 1,000,000 units the 46.28 the stock never had, never more than half of 0.0001 a unit."""
    lines = (("P1-OLD", "10", "12.35"), ("P1-USD", "1000000", "0.0012"))
    for code, _qty, _price in lines:
        _product(client, code)
    _po(client, *lines, cDevise="USD")
    _rec(client, R1, *lines, post=True, **USD)
    assert _stock_value(client, "P1-USD") == Decimal("1600.00")
    old, cheap = _usd_invoice(client, [_ln(*ln, R1) for ln in lines])
    assert (old["dTotalDiff"], old["iMovement"]) == ("0.00", "")
    assert (cheap["dTotalDiff"], cheap["dStockAmount"]) == ("46.28", "46.28")
    assert _stock_value(client, "P1-USD") == Decimal("1646.28")


@pytest.mark.parametrize("seed", range(8))
def test_random_usd_receptions_and_invoices_keep_the_value_of_the_stock(client, seed):
    rnd = random.Random(seed)
    method = ("avg", "std")[seed % 2]
    _product(client, "P1-RND", cCostMethod=method, dStdCost="0.0149" if method == "std" else "")
    recs = []
    for no in (R1, R2):
        qty = rnd.choice([1, 7, 333, 12_345, 1_000_000])
        recs.append((no, qty, Decimal(rnd.randint(1, 30_000)) / 1_000_000))
    _po(client, *(("P1-RND", str(q), str(p)) for _no, q, p in recs), cDevise="USD")
    for no, qty, price in recs:
        _rec(client, no, ("P1-RND", str(qty), f"{price:f}"), post=True, **USD)
        value = _cents(qty * price * Decimal("1.3719"))
        mv = next(m for m in _movements(client, "P1-RND") if m["cDocNo"] == no)
        assert abs(Decimal(mv["dValue"]) - value) <= Decimal("0.01")  # the cent of the average already in stock
        _stock_value(client, "P1-RND")
        half = qty // 2
        for n, part in enumerate(q for q in (half, qty - half) if q):
            [a] = _usd_invoice(client, [_ln("P1-RND", str(part), f"{price:f}", no)], f"{no}-{n}")
            assert (a["dTotalDiff"], a["iMovement"]) == ("0.00", "")
            _stock_value(client, "P1-RND")
