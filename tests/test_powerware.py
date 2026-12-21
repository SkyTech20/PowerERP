"""
PowerWARE web services read by SkyAI (same paths, parameters and XML as the real ones).
These pin the XML contract so SkyAI keeps parsing the ERP the same way.
"""

import xml.etree.ElementTree as ET

import pytest
from conftest import PW, new_po, new_reception


def _xml(resp):
    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert resp.mimetype == "application/xml"
    return ET.fromstring(resp.get_data())


def _local(e):
    return e.tag.split("}")[-1]


def _all(root, name):
    return [e for e in root.iter() if _local(e) == name]


def _text(elem, name):
    for c in elem:
        if _local(c) == name:
            return (c.text or "").strip()
    return None


def test_company_is_required(client):
    for svc in (
        "getReceivingDetails.p?NoReception=700101",
        "getUnbilledPO.p",
        "getUnbilledReceiving.p",
        "getGLaccounts.p",
        "getPODetails.p?PO=500101",
        "getSupplierTerm.p",
    ):
        assert client.get(f"{PW}/{svc}").status_code == 400, svc


def test_get_po_details(client):
    root = _xml(client.get(f"{PW}/getPODetails.p?COMPANY=MA2&PO=500101"))
    assert _local(root) == "dsPOdetail"
    hd = _all(root, "ttPOheader")[0]
    assert _text(hd, "cSupplierCode") == "TECBUR" and _text(hd, "dTotalAmount") == "6714.54"
    lines = _all(root, "ttPOdetail")
    assert [_text(l, "dUnitCost") for l in lines] == ["1250.00", "210.00"]


def test_get_po_details_not_found(client):
    assert client.get(f"{PW}/getPODetails.p?COMPANY=MA2&PO=000000").status_code == 404
    assert client.get(f"{PW}/getPODetails.p?COMPANY=XXX&PO=500101").status_code == 404


def test_po_saved_with_dollar_sign_reaches_skyai_as_numbers(client):
    """Regression: SkyAI received "<dUnitCost>$10.00</dUnitCost>" and lost the amount."""
    new_po(client, lines=[{"cUnique": "1", "cProductcode": "A", "dQuantity": "2", "dUnitCost": "$10.00"}], dGST="$1")
    root = _xml(client.get(f"{PW}/getPODetails.p?COMPANY=MA2&PO=990001"))
    for elem in _all(root, "ttPOheader") + _all(root, "ttPOdetail"):
        for c in elem:
            if _local(c).startswith("d") and _local(c) not in ("dOrderDate", "dDueDate", "dCreationDate"):
                assert "$" not in (c.text or ""), (_local(c), c.text)
    assert _text(_all(root, "ttPOdetail")[0], "dUnitCost") == "10.00"
    # 20.00 + the server's taxes (decision 0023; TECBUR has both numbers): 1.00 + 2.00
    assert _text(_all(root, "ttPOheader")[0], "dTotalAmount") == "23.00"


def test_get_receiving_details(client):
    root = _xml(client.get(f"{PW}/getReceivingDetails.p?COMPANY=MA2&NoReception=700101"))
    hd = _all(root, "ttRcvHeader")[0]
    assert _text(hd, "cPO") == "500101" and _text(hd, "dTotalAmount") == "5748.75"
    det = _all(root, "ttRcvDetail")
    assert _text(det[0], "cProductCode") == "LAP-14I7"
    assert float(_text(det[0], "dQtyReceived")) == 4


def test_reception_saved_with_dollar_sign_reaches_skyai_as_numbers(client):
    new_reception(client, lines=[{"CodeArticle": "A", "QuantiteRecue": "3", "PrixUnitaire": "$4.50"}])
    root = _xml(client.get(f"{PW}/getReceivingDetails.p?COMPANY=MA2&NoReception=990101"))
    det = _all(root, "ttRcvDetail")[0]
    assert _text(det, "dUnitCost") == "4.50"
    assert float(_text(det, "dTotalAmount")) == 13.5
    # 13.50 + the server's taxes (decision 0023; PAPCEN has both numbers): 0.68 + 1.35
    assert _text(_all(root, "ttRcvHeader")[0], "dTotalAmount") == "15.53"


def test_get_unbilled_po_with_supplier_filter(client):
    root = _xml(client.get(f"{PW}/getUnbilledPO.p?COMPANY=MA2&Supplier=tecbur"))
    pos = _all(root, "ttPO")
    assert pos and {_text(p, "cSupplierCode") for p in pos} == {"TECBUR"}
    empty = _xml(client.get(f"{PW}/getUnbilledPO.p?COMPANY=MA2&Supplier=NOPE"))
    assert _all(empty, "ttPO") == []


def test_get_unbilled_receiving(client):
    root = _xml(client.get(f"{PW}/getUnbilledReceiving.p?COMPANY=MA2"))
    nos = {_text(r, "iReceiving") for r in _all(root, "ttReceiving")}
    assert {"700101", "700102", "700201"} <= nos
    assert client.get(f"{PW}/getUnbilledReceiving.p?COMPANY=XXX").status_code == 404


def test_get_supplier_term(client):
    root = _xml(client.get(f"{PW}/getSupplierTerm.p?COMPANY=MA2&SupplierCode=lumpro"))
    codes = [e.text for e in _all(root, "cCode")]
    assert codes == ["LUMPRO"]
    assert client.get(f"{PW}/getSupplierTerm.p?COMPANY=MA2&SupplierCode=NOPE").status_code == 404


def test_get_gl_accounts_xml_and_json(client):
    root = _xml(client.get(f"{PW}/getGLaccounts.p?COMPANY=MA2"))
    assert _all(root, "ttGL") and _all(root, "ttCC")
    js = client.get(f"{PW}/getGLaccounts.p?COMPANY=MA2&format=json").get_json()
    assert js["gl_accounts"] and "cost_centers" in js


def _dsinput(supplier="TECBUR", number="SKY-1", po="", lines="", **hd):
    extra = "".join(f"<{k}>{v}</{k}>" for k, v in hd.items())
    return f"""<?xml version="1.0"?><dsInput><ttInputHD>
        <cNoFourn>{supplier}</cNoFourn><cNoFacture>{number}</cNoFacture><dDateFacture>2026-10-10</dDateFacture>
        <cNoCommAch>{po}</cNoCommAch>{extra}</ttInputHD>{lines}</dsInput>"""


def _post_invoice(client, svc, body):
    return _xml(client.post(f"{PW}/{svc}", data=body, content_type="application/xml"))


def test_ap_invoice_no_po_creates_erp_invoice(client):
    lines = "<ttInputDT><cCodeProduit>SRV</cCodeProduit><dMontant>100</dMontant><cGL>5960</cGL></ttInputDT>"
    root = _post_invoice(
        client, "apInvoiceNoPO.p", _dsinput("HORIZN", "H-1", lines=lines, dTotalTPS="5", dTotalTVP="9.98")
    )
    assert _all(root, "ttInvoice") and not _all(root, "ttError")
    inv = [i for i in client.get("/api/invoices?q=H-1").get_json()["items"] if i["cNoFacture"] == "H-1"][0]
    assert inv["cSource"] == "SkyAI" and inv["cStatut"] == "Posted" and inv["dTotalFacture"] == "114.98"


def test_ap_invoice_with_po_bills_the_reception(client):
    lines = "<ttInputDT><cCodeProduit>LAP-14I7</cCodeProduit><dQteFacturee>4</dQteFacturee><dCoutUnitaire>1250</dCoutUnitaire><iNoReception>700101</iNoReception></ttInputDT>"
    root = _post_invoice(client, "apInvoiceWithPO.p", _dsinput(po="500101", lines=lines, dTotalFacture="5748.75"))
    assert _all(root, "ttInvoice")
    unb = {
        _text(r, "iReceiving")
        for r in _all(_xml(client.get(f"{PW}/getUnbilledReceiving.p?COMPANY=MA2")), "ttReceiving")
    }
    assert "700101" not in unb and "700102" in unb
    inv = client.get("/api/invoices?q=SKY-1").get_json()["items"][0]
    assert inv["dTotalFacture"] == "5748.75"


def test_ap_invoice_incomplete_is_draft(client):
    _post_invoice(
        client,
        "apInvoiceNoPO.p",
        _dsinput(number="SKY-D", lIncomplete="true", lines="<ttInputDT><dMontant>1</dMontant></ttInputDT>"),
    )
    assert client.get("/api/invoices?q=SKY-D").get_json()["items"][0]["cStatut"] == "Draft"


def test_ap_invoice_errors(client):
    def err(body, svc="apInvoiceNoPO.p"):
        root = _post_invoice(client, svc, body)
        e = _all(root, "ttError")
        assert e, ET.tostring(root)
        return _text(e[0], "cErreur")

    assert "vide" in err("")
    assert "XML invalide" in err("<dsInput>")
    assert "ttInputHD" in err("<dsInput></dsInput>")
    assert "requis" in err(_dsinput(supplier=""))
    _post_invoice(client, "apInvoiceNoPO.p", _dsinput(number="DUP-1"))
    assert err(_dsinput(number="DUP-1")) == "Facture existante"


def _sky_invoices(client, number):
    return [i for i in client.get(f"/api/invoices?q={number}").get_json()["items"] if i["cNoFacture"] == number]


@pytest.mark.parametrize(
    ("supplier", "po", "message"),
    [
        ("TECBUR", "999999", "Bon de commande inexistant"),
        ("PAPCEN", "500101", "Bon de commande d'un autre fournisseur"),  # 500101 is TECBUR's PO
    ],
)
def test_ap_invoice_with_a_wrong_po_is_refused(client, supplier, po, message):
    """Decision 0027: the PO an invoice names must exist and be of its supplier; nothing is created."""
    lines = "<ttInputDT><cCodeProduit>LAP-14I7</cCodeProduit><dQteFacturee>1</dQteFacturee><dCoutUnitaire>1250</dCoutUnitaire></ttInputDT>"
    root = _post_invoice(client, "apInvoiceWithPO.p", _dsinput(supplier, "SKY-PO", po=po, lines=lines))
    errors = _all(root, "ttError")
    assert errors and not _all(root, "ttInvoice")
    assert (_text(errors[0], "cNoFourn"), _text(errors[0], "cNoFacture"), _text(errors[0], "cErreur")) == (
        supplier,
        "SKY-PO",
        message,
    )
    assert _sky_invoices(client, "SKY-PO") == []
    unb = {
        _text(r, "iReceiving")
        for r in _all(_xml(client.get(f"{PW}/getUnbilledReceiving.p?COMPANY=MA2")), "ttReceiving")
    }
    assert {"700101", "700102"} <= unb  # nothing billed


def test_ap_invoice_with_po_zero_is_an_invoice_without_po(client):
    """SkyAI's cNoCommAch 0 means no PO (like iNoReception 0): accepted, saved without a PO (decision 0027)."""
    lines = "<ttInputDT><cCodeProduit>SRV</cCodeProduit><dMontant>100</dMontant><cGL>5960</cGL></ttInputDT>"
    root = _post_invoice(client, "apInvoiceNoPO.p", _dsinput("HORIZN", "H-0", po="0", lines=lines))
    assert _all(root, "ttInvoice") and not _all(root, "ttError")
    inv = _sky_invoices(client, "H-0")
    assert len(inv) == 1 and not inv[0].get("cNoCommAch")


@pytest.mark.parametrize("number, query", [("ERROR-123", ""), ("FAIL-7", ""), ("OK-SIM-1", "?simulate_error=1")])
def test_no_error_simulation_on_real_invoices(client, number, query):
    """The mock API's simulation (FAIL / ERROR numbers, ?simulate_error=1) is not in the ERP: those are real invoices."""
    root = _xml(
        client.post(f"{PW}/apInvoiceNoPO.p{query}", data=_dsinput(number=number), content_type="application/xml")
    )
    assert not _all(root, "ttError"), ET.tostring(root)
    assert len(_sky_invoices(client, number)) == 1


# ------------------------------------------------------------------ access (docs/decisions/0005)


def test_services_are_closed_without_an_api_key(anon, monkeypatch):
    url = PW + "/getSupplierTerm.p?COMPANY=MA2"
    monkeypatch.delenv("ERP_API_KEY")
    monkeypatch.delenv("ERP_POWERWARE_OPEN", raising=False)
    assert anon.get(url).status_code == 401
    assert anon.get(url, headers={"X-API-Key": ""}).status_code == 401


def test_powerware_open_opens_them_without_a_key_only(anon, client, monkeypatch):
    url = PW + "/getSupplierTerm.p?COMPANY=MA2"
    monkeypatch.setenv("ERP_POWERWARE_OPEN", "1")
    assert anon.get(url).status_code == 401  # a key is set: it is still required
    assert client.get(url).status_code == 200
    monkeypatch.delenv("ERP_API_KEY")
    _xml(anon.get(url))


def test_get_stats_keeps_its_shape(client, anon, admin):
    # getStats.p had no test (API audit): its fields and today's fixed values are pinned as SkyAI reads them
    root = _xml(client.get(f"{PW}/getStats.p?COMPANY=MA2"))
    assert _local(root) == "response"
    fields = {_local(e): (e.text or "") for e in root}
    assert list(fields) == [
        "COMPANY",
        "DateGenerationStats",
        "TotalBonesCommandeNonFactures",
        "TotalReceptionsNonFacturees",
        "MontantTotalEnAttente",
        "TotalFournisseurs",
        "Devise",
        "StatusSysteme",
        "DerniereMAJ",
    ]
    unbilled = _all(_xml(client.get(f"{PW}/getUnbilledPO.p?COMPANY=MA2")), "ttPO")
    assert fields["COMPANY"] == "MA2" and int(fields["TotalBonesCommandeNonFactures"]) == len(unbilled)
    assert int(fields["TotalReceptionsNonFacturees"]) >= 0 and int(fields["TotalFournisseurs"]) > 0
    assert (fields["MontantTotalEnAttente"], fields["Devise"], fields["StatusSysteme"]) == (
        "0.00",
        "CAD",
        "Opérationnel",
    )
    assert fields["DerniereMAJ"] == "2025-09-19 10:30:00"  # fixed today (S4 of the API audit: not changed here)
    assert len(fields["DateGenerationStats"]) == 19
    default = {_local(e): e.text for e in _xml(client.get(f"{PW}/getStats.p"))}
    assert default["COMPANY"] == "MA2"  # without COMPANY: MA2
    assert anon.get(f"{PW}/getStats.p?COMPANY=MA2").status_code == 401
    assert admin.get(f"{PW}/getStats.p?COMPANY=MA2").status_code == 401  # a session does not open the services


def test_an_unexpected_error_of_a_service_is_logged_with_the_same_answer(app, client, monkeypatch, caplog):
    from powererp.container import container_of

    def boom(*_a, **_k):
        raise RuntimeError("database gone")

    monkeypatch.setattr(container_of(app).get("purchase_orders"), "unbilled", boom)
    r = client.get(f"{PW}/getUnbilledPO.p?COMPANY=MA2")
    assert r.status_code == 500 and r.get_json() == {
        "error": "Erreur lors de la récupération des bons de commande non facturés"
    }  # the answer SkyAI already gets
    assert "getUnbilledPO.p failed" in caplog.text and "database gone" in caplog.text  # and now the cause is kept
