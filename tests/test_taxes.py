"""Taxes (Administration > Taxes): the routes of the tax groups that no other test called (API audit), with what
the permission of the screen (admin.taxes) allows."""


def test_tax_group_list_get_and_put(client, login):
    rows = client.get("/api/tax-groups?size=500").get_json()
    assert {"QC", "EXO"} <= {r["cCode"] for r in rows["items"]}
    qc = client.get("/api/tax-groups/qc")
    assert qc.status_code == 200 and qc.get_json()["cCode"] == "QC" and qc.get_json()["lines"]
    r = client.put("/api/tax-groups/QC", json={**qc.get_json(), "cDescEN": "Quebec (GST + QST)"})
    assert r.status_code == 200 and r.get_json()["cDescEN"] == "Quebec (GST + QST)"
    assert client.get("/api/tax-groups/NOPE").status_code == 404
    viewer = login(["admin.taxes:view"])
    assert viewer.get("/api/tax-groups").status_code == 200
    assert viewer.get("/api/tax-groups/QC").status_code == 200
    assert viewer.put("/api/tax-groups/QC", json=qc.get_json()).status_code == 403
    assert login(["inv.items:view"]).get("/api/tax-groups").status_code == 403
