"""A supplier invoice posted adjusts the stock cost and records the purchase price variance (decision 0025): what is
still on hand absorbs the difference in the average cost, the rest is the variance; standard-cost products, foreign
currency, several lines and invoices on one reception line, a reception put in the stock after its invoice, SkyAI's
apInvoiceWithPO.p, Posted -> Paid, the report and its export; and deleting a reception refreshes its PO's billing."""

import pytest
from conftest import PW, new_po, new_reception

PO = "990701"
REC = "990711"


def _product(client, code, method="avg", std=""):
    body = {
        "cCode": code,
        "cDescFR": code,
        "cStockUOM": "UN",
        "cCategory": "PAP",
        "lStocked": True,
        "cCostMethod": method,
        "dStdCost": std,
    }
    r = client.post("/api/products", json=body)
    assert r.status_code == 201, r.get_json()


def _get(client, code):
    return client.get(f"/api/products/{code}").get_json()


def _rec_line(code, qty, price):
    return {
        "CodeArticle": code,
        "Description": code,
        "QuantiteCommandee": qty,
        "QuantiteRecue": qty,
        "PrixUnitaire": price,
    }


def _setup(client, po_price="10.50", rec_lines=None, post=True, method="avg", std="", rec=REC, **rec_over):
    """Product PPV-A (or PPV-S at standard cost), PO 990701 of PAPCEN at `po_price`, reception 990711 put in the stock
    (10 at 10.00 by default)."""
    code = "PPV-S" if method == "std" else "PPV-A"
    if client.get(f"/api/products/{code}").status_code == 404:
        _product(client, code, method, std)
    if client.get(f"/api/purchase-orders/{PO}").status_code == 404:
        lines = [
            {"cUnique": "1", "cProductcode": code, "cProductDesc": code, "dQuantity": "100", "dUnitCost": po_price}
        ]
        assert new_po(client, cpo=PO, cSupplierCode="PAPCEN", lines=lines).status_code == 201
    lines = rec_lines or [_rec_line(code, "10", "10.00")]
    r = new_reception(client, no=rec, po=PO, Entrepot="ENT-01", lines=lines, **rec_over)
    assert r.status_code == 201, r.get_json()
    if post:
        r = client.post(f"/api/receptions/{rec}/post")
        assert r.status_code == 200, r.get_json()
    return code


def _out(client, code, qty):
    body = {"cType": "OUT", "cProduct": code, "dQty": qty, "cWarehouse": "ENT-01", "cLocation": "REC-01"}
    r = client.post("/api/stock-movements", json=body)
    assert r.status_code == 201, r.get_json()


def _ln(code, qty, cost, rec=REC):
    return {"cCodeProduit": code, "dQuantite": qty, "dCoutUnitaire": cost, "iNoReception": rec}


def _invoice(client, lines, number="PPV-1", status="Posted", **over):
    body = {
        "cNoFourn": "PAPCEN",
        "cNoFacture": number,
        "dDateFacture": "2026-11-20",
        "cNoCommAch": PO,
        "cStatut": status,
        "dTransport": "0",
        "dTotalTPS": "0",
        "dTotalTVP": "0",
        "lines": lines,
        **over,
    }
    r = client.post("/api/invoices", json=body)
    assert r.status_code == 201, r.get_json()
    return r.get_json()


def _vals(client, code=None):
    rows = client.get("/api/stock-movements?f_cType=VAL&size=500").get_json()["items"]
    return [m for m in rows if code is None or m["cProduct"] == code]


def _pieces(inv):
    return [
        (a["iLine"], a["cReception"], a["iReceptionLine"], a["dQty"], a["dTotalDiff"], a["dStockAmount"], a["dAmount"])
        for a in inv["costAdjustments"]
    ]


# ------------------------------------------------------------------ average cost


def test_all_on_hand_absorbs_the_difference_in_the_average(client):
    code = _setup(client)
    assert _get(client, code)["dAvgCost"] == "10.00"
    inv = _invoice(client, [_ln(code, "10", "10.50")])
    assert inv["lPosted"] is True and inv["costWarnings"] == []
    assert _pieces(inv) == [(1, REC, 1, "10", "5.00", "5.00", "0.00")]
    a = inv["costAdjustments"][0]
    assert (a["dBookedUnitCost"], a["dInvoiceUnitCost"], a["dAvgBefore"], a["dAvgAfter"]) == (
        "10.00",
        "10.50",
        "10.00",
        "10.50",
    )
    p = _get(client, code)
    assert (p["dAvgCost"], p["dLastCost"], p["dQtyOnHand"]) == ("10.50", "10.50", "10")
    [mv] = _vals(client, code)
    assert (mv["dQty"], mv["dValue"], mv["dUnitCost"], mv["cDocType"], mv["cDocNo"]) == (
        "0",
        "5.00",
        "10.50",
        "INV",
        str(inv["id"]),
    )
    assert (mv["cWarehouse"], mv["cLocation"], mv["cLot"], mv["cReason"]) == ("ENT-01", "", "", "PAPCEN")
    assert mv["cComment"] == f"PPV-1 · REC {REC}-1" and a["iMovement"] == mv["iNo"]
    assert mv["dAvgCostAfter"] == "10.50"
    # the stock value follows the average; the stock card (quantities) does not list the VAL movement
    val = [v for v in client.get(f"/api/inventory/valuation?q={code}").get_json()["items"] if v["cProduct"] == code]
    assert val[0]["dValue"] == "105.00"
    card = client.get(f"/api/inventory/stock/card?product={code}&warehouse=ENT-01&location=REC-01").get_json()
    assert [r["cType"] for r in card["items"]] == ["IN"]


def test_part_on_hand_absorbs_its_share_the_rest_is_variance(client):
    code = _setup(client)
    _out(client, code, "6")
    inv = _invoice(client, [_ln(code, "10", "10.50")])
    assert _pieces(inv) == [(1, REC, 1, "10", "5.00", "2.00", "3.00")]
    assert inv["costAdjustments"][0]["dStockQty"] == "4"
    assert _get(client, code)["dAvgCost"] == "10.50"  # (4 x 10 + 2) / 4
    assert [m["dValue"] for m in _vals(client, code)] == ["2.00"]


def test_nothing_on_hand_is_all_variance_and_no_movement(client):
    code = _setup(client)
    _out(client, code, "10")
    inv = _invoice(client, [_ln(code, "10", "10.50")])
    assert _pieces(inv) == [(1, REC, 1, "10", "5.00", "0.00", "5.00")]
    p = _get(client, code)
    assert (p["dAvgCost"], p["dLastCost"]) == ("10.00", "10.50")  # the average does not move, the last cost does
    assert _vals(client, code) == []


def test_a_standard_cost_product_keeps_its_standard_cost(client):
    code = _setup(client, method="std", std="9.00")
    inv = _invoice(client, [_ln(code, "10", "10.50")])
    assert _pieces(inv) == [(1, REC, 1, "10", "5.00", "0.00", "5.00")]
    assert inv["costAdjustments"][0]["cCostMethod"] == "std"
    p = _get(client, code)
    assert (p["dStdCost"], p["dAvgCost"], p["dLastCost"]) == ("9.00", "10.50", "10.50")  # average: information
    [mv] = _vals(client, code)
    assert (mv["dValue"], mv["dAvgCostAfter"]) == ("0.00", "10.50")


def test_a_difference_of_zero_records_the_row_without_a_movement(client):
    code = _setup(client, po_price="10.00")
    inv = _invoice(client, [_ln(code, "10", "10.00")])
    assert _pieces(inv) == [(1, REC, 1, "10", "0.00", "0.00", "0.00")]
    assert inv["costAdjustments"][0]["iMovement"] == ""
    assert _vals(client, code) == []
    # the row counts the quantity adjusted: the report lists only the variances
    assert client.get("/api/invoices/price-variances").get_json()["items"] == []


# ------------------------------------------------------------------ currency, several lines, several invoices


def test_an_invoice_in_the_receptions_currency_uses_its_rate(client):
    code = _setup(
        client, po_price="8.40", rec_lines=[_rec_line("PPV-A", "10", "8.00")], Devise="USD", dTauxChange="1.25"
    )
    assert _get(client, code)["dAvgCost"] == "10.00"  # 8 USD x 1.25
    inv = _invoice(client, [_ln(code, "10", "8.40")], cDevise="USD")
    a = inv["costAdjustments"][0]
    assert (a["dExchangeRate"], a["dInvoiceUnitCost"], a["dBookedUnitCost"], a["cDevise"]) == (
        "1.25",
        "10.50",
        "10.00",
        "USD",
    )
    assert (a["dTotalDiff"], a["dStockAmount"]) == ("5.00", "5.00")
    assert _get(client, code)["dAvgCost"] == "10.50"


def test_an_invoice_in_a_third_currency_is_not_posted(client):
    """Decision 0047: refused on the screens' path (it was posted with a warning). SkyAI's path: see
    test_phase1_purchasing.py."""
    code = _setup(
        client, po_price="8.40", rec_lines=[_rec_line("PPV-A", "10", "8.00")], Devise="USD", dTauxChange="1.25"
    )
    inv = _invoice(client, [_ln(code, "10", "8.40")], cDevise="EUR", status="Draft")
    assert inv["currencyGap"] == {"cDevise": "EUR", "cExpected": "USD"}
    r = client.put(f"/api/invoices/{inv['id']}", json={**inv, "cStatut": "Posted"})
    assert (r.status_code, r.get_json()) == (
        409,
        {"error": "currency_mismatch", "field": "cDevise", "detail": "EUR / USD"},
    )
    assert _get(client, code)["dAvgCost"] == "10.00" and _vals(client, code) == []


def test_two_lines_of_one_product_take_the_reception_lines_in_order(client):
    lines = [_rec_line("PPV-A", "4", "10.00"), _rec_line("PPV-A", "6", "10.20")]
    code = _setup(client, rec_lines=lines)
    assert _get(client, code)["dAvgCost"] == "10.12"
    inv = _invoice(client, [_ln(code, "5", "10.50"), _ln(code, "5", "10.50")])
    assert _pieces(inv) == [
        (1, REC, 1, "4", "2.00", "2.00", "0.00"),
        (1, REC, 2, "1", "0.30", "0.30", "0.00"),
        (2, REC, 2, "5", "1.50", "1.50", "0.00"),
    ]
    assert _get(client, code)["dAvgCost"] == "10.50"
    assert len(_vals(client, code)) == 3


def test_a_second_invoice_on_the_same_reception_line_takes_what_is_left(client):
    code = _setup(client)
    first = _invoice(client, [_ln(code, "4", "10.50")], number="PPV-1")
    second = _invoice(client, [_ln(code, "6", "10.40")], number="PPV-2")
    assert _pieces(first) == [(1, REC, 1, "4", "2.00", "2.00", "0.00")]
    assert _pieces(second) == [(1, REC, 1, "6", "2.40", "2.40", "0.00")]
    assert second["costWarnings"] == []
    assert _get(client, code)["dAvgCost"] == "10.44"  # 10 + (2.00 + 2.40) / 10
    assert _get(client, code)["dLastCost"] == "10.40"  # the last invoice posted


def _sky(client, number, lines, **hd):
    head = "".join(f"<{k}>{v}</{k}>" for k, v in hd.items())
    rows = "".join(
        f"<ttInputDT><cCodeProduit>{c}</cCodeProduit><dQteFacturee>{q}</dQteFacturee>"
        f"<dCoutUnitaire>{u}</dCoutUnitaire><iNoReception>{r}</iNoReception></ttInputDT>"
        for c, q, u, r in lines
    )
    body = f"""<?xml version="1.0"?><dsInput><ttInputHD><cNoFourn>PAPCEN</cNoFourn><cNoFacture>{number}</cNoFacture>
        <dDateFacture>2026-11-20</dDateFacture><cNoCommAch>{PO}</cNoCommAch>{head}</ttInputHD>{rows}</dsInput>"""
    return client.post(f"{PW}/apInvoiceWithPO.p", data=body, content_type="application/xml")


def _invoice_id(client, number):
    return next(
        i["id"] for i in client.get(f"/api/invoices?q={number}").get_json()["items"] if i["cNoFacture"] == number
    )


def test_skyai_posting_adjusts_and_its_answer_does_not_change(client):
    code = _setup(client)
    r = _sky(client, "SKY-PPV", [(code, "12", "10.50", REC)])  # more than received: SkyAI is never refused
    assert r.status_code == 200
    assert r.get_data(as_text=True) == (
        '<?xml version="1.0"?>\n<dsOutput xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">\n    <ttInvoice>\n'
        "        <cNoFourn>PAPCEN</cNoFourn>\n        <cNoFacture>SKY-PPV</cNoFacture>\n"
        "        <dDateFacture>2026-11-20</dDateFacture>\n    </ttInvoice>\n</dsOutput>"
    )
    inv = client.get(f"/api/invoices/{_invoice_id(client, 'SKY-PPV')}").get_json()
    assert inv["cStatut"] == "Posted" and inv["cSource"] == "SkyAI"
    assert _pieces(inv) == [(1, REC, 1, "10", "5.00", "5.00", "0.00")]  # only what was received
    assert [(w["code"], w["detail"]) for w in inv["costWarnings"]] == [("qty_over_received", "10")]
    assert _get(client, code)["dAvgCost"] == "10.50"


# ------------------------------------------------------------------ when it happens


def test_a_reception_put_in_the_stock_after_its_invoice_is_adjusted_then(client):
    code = _setup(client, post=False)
    inv = _invoice(client, [_ln(code, "10", "10.50")])
    assert inv["costAdjustments"] == []
    assert [(w["code"], w["cReception"]) for w in inv["costWarnings"]] == [("not_in_stock", REC)]
    r = client.post(f"/api/receptions/{REC}/post")
    assert r.status_code == 200, r.get_json()
    inv = client.get(f"/api/invoices/{inv['id']}").get_json()
    assert _pieces(inv) == [(1, REC, 1, "10", "5.00", "5.00", "0.00")] and inv["costWarnings"] == []
    assert _get(client, code)["dAvgCost"] == "10.50"


def test_draft_adjusts_nothing_posting_it_does_and_paid_does_not_again(client):
    code = _setup(client)
    draft = _invoice(client, [_ln(code, "10", "10.50")], status="Draft")
    assert draft["lPosted"] is False and draft["costAdjustments"] == [] and _vals(client, code) == []
    posted = client.put(f"/api/invoices/{draft['id']}", json={**draft, "cStatut": "Posted"}).get_json()
    assert posted["lPosted"] is True and len(posted["costAdjustments"]) == 1
    paid = client.put(f"/api/invoices/{draft['id']}", json={**posted, "cStatut": "Paid"})
    assert paid.status_code == 200 and paid.get_json()["cStatut"] == "Paid"
    assert len(paid.get_json()["costAdjustments"]) == 1 and len(_vals(client, code)) == 1
    assert _get(client, code)["dAvgCost"] == "10.50"


def test_a_line_without_a_reception_number_is_not_adjusted(client):
    code = _setup(client)
    inv = _invoice(client, [_ln(code, "10", "10.50", rec="")])
    assert inv["costAdjustments"] == []
    assert [w["code"] for w in inv["costWarnings"]] == ["no_reception"]
    assert _get(client, code)["dAvgCost"] == "10.00"


def test_a_value_adjustment_is_not_typed_by_hand(client):
    body = {"cType": "VAL", "cProduct": "CLAV-SF", "dQty": "1", "cWarehouse": "ENT-01", "cLocation": "A-01-02-A"}
    r = client.post("/api/stock-movements", json=body)
    assert (r.status_code, r.get_json()) == (422, {"error": "invalid_choice", "field": "cType"})


# ------------------------------------------------------------------ the report


def test_the_report_lists_the_variances_with_their_totals_and_filters(client):
    code = _setup(client)
    _out(client, code, "6")
    _invoice(client, [_ln(code, "4", "10.50")], number="PPV-1", dDateFacture="2026-11-10")
    _invoice(client, [_ln(code, "6", "10.40")], number="PPV-2", dDateFacture="2026-11-20")

    def report(**args):
        r = client.get("/api/invoices/price-variances?" + "&".join(f"{k}={v}" for k, v in args.items()))
        assert r.status_code == 200, r.get_json()
        return r.get_json()

    # 4 on hand: the first invoice (4 x 0.50) is absorbed in full (listed: a difference, no variance); of the second
    # (6 x 0.40) the 4 on hand absorb 1.60, the 2 gone are the variance
    res = report()
    assert [(i["cNoFacture"], i["dAmount"], i["dStockAmount"]) for i in res["items"]] == [
        ("PPV-1", "0.00", "2.00"),
        ("PPV-2", "0.80", "1.60"),
    ]
    assert (res["total"], res["dTotalAmount"], res["dTotalStockAmount"], res["dTotalDiff"]) == (
        2,
        "0.80",
        "3.60",
        "4.40",
    )
    assert report(**{"from": "2026-11-21"})["items"] == []
    assert [i["cNoFacture"] for i in report(to="2026-11-19")["items"]] == ["PPV-1"]
    assert [i["cNoFacture"] for i in report(**{"from": "2026-11-20", "to": "2026-11-20"})["items"]] == ["PPV-2"]
    assert len(report(supplier="papcen")["items"]) == 2 and report(supplier="TECBUR")["items"] == []
    for bad in ("from=2026-13-01", "from=2026-11-01x", "to=2026-11-1", "to=tomorrow"):
        r = client.get(f"/api/invoices/price-variances?{bad}")
        field = bad.split("=")[0]
        assert (r.status_code, r.get_json()) == (422, {"error": "invalid_date", "field": field}), bad
        assert client.get(f"/api/invoices/price-variances/export?{bad}").status_code == 422


def test_the_export_is_a_csv_with_its_rows(client):
    code = _setup(client)
    _out(client, code, "6")
    _invoice(client, [_ln(code, "4", "10.50")], number="PPV-1", dDateFacture="2026-11-10")
    _invoice(client, [_ln(code, "6", "10.40")], number="PPV-2", dDateFacture="2026-11-20")
    csv = client.get("/api/invoices/price-variances/export?lang=fr")
    assert csv.status_code == 200 and csv.mimetype == "text/csv"
    assert "attachment" in csv.headers["Content-Disposition"] and ".csv" in csv.headers["Content-Disposition"]
    body = csv.get_data(as_text=True)
    assert body.startswith("\ufeff")  # the BOM: Excel reads the accents as UTF-8
    lines = body[1:].splitlines()
    assert lines[0].startswith("Date de la facture,Facture (ERP),Numéro de facture") and len(lines) == 3
    assert lines[1].startswith("2026-11-10,") and ",PPV-1,PAPCEN," in lines[1] and ",2.00,4,2.00,0.00," in lines[1]
    assert ",PPV-2,PAPCEN," in lines[2] and ",2.40,4,1.60,0.80," in lines[2]
    en = client.get("/api/invoices/price-variances/export?to=2026-11-15").get_data(as_text=True)[1:].splitlines()
    assert en[0].startswith("Invoice date,Invoice (ERP),Invoice number") and len(en) == 2


# ------------------------------------------------------------------ rounding, standard cost without a cost


def test_a_price_typed_with_four_decimals_is_no_variance(client):
    code = _setup(client, po_price="12.3456", rec_lines=[_rec_line("PPV-A", "100", "12.3456")])
    filled = client.get(f"/api/invoices/billable?reception={REC}").get_json()["lines"]
    assert filled[0]["dCoutUnitaire"] == "12.3456"
    inv = _invoice(client, filled)
    assert inv["lines"][0]["dCoutUnitaire"] == "12.3456"  # 4 decimals (decision 0047)
    assert inv["lines"][0]["dMontant"] == "1234.56"
    [a] = inv["costAdjustments"]
    assert (a["dInvoicePrice"], a["dInvoiceUnitCost"], a["dUnitDiff"], a["dTotalDiff"], a["iMovement"]) == (
        "12.3456",
        "12.3456",
        "0.00",
        "0.00",
        "",
    )
    assert _vals(client, code) == [] and _get(client, code)["dAvgCost"] == "12.3456"


def test_one_unit_billed_at_the_rounded_price_is_no_variance(client):
    code = _setup(client, po_price="12.3456", rec_lines=[_rec_line("PPV-A", "1", "12.3456")])
    inv = _invoice(client, [_ln(code, "1", "12.35")])
    [a] = inv["costAdjustments"]
    assert (a["dInvoicePrice"], a["dTotalDiff"], a["dAmount"]) == ("12.35", "0.00", "0.00")
    assert _vals(client, code) == [] and _get(client, code)["dAvgCost"] == "12.3456"
    assert client.get("/api/invoices/price-variances").get_json()["items"] == []


def test_a_standard_cost_product_without_a_standard_cost_is_adjusted_as_average(client):
    code = _setup(client, method="std", std="")
    inv = _invoice(client, [_ln(code, "10", "10.50")])
    assert inv["costAdjustments"][0]["cCostMethod"] == "avg"
    assert _pieces(inv) == [(1, REC, 1, "10", "5.00", "5.00", "0.00")]
    assert [m["dValue"] for m in _vals(client, code)] == ["5.00"]


# ------------------------------------------------------------------ a reception deleted


def test_deleting_a_reception_refreshes_its_pos_billing(client):
    code = _setup(client, po_price="10.00")
    _setup(client, po_price="10.00", rec="990712", post=False)
    _invoice(client, [_ln(code, "10", "10.00")], status="Draft")

    def unbilled_pos():
        return {p["cPO"] for p in client.get("/api/purchase-orders?f_lUnbilled=true&size=500").get_json()["items"]}

    assert PO in unbilled_pos()  # reception 990712 is still waiting for its invoice
    assert client.delete("/api/receptions/990712").status_code == 200
    assert PO not in unbilled_pos()  # its only other reception is billed: the PO is billed


@pytest.mark.parametrize("status", ["Posted", "Paid"])
def test_a_posted_or_paid_invoice_is_read_only_on_the_form(client, status):
    code = _setup(client, po_price="10.00")
    inv = _invoice(client, [_ln(code, "10", "10.00")], status=status)
    assert inv["lPosted"] is True
    # the server keeps what is saved: a Posted invoice only becomes Paid, the rest of the payload is ignored
    if status == "Posted":
        r = client.put(f"/api/invoices/{inv['id']}", json={**inv, "cNoFacture": "OTHER", "cStatut": "Paid"})
        assert r.status_code == 200 and r.get_json()["cNoFacture"] == "PPV-1"
    else:
        assert client.put(f"/api/invoices/{inv['id']}", json={**inv, "cStatut": "Paid"}).status_code == 409


def test_skyai_keeps_its_invoice_when_the_adjustment_fails(app, client, monkeypatch, caplog):
    """SkyAI's path: an unexpected error of the adjustment is undone (savepoint) and logged; the invoice is kept and
    answered as before. The screens' path stays strict."""
    from powererp.container import container_of

    code = _setup(client)
    costs = container_of(app).get("cost_adjustment")

    def boom(no, rows):
        raise RuntimeError("disk full")

    monkeypatch.setattr("powererp.modules.purchasing.cost_adjustment.repo.ppv_insert", boom)
    with pytest.raises(RuntimeError):  # the screens: the request fails (500 outside the tests), nothing is kept
        client.post(
            "/api/invoices",
            json={
                "cNoFourn": "PAPCEN",
                "cNoFacture": "ERP-STRICT",
                "dDateFacture": "2026-11-20",
                "cNoCommAch": PO,
                "cStatut": "Posted",
                "lines": [_ln(code, "10", "10.50")],
            },
        )
    assert not any(
        i["cNoFacture"] == "ERP-STRICT" for i in client.get("/api/invoices?q=ERP-STRICT").get_json()["items"]
    )
    r = _sky(client, "SKY-K0-SAFE", [(code, "10", "10.50", REC)])
    assert r.status_code == 200 and b"ttError" not in r.get_data()
    inv = client.get(f"/api/invoices/{_invoice_id(client, 'SKY-K0-SAFE')}").get_json()
    assert inv["cStatut"] == "Posted" and inv["costAdjustments"] == []
    assert _get(client, code)["dAvgCost"] == "10.00" and _vals(client, code) == []  # the adjustment was undone
    assert "not adjusted" in caplog.text and costs is not None
