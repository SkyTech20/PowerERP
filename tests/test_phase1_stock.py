"""Phase 1 of the improvement plan, stock (docs/decisions/0048), through the API and the database: the defects C4, C5,
C6, C7, M5, M6, M7 of the inventory audit, C3 of the end-to-end audit, M2 of the production audit, and the versions of
the products and warehouses."""

import threading
from decimal import Decimal as D

from conftest import PW
from sqlalchemy import text

from powererp import database
from powererp.core.values import today

AT = {"cWarehouse": "ENT-01", "cLocation": "REC-01"}


def _sql(query, **params):
    with database.unit_of_work() as s:
        return s.execute(text(query), params).all()


def _product(client, code, **over):
    body = {"cCode": code, "cDescFR": code, "cStockUOM": "UN", "cCategory": "PAP", "lStocked": True, **over}
    r = client.post("/api/products", json=body)
    assert r.status_code == 201, r.get_json()
    return r.get_json()


def _mv(client, code, kind, qty, cost="", status=201, **over):
    body = {"cType": kind, "cProduct": code, "dQty": qty, "dUnitCost": cost, **AT, **over}
    r = client.post("/api/stock-movements", json=body)
    assert r.status_code == status, r.get_json()
    return r.get_json()


def _get(client, code):
    return client.get(f"/api/products/{code}").get_json()


def _put(client, code, **values):
    return client.put(f"/api/products/{code}", json=values)


def _error(r):
    body = r.get_json()
    return r.status_code, body.get("error"), body.get("field")


def _value(client, code):
    rows = client.get(f"/api/inventory/valuation?size=500&q={code}").get_json()["items"]
    return sum((D(r["dValue"]) for r in rows if r["cProduct"] == code), D(0))


def _booked(code):
    [(moves, variances)] = _sql(
        "SELECT (SELECT COALESCE(sum(value), 0) FROM stock_movements WHERE product = :p), "
        "(SELECT COALESCE(sum(amount), 0) FROM stock_value_variances WHERE product = :p)",
        p=code,
    )
    return moves + variances


def _variances(client, query=""):
    r = client.get("/api/v1/inventory/value-variances?" + query)
    assert r.status_code == 200, r.get_json()
    return r.get_json()


# ------------------------------------------------------------------ C4: a count dated in the past


def test_a_count_of_the_past_does_not_erase_the_later_movements(client, clock):
    clock.set("2026-12-27T10:00:00-05:00")
    _product(client, "P1B-CNT")
    _mv(client, "P1B-CNT", "IN", "100", "5", dDate="2026-11-01")
    _mv(client, "P1B-CNT", "OUT", "30", dDate="2026-12-15")
    body = {"cWarehouse": "ENT-01", "cProductPrefix": "P1B-CNT", "dDate": "2026-11-30"}
    c = client.post("/api/stock-counts", json=body).get_json()
    assert [ln["dQtyExpected"] for ln in c["lines"]] == ["100"]
    client.put(f"/api/stock-counts/{c['iNo']}", json={"lines": [{**c["lines"][0], "dQtyCounted": "100"}]})
    done = client.post(f"/api/stock-counts/{c['iNo']}/post")
    assert done.status_code == 200 and done.get_json()["lines"][0]["dDiff"] == "0"
    assert _get(client, "P1B-CNT")["dQtyOnHand"] == "70"
    card = "/api/inventory/stock/card?product=P1B-CNT&warehouse=ENT-01&location=REC-01"
    assert client.get(card + "&to=2026-11-30").get_json()["dQtyOnHand"] == "100"
    assert client.get(card).get_json()["dQtyOnHand"] == "70"


def test_a_count_of_the_past_posts_its_difference_at_its_date(client, clock):
    clock.set("2026-12-27T10:00:00-05:00")
    _product(client, "P1B-CN2")
    _mv(client, "P1B-CN2", "IN", "100", "5", dDate="2026-11-01")
    _mv(client, "P1B-CN2", "TRF", "30", cWhTo="ENT-01", cLocTo="A-01-02-A", dDate="2026-12-15")
    lines = [
        {"cProduct": "P1B-CN2", "cLocation": "REC-01", "dQtyCounted": "98"},
        {"cProduct": "P1B-CN2", "cLocation": "A-01-02-A", "dQtyCounted": "0"},
    ]
    c = client.post("/api/stock-counts", json={"cWarehouse": "ENT-01", "dDate": "2026-11-30", "lines": lines})
    done = client.post(f"/api/stock-counts/{c.get_json()['iNo']}/post").get_json()
    assert [ln["dDiff"] for ln in done["lines"]] == ["-2", "0"]
    [no] = done["movements"]
    m = client.get(f"/api/stock-movements/{no}").get_json()
    assert (m["cType"], m["dQty"], m["dDate"]) == ("CNT", "-2", "2026-11-30")
    rows = client.get("/api/inventory/stock?size=500&q=P1B-CN2").get_json()["items"]
    assert {r["cLocation"]: r["dQtyOnHand"] for r in rows} == {"REC-01": "68", "A-01-02-A": "30"}


def test_a_count_in_the_future_and_one_before_a_later_count_are_refused(client):
    r = client.post("/api/stock-counts", json={"cWarehouse": "ENT-01", "dDate": "2099-01-01"})
    assert _error(r) == (422, "future_date", "dDate")
    _product(client, "P1B-CN3")
    _mv(client, "P1B-CN3", "IN", "10", "5", dDate="2026-10-01")
    line = {"cProduct": "P1B-CN3", "cLocation": "REC-01", "dQtyCounted": "9"}
    numbers = [
        client.post("/api/stock-counts", json={"cWarehouse": "ENT-01", "dDate": d, "lines": [line]}).get_json()["iNo"]
        for d in ("2026-11-01", "2026-12-01")
    ]
    assert client.post(f"/api/stock-counts/{numbers[1]}/post").status_code == 200
    assert _error(client.post(f"/api/stock-counts/{numbers[0]}/post")) == (422, "before_count", "dDate")
    assert _get(client, "P1B-CN3")["dQtyOnHand"] == "9"


def test_a_count_is_not_posted_when_the_stock_of_its_sheet_changed(client):
    _product(client, "P1B-CHG")
    _mv(client, "P1B-CHG", "IN", "100", "5")
    line = {"cProduct": "P1B-CHG", "cLocation": "REC-01", "dQtyCounted": "100"}
    c = client.post("/api/stock-counts", json={"cWarehouse": "ENT-01", "lines": [line]}).get_json()
    url = f"/api/stock-counts/{c['iNo']}"
    _mv(client, "P1B-CHG", "OUT", "30")
    for body in ({}, {"lConfirm": False}, {"lConfirm": "yes"}):
        r = client.post(url + "/post", json=body)
        assert _error(r) == (409, "count_changed", "lines")
    [row] = r.get_json()["detail"]
    assert (row["iLine"], row["cProduct"], row["dQtyExpected"], row["dQtyNow"]) == (1, "P1B-CHG", "100", "70")
    assert _error(client.post(url + "/post")) == (409, "count_changed", "lines")  # no body: the same rule
    assert client.get(url).get_json()["cStatus"] == "Draft" and _get(client, "P1B-CHG")["dQtyOnHand"] == "70"
    done = client.post(url + "/post", json={"lConfirm": True})
    assert done.status_code == 200 and done.get_json()["lines"][0]["dDiff"] == "30"
    assert _get(client, "P1B-CHG")["dQtyOnHand"] == "100"


def test_the_changes_since_a_day_are_those_of_the_movements(app, client):
    """The sums of the database are the effects of the movements, one by one (transfers and reservations included)."""
    from powererp.container import container_of
    from powererp.modules.inventory.ledger import MemoryLedger

    _product(client, "P1B-SUM", lLotControl=True)
    for day in ("2026-10-01", "2026-10-02"):
        _mv(client, "P1B-SUM", "IN", "10.125", "5", cLot="Lé1", dDate=day)
        _mv(client, "P1B-SUM", "TRF", "4", cLot="lé1", cWhTo="ENT-01", cLocTo="A-01-02-A", dDate=day)
        _mv(client, "P1B-SUM", "RSV", "1", cLot="Lé1", dDate=day)
        _mv(client, "P1B-SUM", "OUT", "2", cLot="Lé1", dDate=day)
        _mv(client, "P1B-SUM", "ADJ", "-0.5", cLot="Lé1", dDate=day)
    with app.test_request_context():
        with database.unit_of_work():
            ledger = container_of(app).get("stock").ledger
            memory = MemoryLedger()
            memory.movements = ledger.all()
            for args in (("2026-10-01", ["p1b-sum"], "ent-01"), ("2026-09-30", ["P1B-SUM"], ""), ("2026-01-01",)):
                found = ledger.changes_after(*args)
                assert found and sorted(found) == [
                    (day, key, round(q, 6), round(r, 6)) for day, key, q, r in memory.changes_after(*args)
                ]


# ------------------------------------------------------------------ C5, M7: what the quantities mean


def test_the_stock_unit_cannot_change_once_the_product_moved(client):
    kg, un = ({f: u for f in ("cStockUOM", "cPurchaseUOM", "cSalesUOM")} for u in ("KG", "UN"))
    _product(client, "P1B-UOM", **kg)
    assert _put(client, "P1B-UOM", **un).status_code == 200  # never moved
    assert _put(client, "P1B-UOM", **kg).status_code == 200
    _mv(client, "P1B-UOM", "IN", "100", "5")
    assert _error(_put(client, "P1B-UOM", cStockUOM="G")) == (409, "unit_in_use", "cStockUOM")
    _mv(client, "P1B-UOM", "OUT", "100")  # the past quantities are in KG too
    assert _error(_put(client, "P1B-UOM", cStockUOM="G")) == (409, "unit_in_use", "cStockUOM")
    p = _get(client, "P1B-UOM")
    assert p["cStockUOM"] == "KG" and _put(client, "P1B-UOM", **{**p, "cDescEN": "ok"}).status_code == 200


def test_lot_or_serial_control_is_not_turned_on_over_stock_without_one(client):
    _product(client, "P1B-LOT")
    _mv(client, "P1B-LOT", "IN", "10", "5")
    assert _error(_put(client, "P1B-LOT", lLotControl=True)) == (409, "stock_without_lot", "lLotControl")
    assert _error(_put(client, "P1B-LOT", lSerialControl=True)) == (409, "stock_without_serial", "lSerialControl")
    _mv(client, "P1B-LOT", "OUT", "10")
    assert _put(client, "P1B-LOT", lLotControl=True).status_code == 200
    _mv(client, "P1B-LOT", "IN", "10", "5", cLot="L1")
    assert _put(client, "P1B-LOT", cDescEN="still controlled").status_code == 200


# ------------------------------------------------------------------ C7: a negative cost


def test_a_negative_cost_is_refused(client):
    _product(client, "P1B-NEG")
    _mv(client, "P1B-NEG", "IN", "10", "5")
    body = {"cType": "IN", "cProduct": "P1B-NEG", "dQty": "10", "dUnitCost": "-50", **AT}
    assert _error(client.post("/api/stock-movements", json=body)) == (422, "negative", "dUnitCost")
    assert _error(_put(client, "P1B-NEG", dStdCost="-1")) == (422, "negative", "dStdCost")
    assert _get(client, "P1B-NEG")["dAvgCost"] == "5.00"


# ------------------------------------------------------------------ C6, M6, C3: the value


def test_standard_cost_the_movements_and_the_variances_give_the_valuation(client):
    code = "P1B-STD"
    _product(client, code, cCostMethod="std", dStdCost="5")
    m = _mv(client, code, "IN", "100", "8", cReason="=SUM(A1)")
    assert _value(client, code) == D("500.00") == _booked(code)
    assert _put(client, code, dStdCost="6").status_code == 200
    assert _put(client, code, cCostMethod="avg").status_code == 200
    assert _value(client, code) == D("800.00") == _booked(code)
    report = _variances(client, f"product={code.lower()}&from={today()}&to={today()}")
    assert [(r["cKind"], r["dVariance"], r["iMovement"]) for r in report["items"]] == [
        ("standard_price", "300.00", m["iNo"]),
        ("standard_change", "-100.00", ""),
        ("method_change", "-200.00", ""),
    ]
    first = report["items"][0]
    assert (first["dMovementValue"], first["dStockChange"], first["dAmount"]) == ("800.00", "500.00", "-300.00")
    assert (first["dUnitCost"], first["dStockUnitCost"], first["dQty"]) == ("8.00", "5.00", "100")
    assert (report["dTotalVariance"], report["total"]) == ("0.00", 3)
    assert [r["cKind"] for r in _variances(client, f"product={code}&kind=method_change")["items"]] == ["method_change"]
    _mv(client, code, "OUT", "100")
    assert _value(client, code) == 0 == _booked(code)


def test_the_report_checks_its_filters_and_exports_a_csv(client):
    _product(client, "P1B-CSV", cCostMethod="std", dStdCost="5", cDescFR="=1+1")
    _mv(client, "P1B-CSV", "IN", "10", "8")
    url = "/api/v1/inventory/value-variances"
    assert _error(client.get(url + "?from=2026-13-01")) == (422, "invalid_date", "from")
    assert _error(client.get(url + "?kind=other")) == (422, "invalid_choice", "kind")
    r = client.get(url + "/export?lang=fr&product=P1B-CSV")
    head, line = r.get_data(as_text=True).splitlines()
    assert head.startswith("\ufeffDate,Raison,Produit") and "text/csv" in r.headers["Content-Type"]
    assert "Coût standard" in line and line.endswith("80.00,50.00,30.00") and "'=1+1" in line


def test_the_report_needs_the_view_of_the_purchase_price_variance(app):
    assert app.test_client().get("/api/v1/inventory/value-variances").status_code == 401


def test_an_invoice_at_standard_cost_is_not_counted_twice(client):
    """Standard 9, received at 10, billed 10.50: 10 x 1 against the standard here, 10 x 0.50 in the purchase price
    variance (decision 0025); together what was paid above the value of the stock."""
    from test_invoice_cost_adjustment import _invoice, _ln, _setup

    code = _setup(client, method="std", std="9.00")
    inv = _invoice(client, [_ln(code, "10", "10.50")])
    [row] = _variances(client, f"product={code}")["items"]
    assert (row["cKind"], row["dVariance"], row["cDocType"]) == ("standard_price", "10.00", "REC")
    assert [a["dAmount"] for a in inv["costAdjustments"]] == ["5.00"]
    assert D("105.00") - _value(client, code) == D("10.00") + D("5.00") and _booked(code) == _value(client, code)


def test_the_average_keeps_the_value_of_cheap_goods(client):
    code = "P1B-AVG"
    _product(client, code)
    _mv(client, code, "IN", "100000", "0.0123")
    m = _mv(client, code, "IN", "50000", "0.0131")
    p = _get(client, code)
    assert (p["dAvgCost"], p["dStockValue"], m["dAvgCostAfter"]) == ("0.0126", "1885.00", "0.0126")  # shown with 4
    assert _value(client, code) == D("1885.00")
    listed = client.get(f"/api/products?q={code}").get_json()["items"][0]
    assert listed["dAvgCost"] == "0.0126"
    _put(client, code, **{**p, "cDescEN": "kept"})  # an edit sends the average back rounded: ignored
    assert _mv(client, code, "OUT", "150000")["dValue"] == "-1885.00"
    assert _booked(code) == 0


def test_the_stock_card_shows_the_values_of_the_movements(client):
    code = "P1B-CRD"
    _product(client, code)
    _mv(client, code, "IN", "100000", "0.0123")
    _mv(client, code, "IN", "343", "0.0133")
    _mv(client, code, "TRF", "100", cWhTo="ENT-01", cLocTo="A-01-02-A")
    out = _mv(client, code, "OUT", "100000")
    unit = D(out["dUnitCost"])
    assert D(out["dValue"]) != -(unit * 100000).quantize(D("0.01"))  # the cost shown has 4 decimals only
    card = client.get(f"/api/inventory/stock/card?product={code}&warehouse=ENT-01&location=REC-01").get_json()["items"]
    moves = {m["iNo"]: m["dValue"] for m in client.get(f"/api/stock-movements?q={code}").get_json()["items"]}
    assert {r["iNo"]: r["dValue"] for r in card if not r["lTransfer"]} == {
        r["iNo"]: moves[r["iNo"]] for r in card if not r["lTransfer"]
    }
    assert [r["dValue"] for r in card if r["lTransfer"]] == ["-1.23"]  # what the goods moved cost


def test_an_invoice_adjusts_the_average_with_all_its_decimals(client):
    from test_invoice_cost_adjustment import _invoice, _ln, _rec_line, _setup

    _product(client, "PPV-A")
    _mv(client, "PPV-A", "IN", "7", "1")
    code = _setup(client, po_price="3.34", rec_lines=[_rec_line("PPV-A", "30000", "3.33")])
    _invoice(client, [_ln(code, "30000", "3.34")])
    assert _value(client, code) == _booked(code) == D("100207.00")  # 7 x 1 + 30,000 x 3.34, over 30,007 units


def test_a_failed_document_leaves_no_variance(client):
    """The variance is in the transaction of its movement."""
    _product(client, "P1B-TX", cCostMethod="std", dStdCost="5")
    before = _sql("SELECT count(*) FROM stock_value_variances")[0][0]
    _mv(client, "P1B-TX", "IN", "10", "-8", status=422)
    assert _sql("SELECT count(*) FROM stock_value_variances")[0][0] == before


# ------------------------------------------------------------------ M5, production M2: the expiry of a lot


def test_the_form_is_told_before_saving_which_expiry_the_lot_keeps(client):
    code = "P1B-EXC"
    _product(client, code, lLotControl=True)
    _mv(client, code, "IN", "5", "5", cLot="L1", dExpiry="2026-12-01")
    url = f"/api/stock-movements/check-destination?product={code}&warehouse=ENT-01&location=REC-01&lot=L1"
    assert client.get(url).get_json() == {"ok": True}
    assert client.get(url + "&expiry=2026-12-01").get_json() == {"ok": True, "warnings": []}
    kept = client.get(url + "&expiry=2027-01-06").get_json()
    assert kept["ok"] and [(w["code"], w["detail"]) for w in kept["warnings"]] == [("lot_expiry_kept", "2026-12-01")]
    assert client.get(url.replace("L1", "L2") + "&expiry=2027-01-06").get_json()["warnings"] == []


def test_a_lot_keeps_its_earliest_expiry_everywhere(client):
    code = "P1B-EXP"
    _product(client, code, lLotControl=True, lExpiryControl=True)
    _mv(client, code, "IN", "50", "5", cLot="L1", dExpiry="2026-12-01")
    _mv(client, code, "TRF", "10", cLot="L1", cWhTo="ENT-01", cLocTo="A-01-02-A")
    later = _mv(client, code, "IN", "50", "5", cLot="L1", dExpiry="2027-01-06")
    assert later["dExpiry"] == "2026-12-01" and later["warnings"][0]["code"] == "lot_expiry_kept"
    stored = _sql("SELECT location, expiry::text FROM stock_balances WHERE product = :p ORDER BY 1", p=code)
    assert [tuple(r) for r in stored] == [("A-01-02-A", "2026-12-01"), ("REC-01", "2026-12-01")]
    earlier = _mv(client, code, "IN", "5", "5", cLot="l1", dExpiry="2026-11-20")
    assert earlier["warnings"][0]["code"] == "lot_expiry_earlier"
    assert {r[0] for r in _sql("SELECT expiry::text FROM stock_balances WHERE product = :p", p=code)} == {"2026-11-20"}
    card = f"/api/inventory/stock/card?product={code}&warehouse=ENT-01&location=A-01-02-A&lot=L1"
    assert client.get(card).get_json()["dExpiry"] == "2026-11-20"


# ------------------------------------------------------------------ versions


def test_a_product_and_a_warehouse_refuse_an_edit_from_an_older_read(client):
    _product(client, "P1B-VER")
    cases = (("products", "P1B-VER", "cDescEN"), ("warehouses", "ENT-02", "cManager"))
    for url, code, field in cases:
        path = f"/api/{url}/{code}"
        read = client.get(path).get_json()
        assert read["iVersion"] >= 1
        assert client.put(path, json={**read, field: "one"}).get_json()["iVersion"] == read["iVersion"] + 1
        r = client.put(path, json={**read, field: "two"})
        assert _error(r) == (409, "stale_version", "iVersion") and r.get_json()["detail"] == str(read["iVersion"] + 1)
        without = client.put(path, json={field: "three"})  # the API without a version: as before
        assert without.status_code == 200 and without.get_json()["iVersion"] == read["iVersion"] + 2
        assert client.get(path).get_json()[field] == "three"


def test_a_movement_does_not_make_an_open_product_form_stale(client):
    read = _product(client, "P1B-VE2")
    _mv(client, "P1B-VE2", "IN", "10", "5")
    r = _put(client, "P1B-VE2", **{**read, "cDescEN": "saved"})
    assert r.status_code == 200 and r.get_json()["dAvgCost"] == "5.00"


def test_two_edits_at_once_from_the_same_read_one_is_refused(app, client):
    read = _product(client, "P1B-VE3")
    barrier, out = threading.Barrier(2), []

    def edit(value):
        c = app.test_client()
        c.environ_base.update(client.environ_base)
        barrier.wait()
        out.append(c.put("/api/products/P1B-VE3", json={**read, "cDescEN": value}).status_code)

    threads = [threading.Thread(target=edit, args=(v,)) for v in ("a", "b")]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert sorted(out) == [200, 409]


def test_the_version_is_not_in_the_powerware_feeds():
    import pathlib

    import powererp.integrations.powerware as feeds

    folder = pathlib.Path(feeds.__file__).parent
    assert PW and all("iVersion" not in f.read_text(encoding="utf-8") for f in folder.glob("*.py"))


def test_if_match_is_honoured_by_a_product(client):
    """The header alone is enough, as for the documents; a header and a body that differ are refused."""
    _product(client, "P1B-IFM")
    read = client.get("/api/products/P1B-IFM").get_json()
    body = {k: v for k, v in read.items() if k != "iVersion"}
    url, tag = "/api/products/P1B-IFM", f'"{read["iVersion"]}"'
    assert client.put(url, json=body, headers={"If-Match": tag}).status_code == 200
    r = client.put(url, json=body, headers={"If-Match": tag})
    assert _error(r) == (409, "stale_version", "iVersion")
    r = client.put(url, json={**body, "iVersion": read["iVersion"] + 1}, headers={"If-Match": tag})
    assert _error(r) == (422, "invalid_value", "iVersion")
