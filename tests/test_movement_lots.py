"""The Lot field of a manual stock movement (lookup stock_lots) and the check of the location that receives the stock
before Save (GET /api/stock-movements/check-destination, lookup locations with ?product=), on the seed in
data/inventory.json: EXT-5LB (lots, expiry) has lot L2026-09 in ENT-01 / B-01-02-A; B-01-01-A takes one product
(LED-2X4); A-02-02-A is blocked."""

import pytest

EXT = "EXT-5LB"


def mv(client, **over):
    body = {"cType": "IN", "cProduct": EXT, "dQty": "1", "cWarehouse": "ENT-01", "cLocation": "A-01-01-A"}
    body.update(over)
    return client.post("/api/stock-movements", json=body)


def lots(client, query):
    return client.get(f"/api/lookups/stock_lots?all=1&lang=en&{query}").get_json()


@pytest.fixture
def stocked(client):
    """EXT-5LB: LT-A (4, A-01-01-A, expires first), LT-Z used up (A-02-01-A); CLAV-SF lot CL-1 (A-02-01-A)."""
    for body in (
        {"cLot": "LT-A", "dExpiry": "2026-12-20", "dQty": "4"},
        {"cLot": "LT-Z", "dExpiry": "2028-01-01", "dQty": "2", "cLocation": "A-02-01-A"},
        {"cLot": "LT-Z", "dQty": "2", "cLocation": "A-02-01-A", "cType": "OUT"},
        {"cProduct": "CLAV-SF", "cLot": "CL-1", "dQty": "3", "cLocation": "A-02-01-A"},
    ):
        r = mv(client, **body)
        assert r.status_code == 201, r.get_json()


def test_the_lots_with_stock_in_the_warehouse(client, stocked):
    rows = lots(client, f"product={EXT}&warehouse=ent-01")  # codes ignore case
    by = {r["code"]: r for r in rows}
    assert set(by) == {"LT-A", "L2026-09"}  # LT-Z is used up; CL-1 is another product's
    assert [r["code"] for r in rows][0] == "LT-A"  # the first to expire first
    a = by["LT-A"]
    assert (a["dQty"], a["dExpiry"], a["cLocation"], a["cSerial"]) == ("4", "2026-12-20", "A-01-01-A", "")
    assert a["label"] == "4 UN · 2026-12-20 · A-01-01-A"  # the location is named: no location filter
    assert by["L2026-09"]["cLocation"] == "B-01-02-A"


def test_the_lots_of_one_location(client, stocked):
    rows = lots(client, f"product={EXT}&warehouse=ENT-01&location=a-01-01-a")
    assert [(r["code"], r["label"]) for r in rows] == [("LT-A", "4 UN · 2026-12-20")]
    assert lots(client, f"product={EXT}&warehouse=ENT-01&location=A-02-01-A") == []  # LT-Z: zero on hand
    assert [r["code"] for r in lots(client, "product=clav-sf&warehouse=ENT-01")] == ["CL-1"]


def test_the_lots_need_a_product_and_a_warehouse(client, stocked):
    assert lots(client, f"product={EXT}") == []
    assert lots(client, "warehouse=ENT-01") == []
    assert lots(client, "") == []
    assert lots(client, f"product={EXT}&warehouse=QUAR") == []


def test_the_label_shows_the_available_quantity(client, stocked):
    r = mv(client, cType="RSV", dQty="1", cLot="LT-A")  # the API key may reserve by hand
    assert r.status_code == 201, r.get_json()
    a = next(r for r in lots(client, f"product={EXT}&warehouse=ENT-01") if r["code"] == "LT-A")
    assert (a["dQty"], a["dAvailable"], a["label"]) == ("4", "3", "3 UN · 2026-12-20 · A-01-01-A")


def test_the_warehouses_say_whether_they_allow_negative_stock(client, admin):
    wh = admin.get("/api/warehouses/QUAR").get_json()
    r = admin.put("/api/warehouses/QUAR", json={**wh, "lAllowNegative": True})
    assert r.status_code == 200, r.get_json()
    rows = {r["code"]: r for r in client.get("/api/lookups/warehouses?all=1").get_json()}
    assert rows["QUAR"]["lAllowNegative"] is True and rows["ENT-01"]["lAllowNegative"] is False


def test_a_lot_not_released_shows_its_status(client, stocked):
    r = client.post(f"/api/lot-status/{EXT}/LT-A", json={"cStatus": "quarantine", "cReason": "lab"})
    assert r.status_code == 200, r.get_json()
    en = {r["code"]: r["label"] for r in lots(client, f"product={EXT}&warehouse=ENT-01")}
    assert en["LT-A"] == "4 UN · 2026-12-20 · A-01-01-A · Quarantine"
    assert "Quarantine" not in en["L2026-09"]
    fr = client.get(f"/api/lookups/stock_lots?all=1&lang=fr&product={EXT}&warehouse=ENT-01").get_json()
    assert next(r["label"] for r in fr if r["code"] == "LT-A").endswith("· Quarantaine")


# ------------------------------------------------------------------ the location that receives the stock


def check(client, product, location, lot="", warehouse="ENT-01"):
    q = f"product={product}&warehouse={warehouse}&location={location}&lot={lot}"
    return client.get(f"/api/stock-movements/check-destination?{q}").get_json()


@pytest.mark.parametrize(
    "product,location,lot,error,detail",
    [
        (EXT, "B-01-02-A", "NEW", "location_mixed_lots", "L2026-09"),  # one lot of a product per location
        ("CLAV-SF", "B-01-01-A", "", "location_mixed", ""),  # takes one product: LED-2X4 is there
        (EXT, "A-02-02-A", "NEW", "blocked_location", ""),
        (EXT, "ZZZ", "NEW", "unknown_ref", ""),
    ],
)
def test_the_check_refuses_what_a_save_refuses(client, product, location, lot, error, detail):
    assert check(client, product, location, lot) == {"ok": False, "error": error, "detail": detail}
    saved = mv(client, cProduct=product, cLocation=location, cLot=lot, dExpiry="2030-01-01").get_json()
    assert saved["error"] == error and saved["field"] == "cLocation"
    assert saved.get("detail", "") == detail


@pytest.mark.parametrize("location,error", [("B-01-01-A", "location_mixed"), ("A-02-02-A", "blocked_location")])
def test_a_transfer_is_refused_on_its_to_location_as_the_check_says(client, location, error):
    assert check(client, "CLAV-SF", location)["error"] == error
    r = mv(client, cType="TRF", cProduct="CLAV-SF", cLocation="A-01-02-A", cWhTo="ENT-01", cLocTo=location)
    assert (r.get_json()["error"], r.get_json()["field"]) == (error, "cLocTo")


def test_the_check_accepts_what_a_save_accepts(client):
    assert check(client, EXT, "B-01-02-A", "l2026-09") == {"ok": True}  # the same lot, ignoring case
    assert check(client, EXT, "a-01-01-a", "NEW") == {"ok": True}
    assert check(client, EXT, "", "NEW") == {"ok": True}  # nothing to check yet
    assert check(client, "", "A-01-01-A") == {"ok": True}
    r = mv(client, cLocation="a-01-01-a", cLot="NEW", dExpiry="2030-01-01")
    assert r.status_code == 201, r.get_json()


def test_the_location_list_marks_the_locations_that_cannot_receive(client):
    rows = client.get(f"/api/lookups/locations?all=1&wh=ENT-01&product={EXT}&lot=NEW").get_json()
    by = {r["code"]: r for r in rows}
    assert (by["B-01-02-A"]["refusal"], by["B-01-02-A"]["detail"]) == ("location_mixed_lots", "L2026-09")
    assert by["A-02-02-A"]["refusal"] == "blocked_location"
    assert by["B-01-01-A"]["refusal"] == "location_mixed"
    assert "refusal" not in by["A-01-01-A"]
    # without a product: the plain list
    assert all("refusal" not in r for r in client.get("/api/lookups/locations?all=1&wh=ENT-01").get_json())
