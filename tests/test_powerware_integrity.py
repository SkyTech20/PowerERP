"""PowerERP web services (PowerWARE-compatible format): what the review found.

- an invoice that fails half-way is rolled back before its ttError (the answer is still 200 + ttError);
- a SkyAI retry racing the first call is "Facture existante" (unique index, migration 0036), never a second invoice;
- an unexpected error answers a generic message (never the exception's text, never an internal name);
- the dsInput XML is parsed with defusedxml (entities refused); control characters never break the XML out;
- the audit trail records these calls under the module "api".
"""

from __future__ import annotations

import xml.etree.ElementTree as ET

from conftest import PW
from sqlalchemy import text

from powererp import database


def _xml(resp):
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return ET.fromstring(resp.get_data())


def _error(root):
    found = [e for e in root.iter() if e.tag.split("}")[-1] == "cErreur"]
    return (found[0].text or "").strip() if found else None


def _dsinput(number, supplier="TECBUR", lines=""):
    return f"""<?xml version="1.0"?><dsInput><ttInputHD>
        <cNoFourn>{supplier}</cNoFourn><cNoFacture>{number}</cNoFacture><dDateFacture>2026-10-10</dDateFacture>
        </ttInputHD>{lines}</dsInput>"""


LINE = "<ttInputDT><cCodeProduit>SRV</cCodeProduit><dMontant>100</dMontant><cGL>5960</cGL></ttInputDT>"


def _post(client, body, svc="apInvoiceNoPO.p"):
    return _xml(client.post(f"{PW}/{svc}", data=body, content_type="application/xml"))


def _count(number):
    with database.engine.connect() as con:
        return con.execute(text("SELECT count(*) FROM ap_invoices WHERE invoice_number = :n"), {"n": number}).scalar()


def test_an_invoice_failing_half_way_is_rolled_back(app, client, monkeypatch):
    invoices = app.extensions["powererp"].get("invoices")
    original = invoices.from_powerware

    def half_way(header, lines):
        original(header, lines)  # the invoice is written...
        raise RuntimeError("secret internal detail of powererp.integrations.powerware")  # ...then something fails

    monkeypatch.setattr(invoices, "from_powerware", half_way)
    root = _post(client, _dsinput("HALF-1", lines=LINE))
    message = _error(root)
    assert message == "Erreur lors de la création de la facture"
    assert "secret" not in message and "powerware" not in message.lower()
    assert _count("HALF-1") == 0  # nothing kept although the answer is a 200


def test_a_retry_racing_the_first_call_is_an_existing_invoice(app, client, monkeypatch):
    assert _error(_post(client, _dsinput("RACE-1", lines=LINE))) is None
    invoices = app.extensions["powererp"].get("invoices")
    real = invoices.exists
    calls = {"n": 0}

    def not_seen_yet(*args, **kwargs):  # the retry checked before the first call was committed
        calls["n"] += 1
        return False if calls["n"] == 1 else real(*args, **kwargs)

    monkeypatch.setattr(invoices, "exists", not_seen_yet)
    assert _error(_post(client, _dsinput("RACE-1", lines=LINE))) == "Facture existante"
    assert _count("RACE-1") == 1
    with database.engine.connect() as con:
        index = con.execute(
            text("SELECT indexdef FROM pg_indexes WHERE indexname = 'ix_ap_invoices_supplier_number'")
        ).scalar()
    assert index.startswith("CREATE UNIQUE INDEX")


def test_entities_are_refused(client):
    body = """<?xml version="1.0"?><!DOCTYPE d [<!ENTITY big "XXXXXXXXXX"><!ENTITY x SYSTEM "file:///etc/passwd">]>
        <dsInput><ttInputHD><cNoFourn>TECBUR</cNoFourn><cNoFacture>&big;</cNoFacture></ttInputHD></dsInput>"""
    assert _error(_post(client, body)) == "XML invalide"
    assert _count("XXXXXXXXXX") == 0


def test_control_characters_never_break_the_xml(client):
    supplier = client.get("/api/suppliers/LUMPRO").get_json()
    r = client.put("/api/suppliers/LUMPRO", json={**supplier, "cName": "Lum\u0001pro\u000b & Co"})
    assert r.status_code == 200, r.get_json()
    root = _xml(client.get(f"{PW}/getSupplierTerm.p?COMPANY=MA2&SupplierCode=LUMPRO"))  # parses
    names = [e.text for e in root.iter() if e.tag == "cName"]
    assert names == ["Lumpro & Co"]


def test_the_audit_trail_names_the_web_services_api(client, admin):
    _post(client, _dsinput("AUDIT-API-1", lines=LINE))
    rows = admin.get("/api/audit?size=500&kind=change&q=apInvoiceNoPO").get_json()["items"]
    assert rows and {r["screen"] for r in rows} == {"api"}
    assert all("powerware" not in str(r.get("screen", "")).lower() for r in rows)


def test_rows_recorded_before_under_powerware_read_as_api(admin):
    with database.engine.begin() as con:  # a row of an older version (never rewritten)
        con.execute(
            text(
                "INSERT INTO audit_log (username, kind, event, screen, method, path, record, status, ip, details) "
                "VALUES ('skyai', 'change', 'create', 'powerware', 'POST', '/cgi-bin/old-row-x', '', 200, '', '{}')"
            )
        )
    rows = admin.get("/api/audit?size=500&screen=api&q=old-row-x").get_json()["items"]
    assert [r["screen"] for r in rows] == ["api"]
    with database.engine.connect() as con:
        kept = con.execute(text("SELECT screen FROM audit_log WHERE path = '/cgi-bin/old-row-x'")).scalar()
    assert kept == "powerware"
