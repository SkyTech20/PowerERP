"""Purchase orders: creation, totals, unbilled flag, and amounts typed with "$".

The TPS / TVQ of a PO saved here are the server's (decision 0023): the products of these tests do not exist, so they
follow the supplier's numbers (TECBUR has both): 5 % / 9.975 % of the lines + freight."""

from conftest import new_po


def test_create_po_computes_totals(client):
    r = new_po(client, dFreight="5", dGST="99", dPST="99")  # the taxes sent are replaced by the server's
    assert r.status_code == 201
    po = r.get_json()
    assert po["cSupplierName"]  # filled from the supplier code
    assert po["lines"][0]["dTotalAmount"] == "20.00"
    assert po["dSubTotal"] == "20.00"
    assert (po["dGST"], po["dPST"]) == ("1.25", "2.49")  # (20 + 5) x 5 % / 9.975 %
    assert po["dTotalAmount"] == "28.74"
    assert po["lUnbilled"] is True
    assert client.get("/api/purchase-orders/990001").get_json()["dTotalAmount"] == "28.74"


def test_po_required_and_duplicate(client):
    assert client.post("/api/purchase-orders", json={"cPO": "990002"}).get_json() == {
        "error": "required",
        "field": "cSupplierCode",
    }
    assert new_po(client, "500101").status_code == 409


def test_empty_lines_are_dropped(client):
    po = new_po(
        client, lines=[{"cUnique": "1", "dQuantity": "1"}, {"cProductcode": "A", "dQuantity": "1", "dUnitCost": "3"}]
    ).get_json()
    assert po["lineCount"] == 1 and po["dSubTotal"] == "3.00"


# all that was received on PO 500101 (decision 0047: an invoice without reception numbers bills its quantities)
ALL_500101 = [
    {"cCodeProduit": "LAP-14I7", "dQuantite": "4", "dCoutUnitaire": "1250"},
    {"cCodeProduit": "DOCK-USBC", "dQuantite": "4", "dCoutUnitaire": "210"},
]


def _unbilled_pos(client):
    return {p["cPO"] for p in client.get("/api/purchase-orders?f_lUnbilled=true&size=500").get_json()["items"]}


def test_unbilled_flag_moves_po_in_and_out_of_unbilled_list(client):
    """Decision 0024: "Not invoiced yet" of a PO is set by its invoices, never by the PO form."""
    assert new_po(client, lUnbilled=False).get_json()["lUnbilled"] is True  # a new PO waits for its invoice
    put = {"cSupplierCode": "TECBUR", "lUnbilled": False, "lines": []}
    assert client.put("/api/purchase-orders/990001", json=put).get_json()["lUnbilled"] is True
    # the flag moves with the invoices: PO 500101 billed (no reception numbers), then the invoice deleted
    inv = {"cNoFourn": "TECBUR", "cNoFacture": "U-1", "dDateFacture": "2026-10-05", "cNoCommAch": "500101"}
    inv = client.post("/api/invoices", json={**inv, "lines": ALL_500101}).get_json()
    assert "500101" not in _unbilled_pos(client)
    assert client.delete(f"/api/invoices/{inv['id']}").status_code == 200
    assert "500101" in _unbilled_pos(client)


def test_a_po_form_opened_before_its_invoice_does_not_reopen_it(client):
    form = client.get("/api/purchase-orders/500101").get_json()
    assert form["lUnbilled"] is True
    inv = {"cNoFourn": "TECBUR", "cNoFacture": "U-2", "dDateFacture": "2026-10-05", "cNoCommAch": "500101"}
    client.post("/api/invoices", json={**inv, "lines": ALL_500101})
    assert "500101" not in _unbilled_pos(client)
    saved = client.put("/api/purchase-orders/500101", json=form)  # the stale form saved (lUnbilled: true)
    assert saved.status_code == 200 and saved.get_json()["lUnbilled"] is False
    assert "500101" not in _unbilled_pos(client)


def test_update_and_delete_po(client):
    new_po(client)
    upd = client.put(
        "/api/purchase-orders/990001",
        json={"cSupplierCode": "TECBUR", "lines": [{"cProductcode": "X", "dQuantity": "3", "dUnitCost": "2.5"}]},
    ).get_json()
    assert (upd["dGST"], upd["dPST"]) == ("0.38", "0.75")  # the taxes calculated again on the new lines
    assert upd["dTotalAmount"] == "8.63"
    assert client.delete("/api/purchase-orders/990001").status_code == 200
    assert client.get("/api/purchase-orders/990001").status_code == 404


def test_po_amounts_typed_with_dollar_sign(client):
    """Regression: "$" in the unit cost was saved as typed and the line total became 0."""
    po = new_po(
        client,
        dFreight="$5.00",
        dGST="1,25 $",
        dPST="$2.49",
        lines=[
            {"cUnique": "1", "cProductcode": "A", "dQuantity": "2", "dUnitCost": "$10.00"},
            {"cUnique": "2", "cProductcode": "B", "dQuantity": "1", "dUnitCost": "1 234,50 $"},
        ],
    ).get_json()
    assert [l["dUnitCost"] for l in po["lines"]] == ["10.00", "1234.50"]
    assert [l["dTotalAmount"] for l in po["lines"]] == ["20.00", "1234.50"]
    assert po["dSubTotal"] == "1254.50"
    # the taxes are the server's (decision 0023), not the ones typed: (1254.50 + 5) x 5 % / 9.975 %
    assert po["dFreight"] == "5.00" and po["dGST"] == "62.98" and po["dPST"] == "125.64"
    assert po["dTotalAmount"] == "1448.12"


def test_existing_demo_po_is_unchanged(client):
    po = client.get("/api/purchase-orders/500101").get_json()
    assert po["cSupplierCode"] == "TECBUR"
    assert po["dTotalAmount"] == "6714.54"
    assert [l["dUnitCost"] for l in po["lines"]] == ["1250.00", "210.00"]


def test_po_refuses_an_unknown_supplier_and_negative_lines(client):
    # S1 of the API audit: these were saved (201 / 200)
    r = new_po(client, cSupplierCode="NOPE")
    assert (r.status_code, r.get_json()) == (422, {"error": "unknown_ref", "field": "cSupplierCode"})
    line = {"cUnique": "1", "cProductcode": "ITEM-1", "dQuantity": "2", "dUnitCost": "10"}
    for field, value in (("dQuantity", "-5"), ("dUnitCost", "-10")):
        r = new_po(client, lines=[{"cProductDesc": ""}, {**line, field: value}])  # an empty line is not counted
        assert (r.status_code, r.get_json()) == (
            422,
            {"error": "negative", "field": "lines", "detail": f"line 2: {field}"},
        ), field
    assert client.get("/api/purchase-orders/990001").status_code == 404  # nothing saved
    assert new_po(client, lines=[{**line, "dQuantity": "0", "dUnitCost": "0"}]).status_code == 201  # zero: allowed

    po = client.get("/api/purchase-orders/990001").get_json()
    r = client.put("/api/purchase-orders/990001", json={**po, "cSupplierCode": "NOPE2"})
    assert (r.status_code, r.get_json()) == (422, {"error": "unknown_ref", "field": "cSupplierCode"})
    r = client.put("/api/purchase-orders/990001", json={**po, "lines": [{**line, "dQuantity": "-1"}]})
    assert r.get_json() == {"error": "negative", "field": "lines", "detail": "line 1: dQuantity"}
    r = client.put("/api/purchase-orders/990001", json={**po, "cSupplierCode": "papcen"})  # another supplier, any case
    assert r.status_code == 200 and r.get_json()["cSupplierCode"].upper() == "PAPCEN"


def test_po_number_must_stay_reachable(client):
    # a "/" or a ".." made a PO that GET / DELETE /api/purchase-orders/<cPO> could no longer reach
    for cpo in ("../x", "A/B", "..", ".5", "PO 1", "x" * 31, "PO..1"):
        r = new_po(client, cpo=cpo)
        assert (r.status_code, r.get_json()) == (422, {"error": "invalid_value", "field": "cPO"}), cpo
    for cpo in ("990010", "PO-2026_01", "A.1"):
        assert new_po(client, cpo=cpo).status_code == 201, cpo
        assert client.get(f"/api/purchase-orders/{cpo}").status_code == 200, cpo
        assert client.delete(f"/api/purchase-orders/{cpo}").status_code == 200, cpo


def test_po_rules_need_the_po_rights(login):
    viewer = login(["pur.po:view"])
    assert viewer.get("/api/purchase-orders").status_code == 200
    assert new_po(viewer).status_code == 403
    assert viewer.put("/api/purchase-orders/500101", json={"cSupplierCode": "NOPE"}).status_code == 403


def test_an_old_po_with_a_negative_line_still_saves_while_that_line_is_untouched(app, client):
    from powererp import database
    from powererp.container import container_of

    line = {"cUnique": "1", "cProductcode": "ITEM-1", "dQuantity": "-2", "dUnitCost": "10"}
    with database.unit_of_work():  # saved by a path the rule does not check (save(): apCreatePO.p, replenishment)
        container_of(app).get("purchase_orders").save("990050", {"cSupplierCode": "TECBUR", "lines": [line]})
    po = client.get("/api/purchase-orders/990050").get_json()
    r = client.put("/api/purchase-orders/990050", json={**po, "cReference": "kept"})
    assert r.status_code == 200, r.get_json()
    changed = [{**po["lines"][0], "dQuantity": "-3"}]
    po["iVersion"] = r.get_json()["iVersion"]  # decision 0047: the form of the last save
    r = client.put("/api/purchase-orders/990050", json={**po, "lines": changed})
    assert r.get_json() == {"error": "negative", "field": "lines", "detail": "line 1: dQuantity"}
