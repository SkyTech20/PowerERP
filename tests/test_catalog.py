"""Catalog (Inventory > Setup): the item routes of the categories, units of measure and their conversions that no
other test called (API audit); each with what the permission of the screen (inv.setup) allows."""


def test_category_list(client, login):
    rows = client.get("/api/categories?size=500").get_json()
    assert rows["total"] >= 1 and "BOUL" in {r["cCode"] for r in rows["items"]}
    assert login(["inv.setup:view"]).get("/api/categories").status_code == 200
    assert login(["inv.items:view"]).get("/api/categories").status_code == 403  # the lookup, not the screen's list


def test_unit_of_measure_get_and_put(client, login):
    kg = client.get("/api/uom/kg")
    assert kg.status_code == 200 and kg.get_json()["cCode"] == "KG"
    r = client.put("/api/uom/KG", json={**kg.get_json(), "cDescEN": "Kilogram (kg)"})
    assert r.status_code == 200 and r.get_json()["cDescEN"] == "Kilogram (kg)"
    assert client.get("/api/uom/NOPE").status_code == 404
    viewer = login(["inv.setup:view"])
    assert viewer.get("/api/uom/KG").status_code == 200
    assert viewer.put("/api/uom/KG", json={"cDescEN": "x"}).status_code == 403


def test_unit_conversion_put_and_delete(client, login):
    assert client.post("/api/uom", json={"cCode": "BOX10", "cDescFR": "Boîte de 10"}).status_code == 201
    r = client.post("/api/uom-conversions", json={"cFromUOM": "BOX10", "cToUOM": "UN", "dFactor": "10"})
    assert r.status_code == 201, r.get_json()
    r = client.put("/api/uom-conversions/BOX10/UN", json={"dFactor": "12"})
    assert r.status_code == 200 and r.get_json()["dFactor"] == "12"
    assert client.get("/api/uom-conversions/factor?from=BOX10&to=UN").get_json()["dFactor"] == 12
    viewer = login(["inv.setup:view", "inv.setup:create"])
    assert viewer.put("/api/uom-conversions/BOX10/UN", json={"dFactor": "5"}).status_code == 403
    assert viewer.delete("/api/uom-conversions/BOX10/UN").status_code == 403
    assert client.delete("/api/uom-conversions/BOX10/UN").status_code == 200
    assert client.get("/api/uom-conversions/BOX10/UN").status_code == 404
