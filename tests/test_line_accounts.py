"""The GL account, cost center and project of the document lines, from their product (docs/decisions/0026): purchase
lines (PO, reception, supplier invoice) take the inventory account of a stocked product, else its purchase account;
sales lines its sales account; all of them its cost center and project. Only empty fields are filled, on the
screens and for SkyAI (whose answers do not change)."""

import xml.etree.ElementTree as ET

from conftest import PW, new_po, new_reception

from powererp.integrations.powerware.xml import _PO_DETAIL_KEYS

ACCOUNTS = {"cGLInventory": "1310", "cGLPurchase": "5100", "cGLSales": "4010", "cCostCenter": "200-310"}


def _accounts(client):
    for code, desc in (("1310", "Stock"), ("4010", "Ventes"), ("4020", "Ventes services")):
        assert client.post("/api/gl-accounts", json={"cCode": code, "cDesc": desc}).status_code == 201
    for code in ("PRJ-1", "PRJ-2"):
        assert client.post("/api/projects", json={"cCode": code, "cDesc": code}).status_code == 201


def _product(client, code, stocked=True, **over):
    body = {
        "cCode": code,
        "cDescFR": code,
        "cStockUOM": "UN",
        "cCategory": "PAP",
        "lStocked": stocked,
        "cProject": "PRJ-1",
        **ACCOUNTS,
        **over,
    }
    r = client.post("/api/products", json=body)
    assert r.status_code == 201, r.get_json()


def _acc(ln):
    return (ln["cGL"], ln["cCC1"], ln["cCC2"], ln["cProject"])


def _po_line(code, n="1", **over):
    return {"cUnique": n, "cProductcode": code, "cProductDesc": code, "dQuantity": "4", "dUnitCost": "10.00", **over}


def test_purchase_order_lines_take_the_product_accounts(client):
    _accounts(client)
    _product(client, "ACC-S")
    _product(client, "ACC-N", stocked=False)
    _product(client, "ACC-0", cGLInventory="", cGLPurchase="", cCostCenter="", cProject="")
    lines = [
        _po_line("ACC-S"),
        _po_line("ACC-N", "2"),
        _po_line("ACC-S", "3", cGL="5300", cCC1="100", cProject="PRJ-2"),  # typed: kept (no CC2 of another dept)
        _po_line("ACC-0", "4"),  # a product without accounts: the line stays empty, the PO is saved
        _po_line("", "5", cProductDesc="Freight"),  # no product: nothing
    ]
    # the form's calculation shows them as soon as the product is picked (nothing saved)
    calc = client.post("/api/purchase-orders/calc", json={"cSupplierCode": "TECBUR", "lines": lines}).get_json()
    assert _acc(calc["lines"][0]) == ("1310", "200", "310", "PRJ-1")
    assert "cGL" not in lines[0]  # the payload sent is not changed
    r = new_po(client, "990901", lines=lines)
    assert r.status_code == 201, r.get_json()
    po = r.get_json()
    assert [_acc(ln) for ln in po["lines"]] == [
        ("1310", "200", "310", "PRJ-1"),  # stocked: the inventory account
        ("5100", "200", "310", "PRJ-1"),  # not stocked: the purchase account
        ("5300", "100", "", "PRJ-2"),
        ("", "", "", ""),
        ("", "", "", ""),
    ]
    assert client.get("/api/purchase-orders/990901").get_json()["lines"] == po["lines"]
    # a value cleared on the form is filled again from the product; a value changed stays
    po["lines"][0].update(cGL="", cProject="PRJ-2")
    po = client.put("/api/purchase-orders/990901", json=po).get_json()
    assert _acc(po["lines"][0]) == ("1310", "200", "310", "PRJ-2")
    # the PO typed on the screen is checked like the other purchase lines
    r = new_po(client, "990902", lines=[_po_line("ACC-S", cGL="0000")])
    assert (r.status_code, r.get_json()) == (400, {"error": "unknown_gl", "field": "lines", "detail": "1: 0000"})


def test_reception_lines_take_the_po_line_then_the_product(client):
    _accounts(client)
    _product(client, "ACC-S")
    _product(client, "ACC-T")
    lines = [_po_line("ACC-S", cGL="5300", cProject="PRJ-2"), _po_line("ACC-T", "2")]
    assert new_po(client, "990911", cSupplierCode="PAPCEN", lines=lines).status_code == 201
    rec_line = {"QuantiteCommandee": "4", "QuantiteRecue": "4", "PrixUnitaire": "10.00"}
    rec_lines = [
        {"CodeArticle": "ACC-S", "Description": "S", **rec_line},
        {"CodeArticle": "ACC-T", "Description": "T", **rec_line, "cGL": "5100", "cCC1": "100", "cCC2": "210"},
    ]
    # the form fills the lines from the PO (form.js receptionLinesFromPo); the server fills what is still empty
    calc = client.post("/api/receptions/calc", json={"NoBonCommande": "990911", "lines": rec_lines}).get_json()
    assert _acc(calc["lines"][0]) == ("5300", "200", "310", "PRJ-2")
    r = new_reception(client, "990912", "990911", lines=rec_lines)
    assert r.status_code == 201, r.get_json()
    rec = r.get_json()
    assert [_acc(ln) for ln in rec["lines"]] == [
        ("5300", "200", "310", "PRJ-2"),  # the PO line's (its cost center came from the product on the PO)
        ("5100", "100", "210", "PRJ-1"),  # typed: kept; the empty project from the PO line
    ]
    # getReceivingDetails.p (SkyAI): the same keys as always; the GL now filled; no project
    xml = client.get(f"{PW}/getReceivingDetails.p?COMPANY=MA2&NoReception=990912")
    assert xml.status_code == 200
    details = [el for el in ET.fromstring(xml.data) if el.tag == "ttRcvDetail"]
    assert [[c.tag for c in d] for d in details] == [
        [
            "iReceiving",
            "cProductCode",
            "cDescription",
            "dQtyReceived",
            "dUnitCost",
            "dSubTotal",
            "dFreight",
            "dGST",
            "dPST",
            "dTotalAmount",
            "cGL",
            "cCC1",
            "cCC2",
        ]
    ] * 2
    assert [(d.findtext("cGL"), d.findtext("cCC1"), d.findtext("cCC2")) for d in details] == [
        ("5300", "200", "310"),
        ("5100", "100", "210"),
    ]
    assert b"PRJ" not in xml.data


def test_invoice_from_the_po_and_its_reception_carries_the_accounts(client):
    _accounts(client)
    _product(client, "ACC-S")
    _product(client, "ACC-N", stocked=False)
    lines = [_po_line("ACC-S", cProject="PRJ-2"), _po_line("ACC-N", "2")]
    assert new_po(client, "990921", cSupplierCode="PAPCEN", lines=lines).status_code == 201
    rec_line = {"QuantiteCommandee": "4", "QuantiteRecue": "4", "PrixUnitaire": "10.00"}
    rec_lines = [
        {"CodeArticle": "ACC-S", "Description": "S", **rec_line, "cGL": "5300"},
        {"CodeArticle": "ACC-N", "Description": "N", **rec_line},
    ]
    assert new_reception(client, "990922", "990921", lines=rec_lines).status_code == 201
    billable = client.get("/api/invoices/billable?po=990921").get_json()
    assert [(ln["cCodeProduit"], *_acc(ln)) for ln in billable["lines"]] == [
        ("ACC-S", "5300", "200", "310", "PRJ-2"),
        ("ACC-N", "5100", "200", "310", "PRJ-1"),
    ]
    # an invoice line naming the reception, without accounts: the reception line's; typed ones are kept
    inv_lines = [
        {"cCodeProduit": "ACC-S", "dQuantite": "4", "dCoutUnitaire": "10.00", "iNoReception": "990922"},
        {"cCodeProduit": "ACC-N", "dQuantite": "4", "dCoutUnitaire": "10.00", "iNoReception": "990922", "cGL": "5600"},
    ]
    body = {
        "cNoFourn": "PAPCEN",
        "cNoFacture": "ACC-1",
        "dDateFacture": "2026-11-20",
        "cNoCommAch": "990921",
        "dTransport": "0",
        "dTotalTPS": "0",
        "dTotalTVP": "0",
        "lines": inv_lines,
    }
    calc = client.post("/api/invoices/calc", json=body).get_json()
    assert _acc(calc["lines"][0]) == ("5300", "200", "310", "PRJ-2")
    r = client.post("/api/invoices", json=body)
    assert r.status_code == 201, r.get_json()
    inv = r.get_json()
    assert [_acc(ln) for ln in inv["lines"]] == [("5300", "200", "310", "PRJ-2"), ("5600", "200", "310", "PRJ-1")]
    assert [_acc(ln) for ln in client.get(f"/api/invoices/{inv['id']}").get_json()["lines"]] == [
        _acc(ln) for ln in inv["lines"]
    ]
    # the invoice line of an invoice without a PO, from its product only
    body = {
        **body,
        "cNoFacture": "ACC-2",
        "cNoCommAch": "",
        "lines": [{"cCodeProduit": "ACC-N", "dQuantite": "1", "dCoutUnitaire": "5"}],
    }
    inv = client.post("/api/invoices", json=body).get_json()
    assert _acc(inv["lines"][0]) == ("5100", "200", "310", "PRJ-1")


def test_skyai_create_po_gets_the_product_accounts_and_the_same_answers(client):
    _accounts(client)
    _product(client, "ACC-N", stocked=False)
    body = {
        "requisitionNumber": "DA-ACC",
        "supplierCode": "TECBUR",
        "lines": [{"productCode": "ACC-N", "description": "Item", "quantity": 2, "unitCost": "10"}],
    }
    r = client.post(f"{PW}/apCreatePO.p", json=body)
    assert r.status_code == 201
    out = r.get_json()
    assert sorted(out) == ["alreadyExisted", "cPO", "dTotalAmount", "status", "supplierCode"]
    po = client.get(f"/api/purchase-orders/{out['cPO']}").get_json()
    assert _acc(po["lines"][0]) == ("5100", "200", "310", "PRJ-1")
    # getPODetails.p: exactly the keys it always sent, in order; never the new ones
    xml = client.get(f"{PW}/getPODetails.p?COMPANY=MA2&PO={out['cPO']}")
    details = [el for el in ET.fromstring(xml.data) if el.tag == "ttPOdetail"]
    assert [[c.tag for c in d] for d in details] == [list(_PO_DETAIL_KEYS)]
    assert b"5100" not in xml.data and b"PRJ-1" not in xml.data and b"cProject" not in xml.data


def test_skyai_invoice_keeps_the_accounts_sent_and_fills_the_empty_ones(client):
    _accounts(client)
    _product(client, "ACC-N", stocked=False)
    lines = (
        "<ttInputDT><cCodeProduit>ACC-N</cCodeProduit><dMontant>100</dMontant><cGL>5960</cGL></ttInputDT>"
        "<ttInputDT><cCodeProduit>ACC-N</cCodeProduit><dMontant>50</dMontant></ttInputDT>"
    )
    head = "<cNoFourn>TECBUR</cNoFourn><cNoFacture>ACC-SKY</cNoFacture><dDateFacture>2026-11-20</dDateFacture>"
    xml = f'<?xml version="1.0"?><dsInput><ttInputHD>{head}</ttInputHD>{lines}</dsInput>'
    r = client.post(f"{PW}/apInvoiceNoPO.p", data=xml, content_type="application/xml")
    assert r.status_code == 200
    assert r.get_data(as_text=True) == (
        '<?xml version="1.0"?>\n<dsOutput xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">\n    <ttInvoice>\n'
        "        <cNoFourn>TECBUR</cNoFourn>\n        <cNoFacture>ACC-SKY</cNoFacture>\n"
        "        <dDateFacture>2026-11-20</dDateFacture>\n    </ttInvoice>\n</dsOutput>"
    )
    inv = next(i for i in client.get("/api/invoices?size=200").get_json()["items"] if i["cNoFacture"] == "ACC-SKY")
    inv = client.get(f"/api/invoices/{inv['id']}").get_json()
    assert [_acc(ln) for ln in inv["lines"]] == [("5960", "200", "310", "PRJ-1"), ("5100", "200", "310", "PRJ-1")]


def _sellable(client):
    """TUBE-T8 (sold to HOTEL-LAURIER in the demo) with a sales account, a cost center and a project."""
    product = client.get("/api/products/TUBE-T8").get_json()
    product.update(cGLSales="4010", cCostCenter="200-310", cProject="PRJ-1")
    r = client.put("/api/products/TUBE-T8", json=product)
    assert r.status_code == 200, r.get_json()


def _sale(client, lines):
    return client.post(
        "/api/sales-invoices", json={"cCustomer": "HOTEL-LAURIER", "dDate": "2026-11-23", "lines": lines}
    )


def test_sales_invoice_and_credit_note_lines_take_the_product_accounts(client):
    _accounts(client)
    _sellable(client)
    lines = [
        {"cProduct": "TUBE-T8", "dQty": "2"},
        {"cProduct": "TUBE-T8", "dQty": "1", "cGL": "4020", "cCC1": "100", "cProject": "PRJ-2"},
        {"cProduct": "LED-2X4", "dQty": "1"},  # no sales account: empty, the invoice is saved
    ]
    preview = client.post(
        "/api/sales-invoices/calc", json={"cCustomer": "HOTEL-LAURIER", "lines": lines[:1]}
    ).get_json()
    assert _acc(preview["lines"][0]) == ("4010", "200", "310", "PRJ-1")
    r = _sale(client, lines)
    assert r.status_code == 201, r.get_json()
    inv = r.get_json()
    assert [_acc(ln) for ln in inv["lines"]] == [
        ("4010", "200", "310", "PRJ-1"),
        ("4020", "100", "", "PRJ-2"),
        ("", "", "", ""),
    ]
    r = client.post(f"/api/sales-invoices/{inv['iNo']}/post")
    assert r.status_code == 200, r.get_json()
    posted = r.get_json()
    assert [_acc(ln) for ln in posted["lines"]] == [_acc(ln) for ln in inv["lines"]]
    # the printed invoice does not change (decision 0017): no account, no project
    html = client.get(f"/api/sales-invoices/{inv['iNo']}/print").get_data(as_text=True)
    assert "PRJ-1" not in html and "PRJ-2" not in html
    # a credit note line takes the accounts of the invoice line it credits first
    cn = client.post(f"/api/sales-invoices/{inv['iNo']}/credit").get_json()
    assert [_acc(ln) for ln in cn["lines"]] == [_acc(ln) for ln in inv["lines"]]


def test_sales_lines_are_checked_on_save_not_in_the_preview(client):
    _accounts(client)
    _sellable(client)
    bad = [{"cProduct": "TUBE-T8", "dQty": "1", "cGL": "0000"}]
    r = _sale(client, bad)
    assert (r.status_code, r.get_json()) == (400, {"error": "unknown_gl", "field": "lines", "detail": "1: 0000"})
    r = _sale(client, [{"cProduct": "TUBE-T8", "dQty": "1", "cProject": "NOPE"}])
    assert (r.status_code, r.get_json()["error"], r.get_json()["detail"]) == (400, "unknown_project", "1: NOPE")
    r = _sale(client, [{"cProduct": "TUBE-T8", "dQty": "1", "cCC1": "999"}])
    assert (r.status_code, r.get_json()["error"]) == (400, "unknown_cc")
    # the preview calculates the prices while the user is typing: no refusal there
    r = client.post("/api/sales-invoices/calc", json={"cCustomer": "HOTEL-LAURIER", "lines": bad})
    assert r.status_code == 200 and r.get_json()["lines"][0]["cGL"] == "0000"


def test_a_product_account_that_cannot_be_used_is_not_filled(client):
    _accounts(client)
    # an account that requires a cost center, on a product without one: the line stays without a GL (saved)
    assert (
        client.post("/api/gl-accounts", json={"cCode": "5950", "cDesc": "Dépenses", "lRequiresCC": True}).status_code
        == 201
    )
    _product(client, "ACC-R", stocked=False, cGLPurchase="5950", cCostCenter="", cProject="")
    r = new_po(client, "990931", lines=[_po_line("ACC-R")])
    assert r.status_code == 201, r.get_json()
    assert _acc(r.get_json()["lines"][0]) == ("", "", "", "")
    # an inactive account of the product: not filled either
    assert client.put("/api/gl-accounts/1310", json={"cDesc": "Stock", "lActive": False}).status_code == 200
    _product(client, "ACC-I")
    r = new_po(client, "990932", lines=[_po_line("ACC-I")])
    assert r.status_code == 201, r.get_json()
    assert _acc(r.get_json()["lines"][0]) == ("", "200", "310", "PRJ-1")


def test_codes_are_written_as_their_record_writes_them(client):
    _accounts(client)
    _product(client, "ACC-S")
    r = new_po(client, "990941", lines=[_po_line("ACC-S", cProject="prj-2", cCC1="200", cCC2="310")])
    assert r.status_code == 201, r.get_json()
    assert _acc(r.get_json()["lines"][0]) == ("1310", "200", "310", "PRJ-2")
    r = _sale(client, [{"cProduct": "TUBE-T8", "dQty": "1", "cProject": "prj-1"}])
    assert r.status_code == 201 and r.get_json()["lines"][0]["cProject"] == "PRJ-1"


def test_billable_lines_leave_out_an_account_no_longer_usable(client):
    _accounts(client)
    _product(client, "ACC-N", stocked=False)
    assert new_po(client, "990951", cSupplierCode="PAPCEN", lines=[_po_line("ACC-N")]).status_code == 201
    rec_line = {"QuantiteCommandee": "4", "QuantiteRecue": "4", "PrixUnitaire": "10.00", "cGL": "5300"}
    assert new_reception(client, "990952", "990951", lines=[{"CodeArticle": "ACC-N", **rec_line}]).status_code == 201
    assert _acc(client.get("/api/invoices/billable?po=990951").get_json()["lines"][0])[0] == "5300"
    # the reception line's account made inactive: the PO line's (filled from the product) instead
    assert client.put("/api/gl-accounts/5300", json={"cDesc": "Fermé", "lActive": False}).status_code == 200
    line = client.get("/api/invoices/billable?po=990951").get_json()["lines"][0]
    assert _acc(line) == ("5100", "200", "310", "PRJ-1")


def test_a_cost_center_named_by_a_product_is_not_deleted(client):
    for body in (
        {"cCC1": "870", "cDesc": "D"},
        {"cCC1": "870", "cCC2": "871", "cDesc": "S"},
        {"cCC1": "860", "cDesc": "D"},
    ):
        assert client.post("/api/cost-centers", json=body).status_code == 201
    r = client.post(
        "/api/products", json={"cCode": "CC-P", "cDescFR": "x", "cStockUOM": "UN", "cCostCenter": "870-871"}
    )
    assert r.status_code == 201, r.get_json()
    assert client.delete("/api/cost-centers/870/871").status_code == 409
    r = client.post("/api/products", json={"cCode": "CC-Q", "cDescFR": "x", "cStockUOM": "UN", "cCostCenter": "860"})
    assert r.status_code == 201
    assert client.delete("/api/cost-centers/860").status_code == 409
