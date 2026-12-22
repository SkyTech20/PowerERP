"""Sales v2 W0 (decision 0041 §7, §11; QA-06): the currencies and payment terms, the currency, due date and version of
the sales invoices, the per-line tax rounding through the API, and the stale check (If-Match / iVersion)."""

from __future__ import annotations

DAY = "2026-11-23"


def draft(client, lines, **over):
    body = {"cCustomer": "HOTEL-LAURIER", "dDate": DAY, "lines": lines, **over}
    r = client.post("/api/sales-invoices", json=body)
    assert r.status_code == 201, r.get_json()
    return r.get_json()


FIXTURE = [{"cProduct": "TUBE-T8", "dQty": "12", "dPrice": "100", "dDiscountPct": "10"}]


def test_the_fixture_of_the_client_through_the_api(client):
    inv = draft(client, FIXTURE)
    assert (inv["dSubTotal"], inv["dDiscountTotal"], inv["dTaxTotal"], inv["dTotal"]) == (
        "1080.00",
        "120.00",
        "161.73",
        "1241.73",
    )
    assert [(t["cTaxCode"], t["dBase"], t["dTax"]) for t in inv["taxes"]] == [
        ("TPS", "1080.00", "54.00"),
        ("TVQ", "1080.00", "107.73"),
    ]
    assert (inv["cCurrency"], inv["iVersion"], inv["dDueDate"]) == ("CAD", 1, "")


def test_deliveries_of_8_and_4_and_a_credit_of_one_unit(client):
    eight = draft(client, [{**FIXTURE[0], "dQty": "8"}])
    four = draft(client, [{**FIXTURE[0], "dQty": "4"}])
    assert (eight["dSubTotal"], [t["dTax"] for t in eight["taxes"]], eight["dTotal"]) == (
        "720.00",
        ["36.00", "71.82"],
        "827.82",
    )
    assert (four["dSubTotal"], [t["dTax"] for t in four["taxes"]], four["dTotal"]) == (
        "360.00",
        ["18.00", "35.91"],
        "413.91",
    )
    posted = client.post(f"/api/sales-invoices/{draft(client, FIXTURE)['iNo']}/post").get_json()
    line = {"cProduct": "TUBE-T8", "iOrigLine": 1, "dQty": "1"}
    r = client.post(
        "/api/sales-invoices", json={"cType": "credit", "cOrigInvoice": posted["cInvoiceNo"], "lines": [line]}
    )
    assert r.status_code == 201, r.get_json()
    credit = r.get_json()
    assert (credit["dSubTotal"], [t["dTax"] for t in credit["taxes"]], credit["dTotal"]) == (
        "90.00",
        ["4.50", "8.98"],
        "103.48",
    )
    assert credit["cCurrency"] == "CAD"


def test_taxes_are_rounded_per_line_through_the_api(client):
    lines = [{"cProduct": "TUBE-T8", "dQty": "1", "dPrice": "0.15", "dDiscountPct": "0"}] * 2
    inv = draft(client, lines)
    assert [(t["dBase"], t["dTax"]) for t in inv["taxes"]] == [("0.30", "0.02"), ("0.30", "0.02")]
    assert inv["dTotal"] == "0.34"  # per tax group (before 0041): 0.30 + 0.02 + 0.03 = 0.35


def test_posting_stores_the_due_date_of_the_payment_term(client):
    inv = draft(client, [{"cProduct": "TUBE-T8", "dQty": "1"}])
    assert inv["cTermCode"] == "n30"  # the customer's
    r = client.post(f"/api/sales-invoices/{inv['iNo']}/post")
    assert r.status_code == 200, r.get_json()
    assert (r.get_json()["dDueDate"], r.get_json()["iVersion"]) == ("2026-12-23", 2)
    # a term of the company: end of month
    term = {"cCode": "EOM10", "cDescFR": "Net 10 fin de mois", "iDays": 10, "cBasis": "end_of_month"}
    assert client.post("/api/v1/payment-terms", json=term).status_code == 201
    inv = draft(client, [{"cProduct": "TUBE-T8", "dQty": "1"}])  # created with the customer's term, then changed
    assert client.put(f"/api/sales-invoices/{inv['iNo']}", json={"cTermCode": "EOM10"}).status_code == 200
    assert client.post(f"/api/sales-invoices/{inv['iNo']}/post").get_json()["dDueDate"] == "2026-12-10"
    r = client.delete("/api/v1/payment-terms/EOM10")
    assert (r.status_code, r.get_json()["error"]) == (409, "in_use")


def test_the_stale_check_with_if_match_and_iversion(client):
    inv = draft(client, [{"cProduct": "TUBE-T8", "dQty": "1"}])
    url = f"/api/sales-invoices/{inv['iNo']}"
    r = client.get(url)
    assert r.headers["ETag"] == '"1"'
    r = client.put(url, json={"cNotes": "first"}, headers={"If-Match": '"1"'})
    assert r.status_code == 200 and r.get_json()["iVersion"] == 2 and r.headers["ETag"] == '"2"'
    r = client.put(url, json={"cNotes": "late"}, headers={"If-Match": '"1"'})
    assert (r.status_code, r.get_json()) == (409, {"error": "stale_version", "field": "iVersion", "detail": "2"})
    r = client.put(url, json={"cNotes": "late", "iVersion": 1})
    assert r.status_code == 409
    assert client.get(url).get_json()["cNotes"] == "first"
    r = client.put(url, json={"cNotes": "x"}, headers={"If-Match": "nope"})
    assert (r.status_code, r.get_json()["error"], r.get_json()["field"]) == (422, "invalid_value", "If-Match")
    assert client.put(url, json={"cNotes": "no check"}).get_json()["iVersion"] == 3  # not sent: not checked
    assert client.post(url + "/post", headers={"If-Match": '"2"'}).status_code == 409
    assert client.delete(url, headers={"If-Match": '"2"'}).status_code == 409
    r = client.put("/api/v1" + url[len("/api") :], json={"cNotes": "v1"}, headers={"If-Match": '"3"'})
    assert r.status_code == 200 and r.get_json()["iVersion"] == 4  # the same route through /api/v1
    assert client.delete(url, headers={"If-Match": '"4"'}).status_code == 200


def test_currencies_and_payment_terms(client):
    r = client.get("/api/v1/currencies")
    assert r.status_code == 200
    assert {c["cCode"]: c["iDecimals"] for c in r.get_json()["items"]} == {"CAD": 2, "EUR": 2, "USD": 2}
    r = client.post("/api/v1/currencies", json={"cCode": "jpy", "cDescFR": "Yen", "cDescEN": "Yen", "iDecimals": 0})
    assert r.status_code == 201 and r.get_json()["cCode"] == "JPY"
    assert client.get("/api/v1/currencies/jpy").get_json()["iDecimals"] == 0

    def err(url, body):
        r = client.post(url, json=body)
        assert r.status_code == 422, r.get_json()
        return r.get_json()["error"], r.get_json().get("field")

    assert err("/api/v1/currencies", {"cCode": "YENS", "cDescFR": "x"}) == ("invalid_value", "cCode")
    assert err("/api/v1/currencies", {"cCode": "GBP", "cDescFR": "x", "iDecimals": 9}) == ("out_of_range", "iDecimals")
    assert err("/api/v1/payment-terms", {"cCode": "N99", "cDescFR": ""}) == ("required", "cDescFR")
    assert err("/api/v1/payment-terms", {"cCode": "X", "cDescFR": "x", "cBasis": "never"}) == (
        "invalid_choice",
        "cBasis",
    )
    assert client.post("/api/v1/currencies", json={"cCode": "CAD", "cDescFR": "x"}).status_code == 409  # duplicate
    terms = client.get("/api/v1/payment-terms?size=50").get_json()["items"]
    assert {"DUE", "N15", "N30", "N45", "N60", "EOM30"} <= {t["cCode"] for t in terms}
    # used by a sales invoice: not deleted
    draft(client, [{"cProduct": "TUBE-T8", "dQty": "1"}])
    assert client.delete("/api/v1/currencies/CAD").status_code == 409
    assert client.delete("/api/v1/currencies/JPY").status_code == 200


def test_the_money_masters_need_the_rights_of_the_taxes_screen(login):
    viewer = login(["admin.taxes:view"])
    assert viewer.get("/api/v1/currencies").status_code == 200
    assert viewer.post("/api/v1/currencies", json={"cCode": "GBP", "cDescFR": "Livre"}).status_code == 403
    other = login(["sales.customers:view"])
    assert other.get("/api/v1/payment-terms").status_code == 403
