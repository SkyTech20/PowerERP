"""Inventory review fixes: concurrent posts, counts, costs, movement numbers, manual movements, stock card, locations.

Each test names the finding of the code review it covers (C1, C2, H3, H6, M7, M8, M12, M14, L17, L18, L20).
"""

import threading

from conftest import new_reception
from sqlalchemy import text

from powererp import database


def _sql(query, **params):
    with database.unit_of_work() as s:
        return s.execute(text(query), params).all()


def mv(client, **over):
    body = {"cType": "IN", "cProduct": "CLAV-SF", "dQty": "1", "cWarehouse": "ENT-01", "cLocation": "A-01-02-A"}
    body.update(over)
    return client.post("/api/stock-movements", json=body)


def _together(app, client, *calls):
    """Run the calls (method, url) at the same time, each with its own test client (its own request and
    transaction); the status codes in the order of the calls."""
    barrier = threading.Barrier(len(calls))
    out: list = [None] * len(calls)

    def run(i, method, url):
        c = app.test_client()
        c.environ_base.update(client.environ_base)
        barrier.wait()
        out[i] = getattr(c, method)(url).status_code

    threads = [threading.Thread(target=run, args=(i, *call)) for i, call in enumerate(calls)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    return out


# ------------------------------------------------------------------ C1, C2: one post only


def test_a_reception_posted_twice_at_once_goes_into_the_stock_once(app, client):
    lines = [{"CodeArticle": "MON-27Q", "QuantiteRecue": "2", "PrixUnitaire": "250.00"}]
    assert new_reception(client, no="990501", Entrepot="ENT-01", lines=lines).status_code == 201
    codes = _together(app, client, ("post", "/api/receptions/990501/post"), ("post", "/api/receptions/990501/post"))
    assert sorted(codes) == [200, 409]
    assert _sql("SELECT count(*) FROM stock_movements WHERE doc_type = 'REC' AND doc_no = '990501'")[0][0] == 1


def test_a_count_posted_twice_at_once_moves_the_stock_once(app, client):
    c = client.post("/api/stock-counts", json={"cWarehouse": "ENT-01", "cProductPrefix": "CLAV-SF"}).get_json()
    lines = [{**ln, "dQtyCounted": "3"} for ln in c["lines"]]
    assert client.put(f"/api/stock-counts/{c['iNo']}", json={"lines": lines}).status_code == 200
    url = f"/api/stock-counts/{c['iNo']}/post"
    assert sorted(_together(app, client, ("post", url), ("post", url))) == [200, 409]
    moves = _sql("SELECT count(*) FROM stock_movements WHERE doc_type = 'CNT' AND doc_no = :n", n=str(c["iNo"]))
    assert moves[0][0] == len([ln for ln in c["lines"] if float(ln["dQtyExpected"]) != 3])


def test_a_count_takes_the_stock_at_the_time_it_is_posted(client):
    c = client.post("/api/stock-counts", json={"cWarehouse": "ENT-01", "cProductPrefix": "CLAV-SF"}).get_json()
    line = next(ln for ln in c["lines"] if ln["cLocation"] == "A-01-02-A" and not ln["cLot"])
    before = float(line["dQtyExpected"])
    assert mv(client, dQty="5").status_code == 201  # after the sheet was made
    lines = [{**ln, "dQtyCounted": ln["dQtyExpected"]} for ln in c["lines"]]
    client.put(f"/api/stock-counts/{c['iNo']}", json={"lines": lines})
    # counted after the movement: confirmed (without it, 409 count_changed: decision 0048)
    posted = client.post(f"/api/stock-counts/{c['iNo']}/post", json={"lConfirm": True}).get_json()
    done = next(ln for ln in posted["lines"] if ln["cLocation"] == "A-01-02-A" and not ln["cLot"])
    assert float(done["dQtyExpected"]) == before + 5 and float(done["dDiff"]) == -5


def test_a_count_line_twice_is_refused(client):
    c = client.post("/api/stock-counts", json={"cWarehouse": "ENT-01", "cProductPrefix": "CLAV-SF"}).get_json()
    twice = [c["lines"][0], {**c["lines"][0], "cLocation": c["lines"][0]["cLocation"].lower()}]
    r = client.put(f"/api/stock-counts/{c['iNo']}", json={"lines": twice})
    assert r.status_code == 422 and (r.get_json()["error"], r.get_json()["field"]) == ("duplicate", "lines")
    neg = client.put(f"/api/stock-counts/{c['iNo']}", json={"lines": [{**c["lines"][0], "dQtyCounted": "-1"}]})
    assert neg.get_json()["error"] == "negative"


# ------------------------------------------------------------------ M8: a count below the reserved quantity


def test_a_count_below_the_reserved_quantity_is_posted_with_a_warning(client):
    # CLAV-SF at A-01-02-A: reserve what is free, then count 1
    free = client.get("/api/inventory/stock?q=CLAV-SF&f_cWarehouse=ENT-01").get_json()["items"]
    row = next(r for r in free if r["cLocation"] == "A-01-02-A" and not r["cLot"])
    if float(row["dQtyAvailable"]) > 0:
        assert mv(client, cType="RSV", dQty=row["dQtyAvailable"]).status_code == 201
    c = client.post("/api/stock-counts", json={"cWarehouse": "ENT-01", "cProductPrefix": "CLAV-SF"}).get_json()
    lines = [
        {**ln, "dQtyCounted": "1" if ln["cLocation"] == "A-01-02-A" and not ln["cLot"] else ""} for ln in c["lines"]
    ]
    client.put(f"/api/stock-counts/{c['iNo']}", json={"lines": lines})
    r = client.post(f"/api/stock-counts/{c['iNo']}/post")
    assert r.status_code == 200, r.get_json()
    assert [w["code"] for w in r.get_json()["warnings"]] == ["reserved_above_stock"]


# ------------------------------------------------------------------ H3: the stock never rewrites the product


def test_an_edit_of_a_product_keeps_the_costs_of_a_receipt_posted_meanwhile(client):
    stale = client.get("/api/products/CLAV-SF").get_json()
    assert mv(client, dQty="10", dUnitCost="99").status_code == 201
    after_receipt = client.get("/api/products/CLAV-SF").get_json()
    assert after_receipt["dAvgCost"] != stale["dAvgCost"]
    r = client.put("/api/products/CLAV-SF", json={**stale, "cDescEN": "edited"})
    assert r.status_code == 200
    now = client.get("/api/products/CLAV-SF").get_json()
    assert (now["cDescEN"], now["dAvgCost"], now["dLastCost"]) == (
        "edited",
        after_receipt["dAvgCost"],
        after_receipt["dLastCost"],
    )


# ------------------------------------------------------------------ H6, M12: numbering and indexes


def test_movement_numbers_come_from_the_sequence_and_follow_the_highest(client):
    top = _sql("SELECT max(no) FROM stock_movements")[0][0]
    a = mv(client).get_json()["iNo"]
    b = mv(client).get_json()["iNo"]
    assert top < a < b
    assert _sql("SELECT count(*) FROM doc_sequences WHERE doc_type = 'STOCK_MOVE' AND next_value > :a", a=a)[0][0] == 0


def test_the_ledger_has_its_indexes():
    names = {r[0] for r in _sql("SELECT indexname FROM pg_indexes WHERE tablename = 'stock_movements'")}
    assert {"ix_stock_movements_product", "ix_stock_movements_document", "ix_stock_movements_lot"} <= names


# ------------------------------------------------------------------ L18: manual movements


def test_a_manual_movement_is_always_man_and_not_before_the_last_count(client):
    m = mv(client, cDocType="REC", cDocNo="900001").get_json()
    assert (m["cDocType"], m["cDocNo"]) == ("MAN", "900001")
    c = client.post(
        "/api/stock-counts", json={"cWarehouse": "ENT-01", "cProductPrefix": "CLAV-SF", "dDate": "2026-10-15"}
    ).get_json()
    lines = [{**ln, "dQtyCounted": ln["dQtyExpected"]} for ln in c["lines"]]
    client.put(f"/api/stock-counts/{c['iNo']}", json={"lines": lines})
    assert client.post(f"/api/stock-counts/{c['iNo']}/post").status_code == 200
    r = mv(client, dDate="2026-10-14")
    assert r.status_code == 422 and r.get_json()["error"] == "before_count"
    assert mv(client, dDate="2026-10-15").status_code == 201
    assert mv(client, cWarehouse="ENT-02", cLocation="", dDate="2026-10-01").status_code == 201  # not counted


# ------------------------------------------------------------------ L17: the standard cost values what goes out


def test_what_goes_out_of_a_standard_cost_product_is_valued_at_its_standard_cost(client):
    prod = client.get("/api/products/CLAV-SF").get_json()
    assert (
        client.put("/api/products/CLAV-SF", json={**prod, "cCostMethod": "std", "dStdCost": "7.50"}).status_code == 200
    )
    out = mv(client, cType="OUT", dQty="2").get_json()
    assert (out["dUnitCost"], out["dValue"]) == ("7.50", "-15.00")


# ------------------------------------------------------------------ L20: stock card at the end of its period


def test_the_stock_card_figures_are_those_at_the_end_of_the_period(client):
    assert mv(client, dQty="3", dDate="2026-10-01").status_code == 201
    assert mv(client, dQty="4").status_code == 201  # today
    url = "/api/inventory/stock/card?product=CLAV-SF&warehouse=ENT-01&location=A-01-02-A"
    now = client.get(url).get_json()
    then = client.get(url + "&to=2026-10-01").get_json()
    later = sum(float(r["dQtyIn"] or 0) - float(r["dQtyOut"] or 0) for r in now["items"] if r["dDate"] > "2026-10-01")
    assert float(then["dQtyOnHand"]) == float(now["dQtyOnHand"]) - later == float(then["dClosing"])
    assert float(then["dQtyAvailable"]) == float(then["dQtyOnHand"]) - float(then["dQtyReserved"])


# ------------------------------------------------------------------ M14: locations turned on with stock without one


def test_locations_cannot_be_turned_on_while_stock_has_no_location(client):
    wh = client.get("/api/warehouses/ENT-02").get_json()
    assert client.put("/api/warehouses/ENT-02", json={**wh, "lUseLocations": False}).status_code == 200
    assert mv(client, cWarehouse="ENT-02", cLocation="", dQty="2").status_code == 201
    loc = client.post("/api/locations", json={"cWarehouse": "ENT-02", "cCode": "Z-01"})
    assert loc.status_code == 201, loc.get_json()
    wh = client.get("/api/warehouses/ENT-02").get_json()  # read again: its iVersion moved (decision 0048)
    r = client.put("/api/warehouses/ENT-02", json={**wh, "lUseLocations": True})
    assert r.status_code == 409 and r.get_json()["error"] == "stock_without_location"
