"""Purchasing, suppliers and quality review fixes: receptions against their PO (M10), the statuses of a supplier
invoice and its billing flags (M9, decision 0008), a PO referred to (M9), supplier delete (M11), the supplier code
ignoring case (L19), the lot of a nonconformance held once (M15)."""

import threading

from conftest import new_po, new_reception


def _inv(**over):
    body = {
        "cNoFourn": "TECBUR",
        "cNoFacture": "R-1",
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


# ------------------------------------------------------------------ M10: a reception and its PO


def test_a_reception_needs_an_existing_po_of_its_supplier(client):
    r = new_reception(client, no="990601", po="NOPE")
    assert r.status_code == 422 and r.get_json()["field"] == "NoBonCommande"
    r = new_reception(client, no="990602", CodeFournisseur="TECBUR")  # PO 500301 is PAPCEN's
    assert (r.status_code, r.get_json()["error"], r.get_json()["detail"]) == (422, "supplier_mismatch", "PAPCEN")
    r = new_reception(client, no="990603", CodeFournisseur="", Fournisseur="")
    assert r.status_code == 201 and r.get_json()["CodeFournisseur"] == "PAPCEN"  # taken from the PO


def test_check_warns_above_the_open_quantity_of_the_po(client):
    lines = [
        {"CodeArticle": "PAP-8511", "QuantiteRecue": "25", "PrixUnitaire": "54.90"},  # 20 ordered
        {"CodeArticle": "MON-27Q", "QuantiteRecue": "1", "PrixUnitaire": "250"},  # not on the PO
    ]
    assert new_reception(client, no="990604", Entrepot="ENT-01", lines=lines).status_code == 201
    w = client.post("/api/receptions/990604/check").get_json()["warnings"]
    assert [(x["iLine"], x["code"], x["detail"]) for x in w] == [(1, "over_po", "20"), (2, "not_on_po", "")]


# ------------------------------------------------------------------ M9: supplier invoice statuses


def test_the_status_of_an_invoice_follows_its_lifecycle(client):
    assert client.post("/api/invoices", json=_inv(cStatut="Lost")).get_json()["error"] == "invalid_choice"
    inv = client.post("/api/invoices", json=_inv()).get_json()
    url = f"/api/invoices/{inv['id']}"
    assert client.put(url, json=_inv(cStatut="Paid")).get_json()["error"] == "invalid_transition"
    assert client.put(url, json=_inv(cStatut="Posted")).get_json()["cStatut"] == "Posted"
    # posted: read only, only its payment
    r = client.put(url, json=_inv(cStatut="Posted", dTransport="9"))
    assert (r.status_code, r.get_json()["error"]) == (409, "posted")
    assert client.put(url, json=_inv(cStatut="Draft")).status_code == 409
    paid = client.put(url, json=_inv(cStatut="Paid", dTransport="9")).get_json()
    assert paid["cStatut"] == "Paid" and paid["dTransport"] == "0.00"  # the rest of the payload is ignored
    assert client.put(url, json=_inv(cStatut="Paid")).status_code == 409
    assert client.delete(url).status_code == 409


def test_deleting_an_invoice_unbills_its_receptions_and_po(client):
    # all that was received, without reception numbers (decision 0047: an invoice bills its quantities)
    lines = [
        {"cCodeProduit": "LAP-14I7", "dQuantite": "4", "dCoutUnitaire": "1250"},
        {"cCodeProduit": "DOCK-USBC", "dQuantite": "4", "dCoutUnitaire": "210"},
    ]
    inv = client.post("/api/invoices", json=_inv(cNoCommAch="500101", lines=lines)).get_json()
    assert not {"700101", "700102"} & _unbilled_recs(client) and "500101" not in _unbilled_pos(client)
    assert client.delete(f"/api/invoices/{inv['id']}").status_code == 200
    assert {"700101", "700102"} <= _unbilled_recs(client) and "500101" in _unbilled_pos(client)


def test_a_reception_taken_off_an_invoice_is_unbilled_again(client):
    # all they received (decision 0024: a reception is billed once its quantities are invoiced in full)
    two = [
        {"cCodeProduit": "LAP-14I7", "dQuantite": "4", "dCoutUnitaire": "1250", "iNoReception": "700101"},
        {"cCodeProduit": "DOCK-USBC", "dQuantite": "4", "dCoutUnitaire": "210", "iNoReception": "700102"},
    ]
    inv = client.post("/api/invoices", json=_inv(lines=two)).get_json()
    assert not {"700101", "700102"} & _unbilled_recs(client)
    client.put(f"/api/invoices/{inv['id']}", json=_inv(lines=two[:1]))
    recs = _unbilled_recs(client)
    assert "700102" in recs and "700101" not in recs


# ------------------------------------------------------------------ M9: a PO referred to


def test_a_po_with_receptions_keeps_its_quantities_and_is_not_deleted(client):
    assert new_po(client, cpo="990701", cSupplierCode="PAPCEN").status_code == 201
    assert new_reception(client, no="990702", po="990701").status_code == 201
    po = client.get("/api/purchase-orders/990701").get_json()
    assert client.delete("/api/purchase-orders/990701").status_code == 409
    more = [{**po["lines"][0], "dQuantity": "5"}]
    r = client.put("/api/purchase-orders/990701", json={**po, "lines": more})
    assert (r.status_code, r.get_json()["error"]) == (409, "po_in_use")
    cheaper = [{**po["lines"][0], "dUnitCost": "9.00"}]
    assert client.put("/api/purchase-orders/990701", json={**po, "lines": cheaper}).status_code == 200
    client.delete("/api/receptions/990702")
    assert client.delete("/api/purchase-orders/990701").status_code == 200


# ------------------------------------------------------------------ M11, L19: suppliers


def test_a_used_supplier_is_not_deleted_and_its_code_ignores_case(client):
    assert client.get("/api/suppliers/lumpro").get_json()["cCode"] == "LUMPRO"
    assert client.delete("/api/suppliers/LUMPRO").status_code == 409  # products, POs
    client.post("/api/suppliers", json={"cCode": "ZZSUP", "cName": "Test"})
    assert new_po(client, cpo="990801", cSupplierCode="ZZSUP").status_code == 201
    assert client.delete("/api/suppliers/zzsup").status_code == 409  # its PO
    client.delete("/api/purchase-orders/990801")
    assert client.delete("/api/suppliers/zzsup").status_code == 200


# ------------------------------------------------------------------ M15: the lot of a nonconformance


def _lot_in_stock(client):
    rows = client.get("/api/lot-status").get_json()["items"]
    return next(r for r in rows if r["cStatus"] == "released")


def test_a_nonconformance_holds_its_lot_once_and_keeps_it(client):
    lot = _lot_in_stock(client)
    nc = client.post(
        "/api/nonconformances",
        json={"cProduct": lot["cProduct"], "cLot": lot["cLot"], "cDescription": "mould", "lHoldLot": True},
    ).get_json()
    url = f"/api/lot-status/{lot['cProduct']}/{lot['cLot']}"
    assert client.get(url).get_json()["cStatus"] == "on_hold"
    client.post(url, json={"cStatus": "released", "cReason": "lab ok"})
    saved = client.put(f"/api/nonconformances/{nc['iNo']}", json={**nc, "cDescription": "mould, checked"})
    assert saved.status_code == 200
    assert client.get(url).get_json()["cStatus"] == "released"  # not held again by a save
    other = client.put(f"/api/nonconformances/{nc['iNo']}", json={**nc, "cLot": ""})
    assert (other.status_code, other.get_json()["error"]) == (409, "nc_holds_lot")


# ------------------------------------------------------------------ locks of the billing (code review H1, M1, M2)


def _together(app, client, *calls):
    """Run the calls (method, url, json) at the same time, each with its own client (request, transaction)."""
    barrier = threading.Barrier(len(calls))
    out: list = [None] * len(calls)

    def run(i, method, url, body):
        c = app.test_client()
        c.environ_base.update(client.environ_base)
        barrier.wait()
        r = getattr(c, method)(url, json=body) if body is not None else getattr(c, method)(url)
        out[i] = (r.status_code, r.get_json())

    threads = [threading.Thread(target=run, args=(i, *call)) for i, call in enumerate(calls)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    return out


def _billed_reception(client, no, received="1", invoiced="1"):
    """A reception of PAPCEN (PO 500301) and the invoice lines that bill `invoiced` of it."""
    lines = [{"CodeArticle": "MON-27Q", "QuantiteRecue": received, "PrixUnitaire": "250.00"}]
    assert new_reception(client, no=no, Entrepot="ENT-01", lines=lines).status_code == 201
    return [{"cCodeProduit": "MON-27Q", "dQuantite": invoiced, "dCoutUnitaire": "250", "iNoReception": no}]


def _rec_inv(**over):
    """An invoice of the receptions' supplier (decision 0024: a reception of another supplier is refused)."""
    return _inv(cNoFourn="PAPCEN", **over)


def test_an_invoice_deleted_while_its_reception_is_posted_keeps_the_post(app, client):
    inv = client.post("/api/invoices", json=_rec_inv(lines=_billed_reception(client, "990901"))).get_json()
    res = _together(
        app, client, ("delete", f"/api/invoices/{inv['id']}", None), ("post", "/api/receptions/990901/post", None)
    )
    assert [r[0] for r in res] == [200, 200]
    rec = client.get("/api/receptions/990901").get_json()
    assert rec["lStockPosted"] is True and rec["lUnbilled"] is True and len(rec["movements"]) == 1
    assert client.post("/api/receptions/990901/post").status_code == 409


def test_two_invoices_of_one_reception_deleted_together_unbill_it(app, client):
    # each invoice bills half of it (one invoice billing it all would leave nothing for the other: refused)
    lines = _billed_reception(client, "990902", received="2", invoiced="1")
    a = client.post("/api/invoices", json=_rec_inv(cNoFacture="A-1", lines=lines)).get_json()
    b = client.post("/api/invoices", json=_rec_inv(cNoFacture="B-1", lines=lines)).get_json()
    assert "990902" not in _unbilled_recs(client)
    res = _together(
        app, client, ("delete", f"/api/invoices/{a['id']}", None), ("delete", f"/api/invoices/{b['id']}", None)
    )
    assert [r[0] for r in res] == [200, 200]
    assert "990902" in _unbilled_recs(client)


def test_a_reception_and_the_delete_of_its_po_at_once_never_both_succeed(app, client):
    assert new_po(client, cpo="990903", cSupplierCode="PAPCEN").status_code == 201
    body = {
        "NoReception": "990904",
        "NoBonCommande": "990903",
        "DateReception": "2026-10-02",
        "CodeFournisseur": "PAPCEN",
        "lines": [{"CodeArticle": "ITEM-1", "QuantiteRecue": "1", "PrixUnitaire": "1"}],
    }
    res = _together(app, client, ("post", "/api/receptions", body), ("delete", "/api/purchase-orders/990903", None))
    codes = sorted(r[0] for r in res)
    assert codes in ([201, 409], [200, 422]), res
    po = client.get("/api/purchase-orders/990903").status_code
    rec = client.get("/api/receptions/990904").status_code
    assert (po, rec) in ((200, 200), (404, 404))


def test_an_unbilled_po_keeps_its_blanket_order_flag(client):
    assert new_po(client, cpo="990905", cSupplierCode="TECBUR", lBlanketOrder=True).status_code == 201
    assert new_reception(client, no="990906", po="990905", CodeFournisseur="TECBUR").status_code == 201
    [got] = client.get("/api/receptions/990906").get_json()["lines"]
    line = {"cCodeProduit": got["CodeArticle"], "dQuantite": got["QuantiteRecue"], "dCoutUnitaire": "1"}
    inv = client.post("/api/invoices", json=_inv(cNoCommAch="990905", lines=[line])).get_json()
    assert "990905" not in _unbilled_pos(client)  # its only reception is billed
    client.delete(f"/api/invoices/{inv['id']}")
    po = client.get("/api/purchase-orders/990905").get_json()
    assert po["lUnbilled"] is True and po["lBlanketOrder"] is True


def test_a_reception_moved_to_another_po_while_an_invoice_locks_it_is_a_conflict(client, monkeypatch):
    """The PO of a reception is read again once the reception is locked: another PO then would be locked after the
    reception (against the lock order of decision 0008): 409, nothing written."""
    from powererp.modules.purchasing import repository

    lines = _billed_reception(client, "990907")
    real_lock, real_po_of = repository.rec_lock, repository.po_of_receptions
    moved = {"yes": False}

    def rec_lock(no):
        ok = real_lock(no)
        moved["yes"] = True  # another request changed the PO of the reception just before this lock
        return ok

    def po_of_receptions(numbers):
        out = real_po_of(numbers)
        return {k: "990999" for k in out} if moved["yes"] else out

    monkeypatch.setattr(repository, "rec_lock", rec_lock)
    monkeypatch.setattr(repository, "po_of_receptions", po_of_receptions)
    r = client.post("/api/invoices", json=_rec_inv(cNoFacture="MOVED-1", lines=lines))
    assert (r.status_code, r.get_json()["error"]) == (409, "conflict")
    monkeypatch.undo()
    assert "990907" in _unbilled_recs(client)  # nothing was billed
