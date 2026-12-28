"""Supplier invoices from their PO and receptions (decision 0024): the lines left to invoice, the receptions refused
on /api/invoices (not on apInvoiceWithPO.p), the 3-way match and what it blocks, the price tolerance setting, the
TPS / TVQ proposed by the server, and billing by quantity ("Not invoiced yet" of a reception)."""

import pytest
from conftest import PW, new_po, new_reception

PO = "990501"


def _rec_line(code, qty, cost, **more):
    return {
        "CodeArticle": code,
        "Description": code,
        "QuantiteCommandee": qty,
        "QuantiteRecue": qty,
        "PrixUnitaire": cost,
        **more,
    }


@pytest.fixture
def po(client):
    """PO 990501 of PAPCEN: 4 MON-27Q at 250 and 10 PAP-8511 at 14. Reception 990511 brought 3 MON-27Q and the 10
    PAP-8511; reception 990512 the last MON-27Q (at 252)."""
    lines = [
        {"cUnique": "1", "cProductcode": "MON-27Q", "cProductDesc": "Monitor", "dQuantity": "4", "dUnitCost": "250"},
        {"cUnique": "2", "cProductcode": "PAP-8511", "cProductDesc": "Paper", "dQuantity": "10", "dUnitCost": "14"},
    ]
    assert new_po(client, cpo=PO, cSupplierCode="PAPCEN", lines=lines).status_code == 201
    first = [_rec_line("MON-27Q", "3", "250"), _rec_line("PAP-8511", "10", "14")]
    assert new_reception(client, no="990511", po=PO, Entrepot="ENT-01", lines=first).status_code == 201
    second = [_rec_line("MON-27Q", "1", "252")]
    assert new_reception(client, no="990512", po=PO, Entrepot="ENT-01", lines=second).status_code == 201
    return PO


def _inv(lines, number="M-1", **over):
    body = {
        "cNoFourn": "PAPCEN",
        "cNoFacture": number,
        "dDateFacture": "2026-11-30",
        "cNoCommAch": PO,
        "dTransport": "0",
        "dTotalTPS": "0",
        "dTotalTVP": "0",
        "lines": lines,
    }
    body.update(over)
    return body


def _ln(code, qty, cost, rec=""):
    return {"cCodeProduit": code, "dQuantite": qty, "dCoutUnitaire": cost, "iNoReception": rec}


def _unbilled_recs(client):
    return {r["NoReception"] for r in client.get("/api/receptions?f_lUnbilled=true&size=500").get_json()["items"]}


def _unbilled_pos(client):
    return {p["cPO"] for p in client.get("/api/purchase-orders?f_lUnbilled=true&size=500").get_json()["items"]}


def _billable(client, **args):
    query = "&".join(f"{k}={v}" for k, v in args.items())
    r = client.get(f"/api/invoices/billable?{query}")
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def _left(res):
    return [(ln["iNoReception"], ln["cCodeProduit"], ln["dQuantite"], ln["dCoutUnitaire"]) for ln in res["lines"]]


# ------------------------------------------------------------------ pull from the PO / a reception


def test_the_po_gives_its_supplier_currency_and_every_reception_line_left(client, po):
    res = _billable(client, po=po)
    assert (res["cNoCommAch"], res["cNoFourn"], res["cDevise"]) == (PO, "PAPCEN", "CAD") and res["cNomFourn"]
    assert _left(res) == [
        ("990511", "MON-27Q", "3", "250"),
        ("990511", "PAP-8511", "10", "14"),
        ("990512", "MON-27Q", "1", "252"),  # the reception's price, not the PO's
    ]


def test_one_reception_brings_only_its_lines(client, po):
    res = _billable(client, reception="990512")
    assert res["cNoCommAch"] == PO and _left(res) == [("990512", "MON-27Q", "1", "252")]
    r = client.get("/api/invoices/billable?po=500301&reception=990512")
    assert (r.status_code, r.get_json()["error"]) == (422, "reception_po")
    assert client.get("/api/invoices/billable").status_code == 422


def test_a_partly_invoiced_reception_gives_what_is_left(client, po):
    inv = client.post("/api/invoices", json=_inv([_ln("MON-27Q", "2", "250", "990511")])).get_json()
    assert ("990511", "MON-27Q", "1", "250") in _left(_billable(client, po=po))
    # the invoice being edited does not count its own lines
    assert ("990511", "MON-27Q", "3", "250") in _left(_billable(client, po=po, inv=inv["id"]))


def test_the_reception_lookup_lists_what_is_left_to_invoice(client, po):
    def codes(**args):
        query = "&".join(f"{k}={v}" for k, v in args.items())
        return {r["code"] for r in client.get(f"/api/lookups/billable_receptions?all=1&{query}").get_json()}

    assert codes(supplier="PAPCEN", po=PO) == {"990511", "990512"}
    assert codes(supplier="TECBUR", po=PO) == set()
    inv = client.post("/api/invoices", json=_inv([_ln("MON-27Q", "1", "252", "990512")])).get_json()
    assert codes(supplier="PAPCEN", po=PO) == {"990511"}
    assert codes(supplier="PAPCEN", po=PO, inv=inv["id"]) == {"990511", "990512"}


# ------------------------------------------------------------------ receptions refused on /api, not for SkyAI


@pytest.mark.parametrize(
    ("over", "line", "status", "code"),
    [
        ({}, _ln("MON-27Q", "1", "250", "990599"), 422, "unknown_reception"),
        # without a PO: a PO of another supplier is refused before the receptions (decision 0027)
        ({"cNoFourn": "TECBUR", "cNoCommAch": ""}, _ln("MON-27Q", "1", "250", "990511"), 422, "reception_supplier"),
        ({"cNoCommAch": "500301"}, _ln("MON-27Q", "1", "250", "990511"), 422, "reception_po"),
    ],
)
def test_a_wrong_reception_is_refused(client, po, over, line, status, code):
    r = client.post("/api/invoices", json=_inv([line], **over))
    assert (r.status_code, r.get_json()["error"], r.get_json()["field"]) == (status, code, "lines")
    assert r.get_json()["detail"].startswith("line 1: ")


def test_a_reception_invoiced_in_full_is_refused_on_another_invoice(client, po):
    assert client.post("/api/invoices", json=_inv([_ln("MON-27Q", "3", "250", "990511")])).status_code == 201
    r = client.post("/api/invoices", json=_inv([_ln("MON-27Q", "1", "250", "990511")], number="M-2"))
    assert (r.status_code, r.get_json()["error"]) == (409, "reception_invoiced")
    # its other product is still open
    assert (
        client.post("/api/invoices", json=_inv([_ln("PAP-8511", "10", "14", "990511")], number="M-3")).status_code
        == 201
    )


def _sky(client, number, lines, **hd):
    head = "".join(f"<{k}>{v}</{k}>" for k, v in hd.items())
    rows = "".join(
        f"<ttInputDT><cCodeProduit>{c}</cCodeProduit><dQteFacturee>{q}</dQteFacturee>"
        f"<dCoutUnitaire>{u}</dCoutUnitaire><iNoReception>{r}</iNoReception></ttInputDT>"
        for c, q, u, r in lines
    )
    body = f"""<?xml version="1.0"?><dsInput><ttInputHD><cNoFourn>PAPCEN</cNoFourn><cNoFacture>{number}</cNoFacture>
        <dDateFacture>2026-11-30</dDateFacture><cNoCommAch>{PO}</cNoCommAch>{head}</ttInputHD>{rows}</dsInput>"""
    r = client.post(f"{PW}/apInvoiceWithPO.p", data=body, content_type="application/xml")
    assert r.status_code == 200 and b"ttError" not in r.get_data(), r.get_data(as_text=True)
    return client.get(f"/api/invoices?q={number}").get_json()["items"][0]


def test_skyai_is_not_refused_and_its_draft_is_matched_when_posted(client, po):
    assert client.post("/api/invoices", json=_inv([_ln("MON-27Q", "3", "250", "990511")])).status_code == 201
    # already invoiced in full: refused on /api, accepted from SkyAI (its contract is unchanged)
    sky = _sky(client, "SKY-M1", [("MON-27Q", "3", "250", "990511")])
    assert sky["cStatut"] == "Posted"
    # a SkyAI draft over the quantity received is posted from the ERP: the match refuses it
    draft = _sky(client, "SKY-M2", [("MON-27Q", "2", "252", "990512")], lIncomplete="true")
    full = client.get(f"/api/invoices/{draft['id']}").get_json()
    r = client.put(f"/api/invoices/{draft['id']}", json={**full, "cStatut": "Posted"})
    assert (r.status_code, r.get_json()["error"]) == (409, "match_failed")


# ------------------------------------------------------------------ the match and what it blocks


def test_the_match_of_each_line_and_its_summary(client, po):
    lines = [
        _ln("MON-27Q", "4", "250", "990511"),
        _ln("PAP-8511", "10", "15", "990511"),
        {"cDescription": "Fee", "dMontant": "5"},
    ]
    inv = client.post("/api/invoices", json=_inv(lines)).get_json()
    assert inv["cStatut"] == "Draft"  # saved with its warnings
    m = [ln["match"] for ln in client.get(f"/api/invoices/{inv['id']}").get_json()["lines"]]
    assert m[0]["blocking"] and m[0]["issues"][0] == {"code": "qty", "dOpen": "3", "dQty": "4"}
    assert m[1]["blocking"] and m[1]["issues"][0]["code"] == "price" and m[1]["issues"][0]["dPct"] == "7.14"
    assert m[2] is None  # no product: not matched
    assert inv["matchSummary"] == {"iChecked": 2, "iOk": 0, "iBlocking": 2, "dTolerance": "2"}
    ok = client.post("/api/invoices", json=_inv([_ln("MON-27Q", "1", "252", "990512")], number="M-2")).get_json()
    assert ok["lines"][0]["match"]["ok"] is True and ok["matchSummary"]["iOk"] == 1  # 252 vs PO 250: 0.8 %


def test_posting_is_refused_over_the_quantity_received(client, po):
    inv = client.post("/api/invoices", json=_inv([_ln("MON-27Q", "4", "250", "990511")])).get_json()
    r = client.put(f"/api/invoices/{inv['id']}", json=_inv([_ln("MON-27Q", "4", "250", "990511")], cStatut="Posted"))
    assert (r.status_code, r.get_json()["error"], r.get_json()["field"]) == (409, "match_failed", "lines")
    assert r.get_json()["detail"] == "line 1: qty 4 > 3"
    r = client.post("/api/invoices", json=_inv([_ln("MON-27Q", "4", "250", "990511")], number="M-2", cStatut="Posted"))
    assert r.status_code == 409


def test_posting_follows_the_price_tolerance(client, admin, po):
    over = client.post("/api/invoices", json=_inv([_ln("MON-27Q", "3", "260", "990511")])).get_json()  # 4 %
    r = client.put(f"/api/invoices/{over['id']}", json=_inv([_ln("MON-27Q", "3", "260", "990511")], cStatut="Posted"))
    assert (r.status_code, r.get_json()["error"]) == (409, "match_failed") and "price" in r.get_json()["detail"]
    within = _inv([_ln("PAP-8511", "10", "14.25", "990511")], number="M-2", cStatut="Posted")  # 1.8 %
    assert client.post("/api/invoices", json=within).status_code == 201
    # the tolerance is a setting of the company (System settings)
    company = admin.get("/api/company").get_json()
    assert company["dMatchTolerancePct"] in ("2", "2.0")
    assert (
        admin.put("/api/admin/company", json={**company, "dMatchTolerancePct": "150"}).get_json()["error"]
        == "invalid_value"
    )
    assert admin.put("/api/admin/company", json={**company, "dMatchTolerancePct": "5"}).status_code == 200
    r = client.put(f"/api/invoices/{over['id']}", json=_inv([_ln("MON-27Q", "3", "260", "990511")], cStatut="Posted"))
    assert r.status_code == 200 and r.get_json()["matchSummary"]["dTolerance"] == "5"


def test_an_invoice_without_a_po_is_not_matched(client):
    inv = client.post(
        "/api/invoices", json=_inv([{"cDescription": "Rent", "dMontant": "100"}], cNoCommAch="", cStatut="Posted")
    )
    assert inv.status_code == 201 and inv.get_json()["matchSummary"] is None


# ------------------------------------------------------------------ taxes proposed by the server


def _calc(client, body):
    r = client.post("/api/invoices/calc", json=body)
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def test_calc_proposes_the_taxes_and_keeps_the_lines_as_sent(client, po):
    body = _inv([_ln("MON-27Q", "2", "100", "990511"), {}], dTransport="10")
    res = _calc(client, body)
    # MON-27Q (QC) 200 + freight 10 by the supplier's numbers: 10.50 TPS, 20.95 TVQ
    assert (res["dTotalTPS"], res["dTotalTVP"], res["dTotalTPSCalc"], res["dTotalTVPCalc"]) == (
        "10.50",
        "20.95",
        "10.50",
        "20.95",
    )
    assert (res["dSousTotal"], res["dTotalFacture"], res["taxDiff"]) == ("200.00", "241.45", [])
    assert len(res["lines"]) == 2 and res["lines"][1]["match"] is None and res["lines"][0]["match"]["ok"] is False


def test_a_zero_rated_product_has_no_tax(client, po):
    assert client.put("/api/products/PAP-8511", json={"cPurchaseTaxGroup": "ZERO"}).status_code == 200
    res = _calc(client, _inv([_ln("PAP-8511", "10", "14", "990511")]))
    assert (res["dTotalTPS"], res["dTotalTVP"]) == ("0.00", "0.00")


def test_a_tax_typed_by_hand_is_kept_with_a_warning(client, po):
    first = _calc(client, _inv([_ln("MON-27Q", "2", "100", "990511")]))
    assert first["dTotalTPS"] == "10.00"
    typed = _calc(client, {**first, "dTotalTPS": "12.00", "lines": [_ln("MON-27Q", "3", "100", "990511")]})
    assert typed["dTotalTPS"] == "12.00" and typed["dTotalTPSCalc"] == "15.00"
    assert typed["taxDiff"] == [{"f": "dTotalTPS", "dCalc": "15.00"}]
    assert typed["dTotalTVP"] == "29.93"  # not typed: follows the calculation
    within = _calc(client, {**typed, "dTotalTPS": "15.02"})
    assert within["taxDiff"] == []  # 0.02 or less: no warning
    # the amount typed is what is saved (the supplier's paper invoice)
    saved = client.post("/api/invoices", json={**typed, "cNoFacture": "T-9"}).get_json()
    assert saved["dTotalTPS"] == "12.00"


# ------------------------------------------------------------------ billing by quantity


def test_billing_follows_the_quantities_invoiced(client, po):
    part = client.post("/api/invoices", json=_inv([_ln("MON-27Q", "2", "250", "990511")])).get_json()
    assert {"990511", "990512"} <= _unbilled_recs(client)  # 1 MON-27Q and the PAP-8511 still to invoice
    rest = [_ln("MON-27Q", "1", "250", "990511"), _ln("PAP-8511", "10", "14", "990511")]
    second = client.post("/api/invoices", json=_inv(rest, number="M-2")).get_json()
    assert "990511" not in _unbilled_recs(client) and PO in _unbilled_pos(client)  # 990512 still open
    last = client.post("/api/invoices", json=_inv([_ln("MON-27Q", "1", "252", "990512")], number="M-3")).get_json()
    assert not {"990511", "990512"} & _unbilled_recs(client) and PO not in _unbilled_pos(client)
    # deleting an invoice: its reception (and the PO) wait for an invoice again
    assert client.delete(f"/api/invoices/{second['id']}").status_code == 200
    assert "990511" in _unbilled_recs(client) and "990512" not in _unbilled_recs(client)
    assert PO in _unbilled_pos(client)
    assert client.delete(f"/api/invoices/{part['id']}").status_code == 200
    assert client.delete(f"/api/invoices/{last['id']}").status_code == 200
    assert {"990511", "990512"} <= _unbilled_recs(client)


def test_the_reported_bug_a_form_saved_after_the_invoice_keeps_the_reception_billed(client, po):
    """The report: "Not invoiced yet" never unchecked. The reception form, opened before the invoice was saved,
    sent lUnbilled=true with Check / Put in stock (they save the form first): the billed reception was unbilled
    again, and once in the stock it could not be changed any more."""
    form = client.get("/api/receptions/990512").get_json()
    assert form["lUnbilled"] is True
    client.post("/api/invoices", json=_inv([_ln("MON-27Q", "1", "252", "990512")]))
    assert client.get("/api/receptions/990512").get_json()["lUnbilled"] is False
    assert client.put("/api/receptions/990512", json=form).status_code == 200  # Put in stock: save the form...
    assert client.post("/api/receptions/990512/post").status_code == 200  # ... then post
    rec = client.get("/api/receptions/990512").get_json()
    assert rec["lStockPosted"] is True and rec["lUnbilled"] is False and "990512" not in _unbilled_recs(client)


# ------------------------------------------------------------------ review fixes: a reception corrected, races


def _correct(client, no, qty):
    """The reception form saved with its MON-27Q received corrected to `qty` (not in the stock yet)."""
    rec = client.get(f"/api/receptions/{no}").get_json()
    for ln in rec["lines"]:
        if ln["CodeArticle"] == "MON-27Q":
            ln["QuantiteRecue"] = qty
    r = client.put(f"/api/receptions/{no}", json=rec)
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def test_a_reception_corrected_up_is_unbilled_and_back_down_is_billed(client, po):
    client.post("/api/invoices", json=_inv([_ln("MON-27Q", "1", "252", "990512")]))
    assert "990512" not in _unbilled_recs(client)
    assert _correct(client, "990512", "2")["lUnbilled"] is True  # 1 more received: waits for its invoice
    assert "990512" in _unbilled_recs(client) and PO in _unbilled_pos(client)
    assert _correct(client, "990512", "1")["lUnbilled"] is False


def test_a_reception_corrected_down_to_what_is_invoiced_is_billed(client, po):
    lines = [_ln("MON-27Q", "1", "250", "990511"), _ln("PAP-8511", "10", "14", "990511")]
    client.post("/api/invoices", json=_inv(lines))
    assert "990511" in _unbilled_recs(client)  # 2 MON-27Q still to invoice
    assert _correct(client, "990511", "1")["lUnbilled"] is False


def test_invoice_first_then_check_and_put_in_stock_keep_it_billed(client, po):
    form = client.get("/api/receptions/990512").get_json()
    client.post("/api/invoices", json=_inv([_ln("MON-27Q", "1", "252", "990512")]))
    for step in ("check", "post"):  # each saves the (stale) form first, as the screen does
        saved = client.put("/api/receptions/990512", json=form)
        assert saved.status_code == 200
        form["iVersion"] = saved.get_json()["iVersion"]  # the screen shows the answer of its save (decision 0047)
        assert client.post(f"/api/receptions/990512/{step}").status_code == 200
    assert client.get("/api/receptions/990512").get_json()["lUnbilled"] is False


def test_two_invoices_of_all_of_one_reception_at_once_one_is_refused(app, client, po):
    from test_purchasing_integrity import _together

    res = _together(
        app,
        client,
        ("post", "/api/invoices", _inv([_ln("MON-27Q", "1", "252", "990512")], number="RACE-1")),
        ("post", "/api/invoices", _inv([_ln("MON-27Q", "1", "252", "990512")], number="RACE-2")),
    )
    assert sorted((code, (body or {}).get("error")) for code, body in res) == [(201, None), (409, "reception_invoiced")]
    assert "990512" not in _unbilled_recs(client)


def test_an_invoice_and_the_post_of_its_reception_at_once(app, client, po):
    from test_purchasing_integrity import _together

    res = _together(
        app,
        client,
        ("post", "/api/invoices", _inv([_ln("MON-27Q", "1", "252", "990512")])),
        ("post", "/api/receptions/990512/post", None),
    )
    assert sorted(r[0] for r in res) == [200, 201]
    rec = client.get("/api/receptions/990512").get_json()
    assert rec["lStockPosted"] is True and rec["lUnbilled"] is False


def test_a_saved_invoice_keeps_its_taxes_when_shown(client, po):
    """A SkyAI invoice with 0 TPS / TVQ (from the paper): shown as saved, with the calculated amounts and a warning;
    the form's calculation keeps them (only a new invoice follows the calculation from 0)."""
    sky = _sky(client, "SKY-T1", [("MON-27Q", "1", "252", "990512")], lIncomplete="true")
    view = client.get(f"/api/invoices/{sky['id']}").get_json()
    assert (view["dTotalTPS"], view["dTotalTVP"]) == ("0.00", "0.00")
    assert (view["dTotalTPSCalc"], view["dTotalTVPCalc"]) == ("12.60", "25.14")
    assert [d["f"] for d in view["taxDiff"]] == ["dTotalTPS", "dTotalTVP"]
    again = _calc(client, view)
    assert (again["dTotalTPS"], again["dTotalTVP"]) == ("0.00", "0.00")
    # saved with the calculated amounts: the form follows the calculation when a line changes
    lines = [_ln("MON-27Q", "3", "250", "990511")]
    ok = client.post("/api/invoices", json=_inv(lines, number="T-2", dTotalTPS="37.50", dTotalTVP="74.81"))
    shown = client.get(f"/api/invoices/{ok.get_json()['id']}").get_json()
    assert shown["taxDiff"] == []
    changed = _calc(client, {**shown, "dTransport": "100"})
    assert changed["dTotalTPS"] == "42.50"


def test_a_posted_invoice_is_shown_as_saved(client, po):
    sky = _sky(client, "SKY-T2", [("MON-27Q", "1", "252", "990512")], dTotalFacture="300.00")
    view = client.get(f"/api/invoices/{sky['id']}").get_json()
    assert view["cStatut"] == "Posted" and view["dTotalFacture"] == "300.00" and view["dTotalTPS"] == "0.00"


def test_the_reception_lookup_needs_a_supplier_or_a_po(client, po):
    assert client.get("/api/lookups/billable_receptions?all=1").get_json() == []
