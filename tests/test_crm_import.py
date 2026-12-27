"""CRM import, duplicates and merge (docs/decisions/0041 §2.4, wave W2 task A).

QA-01  Import C01 twice with the same external ID, then a similar name with a different ID: one exact record is
       updated, a possible duplicate is flagged for review and no unrelated record is merged.
Also: the preview writes nothing (mapping, row errors), CSV and Excel, contacts and leads, the merge preview and the
merge (field choice, children moved, issued invoices kept, audited, idempotent, stale versions), the review list,
dismiss and scan, the record scope, the roles, the Free limit of 100 contacts, the plan gate and the tenants.
"""

from __future__ import annotations

import base64
import io
import uuid

import pytest
from conftest import ADMIN_PASSWORD

from powererp import database
from powererp.core import tenant

V1 = "/api/v1"
HEAD = "ID externe;Nom;Courriel;Téléphone;NEQ\n"


def csv_body(*rows: str, head: str = HEAD) -> bytes:
    return (head + "".join(r + "\n" for r in rows)).encode("utf-8")


def upload(c, content: bytes, kind: str = "customers", name: str = "clients.csv", as_json: bool = False):
    if as_json:
        body = {"kind": kind, "cFileName": name, "cContent": base64.b64encode(content).decode()}
        return c.post(f"{V1}/imports", json=body)
    return c.post(
        f"{V1}/imports", data={"kind": kind, "file": (io.BytesIO(content), name)}, content_type="multipart/form-data"
    )


def ready(c, content: bytes, **kw) -> dict:
    r = upload(c, content, **kw)
    assert r.status_code == 201, r.get_json()
    job = r.get_json()
    assert job["cStatus"] == "ready" and job["lDryRun"] is True
    return job


def confirm(c, job_id: int) -> dict:
    r = c.post(f"{V1}/imports/{job_id}/confirm")
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def customers_with(c, external_id: str) -> list[dict]:
    rows = c.get("/api/customers?size=500").get_json()["items"]
    return [r for r in rows if r["cExternalId"].lower() == external_id.lower()]


def count_customers(c) -> int:
    return c.get("/api/customers?size=1").get_json()["total"]


def rows_of(job: dict) -> list[dict]:
    return job["rows"]["items"]


# ------------------------------------------------------------------ QA-01
def test_qa01_same_external_id_updates_one_record_and_a_similar_name_is_flagged_never_merged(admin):
    first = csv_body("C01;Zqxtest Boulangerie Sainte-Thérèse inc.;ap@zqxtest-bst.example;514 555-0101;")
    before = count_customers(admin)

    # 1. the first import: planned, nothing written before the confirm
    job = ready(admin, first)
    assert job["counts"] == {"total": 1, "create": 1, "update": 0, "flag": 0, "error": 0, "skip": 0}
    assert job["mapping"] == {"ID externe": "cExternalId", "Nom": "cName", "Courriel": "cEmail",
                              "Téléphone": "cPhone", "NEQ": "cBusinessNo"}  # fmt: skip
    assert count_customers(admin) == before and customers_with(admin, "C01") == []
    done = confirm(admin, job["id"])
    assert done["cStatus"] == "done" and done["counts"]["create"] == 1
    code = rows_of(done)[0]["cRecord"]
    assert count_customers(admin) == before + 1

    # 2. the same external id again (other e-mail and phone): that exact record is updated
    again = csv_body("c01;Zqxtest Boulangerie Sainte-Thérèse inc.;compta@zqxtest-bst.example;450 555-0199;")
    job = ready(admin, again)
    assert job["counts"]["update"] == 1 and rows_of(job)[0]["cRecord"] == code
    assert admin.get(f"/api/customers/{code}").get_json()["cEmail"] == "ap@zqxtest-bst.example"  # not yet
    done = confirm(admin, job["id"])
    assert done["counts"]["update"] == 1
    updated = admin.get(f"/api/customers/{code}").get_json()
    assert (updated["cEmail"], updated["cPhone"], updated["iVersion"]) == (
        "compta@zqxtest-bst.example",
        "450 555-0199",
        1,
    )
    assert [r["cCode"] for r in customers_with(admin, "C01")] == [code]
    assert count_customers(admin) == before + 1

    # 3. a similar name with another external id: created and flagged for review, nothing merged
    similar = csv_body("C99;Zqxtest Boulangerie Ste-Therese Ltée;;;")
    job = ready(admin, similar)
    assert job["counts"]["flag"] == 1 and rows_of(job)[0]["cCandidate"] == code
    done = confirm(admin, job["id"])
    assert done["counts"]["flag"] == 1
    other = rows_of(done)[0]["cRecord"]
    assert other != code and count_customers(admin) == before + 2
    pairs = admin.get(f"{V1}/crm/duplicates").get_json()["items"]
    pair = next(p for p in pairs if {p["a"]["cCode"], p["b"]["cCode"]} == {code, other})
    assert pair["cStatus"] == "open" and "name" in pair["reasons"] and pair["cSource"] == "import"
    for c_ in (code, other):
        row = admin.get(f"/api/customers/{c_}").get_json()
        assert row["cMergedInto"] == "" and row["cStatus"] == "active"
    assert admin.get(f"/api/customers/{code}").get_json()["cName"] == "Zqxtest Boulangerie Sainte-Thérèse inc."


# ------------------------------------------------------------------ the preview
def test_preview_writes_nothing_and_the_mapping_can_change(admin):
    content = csv_body(
        "Z1;Zqxprev One;one@zqxprev.example;;",
        "Z2;;two@zqxprev.example;;",  # no name: an error row
        "Z3;Zqxprev Three;not-an-email;;",  # a bad e-mail: an error row
        "Z1;Zqxprev Again;;;",  # the same external id twice in the file
        head="Ref;Customer name;Mail;Phone;Notes here\n",
    )
    before = count_customers(admin)
    job = ready(admin, content, as_json=True)
    # Ref is not a known header: the external id is not mapped, the e-mail / name are
    assert job["mapping"]["Customer name"] == "cName" and job["mapping"]["Ref"] == ""
    r = admin.post(f"{V1}/imports/{job['id']}/preview", json={"mapping": {"Ref": "cExternalId", "Customer name": "cName",
                                                                          "Mail": "cEmail", "Phone": "cPhone"}})  # fmt: skip
    assert r.status_code == 200, r.get_json()
    job = r.get_json()
    errors = {x["iRow"]: (x["cError"], x["cField"]) for x in rows_of(job) if x["cAction"] == "error"}
    assert errors == {3: ("required", "cName"), 4: ("invalid_email", "cEmail"), 5: ("duplicate", "cExternalId")}
    assert job["counts"]["create"] == 1 and count_customers(admin) == before
    only_errors = admin.get(f"{V1}/imports/{job['id']}?action=error").get_json()
    assert only_errors["rows"]["total"] == 3

    # a mapping without the name, a field twice, an unknown column: 422, nothing changes
    bad = [
        ({"Ref": "cExternalId"}, ("required", "mapping")),
        ({"Ref": "cName", "Mail": "cName"}, ("duplicate", "mapping")),
        ({"Nope": "cName"}, ("invalid_value", "mapping")),
        ({"Ref": "cNope", "Customer name": "cName"}, ("invalid_choice", "mapping")),
    ]
    for mapping, expected in bad:
        r = admin.post(f"{V1}/imports/{job['id']}/preview", json={"mapping": mapping})
        assert (r.status_code, r.get_json()["error"], r.get_json()["field"]) == (422, *expected)

    done = confirm(admin, job["id"])
    assert (done["counts"]["create"], done["counts"]["error"]) == (1, 3)
    assert count_customers(admin) == before + 1
    # a done job is not planned again; a second confirm writes nothing
    r = admin.post(f"{V1}/imports/{job['id']}/preview", json={"mapping": {"Customer name": "cName"}})
    assert (r.status_code, r.get_json()["error"]) == (409, "invalid_status")
    assert confirm(admin, job["id"])["counts"] == done["counts"]
    assert count_customers(admin) == before + 1
    assert job["id"] in [j["id"] for j in admin.get(f"{V1}/imports").get_json()["items"]]


def test_the_file_is_checked(admin):
    r = upload(admin, b"anything", name="clients.pdf")
    assert (r.status_code, r.get_json()["error"], r.get_json()["detail"]) == (422, "invalid_file", "type")
    r = upload(admin, b"\n\n", name="clients.csv")
    assert (r.status_code, r.get_json()["error"], r.get_json()["detail"]) == (422, "invalid_file", "empty")
    r = upload(admin, b"PK\x03\x04 broken", name="clients.xlsx")
    assert (r.status_code, r.get_json()["error"], r.get_json()["detail"]) == (422, "invalid_file", "unreadable")
    r = upload(admin, csv_body("Z;Zqx;;;"), kind="suppliers")
    assert (r.status_code, r.get_json()["error"], r.get_json()["field"]) == (422, "invalid_choice", "kind")
    r = admin.post(f"{V1}/imports", json={"kind": "customers"})
    assert (r.status_code, r.get_json()["error"], r.get_json()["field"]) == (422, "required", "file")
    assert admin.get(f"{V1}/imports/999999999").status_code == 404


def test_excel_comma_csv_and_windows_1252(admin):
    from openpyxl import Workbook

    book = Workbook()
    sheet = book.active
    sheet.append(["External ID", "Name", "Email", "City"])
    sheet.append(["XL-1", "Zqxexcel Première", "xl1@zqxexcel.example", "Québec"])
    sheet.append([None, None, None, None])
    sheet.append([1234, "Zqxexcel Number Id", "", "Laval"])
    buf = io.BytesIO()
    book.save(buf)
    job = ready(admin, buf.getvalue(), name="clients.xlsx")
    assert job["columns"] == ["External ID", "Name", "Email", "City"] and job["counts"]["create"] == 2
    done = confirm(admin, job["id"])
    assert {r["cExternalId"] for r in rows_of(done)} == {"XL-1", "1234"}
    assert customers_with(admin, "1234")[0]["cCity"] == "Laval"

    latin = "Code externe,Nom,Ville\nW-1,Zqxwin Société,Montréal\n".encode("cp1252")
    job = ready(admin, latin)
    assert job["mapping"] == {"Code externe": "", "Nom": "cName", "Ville": "cCity"}
    assert rows_of(job)[0]["data"]["Ville"] == "Montréal"


# ------------------------------------------------------------------ contacts and leads
def test_contacts_are_added_to_their_customer_by_external_id_or_code(admin):
    confirm(admin, ready(admin, csv_body("CT-1;Zqxcontact Corp;;;"))["id"])
    code = customers_with(admin, "CT-1")[0]["cCode"]
    content = (
        "Customer external id;Customer;Name;Email;Billing\n"
        "CT-1;;Julie Zqx;julie@zqxcontact.example;oui\n"
        f";{code};Marc Zqx;marc@zqxcontact.example;\n"
        ";NOPE-ZQX;Nobody;;\n"
    ).encode()
    job = ready(admin, content, kind="contacts")
    assert job["counts"]["create"] == 2 and rows_of(job)[2]["cError"] == "unknown_ref"
    confirm(admin, job["id"])
    contacts = admin.get(f"/api/customers/{code}").get_json()["contacts"]
    assert [(x["cName"], x["lBilling"]) for x in contacts] == [("Julie Zqx", True), ("Marc Zqx", False)]
    uid = contacts[0]["cUid"]
    # the same contact again (matched by e-mail): updated, its uid kept
    again = "Customer external id;Name;Email;Phone\nCT-1;Julie Zqx-Roy;julie@zqxcontact.example;418 555 0000\n"
    job = ready(admin, again.encode(), kind="contacts")
    assert job["counts"]["update"] == 1
    confirm(admin, job["id"])
    contacts = admin.get(f"/api/customers/{code}").get_json()["contacts"]
    assert len(contacts) == 2 and (contacts[0]["cUid"], contacts[0]["cName"]) == (uid, "Julie Zqx-Roy")
    # a contacts file must name the customer
    r = upload(admin, b"Name;Email\nA;a@zqx.example\n", kind="contacts")
    assert r.status_code == 201 and r.get_json()["mappingError"]["detail"] == "cCustomer"


def test_leads_upsert_by_external_id_and_flag_the_same_email(admin):
    head = "External ID;Title;Company;Email;Phone\n"
    job = ready(admin, (head + "L-1;Zqxlead ERP;Zqx Usinage;buyer@zqxlead.example;\n").encode(), kind="leads")
    done = confirm(admin, job["id"])
    no = int(rows_of(done)[0]["cRecord"])
    assert admin.get(f"{V1}/crm/leads/{no}").get_json()["cExternalId"] == "L-1"
    # the same external id: the same lead is updated
    done = confirm(admin, ready(admin, (head + "L-1;Zqxlead ERP v2;;;\n").encode(), kind="leads")["id"])
    assert rows_of(done)[0]["cAction"] == "update" and rows_of(done)[0]["cRecord"] == str(no)
    assert admin.get(f"{V1}/crm/leads/{no}").get_json()["cName"] == "Zqxlead ERP v2"
    # another id with the same e-mail: created and flagged
    done = confirm(admin, ready(admin, (head + "L-2;Other;;BUYER@zqxlead.example;\n").encode(), kind="leads")["id"])
    assert rows_of(done)[0]["cAction"] == "flag" and rows_of(done)[0]["cCandidate"] == str(no)
    pairs = admin.get(f"{V1}/crm/duplicates?kind=lead").get_json()["items"]
    assert any({p["a"]["iNo"], p["b"]["iNo"]} == {no, int(rows_of(done)[0]["cRecord"])} for p in pairs)
    # the lead form's list (wave 6): each lead names the other, never itself; an unknown lead is 404
    other = int(rows_of(done)[0]["cRecord"])
    mine = admin.get(f"{V1}/crm/leads/{no}/duplicates").get_json()["items"]
    assert [d["iNo"] for d in mine] == [other] and mine[0]["cEmail"].lower() == "buyer@zqxlead.example"
    assert [d["iNo"] for d in admin.get(f"{V1}/crm/leads/{other}/duplicates").get_json()["items"]] == [no]
    assert admin.get(f"{V1}/crm/leads/999999/duplicates").status_code == 404


# ------------------------------------------------------------------ merge
def _customer(c, code, **over):
    body = {"cCode": code, "cName": f"Zqxmerge {code}", "cTaxGroup": "QC", **over}
    r = c.post("/api/customers", json=body)
    assert r.status_code == 201, r.get_json()
    return r.get_json()


def _draft(c, customer):
    warehouse = c.get("/api/customers/HOTEL-LAURIER").get_json()["cWarehouse"]  # a demo warehouse with stock
    r = c.post("/api/sales-invoices", json={"cCustomer": customer, "dDate": "2026-12-10", "cWarehouse": warehouse,
                                            "lines": [{"cProduct": "TUBE-T8", "dQty": "1"}]})  # fmt: skip
    assert r.status_code == 201, r.get_json()
    return r.get_json()["iNo"]


def test_merge_preview_and_merge_move_the_children_and_keep_issued_invoices(admin):
    _customer(admin, "ZM-A", cEmail="", cPhone="514 555 1000", contacts=[{"cName": "Ann", "lPrimary": True}])
    _customer(admin, "ZM-B", cEmail="b@zqxmerge.example", cExternalId="EXT-B", cBusinessNo="1170000000",
              contacts=[{"cName": "Bob", "cEmail": "bob@zqxmerge.example", "lPrimary": True}],
              addresses=[{"cCode": "SHIP", "cAddress1": "1 rue B"}])  # fmt: skip
    bob_uid = admin.get("/api/customers/ZM-B").get_json()["contacts"][0]["cUid"]
    lead = admin.post(f"{V1}/crm/leads", json={"cName": "Zqxmerge deal", "cCustomer": "ZM-B"}).get_json()["iNo"]
    draft = _draft(admin, "ZM-B")
    issued = _draft(admin, "ZM-B")
    r = admin.post(f"/api/sales-invoices/{issued}/post")
    assert r.status_code == 200, r.get_json()

    r = admin.get(f"{V1}/customers/ZM-A/merge-preview?others=ZM-B")
    assert r.status_code == 200, r.get_json()
    p = r.get_json()
    assert p["moves"] == {"contacts": 1, "addresses": 1, "leads": 1, "activities": 0, "messages": 0,
                          "openQuotes": 0, "draftInvoices": 1}  # fmt: skip
    assert p["stays"] == {"issuedInvoices": 1} and p["versions"] == {"ZM-A": 0, "ZM-B": 0}
    fields = {f["cField"]: f for f in p["fields"]}
    assert (fields["cEmail"]["cSource"], fields["cEmail"]["kept"]) == ("ZM-B", "b@zqxmerge.example")  # master empty
    assert (fields["cName"]["cSource"], fields["cName"]["lDiffers"]) == ("ZM-A", True)
    assert fields["cExternalId"]["cSource"] == "ZM-B"
    assert admin.get("/api/customers/ZM-B").get_json()["cMergedInto"] == ""  # a preview changes nothing

    body = {"master": "ZM-A", "others": ["ZM-B"], "fields": {"cName": "ZM-B"}, "versions": p["versions"]}
    r = admin.post(f"{V1}/customers/merge", json=body, headers={"Idempotency-Key": "merge-zm-1"})
    assert r.status_code == 200, r.get_json()
    out = r.get_json()
    assert out["merged"] == ["ZM-B"] and out["lReplayed"] is False
    master = admin.get("/api/customers/ZM-A").get_json()
    assert (master["cCode"], master["cName"], master["cEmail"], master["cExternalId"], master["iVersion"]) == (
        "ZM-A",
        "Zqxmerge ZM-B",
        "b@zqxmerge.example",
        "EXT-B",
        1,
    )
    assert [(x["cName"], x["lPrimary"]) for x in master["contacts"]] == [("Ann", True), ("Bob", False)]
    assert master["contacts"][1]["cUid"] == bob_uid  # the same contact row: its uid is kept
    assert [a["cCode"] for a in master["addresses"]] == ["SHIP"]
    merged = admin.get("/api/customers/ZM-B").get_json()
    assert (merged["cMergedInto"], merged["cStatus"], merged["lActive"], merged["contacts"], merged["cExternalId"]) == (
        "ZM-A",
        "archived",
        False,
        [],
        "",
    )
    assert admin.get(f"{V1}/crm/leads/{lead}").get_json()["cCustomer"] == "ZM-A"
    assert admin.get(f"/api/sales-invoices/{draft}").get_json()["cCustomer"] == "ZM-A"
    assert admin.get(f"/api/sales-invoices/{issued}").get_json()["cCustomer"] == "ZM-B"  # issued: never changed

    # the same request again (same key): the kept answer; another key: nothing changes, replayed
    again = admin.post(f"{V1}/customers/merge", json=body, headers={"Idempotency-Key": "merge-zm-1"})
    assert again.status_code == 200 and again.headers.get("Idempotent-Replayed") == "true"
    r = admin.post(f"{V1}/customers/merge", json=body)
    assert r.status_code == 200 and r.get_json()["lReplayed"] is True
    assert admin.get("/api/customers/ZM-A").get_json()["iVersion"] == 1
    # the import with the merged customer's external id updates the master
    job = ready(admin, csv_body("EXT-B;;;;"))
    assert rows_of(job)[0]["cRecord"] == "ZM-A" and job["counts"]["update"] == 1
    # audited, with the system messages
    with database.unit_of_work():
        from sqlalchemy import text as sql

        events = (
            database.current()
            .execute(sql("SELECT record, before IS NOT NULL FROM audit_log WHERE event = 'customer_merge'"))
            .all()
        )
        kinds = (
            database.current()
            .execute(sql("SELECT count(*) FROM record_messages WHERE res_model = 'customers' AND kind = 'system'"))
            .scalar()
        )
    assert ("ZM-A", True) in [tuple(e) for e in events] and kinds == 2


def test_merge_refusals(admin):
    _customer(admin, "ZR-A")
    _customer(admin, "ZR-B")
    _customer(admin, "ZR-C")
    versions = {"ZR-A": 0, "ZR-B": 0, "ZR-C": 0}

    def merge(**body):
        r = admin.post(f"{V1}/customers/merge", json={"master": "ZR-A", "others": ["ZR-B"], "versions": versions,
                                                      **body})  # fmt: skip
        return r.status_code, r.get_json().get("error"), r.get_json().get("field")

    assert merge(others=["ZR-A"]) == (422, "same_customer", "others")
    assert merge(others=[]) == (422, "required", "others")
    assert merge(others=["NOPE-ZQX"]) == (404, "not_found", None)
    assert merge(versions={"ZR-A": 0}) == (422, "required", "versions")
    assert merge(fields={"cCode": "ZR-B"}) == (422, "invalid_choice", "fields")
    assert merge(fields={"cName": "ZR-C"}) == (422, "invalid_value", "fields")
    assert admin.put("/api/customers/ZR-B", json={"cNotes": "changed"}).status_code == 200  # ZR-B is now version 1
    r = admin.post(f"{V1}/customers/merge", json={"master": "ZR-A", "others": ["ZR-B"], "versions": versions})
    assert (r.status_code, r.get_json()["error"], r.get_json()["detail"]) == (409, "stale_version", "ZR-B:1")
    r = admin.get(f"{V1}/customers/ZR-A/merge-preview?others=ZR-A")
    assert (r.status_code, r.get_json()["error"]) == (422, "same_customer")
    # merged into ZR-A, ZR-B cannot be merged into ZR-C
    assert merge(versions={**versions, "ZR-B": 1}) == (200, None, None)
    r = admin.post(f"{V1}/customers/merge", json={"master": "ZR-C", "others": ["ZR-B"], "versions": versions})
    assert (r.status_code, r.get_json()["error"]) == (409, "invalid_status")
    assert admin.get(f"{V1}/customers/ZR-C/merge-preview?others=ZR-B").status_code == 409


def _quote(c, customer, **over):
    body = {"cCustomer": customer, "lines": [{"cProduct": "TUBE-T8", "dQty": "2", "dPrice": "100"}], **over}
    r = c.post(f"{V1}/quotes", json=body)
    assert r.status_code == 201, r.get_json()
    return r.get_json()


def _get_quote(c, quote):
    return c.get(f"{V1}/quotes/{quote['id']}").get_json()


def _act(c, quote, action, status=200, **body):
    payload = {"revision": quote["revision"]["iRevision"], "iVersion": quote["iVersion"], **body}
    r = c.post(f"{V1}/quotes/{quote['id']}/{action}", json=payload, headers={"Idempotency-Key": uuid.uuid4().hex})
    assert r.status_code == status, r.get_json()
    return r.get_json()


def _merge(c, master, *others):
    versions = c.get(f"{V1}/customers/{master}/merge-preview?others={','.join(others)}").get_json()["versions"]
    r = c.post(f"{V1}/customers/merge", json={"master": master, "others": list(others), "versions": versions})
    assert r.status_code == 200, r.get_json()


def test_merge_moves_the_open_quotes_and_keeps_the_sent_ones(admin):
    ship = {"cCode": "SHIP", "cAddress1": "1 rue B", "cCity": "Laval"}
    _customer(admin, "ZQ-A", cAddress1="9 rue A")
    _customer(admin, "ZQ-B", cAddress1="8 rue B", addresses=[ship],
              contacts=[{"cName": "Bob", "cEmail": "bob@zqxquote.example"}])  # fmt: skip
    uid = admin.get("/api/customers/ZQ-B").get_json()["contacts"][0]["cUid"]
    opp = admin.post(
        f"{V1}/crm/leads", json={"cName": "Zqxquote", "cType": "opportunity", "cCustomer": "ZQ-B"}
    ).get_json()["iNo"]
    draft = _quote(admin, "ZQ-B", iOpportunity=opp, cContactUid=uid, cShipTo="SHIP")
    high = [{"cProduct": "TUBE-T8", "dQty": "1", "dPrice": "100", "dDiscountPct": "20"}]
    pending = _act(admin, _quote(admin, "ZQ-B", lines=high), "submit")
    approved = _act(admin, _act(admin, _quote(admin, "ZQ-B", lines=high), "submit"), "approve")
    sent = _act(admin, _quote(admin, "ZQ-B"), "send", manual=True)
    declined = _act(admin, _act(admin, _quote(admin, "ZQ-B"), "send", manual=True), "decline", reason="No")
    revised = _act(admin, _act(admin, _quote(admin, "ZQ-B"), "send", manual=True), "revise", 201)
    closed = {q["id"]: _get_quote(admin, q) for q in (sent, declined)}
    pdf = admin.get(f"{V1}/quotes/{sent['id']}/revisions/1/pdf").data

    p = admin.get(f"{V1}/customers/ZQ-A/merge-preview?others=ZQ-B").get_json()
    assert p["moves"]["openQuotes"] == 4
    _merge(admin, "ZQ-A", "ZQ-B")

    for q in (draft, pending, approved, revised):
        now = _get_quote(admin, q)
        assert (now["cCustomer"], now["cCustomerName"]) == ("ZQ-A", "Zqxmerge ZQ-A")
        assert (now["cStatus"], now["iVersion"]) == (q["cStatus"], q["iVersion"] + 1)
        assert now["revision"]["iVersion"] == q["revision"]["iVersion"] + 1
        assert (now["revision"]["cBillTo"], now["revision"]["billToAddress"]["cAddress1"]) == ("ZQ-A", "9 rue A")
    for q in (sent, declined):  # issued: nothing changes, nor its PDF
        assert _get_quote(admin, q) == closed[q["id"]]
    assert admin.get(f"{V1}/quotes/{sent['id']}/revisions/1/pdf").data == pdf
    # the draft is saved: its contact and its address are the master's now; a screen open before must reload
    r = admin.put(f"{V1}/quotes/{draft['id']}", json={"iVersion": draft["iVersion"], "cReference": "old"})
    assert (r.status_code, r.get_json()["error"]) == (409, "stale_version")
    now = _get_quote(admin, draft)
    body = {"iVersion": now["iVersion"], "cReference": "PO-1", "cContactUid": uid, "cShipTo": "SHIP"}
    r = admin.put(f"{V1}/quotes/{draft['id']}", json=body)
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["revision"]["shipToAddress"]["cAddress1"] == "1 rue B"
    # the approval still covers the approved one: it is sent as it is
    _act(admin, _get_quote(admin, approved), "send", manual=True)


def _first_revision(quote):
    from sqlalchemy import text

    q = "SELECT bill_to, bill_to_address, ship_to, ship_to_address FROM sales_quote_revisions WHERE quote_id = :q AND revision = 1"
    with database.engine.connect() as con:
        return dict(con.execute(text(q), {"q": quote["id"]}).mappings().one())


def test_a_quote_sent_before_a_merge_is_revised_for_the_master(admin):
    """The new draft is the master's, through two merges, and can be saved; what was sent does not change."""

    def ship(street):
        return [{"cCode": "SHIP", "cAddress1": street}]

    _customer(admin, "ZV-A", cName="Zqxrev", cAddress1="9 rue A", addresses=ship("1 rue A"))
    _customer(admin, "ZV-M", cName="Zqxrev")
    _customer(admin, "ZV-B", cName="Zqxrev", addresses=ship("2 rue B"), contacts=[{"cName": "Bob"}])
    uid = admin.get("/api/customers/ZV-B").get_json()["contacts"][0]["cUid"]
    sent = [_act(admin, _quote(admin, "ZV-B", cShipTo="SHIP", cContactUid=uid), "send", manual=True) for _ in "12"]
    declined = _act(admin, sent.pop(), "decline", reason="No")
    _merge(admin, "ZV-M", "ZV-B")
    _merge(admin, "ZV-A", "ZV-M")
    for q in (sent[0], declined):
        assert _get_quote(admin, q)["cCustomer"] == "ZV-B"  # untouched by the merge
        pdf = admin.get(f"{V1}/quotes/{q['id']}/revisions/1/pdf").data
        old = _first_revision(q)
        new = _act(admin, q, "revise", 201)
        assert (new["cCustomer"], new["cCustomerName"], new["cContactUid"]) == ("ZV-A", "Zqxrev", uid)
        rev = new["revision"]
        assert (rev["cBillTo"], rev["billToAddress"]["cAddress1"]) == ("ZV-A", "9 rue A")
        assert (rev["cShipTo"], rev["shipToAddress"]["cAddress1"]) == ("SHIP-2", "2 rue B")
        r = admin.put(f"{V1}/quotes/{q['id']}", json={"iVersion": new["iVersion"], "cReference": "R2"})
        assert r.status_code == 200, r.get_json()
        assert r.get_json()["revision"]["shipToAddress"]["cAddress1"] == "2 rue B"
        assert r.get_json()["revision"]["dTotal"] == q["revision"]["dTotal"]
        assert _first_revision(q) == old and old["bill_to"] == "ZV-B"
        assert admin.get(f"{V1}/quotes/{q['id']}/revisions/1/pdf").data == pdf


def test_merge_an_open_quote_keeps_its_delivery_address_when_the_codes_collide(admin):
    def ship(street):
        return [{"cCode": "SHIP", "cAddress1": street}]

    for code, street in (("ZH-A", "1 rue A"), ("ZH-B", "2 rue B"), ("ZH-C", "3 rue C"), ("ZH-D", "1 rue A")):
        _customer(admin, code, cName="Zqxship", addresses=ship(street))
    quotes = {c: [_quote(admin, c, cShipTo="SHIP") for _ in range(2)] for c in ("ZH-B", "ZH-C", "ZH-D")}
    _merge(admin, "ZH-A", "ZH-B", "ZH-C", "ZH-D")
    addresses = admin.get("/api/customers/ZH-A").get_json()["addresses"]
    assert {a["cCode"]: a["cAddress1"] for a in addresses} == {
        "SHIP": "1 rue A",
        "SHIP-2": "2 rue B",
        "SHIP-3": "3 rue C",
    }
    assert len(addresses) == 3  # the same address as the master's is not repeated
    for code, street in (("ZH-B", "2 rue B"), ("ZH-C", "3 rue C"), ("ZH-D", "1 rue A")):
        for q in quotes[code]:
            now = _get_quote(admin, q)
            r = admin.put(f"{V1}/quotes/{q['id']}", json={"iVersion": now["iVersion"], "cReference": "x"})
            assert r.status_code == 200, r.get_json()
            assert r.get_json()["revision"]["shipToAddress"]["cAddress1"] == street


@pytest.mark.parametrize("change", ["edited", "removed"])
@pytest.mark.parametrize("sent", [False, True], ids=["open", "sent"])
def test_a_merge_never_changes_where_a_quote_is_delivered(admin, change, sent):
    """The address was edited or removed after the quote was made, and the master has another one with its code."""

    def ship(street):
        return [{"cCode": "SHIP", "cAddress1": street}]

    a, b = f"ZE{change[0].upper()}{int(sent)}A", f"ZE{change[0].upper()}{int(sent)}B"
    _customer(admin, a, addresses=ship("1 rue A"))
    _customer(admin, b, addresses=ship("2 rue B"))
    quotes = [_quote(admin, b, cShipTo="SHIP") for _ in range(2)]
    if sent:
        quotes = [_act(admin, q, "send", manual=True) for q in quotes]
    row = admin.get(f"/api/customers/{b}").get_json()
    row["addresses"] = ship("3 rue C") if change == "edited" else []
    assert admin.put(f"/api/customers/{b}", json=row).status_code == 200
    _merge(admin, a, b)
    for q in quotes:
        now = _act(admin, q, "revise", 201) if sent else _get_quote(admin, q)
        assert (now["revision"]["cShipTo"], now["revision"]["shipToAddress"]["cAddress1"]) == ("SHIP-2", "2 rue B")
        r = admin.put(f"{V1}/quotes/{q['id']}", json={"iVersion": now["iVersion"], "cReference": "x"})
        assert r.status_code == 200, r.get_json()
        assert r.get_json()["revision"]["shipToAddress"]["cAddress1"] == "2 rue B"
    addresses = {x["cCode"]: x["cAddress1"] for x in admin.get(f"/api/customers/{a}").get_json()["addresses"]}
    assert addresses == {"SHIP": "1 rue A", "SHIP-2": "2 rue B"}  # written once for both quotes


@pytest.mark.parametrize("sent", [False, True], ids=["draft", "revised"])
def test_a_quote_with_no_ship_to_address_stays_delivered_to_its_customers_main_address(admin, sent):
    there = {"cAddress1": "99 rue Autre", "cCity": "Laval", "cProvince": "QC"}
    main = {"cAddress1": "2 rue B", "cCity": "Gatineau", "cProvince": "QC"}
    a, b, same, none = (f"ZN{int(sent)}{x}" for x in ("A", "B", "S", "N"))
    _customer(admin, a, addresses=[{"cCode": "MAIN", "lDefault": True, **there}])
    _customer(admin, b, **main)
    _customer(admin, same, **there)
    _customer(admin, none)
    quotes = {c: _quote(admin, c) for c in (b, same, none)}
    if sent:
        quotes = {c: _act(admin, q, "send", manual=True) for c, q in quotes.items()}
    _merge(admin, a, b, same, none)
    got = {}
    for c, q in quotes.items():
        now = _act(admin, q, "revise", 201) if sent else _get_quote(admin, q)
        r = admin.put(f"{V1}/quotes/{q['id']}", json={"iVersion": now["iVersion"], "cReference": "x"})
        assert r.status_code == 200, r.get_json()
        saved = r.get_json()["revision"]
        assert saved["shipToAddress"] == now["revision"]["shipToAddress"]
        got[c] = (saved["cShipTo"], saved["shipToAddress"]["cAddress1"], saved["shipToAddress"]["cCity"])
    # the main address of the merged customer; the master's when it is the same place, or when there was none
    assert got == {b: (b, "2 rue B", "Gatineau"), same: ("MAIN", *list(there.values())[:2]), none: got[same]}
    addresses = admin.get(f"/api/customers/{a}").get_json()["addresses"]
    assert [(x["cCode"], x["lDefault"]) for x in addresses] == [("MAIN", True), (b, False)]


@pytest.mark.parametrize("sent", [False, True], ids=["draft", "revised"])
def test_a_master_with_no_ship_to_address_keeps_its_own_for_its_other_documents(admin, sent):
    """The quote of the merged customer stays delivered to that customer's main address; the master's new documents
    go to the master's main address, as before the merge, also once the master is saved."""
    there = {"cAddress1": "99 rue Autre", "cCity": "Laval", "cProvince": "QC"}
    a, b, same, none = (f"ZM{int(sent)}{x}" for x in ("A", "B", "S", "N"))
    _customer(admin, a, **there)
    _customer(admin, b, cAddress1="2 rue B", cCity="Gatineau", cProvince="QC")
    _customer(admin, same, **there)
    _customer(admin, none)

    def place(quote):
        rev = quote["revision"]
        return rev["shipToAddress"].get("cAddress1") or rev["billToAddress"]["cAddress1"]

    def moved(code):
        quote = _quote(admin, code)
        if sent:
            quote = _act(admin, quote, "send", manual=True)
        _merge(admin, a, code)
        now = _act(admin, quote, "revise", 201) if sent else _get_quote(admin, quote)
        r = admin.put(f"{V1}/quotes/{quote['id']}", json={"iVersion": now["iVersion"], "cReference": "x"})
        assert r.status_code == 200, r.get_json()
        assert place(now) == place(r.get_json())
        return place(now)

    assert [moved(same), moved(none)] == ["99 rue Autre"] * 2
    assert admin.get(f"/api/customers/{a}").get_json()["addresses"] == []  # nothing to keep: nothing written
    assert moved(b) == "2 rue B"
    assert place(_quote(admin, a)) == "99 rue Autre"
    row = admin.get(f"/api/customers/{a}").get_json()
    assert [(x["cCode"], x["cAddress1"], x["lDefault"]) for x in row["addresses"]] == [
        ("HQ", "99 rue Autre", True),
        (b, "2 rue B", False),
    ]
    assert admin.put(f"/api/customers/{a}", json=row).status_code == 200
    assert place(_quote(admin, a)) == "99 rue Autre"


def test_a_merged_quote_takes_the_taxes_of_the_master(admin):
    """As a save with the customer changed: the taxes and totals of the master, the prices kept; an approval of other
    amounts is withdrawn, one of the same amounts stays."""
    high = [{"cProduct": "TUBE-T8", "dQty": "1", "dPrice": "100", "dDiscountPct": "20"}]
    _customer(admin, "ZX-ON", cTaxGroup="ON")
    _customer(admin, "ZX-QC", cTaxGroup="QC")
    _customer(admin, "ZX-ON2", cTaxGroup="ON")
    draft = _quote(admin, "ZX-QC")
    pending = _act(admin, _quote(admin, "ZX-QC", lines=high), "submit")
    approved = _act(admin, _act(admin, _quote(admin, "ZX-QC", lines=high), "submit"), "approve")
    stands = _act(admin, _act(admin, _quote(admin, "ZX-ON2", lines=high), "submit"), "approve")
    sent = _act(admin, _quote(admin, "ZX-QC"), "send", manual=True)
    like = _quote(admin, "ZX-ON")["revision"]
    _merge(admin, "ZX-ON", "ZX-QC", "ZX-ON2")

    def taxes(rev):
        return [(t["cTaxCode"], t["dBase"], t["dTax"]) for t in rev["taxes"]]

    now = _get_quote(admin, draft)["revision"]
    assert (now["cTaxGroup"], now["dTotal"], taxes(now)) == ("ON", like["dTotal"], taxes(like))
    assert taxes(now) != taxes(draft["revision"])
    assert (now["lines"][0]["dPrice"], now["lines"][0]["cTaxGroup"]) == (draft["revision"]["lines"][0]["dPrice"], "ON")
    assert _get_quote(admin, pending)["cStatus"] == "pending"
    withdrawn = _get_quote(admin, approved)
    assert withdrawn["cStatus"] == "draft" and withdrawn["revision"]["cTaxGroup"] == "ON"
    assert _act(admin, withdrawn, "send", 409, manual=True)["error"] == "approval_required"
    kept = _get_quote(admin, stands)
    assert kept["cStatus"] == "approved"
    _act(admin, kept, "send", manual=True)
    # a quote sent before: its next revision is the master's, with its taxes
    revised = _act(admin, sent, "revise", 201)["revision"]
    assert (revised["cTaxGroup"], revised["dTotal"]) == ("ON", like["dTotal"])


def test_a_merge_is_not_stopped_by_a_quote_a_save_would_refuse(admin):
    """A product archived since: the line stays as it was, its taxes are the master's."""
    code = "ZQARCH"
    r = admin.post("/api/products", json={"cCode": code, "cDescFR": "Zqx", "cUOM": "UN", "lSellable": True})
    assert r.status_code == 201, r.get_json()
    _customer(admin, "ZY-ON", cTaxGroup="ON")
    _customer(admin, "ZY-QC", cTaxGroup="QC")
    lines = [{"cProduct": code, "dQty": "2", "dPrice": "50"}, {"cLineType": "note", "cDescription": "Kept"}]
    quote = _quote(admin, "ZY-QC", lines=lines)
    product = admin.get(f"/api/products/{code}").get_json()
    assert admin.put(f"/api/products/{code}", json={**product, "lActive": False}).status_code == 200
    _merge(admin, "ZY-ON", "ZY-QC")
    now = _get_quote(admin, quote)
    assert (now["cCustomer"], now["revision"]["cTaxGroup"]) == ("ZY-ON", "ON")
    assert [ln["cDescription"] for ln in now["revision"]["lines"]] == [
        ln["cDescription"] for ln in quote["revision"]["lines"]
    ]
    assert [(t["cTaxCode"], t["dTax"]) for t in now["revision"]["taxes"]] == [("TVH-ON", "13.00")]


def test_merge_two_customers_with_the_same_address_code_leaves_a_master_that_can_be_saved(admin):
    _customer(admin, "ZT-A")
    for code in ("ZT-B", "ZT-C"):
        _customer(admin, code, addresses=[{"cCode": "SHIP", "cAddress1": f"1 rue {code}"}])
    _merge(admin, "ZT-A", "ZT-B", "ZT-C")
    master = admin.get("/api/customers/ZT-A").get_json()
    assert [(a["cCode"], a["cAddress1"]) for a in master["addresses"]] == [("SHIP", "1 rue ZT-B")]
    assert admin.put("/api/customers/ZT-A", json=master).status_code == 200


# ------------------------------------------------------------------ review list, dismiss, scan
def test_scan_dismiss_and_merge_close_the_pairs(admin):
    _customer(admin, "ZS-1", cName="Zqxscan Plomberie Tremblay", cPhone="(819) 555-2200")
    _customer(admin, "ZS-2", cName="Zqxscan Plomberie Tremblay inc.")
    _customer(admin, "ZS-3", cName="Zqxscan Other", cPhone="1-819-555-2200")
    r = admin.post(f"{V1}/crm/duplicates/scan")
    assert r.status_code == 200 and r.get_json()["flagged"] >= 2
    items = admin.get(f"{V1}/crm/duplicates?size=200").get_json()["items"]
    mine = {
        frozenset((p["a"]["cCode"], p["b"]["cCode"])): p
        for p in items
        if p["a"]["cCode"].startswith("ZS-") or p["b"]["cCode"].startswith("ZS-")
    }
    assert set(mine) == {frozenset({"ZS-1", "ZS-2"}), frozenset({"ZS-1", "ZS-3"})}
    assert mine[frozenset({"ZS-1", "ZS-3"})]["reasons"] == ["phone"]
    dismissed = mine[frozenset({"ZS-1", "ZS-3"})]["id"]
    assert admin.post(f"{V1}/crm/duplicates/{dismissed}/dismiss").get_json()["cStatus"] == "dismissed"
    assert admin.post(f"{V1}/crm/duplicates/scan").get_json()["flagged"] == 0  # a dismissed pair stays dismissed
    listed = admin.get(f"{V1}/crm/duplicates?status=dismissed").get_json()["items"]
    assert [p["id"] for p in listed] == [dismissed] and listed[0]["cDecidedBy"] == "admin"
    pair = mine[frozenset({"ZS-1", "ZS-2"})]["id"]
    body = {"master": "ZS-1", "others": ["ZS-2"], "versions": {"ZS-1": 0, "ZS-2": 0}}
    assert admin.post(f"{V1}/customers/merge", json=body).status_code == 200
    merged = admin.get(f"{V1}/crm/duplicates?status=merged").get_json()["items"]
    assert [p["id"] for p in merged] == [pair]
    r = admin.post(f"{V1}/crm/duplicates/{pair}/dismiss")
    assert (r.status_code, r.get_json()["error"]) == (409, "invalid_status")
    r = admin.get(f"{V1}/crm/duplicates?kind=supplier")
    assert (r.status_code, r.get_json()["error"]) == (422, "invalid_choice")
    assert admin.post(f"{V1}/crm/duplicates/999999999/dismiss").status_code == 404


# ------------------------------------------------------------------ roles and record scope
def test_permissions_and_record_scope(app, admin, client, login):
    viewer = login(["crm.import:view", "crm.duplicates:view"])
    assert viewer.get(f"{V1}/imports").status_code == 200
    r = upload(viewer, csv_body("P1;Zqxperm;;;"))
    assert (r.status_code, r.get_json()["error"]) == (403, "forbidden")
    assert viewer.post(f"{V1}/crm/duplicates/scan").status_code == 403
    _customer(admin, "ZP-A")
    _customer(admin, "ZP-B", cSalesperson="other")
    body = {"master": "ZP-A", "others": ["ZP-B"], "versions": {"ZP-A": 0, "ZP-B": 0}}
    assert viewer.post(f"{V1}/customers/merge", json=body).status_code == 403
    # a manager whose scope is own: a customer of another salesperson is 404, for the preview and the merge
    r = admin.post("/api/roles", json={"cCode": "ZQXMGR", "cDescFR": "Gestion", "cRecordScope": "own",
                                       "permissions": ["crm.duplicates:view", "crm.duplicates:merge",
                                                       "crm.import:view", "crm.import:create"]})  # fmt: skip
    assert r.status_code == 201, r.get_json()
    r = admin.post("/api/users", json={"username": "zqxmgr", "name": "M", "role": "ZQXMGR", "password": "Secret-123"})
    assert r.status_code == 201, r.get_json()
    mgr = app.test_client()
    assert mgr.post("/api/auth/login", json={"username": "zqxmgr", "password": "Secret-123"}).status_code == 200
    assert mgr.get(f"{V1}/customers/ZP-A/merge-preview?others=ZP-B").status_code == 404
    assert mgr.post(f"{V1}/customers/merge", json=body).status_code == 404
    assert admin.get("/api/customers/ZP-B").get_json()["cMergedInto"] == ""
    # an import row that would update a customer outside the scope is an error row
    assert admin.put("/api/customers/ZP-B", json={"cExternalId": "ZP-EXT"}).status_code == 200
    job = ready(mgr, csv_body("ZP-EXT;Zqxperm renamed;;;"))
    assert rows_of(job)[0]["cError"] == "not_found"


def test_an_import_never_names_a_customer_outside_the_record_scope(app, admin):
    """A possible duplicate outside the caller's record scope is flagged for review, but its code is not shown."""
    _customer(admin, "ZS-HIDDEN", cSalesperson="other", cEmail="ap@zqxscope.example")
    r = admin.post("/api/roles", json={"cCode": "ZQXOWN", "cDescFR": "Propre", "cRecordScope": "own",
                                       "permissions": ["crm.import:view", "crm.import:create"]})  # fmt: skip
    assert r.status_code == 201, r.get_json()
    r = admin.post("/api/users", json={"username": "zqxown", "name": "O", "role": "ZQXOWN", "password": "Secret-123"})
    assert r.status_code == 201, r.get_json()
    own = app.test_client()
    assert own.post("/api/auth/login", json={"username": "zqxown", "password": "Secret-123"}).status_code == 200
    job = ready(own, csv_body("ZS-1;Zqxscope Other Name;AP@zqxscope.example;;"))
    row = rows_of(job)[0]
    assert (row["cAction"], row["cCandidate"]) == ("flag", "")
    done = confirm(own, job["id"])
    row = rows_of(done)[0]
    assert (row["cAction"], row["cCandidate"]) == ("flag", "")
    assert "ZS-HIDDEN" not in str(own.get(f"{V1}/imports/{job['id']}").get_json())
    # the pair is still there for the manager's review
    pairs = admin.get(f"{V1}/crm/duplicates").get_json()["items"]
    assert any({p["a"]["cCode"], p["b"]["cCode"]} == {"ZS-HIDDEN", row["cRecord"]} for p in pairs)


def test_a_scan_tells_only_the_pairs_the_caller_may_see(admin, login):
    own, name = _scoped(login, "own")
    for code, who in (("ZS-1", "other"), ("ZS-2", "other"), ("ZS-3", name), ("ZS-4", name)):
        _customer(admin, code, cName=f"Zqxscan{who}", cEmail=f"{who}@zqxscan.example", cSalesperson=who)
    before = len(own.get(f"{V1}/crm/duplicates?status=all&size=200").get_json()["items"])
    out = own.post(f"{V1}/crm/duplicates/scan").get_json()
    seen = own.get(f"{V1}/crm/duplicates?status=all&size=200").get_json()["items"]
    assert (out["found"], out["flagged"]) == (len(seen), len(seen) - before)
    everyone = admin.post(f"{V1}/crm/duplicates/scan").get_json()
    assert everyone["found"] > out["found"] and everyone["flagged"] == 0  # the others were flagged, not told


CRM_DATA = ["crm.pipeline:view", "crm.duplicates:view", "crm.duplicates:edit", "crm.import:view", "crm.import:create"]
LEADS = "External ID;Title;Email;Phone\n"


def _scoped(login, scope):
    """A user of the CRM data screens with this record scope: (client, user name)."""
    from sqlalchemy import select, update

    from powererp.models import Role, User

    c = login(CRM_DATA)
    name = c.get("/api/auth/me").get_json()["username"]
    with database.session_scope() as s:
        role_id = s.scalar(select(User.role_id).where(User.username == name))
        s.execute(update(Role).where(Role.id == role_id).values(record_scope=scope))
    return c, name


def _lead(c, **body):
    r = c.post(f"{V1}/crm/leads", json={"cName": "Zqxlead", **body})
    assert r.status_code == 201, r.get_json()
    return r.get_json()["iNo"]


def _flag(c, name, email):
    """A lead imported with the e-mail of an existing one: (its number, the pairs flagged)."""
    done = confirm(c, ready(c, (LEADS + f"{name};{name};{email};\n").encode(), kind="leads")["id"])
    return int(rows_of(done)[0]["cRecord"])


def _pairs(c):
    r = c.get(f"{V1}/crm/duplicates?kind=lead&status=all&size=200")
    assert r.status_code == 200, r.get_json()
    out = r.get_json()
    assert out["total"] == len(out["items"])
    return {frozenset((p["a"]["iNo"], p["b"]["iNo"])): p["id"] for p in out["items"]}


def test_lead_pairs_follow_the_record_scope_own_and_team(admin, login):
    own, own_name = _scoped(login, "own")
    team, team_name = _scoped(login, "team")
    members = [{"cUser": team_name, "lActive": True}]
    r = admin.post(f"{V1}/crm/teams", json={"cCode": "ZQT", "cDescFR": "Zqx", "members": members})
    assert r.status_code == 201, r.get_json()
    theirs = _lead(admin, cEmail="a@zqxpair.example", cSalesperson="admin", cTeam="ZQT", cPhone="514 555 7777")
    nobody = _flag(admin, "Zqxpair", "a@zqxpair.example")  # one side visible to own, both to the team
    foreign = _lead(admin, cEmail="b@zqxpair.example", cSalesperson="admin")
    other = _flag(admin, "Zqxpair2", "b@zqxpair.example")
    mine = _lead(admin, cEmail="c@zqxpair.example", cSalesperson=own_name)
    twin = _flag(admin, "Zqxpair3", "c@zqxpair.example")

    pairs = _pairs(admin)
    hidden, foreign_pair = pairs[frozenset((theirs, nobody))], pairs[frozenset((foreign, other))]
    assert set(_pairs(own)) == {frozenset((mine, twin))}
    assert set(_pairs(team)) == {frozenset((theirs, nobody))}
    assert "a@zqxpair.example" not in str(own.get(f"{V1}/crm/duplicates?kind=lead").get_json())
    # the lead form agrees with the list
    assert own.get(f"{V1}/crm/leads/{nobody}/duplicates").get_json()["items"] == []
    for c, cand in ((own, hidden), (own, foreign_pair), (team, foreign_pair)):
        assert c.post(f"{V1}/crm/duplicates/{cand}/dismiss").status_code == 404
    assert team.post(f"{V1}/crm/duplicates/{hidden}/dismiss").status_code == 200
    assert own.post(f"{V1}/crm/duplicates/{pairs[frozenset((mine, twin))]}/dismiss").status_code == 200


def test_an_import_never_tells_a_lead_outside_the_record_scope(admin, login):
    team, team_name = _scoped(login, "team")
    own, _name = _scoped(login, "own")
    members = [{"cUser": team_name, "lActive": True}]
    assert admin.post(f"{V1}/crm/teams", json={"cCode": "ZQI", "cDescFR": "Zqx", "members": members}).status_code == 201
    body = {"cEmail": "x@zqxleak.example", "cExternalId": "ZQ-SECRET", "cSalesperson": "admin", "cTeam": "ZQI"}
    no = _lead(admin, **body)
    content = (LEADS + "zq-secret;Renamed;;\nZQ-NEW;New;X@zqxleak.example;\n").encode()
    job = ready(own, content, kind="leads")
    known, same = rows_of(job)
    assert (known["cAction"], known["cError"], known["cRecord"], known["cCandidate"]) == ("error", "not_found", "", "")
    assert (same["cAction"], same["cCandidate"]) == ("flag", "")
    known, same = rows_of(confirm(own, job["id"]))
    assert (known["cError"], known["cRecord"], same["cAction"], same["cCandidate"]) == ("not_found", "", "flag", "")
    assert admin.get(f"{V1}/crm/leads/{no}").get_json()["cName"] == "Zqxlead"
    # a member of its team sees both
    job = ready(team, (LEADS + "zq-secret;Renamed;;\nZQ-NEW2;New;X@zqxleak.example;\n").encode(), kind="leads")
    known, same = rows_of(job)
    assert (known["cAction"], known["cRecord"], same["cAction"], same["cCandidate"]) == (
        "update",
        str(no),
        "flag",
        str(no),
    )


def test_a_lead_text_too_long_is_an_error_of_the_preview(admin):
    head = "External ID;Title;Notes\n"
    _lead(admin, cExternalId="ZL-OLD")
    rows = (
        "ZL-1;" + "x" * 201 + ";",
        "ZL-2;Zqxlong;" + "x" * 10_001,
        "ZL-OLD;" + "x" * 201 + ";",
        "ZL-3;" + "x" * 200 + ";ok",
    )
    job = ready(admin, (head + "\n".join(rows) + "\n").encode(), kind="leads")
    assert [(r["cAction"], r["cError"], r["cField"]) for r in rows_of(job)] == [
        ("error", "out_of_range", "cName"),
        ("error", "out_of_range", "cNotes"),
        ("error", "out_of_range", "cName"),
        ("create", "", ""),
    ]
    assert confirm(admin, job["id"])["counts"]["create"] == 1


def test_an_import_never_tells_a_customer_code_outside_the_record_scope(admin, login):
    own, _name = _scoped(login, "own")
    _customer(admin, "ZC-HID", cSalesperson="other", cExternalId="ZC-EXT")
    content = b"Code;ID externe;Nom\nzc-hid;ZC-OTHER;Zqx one\nzc-hid;;Zqx two\n"
    rows = rows_of(ready(own, content))
    assert [(r["cError"], r["cRecord"], r["cCandidate"]) for r in rows] == [("not_found", "", "")] * 2
    rows = rows_of(ready(own, b"Customer;Name\nzc-hid;Zqx\n", kind="contacts"))
    assert [(r["cError"], r["cRecord"], r["cCandidate"]) for r in rows] == [("not_found", "", "")]
    rows = rows_of(ready(admin, content))  # the scope `all` is told, as before
    assert [(r["cError"], r["cCandidate"]) for r in rows] == [("duplicate", "ZC-HID"), ("", "")]


def test_an_imported_lead_given_to_a_colleague_by_the_rules_is_imported(admin, login):
    """The assignment gives the new lead to someone outside the importer's record scope: the row is still written."""
    own, _name = _scoped(login, "own")
    members = [{"cUser": "admin", "lActive": True}]
    team = {"cCode": "ZQR", "cDescFR": "Zqx", "lAssignEnabled": True, "members": members}
    assert admin.post(f"{V1}/crm/teams", json=team).status_code == 201
    r = admin.put(f"{V1}/crm/settings/assignment", json={"lEnabled": True, "cDefaultTeam": "ZQR"})
    assert r.status_code == 200, r.get_json()
    done = confirm(own, ready(own, (LEADS + "ZQ-R1;Zqxrule;;\n").encode(), kind="leads")["id"])
    assert done["counts"]["create"] == 1, rows_of(done)
    assert admin.get(f"{V1}/crm/leads/{rows_of(done)[0]['cRecord']}").get_json()["cSalesperson"] == "admin"


@pytest.mark.parametrize("scope", ["own", "team"])
def test_a_scoped_user_sees_and_confirms_only_its_own_imports(admin, login, scope):
    rep, _name = _scoped(login, scope)
    theirs = ready(admin, csv_body("IO-1;Zqxown Admin;secret@zqxown.example;;"))["id"]
    mine = ready(rep, csv_body("IO-2;Zqxown Rep;;;"))["id"]
    listed = [j["id"] for j in rep.get(f"{V1}/imports").get_json()["items"]]
    assert mine in listed and theirs not in listed
    assert rep.get(f"{V1}/imports/{theirs}").status_code == 404
    assert rep.post(f"{V1}/imports/{theirs}/preview", json={"mapping": {"Nom": "cName"}}).status_code == 404
    assert rep.post(f"{V1}/imports/{theirs}/confirm").status_code == 404
    assert admin.get(f"{V1}/imports/{theirs}").get_json()["cStatus"] == "ready"
    assert rep.get(f"{V1}/imports/{mine}").status_code == 200
    assert confirm(rep, mine)["cStatus"] == "done"
    assert {mine, theirs} <= {j["id"] for j in admin.get(f"{V1}/imports").get_json()["items"]}  # `all`: every import


def test_control_characters_of_a_file_are_removed(admin):
    content = b'Nom\x00;Courriel;Notes\nZqx\x00nul \x07Inc.;a@zqxnul.example;"line 1\nline 2"\n'
    job = ready(admin, content, name="cli\x00ents.csv")
    assert job["columns"] == ["Nom", "Courriel", "Notes"] and job["cFileName"] == "clients.csv"
    assert rows_of(job)[0]["data"] == {
        "Nom": "Zqxnul Inc.",
        "Courriel": "a@zqxnul.example",
        "Notes": "line 1\nline 2",
    }
    code = rows_of(confirm(admin, job["id"]))[0]["cRecord"]
    assert admin.get(f"/api/customers/{code}").get_json()["cNotes"] == "line 1\nline 2"


def test_lead_pairs_follow_the_callers_branches(tenants, admin, sub_user):
    """A user limited to branch X never sees, names or dismisses a lead of branch Y (as the CRM's lead list)."""
    from sqlalchemy import text as sql

    head = "External ID;Title;Email\n"
    done = confirm(
        admin, ready(admin, (head + "L-BY;Zqxbranch Y;buyer@zqxbranch.example\n").encode(), kind="leads")["id"]
    )
    hidden = int(rows_of(done)[0]["cRecord"])
    with database.unit_of_work():
        database.current().execute(
            sql("UPDATE crm_leads SET branch_id = :b WHERE company_id = :c AND no = :n"),
            {"b": tenants.branch_y, "c": tenants.a.company_id, "n": hidden},
        )
    assert sub_user.get(f"{V1}/crm/leads/{hidden}").status_code == 404  # the CRM's own rule
    # the same e-mail from branch X: created and flagged, but the other branch's number is not shown
    job = ready(sub_user, (head + "L-BX;Zqxbranch X;BUYER@zqxbranch.example\n").encode(), kind="leads")
    assert (rows_of(job)[0]["cAction"], rows_of(job)[0]["cCandidate"]) == ("flag", "")
    done = confirm(sub_user, job["id"])
    row = rows_of(done)[0]
    assert (row["cAction"], row["cCandidate"]) == ("flag", "")
    mine = int(row["cRecord"])
    # the review list: the administrator sees the pair, the branch-X user does not and cannot dismiss it
    pairs = admin.get(f"{V1}/crm/duplicates?kind=lead").get_json()["items"]
    pair = next(p for p in pairs if {p["a"]["iNo"], p["b"]["iNo"]} == {hidden, mine})
    listed = sub_user.get(f"{V1}/crm/duplicates?kind=lead&status=all").get_json()
    assert all(hidden not in (p["a"]["iNo"], p["b"]["iNo"]) for p in listed["items"])
    assert "Zqxbranch Y" not in str(listed)
    assert sub_user.post(f"{V1}/crm/duplicates/{pair['id']}/dismiss").status_code == 404
    assert pair["id"] in [p["id"] for p in admin.get(f"{V1}/crm/duplicates?kind=lead").get_json()["items"]]  # open
    # the lead form's list: the branch-X user sees no duplicate of their lead (the other is in branch Y)
    assert sub_user.get(f"{V1}/crm/leads/{mine}/duplicates").get_json()["items"] == []
    assert [d["iNo"] for d in admin.get(f"{V1}/crm/leads/{mine}/duplicates").get_json()["items"]] == [hidden]
    # the other branch's external id: an error row, its number is not shown
    job = ready(sub_user, (head + "L-BY;Zqxbranch Y renamed;\n").encode(), kind="leads")
    assert (rows_of(job)[0]["cError"], rows_of(job)[0]["cRecord"]) == ("not_found", "")
    # the administrator (every branch) dismisses it
    assert admin.post(f"{V1}/crm/duplicates/{pair['id']}/dismiss").status_code == 200


# ------------------------------------------------------------------ the plan: Free limit, upgrade
def _company_id():
    with database.unit_of_work():
        return tenant.current().company_id


def test_an_import_over_the_free_contacts_limit_is_refused_before_writing(admin, clock, plan_tier):
    clock.set("2026-12-10T15:00:00+00:00")
    cid = _company_id()
    plan_tier.publish("TEAM")
    plan_tier(cid, "FREE", features={"crm.advanced": 1})
    used = admin.get("/api/account/usage").get_json()["limits"]["contacts"]["used"]
    fit = 100 - used
    assert fit > 2
    rows = [f"FL-{i};Zqxfree {i};;;" for i in range(fit + 2)]
    before = count_customers(admin)
    job = ready(admin, csv_body(*rows))
    r = admin.post(f"{V1}/imports/{job['id']}/confirm")
    assert r.status_code == 409
    err = r.get_json()
    assert (err["error"], err["field"]) == ("limit_reached", "contacts")
    assert (err["detail"]["limit"], err["detail"]["used"], err["detail"]["adding"], err["detail"]["fit"]) == (
        100,
        used,
        fit + 2,
        fit,
    )
    assert count_customers(admin) == before  # nothing written
    assert admin.get(f"{V1}/imports/{job['id']}").get_json()["cStatus"] == "ready"
    # the rows that fit go through
    job = ready(admin, csv_body(*rows[:fit]))
    counts = confirm(admin, job["id"])["counts"]
    assert counts["create"] + counts["flag"] == fit  # "Zqxfree 1", "Zqxfree 2"... look alike: flagged
    assert admin.get("/api/account/usage").get_json()["limits"]["contacts"]["used"] == 100


def test_free_without_crm_advanced_is_asked_to_upgrade(admin, clock, plan_tier):
    clock.set("2026-12-10T15:00:00+00:00")
    plan_tier.publish("TEAM")
    plan_tier(_company_id(), "FREE")
    r = upload(admin, csv_body("U1;Zqxup;;;"))
    assert (r.status_code, r.get_json()["error"], r.get_json()["field"]) == (403, "upgrade_required", "crm.advanced")
    r = admin.get(f"{V1}/crm/duplicates")
    assert (r.status_code, r.get_json()["error"]) == (403, "upgrade_required")
    assert admin.get("/api/customers?size=1").status_code == 200  # crm.basic / contacts stay


# ------------------------------------------------------------------ tenants
def test_tenant_b_never_sees_or_touches_a(app, tenants, admin_b):
    a = app.test_client()
    assert a.post("/api/auth/login", json={"username": "admin", "password": ADMIN_PASSWORD}).status_code == 200
    # B imports a customer with external id SHARED-1 and flags a duplicate
    job_b = ready(admin_b, b"Code;ID externe;Nom;Courriel\nZQXB-ONLY1;SHARED-1;Zqxtenant Shared;s@zqxtenant.example\n")
    confirm(admin_b, job_b["id"])
    confirm(admin_b, ready(admin_b, csv_body("B-2;Zqxtenant Shared inc.;;;"))["id"])
    b_pairs = admin_b.get(f"{V1}/crm/duplicates").get_json()["items"]
    assert len(b_pairs) == 1
    # A: B's job and pair are 404 / not listed; the same external id in A creates A's own customer
    assert a.get(f"{V1}/imports/{job_b['id']}").status_code == 404
    assert a.post(f"{V1}/imports/{job_b['id']}/confirm").status_code == 404
    assert job_b["id"] not in [j["id"] for j in a.get(f"{V1}/imports").get_json()["items"]]
    assert a.post(f"{V1}/crm/duplicates/{b_pairs[0]['id']}/dismiss").status_code == 404
    assert all("Zqxtenant" not in str(p) for p in a.get(f"{V1}/crm/duplicates?status=all").get_json()["items"])
    job_a = ready(a, csv_body("SHARED-1;Zqxtenant A side;;;"))
    assert job_a["counts"]["create"] == 1  # not B's customer, not flagged against B's
    assert a.get(f"{V1}/customers/ZQXB-ONLY1/merge-preview?others=HOTEL-LAURIER").status_code == 404
    assert a.get(f"{V1}/customers/HOTEL-LAURIER/merge-preview?others=ZQXB-ONLY1").status_code == 404
    body = {"master": "HOTEL-LAURIER", "others": ["ZQXB-ONLY1"], "versions": {"HOTEL-LAURIER": 0, "ZQXB-ONLY1": 0}}
    assert a.post(f"{V1}/customers/merge", json=body).status_code == 404
    assert admin_b.get("/api/customers/ZQXB-ONLY1").get_json()["cMergedInto"] == ""
    assert admin_b.get(f"{V1}/crm/duplicates").get_json()["items"][0]["cStatus"] == "open"


@pytest.mark.parametrize("kind", ["customers", "contacts", "leads"])
def test_the_fields_of_each_kind_are_listed(admin, kind):
    head = {"customers": "Name\n", "contacts": "Customer;Name\n", "leads": "Name\n"}[kind]
    r = upload(admin, (head + ("x;y\n" if kind == "contacts" else "y\n")).encode(), kind=kind)
    assert r.status_code == 201, r.get_json()
    fields = r.get_json()["fields"]
    assert {"cField": "cName", "lRequired": True} in fields
