"""Catalog v2 (docs/decisions/0041 §3, item P1 of wave W1): SKU and barcode unique per company, GTIN check digit,
variants of a template, the archive check, and the costs and margins behind "inv.items:cost" (QA-04, QA-23 export)."""

from conftest import ADMIN_PASSWORD

BODY = {"cDescFR": "Article", "cDescEN": "Item", "cStockUOM": "UN", "cCategory": "PAP", "cSalesTaxGroup": "QC"}
EAN = "4006381333931"  # a GTIN-13 with its check digit
UPC_A = "036000291452"  # a GTIN-12
COST_KEYS = {"dStdCost", "dAvgCost", "dLastCost", "dCost", "dMargin", "dMarginPct", "dStockValue"}


def product(c, code, headers=None, **over):
    return c.post("/api/products", json={**BODY, "cCode": code, **over}, headers=headers or {})


# ------------------------------------------------------------------ QA-04: SKU and barcode unique per company


def test_sku_is_unique_per_company(app, tenants, admin_b):
    a = tenants.login(app, "admin", ADMIN_PASSWORD)
    assert product(a, "QA04-SKU").status_code == 201
    r = product(a, "QA04-SKU")
    assert r.status_code == 409 and r.get_json() == {"error": "duplicate", "field": "cCode"}
    assert product(a, "qa04-sku").status_code == 409  # ignoring case
    # the same SKU in company B (another account) and in company A2 (same account)
    assert product(admin_b, "QA04-SKU").status_code == 201
    assert product(a, "QA04-SKU", {"X-Company": str(tenants.a2.company_id)}).status_code == 201
    assert product(admin_b, "QA04-SKU").status_code == 409


def test_barcode_check_digit_and_unique_per_company(app, tenants, admin_b):
    a = tenants.login(app, "admin", ADMIN_PASSWORD)
    r = product(a, "BC-1", cUPC="4006381 333931")  # the spaces between the groups are left out
    assert r.status_code == 201 and r.get_json()["cUPC"] == EAN
    for bad in ("4006381333932", "40063813339", "ABCDEFGH", "400638133393X"):
        r = product(a, "BC-BAD", cUPC=bad)
        assert (r.status_code, r.get_json()) == (422, {"error": "invalid_value", "field": "cUPC"}), bad
    r = product(a, "BC-2", cUPC=EAN)
    assert r.status_code == 409 and r.get_json() == {"error": "duplicate", "field": "cUPC", "detail": "BC-1"}
    assert product(a, "BC-2", cUPC=UPC_A).status_code == 201
    assert a.put("/api/products/BC-2", json={"cUPC": EAN}).status_code == 409
    assert a.put("/api/products/BC-2", json={"cUPC": "96385074"}).status_code == 200  # a GTIN-8
    assert product(admin_b, "BC-1", cUPC=EAN).status_code == 201  # another company
    # found by its barcode, in the caller's company only
    assert a.get(f"/api/v1/items/by-barcode/{EAN}").get_json()["cCode"] == "BC-1"
    assert a.get("/api/v1/items/by-barcode/96385074").get_json()["cCode"] == "BC-2"
    assert a.get(f"/api/v1/items/by-barcode/{UPC_A}").status_code == 404
    assert admin_b.get(f"/api/v1/items/by-barcode/{EAN}").get_json()["cDescFR"] == "Article"


def test_a_barcode_stored_before_the_rule_stays_until_it_changes(client):
    from powererp import database
    from powererp.store import store

    assert product(client, "OLD-UPC").status_code == 201
    with database.unit_of_work():
        row = store("products").get("OLD-UPC")
        store("products").update({**row, "cUPC": "12345"})  # written before the check digit rule
    r = client.put("/api/products/OLD-UPC", json={"cDescFR": "Renommé"})
    assert r.status_code == 200 and r.get_json()["cUPC"] == "12345"
    assert client.put("/api/products/OLD-UPC", json={"cUPC": "12346"}).status_code == 422


# ------------------------------------------------------------------ variants


def _attributes(c):
    colours = [{"cCode": "RED", "cDescFR": "Rouge", "cDescEN": "Red"}, {"cCode": "BLUE", "cDescFR": "Bleu"}]
    r = c.post("/api/item-attributes", json={"cCode": "COLOR", "cDescFR": "Couleur", "values": colours})
    assert r.status_code == 201, r.get_json()
    sizes = [{"cCode": "S", "cDescFR": "Petit"}, {"cCode": "M", "cDescFR": "Moyen"}]
    assert (
        c.post("/api/item-attributes", json={"cCode": "SIZE", "cDescFR": "Taille", "values": sizes}).status_code == 201
    )


def test_attribute_values_are_checked(client):
    r = client.post("/api/item-attributes", json={"cCode": "A B", "cDescFR": "x"})
    assert r.get_json() == {"error": "invalid_value", "field": "cCode"}
    r = client.post(
        "/api/item-attributes", json={"cCode": "FIT", "cDescFR": "Coupe", "values": [{"cCode": "S"}, {"cCode": "s"}]}
    )
    assert r.status_code == 422 and r.get_json()["error"] == "duplicate" and r.get_json()["field"] == "values"
    r = client.post("/api/item-attributes", json={"cCode": "FIT", "cDescFR": "Coupe", "values": [{"cCode": "A=B"}]})
    assert r.get_json()["error"] == "invalid_value"
    r = client.post("/api/item-attributes", json={"cCode": "FIT", "cDescFR": "Coupe", "values": [{"cCode": "SLIM"}]})
    assert r.status_code == 201 and r.get_json()["values"][0]["iSeq"] == 1


def test_variants_of_a_template(client, login):
    _attributes(client)
    r = product(client, "TSHIRT", cDescFR="T-shirt", lTemplate=True, dPrice1="20", dStdCost="8")
    tpl = r.get_json()
    assert r.status_code == 201 and (tpl["lStocked"], tpl["lSellable"], tpl["lPurchasable"]) == (False, False, False)
    r = client.post("/api/v1/items/TSHIRT/variants", json={"attributes": {"SIZE": [], "color": ["red", "BLUE"]}})
    assert r.status_code == 201, r.get_json()
    made = {v["cCode"]: v for v in r.get_json()}
    assert set(made) == {"TSHIRT-BLUE-M", "TSHIRT-BLUE-S", "TSHIRT-RED-M", "TSHIRT-RED-S"}
    assert made["TSHIRT-RED-M"]["cCombinationKey"] == "COLOR=RED;SIZE=M"
    v = client.get("/api/products/TSHIRT-RED-M").get_json()
    assert (v["cTemplate"], v["lTemplate"], v["lStocked"], v["lSellable"]) == ("TSHIRT", False, True, True)
    assert (v["dPrice1"], v["dStdCost"], v["cDescFR"]) == ("20", "8", "T-shirt Rouge, Moyen")
    assert v["variant_values"] == [{"cAttribute": "COLOR", "cValue": "RED"}, {"cAttribute": "SIZE", "cValue": "M"}]
    # again: every combination exists, nothing made; the same key answers the first answer again
    assert client.post("/api/v1/items/TSHIRT/variants", json={"attributes": {"COLOR": [], "SIZE": []}}).get_json() == []
    headers = {"Idempotency-Key": "variants-1"}
    body = {"attributes": {"COLOR": ["BLUE"], "SIZE": ["M"]}}
    first = client.post("/api/v1/items/TSHIRT/variants", json=body, headers=headers)
    again = client.post("/api/v1/items/TSHIRT/variants", json=body, headers=headers)
    assert first.status_code == again.status_code == 201 and again.headers.get("Idempotent-Replayed") == "true"
    # a variant made by hand with a combination the template already has
    r = product(
        client,
        "TSHIRT-X",
        cTemplate="tshirt",
        variant_values=[{"cAttribute": "size", "cValue": "m"}, {"cAttribute": "COLOR", "cValue": "RED"}],
    )
    assert r.status_code == 409 and r.get_json() == {
        "error": "duplicate",
        "field": "variant_values",
        "detail": "TSHIRT-RED-M",
    }
    r = product(client, "TSHIRT-X", cTemplate="TSHIRT", variant_values=[{"cAttribute": "SIZE", "cValue": "XL"}])
    assert r.get_json() == {"error": "unknown_ref", "field": "variant_values", "detail": "line 1: SIZE=XL"}
    assert product(client, "TSHIRT-X", cTemplate="TUBE-T8", variant_values=[]).get_json()["field"] == "cTemplate"
    # errors of the generation
    r = client.post("/api/v1/items/TUBE-T8/variants", json={"attributes": {"SIZE": []}})
    assert r.get_json() == {"error": "invalid_value", "field": "lTemplate", "detail": "TUBE-T8: not a template"}
    r = client.post("/api/v1/items/TSHIRT/variants", json={"attributes": {"SIZE": ["XL"]}})
    assert r.get_json() == {"error": "unknown_ref", "field": "attributes", "detail": "SIZE=XL"}
    assert client.post("/api/v1/items/TSHIRT/variants", json={}).get_json()["error"] == "required"
    assert client.post("/api/v1/items/NOPE/variants", json={"attributes": {"SIZE": []}}).status_code == 404
    # what the variants hold back: the template, its attributes and their values
    assert client.delete("/api/products/TSHIRT").status_code == 409
    r = client.put("/api/products/TSHIRT", json={"lTemplate": False})
    assert r.status_code == 409 and r.get_json()["field"] == "lTemplate"
    assert client.delete("/api/item-attributes/COLOR").status_code == 409
    r = client.put("/api/item-attributes/COLOR", json={"values": [{"cCode": "BLUE"}]})
    assert r.status_code == 409 and r.get_json() == {"error": "in_use", "field": "values", "detail": "RED"}
    # a template is not sold, its variants are
    sale = {"cCustomer": "hotel-laurier", "dDate": "2026-11-23"}
    r = client.post("/api/sales-invoices", json={**sale, "lines": [{"cProduct": "TSHIRT", "dQty": "1"}]})
    assert r.get_json()["error"] == "not_sellable"
    r = client.post("/api/sales-invoices", json={**sale, "lines": [{"cProduct": "TSHIRT-RED-M", "dQty": "1"}]})
    assert r.status_code == 201, r.get_json()
    # the generation is a "create" of Inventory > Products
    viewer = login(["inv.items:view"])
    assert viewer.post("/api/v1/items/TSHIRT/variants", json={"attributes": {"SIZE": []}}).status_code == 403


# ------------------------------------------------------------------ QA-04: archive


def test_an_archived_item_stays_on_issued_documents_and_takes_no_new_line(client):
    inv = client.post(
        "/api/sales-invoices",
        json={"cCustomer": "hotel-laurier", "dDate": "2026-11-23", "lines": [{"cProduct": "TUBE-T8", "dQty": "2"}]},
    ).get_json()
    assert client.post(f"/api/sales-invoices/{inv['iNo']}/post").status_code == 200
    assert client.put("/api/products/TUBE-T8", json={"cStatus": "discontinued"}).status_code == 200
    issued = client.get(f"/api/sales-invoices/{inv['iNo']}").get_json()
    assert [ln["cProduct"] for ln in issued["lines"]] == ["TUBE-T8"] and issued["cStatus"] == "posted"
    assert client.get(f"/api/sales-invoices/{inv['iNo']}/print").status_code == 200
    r = client.post(
        "/api/sales-invoices",
        json={"cCustomer": "hotel-laurier", "dDate": "2026-11-23", "lines": [{"cProduct": "TUBE-T8", "dQty": "1"}]},
    )
    assert r.status_code == 422 and r.get_json()["error"] == "not_sellable"


def test_for_new_line_refuses_an_archived_product_with_inactive(app, client):
    from powererp import database
    from powererp.container import container_of
    from powererp.core.errors import AppError

    assert client.put("/api/products/TUBE-T8", json={"cStatus": "inactive"}).status_code == 200
    products = container_of(app).get("products")
    with database.unit_of_work():
        try:
            products.for_new_line("tube-t8")
            raise AssertionError("an archived product took a new line")
        except AppError as e:
            assert (e.code, e.field, e.status) == ("inactive", "cProduct", 422)
        assert products.for_new_line("CLAV-SF")["cCode"] == "CLAV-SF"


# ------------------------------------------------------------------ QA-23: costs and margins


def test_costs_and_margins_need_the_cost_permission(client, login):
    rep = login(["inv.items:view"])
    p = rep.get("/api/products/TUBE-T8").get_json()
    assert p["cCode"] == "TUBE-T8" and p["dQtyOnHand"] == "100" and not COST_KEYS & set(p)
    assert all("dPurchasePrice" not in ln for ln in p["lines"]) and all("dValue" not in s for s in p["stock"])
    # the export of the items (the list the Export CSV writes) has no cost column
    listed = rep.get("/api/products?size=500").get_json()["items"]
    assert listed and not COST_KEYS & set().union(*listed)
    manager = login(["inv.items:view", "inv.items:cost"])
    p = manager.get("/api/products/TUBE-T8").get_json()
    assert (p["dAvgCost"], p["dMarginPct"], p["lines"][0]["dPurchasePrice"]) == ("12.74", "27.2", "312.50")
    assert "dAvgCost" in manager.get("/api/products?q=TUBE-T8").get_json()["items"][0]


def test_a_save_without_the_cost_permission_keeps_the_costs(client, login):
    assert client.put("/api/products/TUBE-T8", json={"dStdCost": "11"}).status_code == 200
    editor = login(["inv.items:view", "inv.items:create", "inv.items:edit"])
    before = client.get("/api/products/TUBE-T8").get_json()
    lines = [{k: v for k, v in ln.items() if k != "dPurchasePrice"} for ln in before["lines"]]
    r = editor.put("/api/products/TUBE-T8", json={"cDescEN": "LED tube", "dStdCost": "", "lines": lines})
    assert r.status_code == 200 and not COST_KEYS & set(r.get_json())
    after = client.get("/api/products/TUBE-T8").get_json()
    assert after["cDescEN"] == "LED tube" and after["dStdCost"] == "11"
    assert after["lines"][0]["dPurchasePrice"] == before["lines"][0]["dPurchasePrice"] == "312.50"
    r = editor.post("/api/products", json={**BODY, "cCode": "NOCOST", "dStdCost": "5"})
    assert r.status_code == 201 and client.get("/api/products/NOCOST").get_json()["dStdCost"] == ""
