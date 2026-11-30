"""GL accounts and cost centers still used cannot be deleted (409 in_use); the lookups get their language and
parent from the route (no request read in the services); a category cannot become its own ancestor."""

from __future__ import annotations

from conftest import new_po, new_reception


def _used_reception(client, gl="", cc1="", cc2=""):
    assert new_po(client, "990501").status_code == 201
    r = new_reception(client, "990601", "990501", CodeFournisseur="TECBUR")
    assert r.status_code == 201, r.get_json()
    rec = r.get_json()
    for ln in rec["lines"]:
        ln.update({"cGL": gl, "cCC1": cc1, "cCC2": cc2})
    r = client.put("/api/receptions/990601", json=rec)
    assert r.status_code == 200, r.get_json()


def test_a_gl_account_used_by_a_purchase_line_or_a_tax_code_is_not_deleted(client):
    for code in ("8801", "8802", "8803"):
        assert client.post("/api/gl-accounts", json={"cCode": code, "cDesc": code}).status_code == 201
    _used_reception(client, gl="8801")
    r = client.delete("/api/gl-accounts/8801")
    assert (r.status_code, r.get_json()["error"]) == (409, "in_use")

    tax = client.get("/api/tax-codes?size=1").get_json()["items"][0]
    tax = client.get(f"/api/tax-codes/{tax['cCode']}").get_json()
    assert client.put(f"/api/tax-codes/{tax['cCode']}", json={**tax, "cGLRecoverable": "8802"}).status_code == 200
    assert client.delete("/api/gl-accounts/8802").status_code == 409

    assert client.delete("/api/gl-accounts/8803").status_code == 200  # not used


def test_a_cost_center_used_by_a_purchase_line_is_not_deleted(client):
    assert client.post("/api/cost-centers", json={"cCC1": "880", "cDesc": "Dept"}).status_code == 201
    assert client.post("/api/cost-centers", json={"cCC1": "880", "cCC2": "881", "cDesc": "Sub"}).status_code == 201
    assert client.post("/api/cost-centers", json={"cCC1": "880", "cCC2": "882", "cDesc": "Sub"}).status_code == 201
    _used_reception(client, cc1="880", cc2="881")
    assert client.delete("/api/cost-centers/880/881").status_code == 409
    assert client.delete("/api/cost-centers/880/882").status_code == 200


def test_lookups_get_the_language_and_the_department_from_the_route(client):
    assert client.post("/api/cost-centers", json={"cCC1": "890", "cDesc": "Dépt", "cDescEN": "Dept"}).status_code == 201
    body = {"cCC1": "890", "cCC2": "891", "cDesc": "Sous", "cDescEN": "Sub"}
    assert client.post("/api/cost-centers", json=body).status_code == 201
    assert client.get("/api/lookups/cc2?cc1=890&lang=en").get_json() == [{"code": "891", "label": "Sub"}]
    assert client.get("/api/lookups/cc2?cc1=890").get_json() == [{"code": "891", "label": "Sous"}]
    assert {"code": "890", "label": "Dept"} in client.get("/api/lookups/cc1?lang=en&all=1").get_json()


def test_a_category_cannot_be_its_own_ancestor(client):
    assert client.post("/api/categories", json={"cCode": "CYC-A", "cDescFR": "A"}).status_code == 201
    assert (
        client.post("/api/categories", json={"cCode": "CYC-B", "cDescFR": "B", "cParent": "CYC-A"}).status_code == 201
    )
    body = {"cCode": "CYC-C", "cDescFR": "C", "cParent": "CYC-B"}
    assert client.post("/api/categories", json=body).status_code == 201
    a = client.get("/api/categories/CYC-A").get_json()
    r = client.put("/api/categories/CYC-A", json={**a, "cParent": "CYC-C"})
    assert (r.status_code, r.get_json()["error"], r.get_json()["field"]) == (400, "category_cycle", "cParent")
