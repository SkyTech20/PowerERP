"""Sales invoices and credit notes: what the review found (docs/decisions/0003, 0004, 0013, 0017).

- the post locks the draft and checks its status on the locked copy (two posts, a PUT / DELETE racing a post);
- the numbers are unique per type in the table;
- a credit note never pays back more than the invoice (price, quantity, two credit notes at the same time), is not
  dated before it, and the credit notes of an invoice add up to it to the cent;
- a missing tax rate is an error (the preview only warns);
- a posted invoice prints what it printed when it was posted; prices print with their decimals;
- the list is paged by the database.
"""

from __future__ import annotations

import threading
import time

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from powererp import database
from tests.conftest import API_KEY

DAY = "2026-11-23"


def _client(app):
    c = app.test_client()
    c.environ_base["HTTP_X_API_KEY"] = API_KEY
    return c


def draft(client, lines, **over):
    body = {"cCustomer": "HOTEL-LAURIER", "dDate": DAY, "lines": lines, **over}
    r = client.post("/api/sales-invoices", json=body)
    assert r.status_code == 201, r.get_json()
    return r.get_json()


def posted(client, lines, **over):
    no = draft(client, lines, **over)["iNo"]
    r = client.post(f"/api/sales-invoices/{no}/post")
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def credit(client, inv, lines, **over):
    body = {"cType": "credit", "cOrigInvoice": inv["cInvoiceNo"], "dDate": DAY, "lines": lines, **over}
    r = client.post("/api/sales-invoices", json=body)
    assert r.status_code == 201, r.get_json()
    return r.get_json()


def on_hand(client, product):
    rows = client.get(f"/api/inventory/stock?q={product}&size=100").get_json()["items"]
    return sum(float(r["dQtyOnHand"]) for r in rows if r["cProduct"] == product)


def in_thread(fn):
    out: dict = {}
    t = threading.Thread(target=lambda: out.setdefault("r", fn()))
    t.start()
    return t, out


def _held(no):
    """Another transaction holding the row of the invoice (as a post in progress would)."""
    con = database.engine.connect()
    con.execute(text("SELECT 1 FROM sales_invoices WHERE no = :n FOR UPDATE"), {"n": no})
    return con


# ---------------------------------------------------------------- C1: one post, the draft locked


def test_two_posts_at_the_same_time_post_once(app, client):
    no = draft(client, [{"cProduct": "TUBE-T8", "dQty": "4"}])["iNo"]
    before = on_hand(client, "TUBE-T8")
    barrier = threading.Barrier(2)

    def post():
        c = _client(app)
        barrier.wait()
        return c.post(f"/api/sales-invoices/{no}/post")

    runs = [in_thread(post) for _ in range(2)]
    for t, _out in runs:
        t.join(30)
    codes = sorted(out["r"].status_code for _t, out in runs)
    assert codes == [200, 409], [out["r"].get_json() for _t, out in runs]
    assert on_hand(client, "TUBE-T8") == before - 4  # the stock went out once
    inv = client.get(f"/api/sales-invoices/{no}").get_json()
    assert inv["cStatus"] == "posted" and inv["cInvoiceNo"]


def test_the_post_waits_for_the_lock_of_the_draft(app, client):
    no = draft(client, [{"cProduct": "TUBE-T8", "dQty": "1"}])["iNo"]
    con = _held(no)
    t, out = in_thread(lambda: _client(app).post(f"/api/sales-invoices/{no}/post"))
    time.sleep(0.5)
    assert t.is_alive()  # waiting for the row
    con.rollback()
    con.close()
    t.join(30)
    assert out["r"].status_code == 200, out["r"].get_json()


@pytest.mark.parametrize("method", ["put", "delete"])
def test_a_change_racing_a_post_sees_it_posted(app, client, method):
    no = draft(client, [{"cProduct": "TUBE-T8", "dQty": "1"}])["iNo"]
    con = _held(no)  # a post in progress
    c = _client(app)
    call = (lambda: c.put(f"/api/sales-invoices/{no}", json={"cNotes": "x"})) if method == "put" else None
    call = call or (lambda: c.delete(f"/api/sales-invoices/{no}"))
    t, out = in_thread(call)
    time.sleep(0.5)
    assert t.is_alive()
    con.execute(text("UPDATE sales_invoices SET status = 'posted', invoice_no = '987654' WHERE no = :n"), {"n": no})
    con.commit()  # the post ends: the change re-checks the status on the locked row
    con.close()
    t.join(30)
    r = out["r"]
    assert (r.status_code, r.get_json()["error"]) == (409, "posted")
    assert client.get(f"/api/sales-invoices/{no}").get_json()["cStatus"] == "posted"


def test_a_number_is_given_once_per_type(client):
    inv = posted(client, [{"cProduct": "TUBE-T8", "dQty": "1"}])
    other = draft(client, [{"cProduct": "TUBE-T8", "dQty": "1"}])["iNo"]
    with pytest.raises(IntegrityError):
        with database.engine.begin() as con:
            con.execute(
                text("UPDATE sales_invoices SET status = 'posted', invoice_no = :x WHERE no = :n"),
                {"x": inv["cInvoiceNo"], "n": other},
            )


# ---------------------------------------------------------------- credit notes (H2, H4, M11, L20)


def test_a_credit_note_never_pays_back_more_than_the_invoice(client):
    inv = posted(client, [{"cProduct": "TUBE-T8", "dQty": "10"}])
    base = {"cType": "credit", "cOrigInvoice": inv["cInvoiceNo"], "dDate": DAY}

    def err(line, **over):
        r = client.post("/api/sales-invoices", json={**base, "lines": [{"cProduct": "TUBE-T8", **line}], **over})
        assert r.status_code == 400, r.get_json()
        return r.get_json()["error"], r.get_json()["field"]

    assert err({"dQty": "1", "dPrice": "-5"}) == ("negative", "lines")
    assert err({"dQty": "1", "dPrice": "1000"}) == ("above_invoice_price", "lines")
    assert err({"dQty": "1", "dPrice": inv["lines"][0]["dPrice"], "dDiscountPct": "-10"})[0] == "out_of_range"
    assert err({"dQty": "1"}, dDate="2026-11-22") == ("before_invoice", "dDate")
    # a lower price (an adjustment) is a credit
    cn = credit(client, inv, [{"cProduct": "TUBE-T8", "dQty": "1", "dPrice": "5", "dDiscountPct": "0"}])
    assert cn["lines"][0]["dAmount"] == "5.00"


def test_two_credit_notes_at_the_same_time_do_not_over_credit(app, client):
    inv = posted(client, [{"cProduct": "TUBE-T8", "dQty": "10"}])
    a = credit(client, inv, [{"cProduct": "TUBE-T8", "dQty": "10", "lReturn": True}])["iNo"]
    b = credit(client, inv, [{"cProduct": "TUBE-T8", "dQty": "10", "lReturn": True}])["iNo"]
    before = on_hand(client, "TUBE-T8")
    barrier = threading.Barrier(2)

    def post(no):
        c = _client(app)
        barrier.wait()
        return c.post(f"/api/sales-invoices/{no}/post")

    runs = [in_thread(lambda no=no: post(no)) for no in (a, b)]
    for t, _out in runs:
        t.join(30)
    answers = sorted((out["r"].status_code, out["r"].get_json().get("error", "")) for _t, out in runs)
    assert answers == [(200, ""), (400, "over_credit")], answers
    assert on_hand(client, "TUBE-T8") == before + 10  # the goods came back once


def test_the_post_of_a_credit_note_waits_for_the_invoice_it_credits(app, client):
    inv = posted(client, [{"cProduct": "TUBE-T8", "dQty": "2"}])
    cn = credit(client, inv, [{"cProduct": "TUBE-T8", "dQty": "1", "lReturn": False}])["iNo"]
    con = _held(inv["iNo"])  # another credit note of the same invoice being posted
    t, out = in_thread(lambda: _client(app).post(f"/api/sales-invoices/{cn}/post"))
    time.sleep(0.5)
    assert t.is_alive()
    con.rollback()
    con.close()
    t.join(30)
    assert out["r"].status_code == 200, out["r"].get_json()


def test_the_credit_notes_of_an_invoice_add_up_to_it_to_the_cent(client):
    inv = posted(client, [{"cProduct": "TUBE-T8", "dQty": "3", "dPrice": "15.3333", "dDiscountPct": "0"}])
    assert inv["lines"][0]["dAmount"] == "46.00"
    notes = []
    for _ in range(3):
        cn = credit(client, inv, [{"cProduct": "TUBE-T8", "dQty": "1", "lReturn": False}])
        r = client.post(f"/api/sales-invoices/{cn['iNo']}/post")
        assert r.status_code == 200, r.get_json()
        notes.append(r.get_json())
    assert [n["lines"][0]["dAmount"] for n in notes] == ["15.33", "15.33", "15.34"]  # the last one: what is left

    def total(rows, field):
        return round(sum(float(r[field]) for r in rows), 2)

    assert total(notes, "dSubTotal") == float(inv["dSubTotal"])
    assert total(notes, "dTaxTotal") == float(inv["dTaxTotal"])
    assert total(notes, "dTotal") == float(inv["dTotal"])
    for t in inv["taxes"]:
        credited = [x for n in notes for x in n["taxes"] if x["cTaxCode"] == t["cTaxCode"]]
        assert total(credited, "dTax") == float(t["dTax"]), t["cTaxCode"]


def test_a_return_without_a_unit_conversion_is_a_problem(app, client, monkeypatch):
    inv = posted(client, [{"cProduct": "TUBE-T8", "dQty": "2"}])
    cn = credit(client, inv, [{"cProduct": "TUBE-T8", "dQty": "1", "lReturn": True}])
    service = app.extensions["powererp"].get("sales_invoices")
    monkeypatch.setitem(service.refs, "unit_factor", lambda *_a: None)  # the conversion was deleted since
    check = client.post(f"/api/sales-invoices/{cn['iNo']}/check").get_json()
    assert not check["ok"] and check["problems"][0]["code"] == "no_conversion"


# ---------------------------------------------------------------- H3: a missing tax rate


def test_a_tax_without_a_rate_at_the_date_is_an_error(client):
    inv = draft(client, [{"cProduct": "TUBE-T8", "dQty": "1"}])
    assert inv["taxes"]
    code = inv["taxes"][0]["cTaxCode"]
    tax = client.get(f"/api/tax-codes/{code}").get_json()
    lines = [{**ln, "dStartDate": "2099-01-01", "dEndDate": ""} for ln in tax["lines"]][:1]
    assert client.put(f"/api/tax-codes/{code}", json={**tax, "lines": lines}).status_code == 200

    r = client.post("/api/sales-invoices", json={"cCustomer": "HOTEL-LAURIER", "dDate": DAY, "lines": inv["lines"]})
    assert (r.status_code, r.get_json()["error"], r.get_json()["field"]) == (400, "no_tax_rate", "lines")
    assert code in r.get_json()["detail"]
    # the preview calculates without it and says so
    r = client.post(
        "/api/sales-invoices/calc", json={"cCustomer": "HOTEL-LAURIER", "dDate": DAY, "lines": inv["lines"]}
    )
    assert r.status_code == 200 and any(code in w for w in r.get_json()["warnings"])
    # a draft saved before cannot be posted
    check = client.post(f"/api/sales-invoices/{inv['iNo']}/check").get_json()
    assert not check["ok"] and check["problems"][0]["code"] == "no_tax_rate"
    assert client.post(f"/api/sales-invoices/{inv['iNo']}/post").get_json()["error"] == "no_tax_rate"


# ---------------------------------------------------------------- M9, M10: printing


def test_a_posted_invoice_reprints_what_it_printed(client, admin):
    inv = posted(client, [{"cProduct": "TUBE-T8", "dQty": "2", "dPrice": "15.1234", "dDiscountPct": "0"}])
    html = client.get(f"/api/sales-invoices/{inv['iNo']}/print").get_data(as_text=True)
    assert "15,1234" in html  # the price with its 4 decimals
    assert "Hôtel Laurier" in html
    customer = client.get("/api/customers/HOTEL-LAURIER").get_json()
    r = client.put("/api/customers/HOTEL-LAURIER", json={**customer, "cName": "Renamed", "cLegalName": "Renamed Inc"})
    assert r.status_code == 200, r.get_json()
    company = admin.get("/api/company").get_json()
    r = admin.put("/api/admin/company", json={**company, "cName": "New Co", "cLegalName": "New Co Inc"})
    assert r.status_code == 200, r.get_json()

    again = client.get(f"/api/sales-invoices/{inv['iNo']}/print").get_data(as_text=True)
    assert "Renamed" not in again and "New Co" not in again
    assert (company.get("cLegalName") or company["cName"]) in again
    # a draft prints today's data
    other = draft(client, [{"cProduct": "TUBE-T8", "dQty": "1"}])
    assert "Renamed" in client.get(f"/api/sales-invoices/{other['iNo']}/print").get_data(as_text=True)


# ---------------------------------------------------------------- M12: the list paged by the database


def test_the_list_is_searched_filtered_sorted_and_paged(client):
    posted(client, [{"cProduct": "TUBE-T8", "dQty": "1"}])
    draft(client, [{"cProduct": "TUBE-T8", "dQty": "1"}, {"cProduct": "EXT-5LB", "dQty": "1"}])
    page = client.get("/api/sales-invoices?f_cStatus=posted&size=500").get_json()
    assert page["total"] >= 1 and {i["cStatus"] for i in page["items"]} == {"posted"}
    item = page["items"][0]
    assert "lines" not in item and "snapshot" not in item and item["iLines"] >= 1
    everything = client.get("/api/sales-invoices?size=500").get_json()
    numbers = [i["iNo"] for i in client.get("/api/sales-invoices?sort=iNo&dir=desc&size=500").get_json()["items"]]
    assert numbers == sorted(numbers, reverse=True) and len(numbers) == everything["total"]
    one = client.get("/api/sales-invoices?sort=iNo&size=1&page=2").get_json()
    assert one["size"] == 1 and one["page"] == 2 and one["items"][0]["iNo"] == sorted(numbers)[1]
    assert client.get("/api/sales-invoices?q=laurier&size=500").get_json()["total"] >= 2
    assert client.get("/api/sales-invoices?q=no-such-text").get_json()["total"] == 0
    assert client.get("/api/sales-invoices?f_nothere=1").get_json()["total"] == 0
    by_lines = client.get("/api/sales-invoices?sort=iLines&dir=desc&size=500").get_json()["items"]
    assert [i["iLines"] for i in by_lines] == sorted((i["iLines"] for i in by_lines), reverse=True)
