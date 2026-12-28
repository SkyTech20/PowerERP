"""ERP invoices: totals, duplicates, and how an invoice bills receptions and POs."""

from conftest import new_po


def _inv(**over):
    body = {
        "cNoFourn": "TECBUR",
        "cNoFacture": "T-1",
        "dDateFacture": "2026-10-05",
        "dTransport": "0",
        "dTotalTPS": "0",
        "dTotalTVP": "0",
        "lines": [{"cCodeProduit": "A", "dQuantite": "2", "dCoutUnitaire": "10"}],
    }
    body.update(over)
    return body


def _unbilled_recs(client):
    return {r["NoReception"] for r in client.get("/api/receptions?f_lUnbilled=true&size=500").get_json()["items"]}


def _unbilled_pos(client):
    return {p["cPO"] for p in client.get("/api/purchase-orders?f_lUnbilled=true&size=500").get_json()["items"]}


def test_invoice_totals(client):
    inv = client.post("/api/invoices", json=_inv(dTransport="1", dTotalTPS="$1.05", dTotalTVP="2,10")).get_json()
    assert inv["dSousTotal"] == "20.00" and inv["dTotalFacture"] == "24.15"
    assert inv["cStatut"] == "Draft" and inv["cDevise"] == "CAD" and inv["cSource"] == "ERP"
    assert inv["cNomFourn"]


def test_invoice_line_with_amount_only(client):
    inv = client.post("/api/invoices", json=_inv(lines=[{"cDescription": "Service", "dMontant": "$50"}])).get_json()
    assert inv["lines"][0]["dMontant"] == "50.00" and inv["lines"][0]["cCodeProduit"] == "LINE"


def test_invoice_duplicate_is_case_insensitive(client):
    assert client.post("/api/invoices", json=_inv()).status_code == 201
    assert client.post("/api/invoices", json=_inv(cNoFourn="tecbur", cNoFacture="t-1")).status_code == 409


def test_invoice_with_reception_bills_only_that_reception(client):
    assert {"700101", "700102"} <= _unbilled_recs(client)
    client.post(
        "/api/invoices",
        json=_inv(
            cNoCommAch="500101",
            # all it received (decision 0024: a reception is billed once its quantities are invoiced in full)
            lines=[{"cCodeProduit": "LAP-14I7", "dQuantite": "4", "dCoutUnitaire": "1250", "iNoReception": "700101"}],
        ),
    )
    recs = _unbilled_recs(client)
    assert "700101" not in recs and "700102" in recs
    assert "500101" in _unbilled_pos(client)  # 700102 is still open


def test_invoice_with_po_and_no_reception_bills_all_po_receptions(client):
    # decision 0047: by its quantities, all that was received here (it billed the PO whole whatever its lines)
    lines = [
        {"cCodeProduit": "LAP-14I7", "dQuantite": "4", "dCoutUnitaire": "1250"},
        {"cCodeProduit": "DOCK-USBC", "dQuantite": "4", "dCoutUnitaire": "210"},
    ]
    client.post("/api/invoices", json=_inv(cNoCommAch="500101", lines=lines))
    recs = _unbilled_recs(client)
    assert "700101" not in recs and "700102" not in recs
    assert "500101" not in _unbilled_pos(client)


def test_update_and_delete_invoice(client):
    inv = client.post("/api/invoices", json=_inv()).get_json()
    upd = client.put(
        f"/api/invoices/{inv['id']}",
        json=_inv(cStatut="Posted", lines=[{"cCodeProduit": "A", "dQuantite": "1", "dCoutUnitaire": "5"}]),
    ).get_json()
    assert upd["cStatut"] == "Posted" and upd["dTotalFacture"] == "5.00"
    # posted: no longer deleted (decision 0008); a draft is
    assert client.delete(f"/api/invoices/{inv['id']}").status_code == 409
    draft = client.post("/api/invoices", json=_inv(cNoFacture="DEL-1")).get_json()
    assert client.delete(f"/api/invoices/{draft['id']}").status_code == 200
    assert client.get(f"/api/invoices/{draft['id']}").status_code == 404


# ------------------------------------------------------------------ the PO named must exist (decision 0027)


def _drop_po(cpo):
    """Take a PO out of the database behind the API (an older invoice whose PO is gone: the API refuses the delete
    of a PO an invoice refers to). The tables are put back before the next test."""
    from sqlalchemy import text

    from powererp import database

    with database.session_scope() as s:
        s.execute(text("DELETE FROM purchase_orders WHERE po_no = :po"), {"po": cpo})  # its lines cascade


def test_an_unknown_po_is_refused(client):
    r = client.post("/api/invoices", json=_inv(cNoCommAch="999999"))
    assert (r.status_code, r.get_json()["error"], r.get_json()["field"]) == (422, "unknown_ref", "cNoCommAch")
    assert not [i for i in client.get("/api/invoices?q=T-1").get_json()["items"] if i["cNoFacture"] == "T-1"]
    inv = client.post("/api/invoices", json=_inv()).get_json()
    r = client.put(f"/api/invoices/{inv['id']}", json=_inv(cNoCommAch="999999"))
    assert (r.status_code, r.get_json()["error"], r.get_json()["field"]) == (422, "unknown_ref", "cNoCommAch")
    assert not client.get(f"/api/invoices/{inv['id']}").get_json().get("cNoCommAch")  # nothing saved


def test_a_po_of_another_supplier_is_refused(client):
    # 500101 is TECBUR's PO
    r = client.post("/api/invoices", json=_inv(cNoFourn="PAPCEN", cNoCommAch="500101"))
    body = r.get_json()
    assert (r.status_code, body["error"], body["field"], body["detail"]) == (
        422,
        "supplier_mismatch",
        "cNoFourn",
        "TECBUR",
    )
    inv = client.post("/api/invoices", json=_inv(cNoCommAch="500101")).get_json()
    r = client.put(f"/api/invoices/{inv['id']}", json=_inv(cNoFourn="PAPCEN", cNoCommAch="500101"))
    assert (r.status_code, r.get_json()["error"]) == (422, "supplier_mismatch")


def test_the_po_of_the_supplier_or_no_po_is_accepted(client):
    assert client.post("/api/invoices", json=_inv()).status_code == 201  # no PO (decision 0024)
    # the supplier is compared ignoring case
    r = client.post("/api/invoices", json=_inv(cNoFourn="tecbur", cNoFacture="T-2", cNoCommAch="500101"))
    assert r.status_code == 201 and r.get_json()["cNoCommAch"] == "500101"


def test_an_invoice_whose_po_is_gone_is_still_saved_while_its_po_and_supplier_stay(client):
    assert new_po(client, cpo="990701").status_code == 201  # TECBUR
    inv = client.post("/api/invoices", json=_inv(cNoCommAch="990701")).get_json()
    _drop_po("990701")
    lines = [{"cCodeProduit": "A", "dQuantite": "3", "dCoutUnitaire": "10"}]
    r = client.put(f"/api/invoices/{inv['id']}", json=_inv(cNoCommAch="990701", lines=lines))
    assert r.status_code == 200 and r.get_json()["dSousTotal"] == "30.00"
    # changing its supplier checks the PO again
    r = client.put(f"/api/invoices/{inv['id']}", json=_inv(cNoFourn="PAPCEN", cNoCommAch="990701"))
    assert (r.status_code, r.get_json()["error"]) == (422, "unknown_ref")


def test_an_invoice_whose_po_is_gone_is_still_posted_and_paid(client):
    # a line without an item is not matched (decision 0024): only the PO being gone is tested here
    service = [{"cDescription": "Service", "dMontant": "50"}]
    assert new_po(client, cpo="990702").status_code == 201  # TECBUR
    inv = client.post("/api/invoices", json=_inv(cNoCommAch="990702", lines=service)).get_json()
    _drop_po("990702")
    r = client.put(f"/api/invoices/{inv['id']}", json=_inv(cNoCommAch="990702", lines=service, cStatut="Posted"))
    assert r.status_code == 200 and r.get_json()["cStatut"] == "Posted", r.get_json()
    r = client.put(f"/api/invoices/{inv['id']}", json=_inv(cNoCommAch="990702", lines=service, cStatut="Paid"))
    assert r.status_code == 200 and r.get_json()["cStatut"] == "Paid", r.get_json()
