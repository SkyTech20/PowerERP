"""The TPS / TVQ of the purchase orders and receptions (decision 0023): calculated by the server from each product's
purchase tax group; the freight and the lines without a group by the supplier's numbers; a supplier without a number
charges none. The PowerERP web services (SkyAI) keep the taxes they send."""

from decimal import ROUND_HALF_UP, Decimal

import pytest
from conftest import PW, new_po, new_reception


def _tax(amount, rate):
    return str((Decimal(amount) * Decimal(rate)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


@pytest.fixture
def zero(client):
    """PAP-8511 bought zero-rated (group ZERO, like FRAISE-IQF in the demo); MON-27Q stays in QC."""
    r = client.put("/api/products/PAP-8511", json={"cPurchaseTaxGroup": "ZERO"})
    assert r.status_code == 200, r.get_json()
    assert client.get("/api/products/MON-27Q").get_json()["cPurchaseTaxGroup"] == "QC"
    return "PAP-8511"


@pytest.fixture
def nonum(client):
    """A supplier without TPS / TVQ numbers."""
    r = client.post("/api/suppliers", json={"cCode": "NONUM", "cName": "Sans numéro", "iStatutAch": "0"})
    assert r.status_code == 201, r.get_json()
    return "NONUM"


def _line(code, qty, cost, n=1):
    return {"cUnique": str(n), "cProductcode": code, "cProductDesc": code, "dQuantity": qty, "dUnitCost": cost}


def _rec_line(code, qty, cost):
    return {
        "CodeArticle": code,
        "Description": code,
        "QuantiteCommandee": qty,
        "QuantiteRecue": qty,
        "PrixUnitaire": cost,
    }


# ------------------------------------------------------------------ purchase orders


def test_zero_rated_product_alone_has_no_tax(client, zero):
    """The bug: 1,680.00 of a ZERO product got 84.00 TPS + 167.58 TVQ (the screen's 5 % / 9.975 %)."""
    po = new_po(client, lines=[_line(zero, "120", "14")], dGST="84.00", dPST="167.58").get_json()
    assert (po["dSubTotal"], po["dGST"], po["dPST"], po["dTotalAmount"]) == ("1680.00", "0.00", "0.00", "1680.00")


def test_qc_product_pays_tps_and_tvq(client):
    po = new_po(client, lines=[_line("MON-27Q", "2", "100")], dGST="0", dPST="0").get_json()
    assert (po["dGST"], po["dPST"], po["dTotalAmount"]) == ("10.00", "19.95", "229.95")


def test_mixed_lines_only_the_qc_part_is_taxed(client, zero):
    po = new_po(client, lines=[_line(zero, "120", "14"), _line("MON-27Q", "1", "100", 2)]).get_json()
    assert po["dSubTotal"] == "1780.00"
    assert (po["dGST"], po["dPST"]) == ("5.00", "9.98")


def test_freight_is_taxed_by_the_supplier_numbers(client, zero):
    po = new_po(client, lines=[_line(zero, "120", "14")], dFreight="50").get_json()
    assert (po["dGST"], po["dPST"]) == (_tax(50, "0.05"), _tax(50, "0.09975")) == ("2.50", "4.99")
    assert po["dTotalAmount"] == "1737.49"


def test_supplier_without_numbers_charges_nothing_even_for_a_qc_product(client, nonum):
    po = new_po(client, cSupplierCode=nonum, lines=[_line("MON-27Q", "2", "100")], dFreight="10", dGST="9").get_json()
    assert (po["dGST"], po["dPST"], po["dTotalAmount"]) == ("0.00", "0.00", "210.00")


def test_line_without_product_follows_the_supplier(client):
    po = new_po(
        client, lines=[{"cUnique": "1", "cProductDesc": "Service", "dQuantity": "1", "dUnitCost": "40"}]
    ).get_json()
    assert (po["dGST"], po["dPST"]) == ("2.00", "3.99")


def test_save_recalculates_whatever_the_screen_sends(client, zero):
    new_po(client, lines=[_line("MON-27Q", "1", "100")])
    body = client.get("/api/purchase-orders/990001").get_json()
    body.update({"dGST": "1234.00", "dPST": "1234.00", "lines": [_line(zero, "10", "10")]})
    upd = client.put("/api/purchase-orders/990001", json=body).get_json()
    assert (upd["dGST"], upd["dPST"], upd["dTotalAmount"]) == ("0.00", "0.00", "100.00")


def test_po_calc_answers_what_the_save_stores(client, zero):
    body = {
        "cPO": "990001",
        "cSupplierCode": "TECBUR",
        "dCreationDate": "2026-10-01",
        "dFreight": "12.34",
        "dGST": "0",
        "dPST": "0",
        "lines": [_line(zero, "120", "14"), _line("MON-27Q", "3", "33.33", 2), {"cUnique": "3"}],
    }
    calc = client.post("/api/purchase-orders/calc", json=body)
    assert calc.status_code == 200
    out = calc.get_json()
    assert out["lines"] == body["lines"]  # as sent, the empty line included (the form merges the answer)
    assert client.get("/api/purchase-orders/990001").status_code == 404  # nothing saved
    saved = client.post("/api/purchase-orders", json=body).get_json()
    for f in ("dSubTotal", "dGST", "dPST", "dTotalAmount"):
        assert out[f] == saved[f], f
    # MON-27Q 99.99 (QC) + freight 12.34 (supplier): each rounded on its own
    assert out["dGST"] == str(Decimal(_tax("99.99", "0.05")) + Decimal(_tax("12.34", "0.05")))


def test_apcreatepo_uses_the_same_rule(client, zero, nonum):
    """apCreatePO.p (SkyAI requisitions) sends no taxes: the ERP calculates them with the rule of every purchase."""

    def create(ref, supplier, lines):
        out = client.post(
            f"{PW}/apCreatePO.p", json={"requisitionNumber": ref, "supplierCode": supplier, "lines": lines}
        )
        assert out.status_code == 201, out.get_json()
        return out.get_json(), client.get(f"/api/purchase-orders/{out.get_json()['cPO']}").get_json()

    out, po = create("DA-Z", "TECBUR", [{"productCode": zero, "quantity": 2, "unitCost": "10"}])
    assert (po["dGST"], po["dPST"], po["dTotalAmount"]) == ("0.00", "0.00", "20.00")
    assert set(out) == {"status", "cPO", "supplierCode", "dTotalAmount", "alreadyExisted"}  # the answer as before
    assert out["dTotalAmount"] == "20.00"
    _out, po = create(
        "DA-M",
        "TECBUR",
        [
            {"productCode": zero, "quantity": 2, "unitCost": "10"},
            {"productCode": "MON-27Q", "quantity": 1, "unitCost": "100"},
        ],
    )
    assert (po["dGST"], po["dPST"]) == ("5.00", "9.98")
    _out, po = create("DA-N", nonum, [{"productCode": "MON-27Q", "quantity": 1, "unitCost": "100"}])
    assert (po["dGST"], po["dPST"]) == ("0.00", "0.00")
    # the screen's calculation of that PO gives what apCreatePO.p stored
    _out, po = create("DA-Q", "TECBUR", [{"description": "Item", "quantity": 3, "unitCost": "33.33"}])
    calc = client.post("/api/purchase-orders/calc", json=po).get_json()
    assert (calc["dGST"], calc["dPST"]) == (po["dGST"], po["dPST"]) == ("5.00", "9.97")


def test_old_records_keep_their_taxes_until_saved(client, zero):
    """Rule 7: the demo PO 500301 was stored with TPS / TVQ on all its lines (written by save(), as given); PAP-8511 is
    now zero-rated. It keeps its taxes when read; the form shows what a save would store (calc, nothing saved); the
    save from the screen stores it."""
    po = client.get("/api/purchase-orders/500301").get_json()
    assert (po["dGST"], po["dPST"], po["dTotalAmount"]) == ("93.60", "186.73", "2152.33")
    calc = client.post("/api/purchase-orders/calc", json=po).get_json()
    assert (calc["dGST"], calc["dPST"]) == ("38.70", "77.21")  # TON-26A (QC) 774.00 only
    assert client.get("/api/purchase-orders/500301").get_json()["dGST"] == "93.60"  # still stored as it was
    saved = client.put("/api/purchase-orders/500301", json=po).get_json()
    assert (saved["dGST"], saved["dPST"], saved["dTotalAmount"]) == ("38.70", "77.21", "1987.91")


@pytest.fixture
def dated_tax(client):
    """Product TUBE-T8 bought in group OLDG, whose tax OLDT has a rate only until 2025-12-31."""
    r = client.post(
        "/api/tax-codes",
        json={
            "cCode": "OLDT",
            "cDescFR": "Ancienne",
            "cKind": "pst",
            "lines": [{"dStartDate": "2020-01-01", "dEndDate": "2025-12-31", "dRate": "10"}],
        },
    )
    assert r.status_code == 201, r.get_json()
    r = client.post(
        "/api/tax-groups",
        json={
            "cCode": "OLDG",
            "cDescFR": "Ancien",
            "cTreatment": "taxable",
            "lines": [{"iSeq": 1, "cTaxCode": "OLDT", "lCompound": False}],
        },
    )
    assert r.status_code == 201, r.get_json()
    assert client.put("/api/products/TUBE-T8", json={"cPurchaseTaxGroup": "OLDG"}).status_code == 200
    return "TUBE-T8"


def test_a_tax_without_a_rate_is_reported_by_calc_and_not_charged(client, dated_tax):
    body = {
        "cPO": "990001",
        "cSupplierCode": "TECBUR",
        "dCreationDate": "2026-10-01",
        "dFreight": "0",
        "lines": [_line(dated_tax, "1", "100")],
    }
    calc = client.post("/api/purchase-orders/calc", json=body).get_json()
    assert calc["taxWarnings"] == ["OLDG: OLDT 2026-10-01"]
    assert (calc["dGST"], calc["dPST"]) == ("0.00", "0.00")
    saved = client.post("/api/purchase-orders", json=body)  # the save stays lenient (decision 0013)
    assert saved.status_code == 201 and saved.get_json()["dPST"] == "0.00"
    ok = client.post("/api/purchase-orders/calc", json={**body, "dCreationDate": "2025-06-01"}).get_json()
    assert ok["taxWarnings"] == [] and ok["dPST"] == "10.00"
    rec = client.post(
        "/api/receptions/calc",
        json={"NoBonCommande": "500101", "DateReception": "2026-10-02", "lines": [_rec_line(dated_tax, "1", "100")]},
    ).get_json()
    assert rec["taxWarnings"] == ["OLDG: OLDT 2026-10-02"]


def test_the_date_the_screen_edits_is_the_tax_date_and_the_order_date(client, dated_tax):
    """The PO form edits dCreationDate: it decides the rates, and the PO is stored with it as its order date."""
    new_po(client, dCreationDate="2025-06-01", lines=[_line(dated_tax, "1", "100")])
    po = client.get("/api/purchase-orders/990001").get_json()
    assert po["dPST"] == "10.00"
    saved = client.put("/api/purchase-orders/990001", json={**po, "dCreationDate": "2026-10-01"}).get_json()
    assert saved["dPST"] == "0.00" and saved["dCreationDate"] == "2026-10-01"
    xml = client.get(f"{PW}/getPODetails.p?COMPANY=MA2&PO=990001").get_data(as_text=True)
    assert "<dOrderDate>2026-10-01</dOrderDate>" in xml


def test_calc_and_save_count_the_same_lines(client):
    lines = [_line("MON-27Q", "1", "100"), {"cUnique": "2", "dQuantity": "5", "dUnitCost": "10"}]  # no code, no text
    calc = client.post(
        "/api/purchase-orders/calc", json={"cPO": "990001", "cSupplierCode": "TECBUR", "lines": lines}
    ).get_json()
    saved = new_po(client, lines=lines).get_json()
    assert saved["lineCount"] == 1
    for f in ("dSubTotal", "dGST", "dPST", "dTotalAmount"):
        assert (
            calc[f] == saved[f] == {"dSubTotal": "100.00", "dGST": "5.00", "dPST": "9.98", "dTotalAmount": "114.98"}[f]
        ), f
    rlines = [_rec_line("MON-27Q", "1", "100"), {"QuantiteRecue": "5", "PrixUnitaire": "10"}]
    rcalc = client.post("/api/receptions/calc", json={"NoBonCommande": "500101", "lines": rlines}).get_json()
    rsaved = new_reception(client, po="500101", CodeFournisseur="TECBUR", lines=rlines).get_json()
    for f in ("SousTotal", "TPS", "TVQ", "MontantTotal"):
        assert rcalc[f] == rsaved[f], f
    assert rsaved["SousTotal"] == "100.00"


def test_skyai_po_details_show_the_taxes_stored(client, zero):
    new_po(client, lines=[_line(zero, "120", "14"), _line("MON-27Q", "1", "100", 2)])
    xml = client.get(f"{PW}/getPODetails.p?COMPANY=MA2&PO=990001").get_data(as_text=True)
    assert "<dGST>5.00</dGST>" in xml and "<dPST>9.98</dPST>" in xml  # field names unchanged


# ------------------------------------------------------------------ receptions


def test_reception_taxes_by_product_group(client, zero):
    rec = new_reception(
        client,
        CodeFournisseur="TECBUR",
        po="500101",
        TPS="84.00",
        TVQ="167.58",
        Transport="10",
        lines=[_rec_line(zero, "120", "14"), _rec_line("MON-27Q", "1", "100")],
    )
    assert rec.status_code == 201, rec.get_json()
    rec = rec.get_json()
    # MON-27Q 100 (QC): 5.00 / 9.98; freight 10 (supplier): 0.50 / 1.00; PAP-8511 (ZERO): nothing
    assert (rec["SousTotal"], rec["TPS"], rec["TVQ"], rec["MontantTotal"]) == ("1780.00", "5.50", "10.98", "1806.48")


def test_reception_supplier_without_numbers(client, nonum):
    assert new_po(client, cpo="990009", cSupplierCode=nonum).status_code == 201
    rec = new_reception(
        client, po="990009", CodeFournisseur=nonum, Transport="5", lines=[_rec_line("MON-27Q", "1", "100")]
    )
    assert rec.status_code == 201, rec.get_json()
    assert (rec.get_json()["TPS"], rec.get_json()["TVQ"]) == ("0.00", "0.00")


def test_reception_update_recalculates_and_calc_agrees(client, zero):
    new_reception(client, CodeFournisseur="TECBUR", po="500101", lines=[_rec_line("MON-27Q", "1", "100")])
    body = client.get("/api/receptions/990101").get_json()
    assert (body["TPS"], body["TVQ"]) == ("5.00", "9.98")
    body.update({"TPS": "1", "TVQ": "1", "lines": [_rec_line(zero, "5", "10")], "Transport": "20"})
    calc = client.post("/api/receptions/calc", json=body).get_json()
    upd = client.put("/api/receptions/990101", json=body).get_json()
    assert (upd["TPS"], upd["TVQ"], upd["MontantTotal"]) == ("1.00", "2.00", "73.00")  # only the freight is taxed
    for f in ("SousTotal", "TPS", "TVQ", "MontantTotal"):
        assert calc[f] == upd[f], f


def test_reception_calc_takes_the_supplier_of_its_po(client):
    out = client.post(
        "/api/receptions/calc", json={"NoBonCommande": "500101", "lines": [_rec_line("MON-27Q", "1", "100")]}
    ).get_json()
    assert (out["TPS"], out["TVQ"]) == ("5.00", "9.98")  # TECBUR, the PO's supplier


# ------------------------------------------------------------------ replenishment


def test_replenishment_follows_the_same_rule(client, zero, nonum):
    r = client.post(
        "/api/inventory/replenishment/po",
        json={
            "cWarehouse": "ENT-01",
            "lines": [
                {"cProduct": zero, "dPurchaseQty": "10", "cSupplierCode": "TECBUR", "dUnitCost": "10"},
                {"cProduct": "MON-27Q", "dPurchaseQty": "1", "cSupplierCode": "TECBUR", "dUnitCost": "100"},
                {"cProduct": "MON-27Q", "dPurchaseQty": "1", "cSupplierCode": nonum, "dUnitCost": "100"},
            ],
        },
    )
    assert r.status_code == 201, r.get_json()
    by = {p["cSupplierCode"]: p["cPO"] for p in r.get_json()["purchaseOrders"]}
    tec = client.get(f"/api/purchase-orders/{by['TECBUR']}").get_json()
    qc = next(ln["dTotalAmount"] for ln in tec["lines"] if ln["cProductcode"] == "MON-27Q")
    assert (tec["dGST"], tec["dPST"]) == (_tax(qc, "0.05"), _tax(qc, "0.09975"))  # the ZERO line is not taxed
    none = client.get(f"/api/purchase-orders/{by[nonum]}").get_json()
    assert (none["dGST"], none["dPST"]) == ("0.00", "0.00")  # a QC product, but no number: no tax
    # the screen's calculation of the same PO gives the same taxes
    calc = client.post("/api/purchase-orders/calc", json=tec).get_json()
    assert (calc["dGST"], calc["dPST"]) == (tec["dGST"], tec["dPST"])
