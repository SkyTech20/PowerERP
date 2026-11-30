"""The receiving / shipping location of a warehouse (docs/decisions/0021): of type receiving / shipping, active and
not blocked; the location keeps that while the warehouse names it. Demo warehouse ENT-01: REC-01 (receiving),
EXP-01 (shipping), A-01-01-A (picking), A-02-02-A (picking, blocked)."""


def error(r):
    body = r.get_json() or {}
    return r.status_code, body.get("error"), body.get("field")


def test_the_warehouse_locations_must_be_of_their_type(client):
    r = client.put("/api/warehouses/ENT-01", json={"cReceivingLoc": "A-01-01-A"})
    assert error(r) == (400, "wrong_location_type", "cReceivingLoc")
    r = client.put("/api/warehouses/ENT-01", json={"cShippingLoc": "REC-01"})
    assert error(r) == (400, "wrong_location_type", "cShippingLoc")
    r = client.put("/api/warehouses/ENT-01", json={"cReceivingLoc": "NOPE"})
    assert error(r) == (400, "unknown_ref", "cReceivingLoc")
    r = client.put("/api/warehouses/ENT-01", json={"cReceivingLoc": "rec-01", "cShippingLoc": "exp-01"})
    assert r.status_code == 200
    assert (r.get_json()["cReceivingLoc"], r.get_json()["cShippingLoc"]) == ("REC-01", "EXP-01")


def test_a_blocked_or_inactive_location_is_refused(client):
    for code, blocked, active in (("REC-02", True, True), ("REC-03", False, False)):
        body = {"cWarehouse": "ENT-01", "cCode": code, "cType": "receiving", "lBlocked": blocked, "lActive": active}
        assert client.post("/api/locations", json=body).status_code == 201
        r = client.put("/api/warehouses/ENT-01", json={"cReceivingLoc": code})
        assert error(r) == (400, "blocked_location", "cReceivingLoc")
    body = {"cWarehouse": "ENT-01", "cCode": "EXP-02", "cType": "shipping", "lBlocked": True, "lActive": True}
    assert client.post("/api/locations", json=body).status_code == 201
    assert error(client.put("/api/warehouses/ENT-01", json={"cShippingLoc": "EXP-02"})) == (
        400,
        "blocked_location",
        "cShippingLoc",
    )


def test_the_lookup_filters_by_type_and_leaves_out_what_cannot_be_chosen(client):
    client.post(
        "/api/locations", json={"cWarehouse": "ENT-01", "cCode": "REC-02", "cType": "receiving", "lBlocked": True}
    )
    every = [r["code"] for r in client.get("/api/lookups/locations?wh=ENT-01").get_json()]
    assert {"REC-01", "REC-02", "A-01-01-A", "A-02-02-A", "EXP-01"} <= set(every)  # no type: every location
    receiving = [r["code"] for r in client.get("/api/lookups/locations?wh=ENT-01&type=RECEIVING").get_json()]
    assert receiving == ["REC-01"]  # REC-02 is blocked
    shipping = [r["code"] for r in client.get("/api/lookups/locations?wh=ENT-01&type=shipping").get_json()]
    assert shipping == ["EXP-01"]


def test_a_location_named_by_its_warehouse_cannot_change_type_be_blocked_deactivated_or_deleted(client):
    for key, body, field in (
        ("REC-01", {"cType": "picking"}, "cType"),
        ("rec-01", {"lBlocked": True}, "lBlocked"),
        ("EXP-01", {"lActive": False}, "lActive"),
        ("EXP-01", {"cType": "receiving"}, "cType"),
    ):
        r = client.put(f"/api/locations/ENT-01/{key}", json=body)
        assert error(r) == (409, "warehouse_default_location", field), key
    r = client.delete("/api/locations/ENT-01/EXP-01")
    assert error(r) == (409, "warehouse_default_location", "cCode")
    loc = client.get("/api/locations/ENT-01/REC-01").get_json()
    assert (loc["cType"], loc["lBlocked"], loc["lActive"]) == ("receiving", False, True)
    # another field of the location can still change
    r = client.put("/api/locations/ENT-01/REC-01", json={"cDescription": "Dock 1"})
    assert r.status_code == 200 and r.get_json()["cDescription"] == "Dock 1"


def test_a_location_no_warehouse_names_can_change_type(client):
    r = client.put("/api/locations/ENT-01/B-01-02-A", json={"cType": "receiving"})
    assert r.status_code == 200 and r.get_json()["cType"] == "receiving"
    # once the warehouse names another location, the old one is free again
    assert client.put("/api/warehouses/ENT-01", json={"cReceivingLoc": "B-01-02-A"}).status_code == 200
    r = client.put("/api/locations/ENT-01/REC-01", json={"cType": "picking"})
    assert r.status_code == 200 and r.get_json()["cType"] == "picking"


def test_the_lookup_of_one_type_is_sorted_by_code_ignoring_case(client):
    for code in ("rec-ok", "REC-00"):
        body = {"cWarehouse": "ENT-01", "cCode": code, "cType": "receiving", "lActive": True}
        assert client.post("/api/locations", json=body).status_code == 201
    codes = [r["code"] for r in client.get("/api/lookups/locations?wh=ENT-01&type=receiving").get_json()]
    assert codes == ["REC-00", "REC-01", "REC-OK"]
    # without a type, the locations keep their picking order (the movement, reception and production forms)
    every = [r["code"] for r in client.get("/api/lookups/locations?wh=ENT-01").get_json()]
    seq = {
        r["cCode"]: r["iPickSeq"] for r in client.get("/api/locations?cWarehouse=ENT-01&size=500").get_json()["items"]
    }
    assert [seq[c] for c in every] == sorted(seq[c] for c in every)


def test_old_data_a_wrong_location_can_still_be_edited(client):
    """A warehouse saved before the rule names a picking location: the location is not refused for an edit of
    another field; the warehouse's next save shows the error."""
    from sqlalchemy import update

    from powererp import database
    from powererp.store import Store

    wh = Store("warehouses")
    with database.engine.begin() as con:  # saved before the rule: no check
        con.execute(update(wh.t).where(wh.cols["cCode"] == "ENT-01").values({wh.cols["cReceivingLoc"]: "A-01-01-A"}))
    assert client.get("/api/warehouses/ENT-01").get_json()["cReceivingLoc"] == "A-01-01-A"
    r = client.put("/api/locations/ENT-01/A-01-01-A", json={"cDescription": "Old dock"})
    assert r.status_code == 200 and r.get_json()["cDescription"] == "Old dock"
    r = client.put("/api/warehouses/ENT-01", json={"cNameEN": "Main"})
    assert error(r) == (400, "wrong_location_type", "cReceivingLoc")


def test_a_warehouse_is_deleted_with_its_locations(client):
    assert client.post("/api/warehouses", json={"cCode": "TMP", "cNameFR": "Temporaire"}).status_code == 201
    body = {"cWarehouse": "TMP", "cCode": "R1", "cType": "receiving", "lActive": True}
    assert client.post("/api/locations", json=body).status_code == 201
    assert client.put("/api/warehouses/TMP", json={"cReceivingLoc": "R1"}).status_code == 200
    assert client.delete("/api/warehouses/TMP").status_code == 200
    assert client.get("/api/warehouses/TMP").status_code == 404
    assert client.get("/api/locations/TMP/R1").status_code == 404
    assert client.delete("/api/warehouses/NOPE").status_code == 404
