"""Inventory > Stock on hand > stock card (GET /api/inventory/stock/card): the movements of one stock line, with the
documents behind them, on the maple demo (receptions, production orders, sales invoices)."""

from tests.test_demo_maple import maple  # noqa: F401  (fixture)


def card(client, line, **extra):
    q = {
        "product": line["cProduct"],
        "warehouse": line["cWarehouse"],
        "location": line["cLocation"],
        "lot": line["cLot"],
        **extra,
    }
    return client.get("/api/inventory/stock/card", query_string=q)


def test_every_stock_line_adds_up_to_its_card(maple):  # noqa: F811
    lines = maple.get("/api/inventory/stock?size=1000").get_json()["items"]
    assert len(lines) > 10
    for line in lines:
        c = card(maple, line).get_json()
        assert c["items"], line
        assert c["dClosing"] == c["dQtyOnHand"] == line["dQtyOnHand"], line


def test_card_links_the_documents(maple):  # noqa: F811
    lines = maple.get("/api/inventory/stock?q=MAPLE-SYRUP-540&size=50").get_json()["items"]
    c = card(maple, lines[0]).get_json()
    made = c["items"][0]
    assert (made["cType"], made["cDocType"]) == ("IN", "PROD")  # made by a production order
    assert maple.get(f"/api/production-orders/{made['cDocNo']}").status_code == 200
    sales = [m for m in c["items"] if m["cDocType"] == "SO"]
    assert sales and all(m["dQtyOut"] for m in sales)
    for m in sales:  # the invoice number of the movement leads to the invoice
        inv = maple.get(f"/api/sales-invoices/{m['iDocId']}").get_json()
        assert inv["cInvoiceNo"] == m["cDocNo"] and inv["cCustomer"] == m["cReason"]

    barrel = maple.get("/api/inventory/stock?q=SYRUP-BULK-AMB&size=50").get_json()["items"][0]
    rec = card(maple, barrel).get_json()["items"][0]
    assert (rec["cType"], rec["cDocType"]) == ("IN", "REC")
    assert maple.get(f"/api/receptions/{rec['cDocNo']}").status_code == 200


def test_card_period_and_errors(maple):  # noqa: F811
    line = maple.get("/api/inventory/stock?q=MAPLE-SYRUP-540&size=50").get_json()["items"][0]
    full = card(maple, line).get_json()["items"]
    cut = full[1]["dDate"]
    part = card(maple, line, **{"from": cut}).get_json()
    assert part["dOpening"] == full[0]["dBalance"] and part["items"][0]["iNo"] == full[1]["iNo"]
    assert card(maple, {**line, "cProduct": "NOPE"}).status_code == 404


def test_card_needs_the_stock_screen(anon):
    assert anon.get("/api/inventory/stock/card?product=X&warehouse=Y").status_code == 401


# Movement-type filter (?type=): it only hides rows; balances, opening, closing and the KPIs stay those of the
# whole card, since every row's dBalance comes from all the movements.
KPIS = ("dOpening", "dOpeningReserved", "dClosing", "dQtyOnHand", "dQtyReserved", "dQtyAvailable")


def mo8(client):
    lines = client.get("/api/inventory/stock?q=MAPLE-SYRUP-540&size=50").get_json()["items"]
    return next(x for x in lines if (x["cWarehouse"], x["cLocation"], x["cLot"]) == ("PLANT", "FG-06", "MO8"))


def rows(c):
    return [(m["iNo"], m["dBalance"]) for m in c["items"]]


def same_totals(a, b):
    assert {k: a[k] for k in KPIS} == {k: b[k] for k in KPIS}


def test_type_filter_keeps_the_real_balances(maple):  # noqa: F811
    line = mo8(maple)
    full = card(maple, line).get_json()
    assert full["cTypes"] == []
    assert [m["cType"] for m in full["items"]] == ["IN", "OUT", "OUT", "OUT"]  # production order + 3 invoices
    out = card(maple, line, type="OUT").get_json()
    assert out["cTypes"] == ["OUT"]
    assert rows(out) == [(m["iNo"], m["dBalance"]) for m in full["items"] if m["cType"] == "OUT"]
    same_totals(out, full)


def test_type_filter_closing_when_the_last_movement_is_hidden(maple):  # noqa: F811
    line = mo8(maple)
    full = card(maple, line).get_json()
    made = card(maple, line, type="IN").get_json()
    assert [(m["cType"], m["dBalance"]) for m in made["items"]] == [("IN", "1000")]
    assert made["dClosing"] == full["dClosing"] == "236"
    same_totals(made, full)


def test_type_filter_several_codes(maple):  # noqa: F811
    line = mo8(maple)
    full = card(maple, line).get_json()
    for value in ("IN,OUT", " out , in"):
        c = card(maple, line, type=value).get_json()
        assert sorted(c["cTypes"]) == ["IN", "OUT"], value
        assert rows(c) == rows(full), value
        same_totals(c, full)


def test_type_filter_with_a_period(maple):  # noqa: F811
    line = mo8(maple)
    cut = card(maple, line).get_json()["items"][1]["dDate"]
    full = card(maple, line, **{"from": cut}).get_json()
    out = card(maple, line, type="OUT", **{"from": cut}).get_json()
    assert out["dOpening"] == full["dOpening"] == "1000"
    assert rows(out) == [(m["iNo"], m["dBalance"]) for m in full["items"] if m["cType"] == "OUT"]
    assert out["items"] and all(m["dDate"] >= cut for m in out["items"])
    same_totals(out, full)


def test_type_filter_without_movements_of_that_type(maple):  # noqa: F811
    line = mo8(maple)
    full = card(maple, line).get_json()
    c = card(maple, line, type="TRF").get_json()
    assert c["items"] == [] and c["cTypes"] == ["TRF"]
    assert c["dClosing"] == full["dClosing"]
    same_totals(c, full)


def test_type_filter_rejects_unknown_codes(maple):  # noqa: F811
    line = mo8(maple)
    for value in ("FOO", "IN,FOO"):
        r = card(maple, line, type=value)
        assert r.status_code == 400, value
        assert r.get_json() == {"error": "invalid_choice", "field": "type"}, value
    # the type is checked before the product: an unknown code wins over an unknown product
    r = maple.get("/api/inventory/stock/card?product=NOPE&warehouse=X&type=FOO")
    assert (r.status_code, r.get_json()) == (400, {"error": "invalid_choice", "field": "type"})


def test_type_filter_echoes_each_code_once(maple):  # noqa: F811
    c = card(maple, mo8(maple), type="IN,IN").get_json()
    assert c["cTypes"] == ["IN"] and [m["cType"] for m in c["items"]] == ["IN"]


def test_every_stock_line_closes_at_its_stock_whatever_the_type(maple):  # noqa: F811
    lines = maple.get("/api/inventory/stock?size=1000").get_json()["items"]
    for line in lines:
        types = {m["cType"] for m in card(maple, line).get_json()["items"]}
        for t in types:
            c = card(maple, line, type=t).get_json()
            assert c["items"] and {m["cType"] for m in c["items"]} == {t}, (line, t)
            assert c["dClosing"] == c["dQtyOnHand"] == line["dQtyOnHand"], (line, t)
