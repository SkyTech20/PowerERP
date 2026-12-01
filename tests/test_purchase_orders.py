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


def _unbilled_pos(client):
    return {p["cPO"] for p in client.get("/api/purchase-orders?f_lUnbilled=true&size=500").get_json()["items"]}


def test_unbilled_flag_moves_po_in_and_out_of_unbilled_list(client):
    """Decision 0024: "Not invoiced yet" of a PO is set by its invoices, never by the PO form."""
    assert new_po(client, lUnbilled=False).get_json()["lUnbilled"] is True  # a new PO waits for its invoice
    put = {"cSupplierCode": "TECBUR", "lUnbilled": False, "lines": []}
    assert client.put("/api/purchase-orders/990001", json=put).get_json()["lUnbilled"] is True
    # the flag moves with the invoices: PO 500101 billed whole (no reception numbers), then the invoice deleted
    inv = {"cNoFourn": "TECBUR", "cNoFacture": "U-1", "dDateFacture": "2026-10-05", "cNoCommAch": "500101"}
    inv = client.post("/api/invoices", json={**inv, "lines": [{"cDescription": "All", "dMontant": "1"}]}).get_json()
    assert "500101" not in _unbilled_pos(client)
    assert client.delete(f"/api/invoices/{inv['id']}").status_code == 200
    assert "500101" in _unbilled_pos(client)


def test_a_po_form_opened_before_its_invoice_does_not_reopen_it(client):
    form = client.get("/api/purchase-orders/500101").get_json()
    assert form["lUnbilled"] is True
    inv = {"cNoFourn": "TECBUR", "cNoFacture": "U-2", "dDateFacture": "2026-10-05", "cNoCommAch": "500101"}
    client.post("/api/invoices", json={**inv, "lines": [{"cDescription": "All", "dMontant": "1"}]})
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
