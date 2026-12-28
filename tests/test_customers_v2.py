"""Customers v2 (docs/decisions/0041 section 2.2 and 12.2, task C4): status, currency, external id, duplicate
detection by normalized e-mail / name, contacts with a stable uid and billing / purchasing roles, iVersion, the
automatic customer code, and the record scope own / team / all of the roles with its presets."""

import pytest

V1 = "/api/v1"
BASE = {"cName": "Boulangerie Ste-Thérèse Ltée", "cTaxGroup": "QC"}


def _new(c, code, **over):
    r = c.post("/api/customers", json={**BASE, "cCode": code, **over})
    assert r.status_code == 201, r.get_json()
    return r.get_json()


def _user_of_role(app, admin, code, name, **role):
    """A user of a new role made through the API (POST /api/roles), logged in."""
    r = admin.post("/api/roles", json={"cCode": code, **role})
    assert r.status_code == 201, r.get_json()
    r = admin.post("/api/users", json={"username": name, "name": name, "role": code, "password": "Secret-123"})
    assert r.status_code == 201, r.get_json()
    c = app.test_client()
    assert c.post("/api/auth/login", json={"username": name, "password": "Secret-123"}).status_code == 200
    return c


# ------------------------------------------------------------------ fields of v2
def test_new_customer_defaults_and_normalized_fields(client):
    row = _new(client, "bst-1", cEmail=" AP@Boulangerie.Example ")
    assert row["cStatus"] == "active" and row["lActive"] is True
    assert row["cCurrency"] == "CAD"  # the company's
    assert row["cEmailNorm"] == "ap@boulangerie.example"
    assert row["cNameNorm"] == "boulangerie ste therese"  # accents, punctuation and "Ltée" gone
    assert row["iVersion"] == 0 and row["cMergedInto"] == ""
    demo = client.get("/api/customers/HOTEL-LAURIER").get_json()
    assert demo["cStatus"] == "active" and demo["cCurrency"] == "CAD" and demo["iVersion"] == 0


def test_status_and_active_follow_each_other(client):
    _new(client, "st-1")
    r = client.put("/api/customers/ST-1", json={"lActive": False}).get_json()  # an older client: lActive only
    assert (r["cStatus"], r["lActive"]) == ("archived", False)
    r = client.put("/api/customers/ST-1", json={"cStatus": "on_hold"}).get_json()
    assert (r["cStatus"], r["lActive"]) == ("on_hold", True)
    r = client.put("/api/customers/ST-1", json={"cStatus": "prospect", "lActive": True}).get_json()
    assert (r["cStatus"], r["lActive"]) == ("prospect", True)
    r = client.put("/api/customers/ST-1", json={**r, "lActive": False}).get_json()  # the screen sends everything
    assert (r["cStatus"], r["lActive"]) == ("archived", False)
    assert "ST-1" not in {x["code"] for x in client.get("/api/lookups/customers").get_json()}
    r = client.put("/api/customers/ST-1", json={"cStatus": "nope"})
    assert (r.status_code, r.get_json()["error"], r.get_json()["field"]) == (422, "invalid_choice", "cStatus")


def test_rules_of_the_new_fields(client):
    def err(**over):
        r = client.post("/api/customers", json={**BASE, "cCode": "rule-1", **over})
        return r.status_code, r.get_json()["error"], r.get_json().get("field")

    assert err(cCurrency="dollars") == (422, "invalid_value", "cCurrency")
    assert err(dCreditLimit="-1") == (422, "negative", "dCreditLimit")
    assert err(lCreditHold=True) == (422, "required", "cCreditHoldReason")
    two = [{"cName": "A", "lPrimary": True}, {"cName": "B", "lPrimary": True}]
    assert err(contacts=two) == (422, "one_primary", "contacts")
    row = _new(client, "rule-1", cCurrency="usd", cExternalId=" CRM-77 ", lCreditHold=True, cCreditHoldReason="late")
    assert (row["cCurrency"], row["cExternalId"], row["lCreditHold"]) == ("USD", "CRM-77", True)
    r = client.post("/api/customers", json={**BASE, "cCode": "rule-2", "cExternalId": "crm-77"})
    assert (r.status_code, r.get_json()["error"], r.get_json()["field"]) == (409, "duplicate", "cExternalId")
    assert client.put("/api/customers/RULE-1", json={"cExternalId": "crm-77"}).status_code == 200  # its own


def test_currency_cannot_change_with_an_open_document(client):
    inv = client.get("/api/sales-invoices").get_json()["items"][0]
    customer = inv["cCustomer"]
    r = client.put(f"/api/customers/{customer}", json={"cCurrency": "USD"})
    assert (r.status_code, r.get_json()["error"], r.get_json()["detail"]) == (409, "currency_in_use", "CAD")
    _new(client, "cur-1")
    assert client.put("/api/customers/CUR-1", json={"cCurrency": "EUR"}).get_json()["cCurrency"] == "EUR"


def test_iversion_stale_check(client):
    row = _new(client, "ver-1")
    r = client.put("/api/customers/VER-1", json={**row, "cNotes": "first"})
    assert r.status_code == 200 and r.get_json()["iVersion"] == 1
    r = client.put("/api/customers/VER-1", json={**row, "cNotes": "second"})  # still iVersion 0: stale
    assert (r.status_code, r.get_json()["error"], r.get_json()["detail"]) == (409, "stale_version", "1")
    assert client.get("/api/customers/VER-1").get_json()["cNotes"] == "first"
    assert client.put("/api/customers/VER-1", json={"cNotes": "no version sent"}).get_json()["iVersion"] == 2
    assert client.put("/api/customers/VER-1", json={"iVersion": "x"}).get_json()["error"] == "invalid_value"


# ------------------------------------------------------------------ duplicate detection
def test_duplicates_by_normalized_email(client):
    _new(client, "dup-1", cName="Resto Un", cEmail="AP@Resto.Example")
    _new(client, "dup-2", cName="Café Deux", contacts=[{"cName": "Paie", "cEmail": "Paie@Deux.example"}])
    hits = client.get(f"{V1}/customers/duplicates?email=%20ap@resto.example%20").get_json()
    assert [(h["cCode"], h["lEmail"], h["lName"]) for h in hits] == [("DUP-1", True, False)]
    hits = client.get(f"{V1}/customers/duplicates?email=paie@deux.example").get_json()
    assert [h["cCode"] for h in hits] == ["DUP-2"]  # the e-mail of a contact
    assert client.get(f"{V1}/customers/duplicates?email=ap@resto.example&exclude=dup-1").get_json() == []
    assert client.get(f"{V1}/customers/duplicates?email=nobody@nowhere.example").get_json() == []


def test_duplicates_by_normalized_name(client):
    _new(client, "dup-3")  # Boulangerie Ste-Thérèse Ltée
    _new(client, "dup-4", cName="Quincaillerie du Nord")
    hits = client.get(f"{V1}/customers/duplicates?name=BOULANGERIE STE THERESE INC.").get_json()
    assert [(h["cCode"], h["lName"], h["lEmail"]) for h in hits] == [("DUP-3", True, False)]
    assert float(hits[0]["dScore"]) >= 0.6
    hits = client.get(f"{V1}/customers/duplicates?name=Boulangerie Sainte-Therese").get_json()
    assert "DUP-3" in {h["cCode"] for h in hits}
    assert client.get(f"{V1}/customers/duplicates?name=Garage Tremblay").get_json() == []
    r = client.get(f"{V1}/customers/duplicates")
    assert (r.status_code, r.get_json()["error"]) == (422, "required")


# ------------------------------------------------------------------ contacts
def test_contacts_keep_their_uid_and_roles(client):
    row = _new(
        client,
        "con-1",
        contacts=[
            {"cName": "Paie", "cEmail": "ap@con.example", "lBilling": True, "lPrimary": True},
            {"cName": "Achats", "cEmail": "buy@con.example", "lPurchasing": True, "cMobile": "514 555-0101"},
        ],
    )
    pay, buy = row["contacts"]
    assert len({pay["cUid"], buy["cUid"]}) == 2 and all(len(c["cUid"]) == 36 for c in row["contacts"])
    assert (pay["lBilling"], pay["lInvoices"], pay["lPrimary"], buy["lPurchasing"]) == (True, True, True, True)
    assert buy["cMobile"] == "514 555-0101"
    # sent back reordered and renamed: same uids; a contact sent without its uid keeps it by its e-mail
    again = client.put(
        "/api/customers/CON-1",
        json={
            "contacts": [
                {**buy, "cName": "Achats et réception"},
                {"cName": "Paie", "cEmail": "AP@con.example", "lBilling": True},
                {"cName": "Nouveau", "cUid": buy["cUid"]},  # a uid already used in this list: a new contact
            ]
        },
    ).get_json()["contacts"]
    assert [c["cUid"] for c in again[:2]] == [buy["cUid"], pay["cUid"]]
    assert again[0]["cName"] == "Achats et réception"
    assert again[2]["cUid"] not in (buy["cUid"], pay["cUid"])
    # a uid of another customer is never taken
    other = _new(client, "con-2", contacts=[{"cName": "X", "cUid": buy["cUid"]}])["contacts"][0]
    assert other["cUid"] != buy["cUid"]
    # removed contacts go; the alias lInvoices still sets lBilling (one release)
    left = client.put(
        "/api/customers/CON-1", json={"contacts": [{"cName": "Paie", "cEmail": "ap@con.example", "lInvoices": True}]}
    )
    left = left.get_json()["contacts"]
    assert [(c["cUid"], c["lBilling"]) for c in left] == [(pay["cUid"], True)]
    assert client.get("/api/customers/CON-1").get_json()["contacts"][0]["cUid"] == pay["cUid"]


def test_contact_roles_rules(client):
    r = client.post("/api/customers", json={**BASE, "cCode": "con-3", "contacts": [{"cName": "X", "lBilling": True}]})
    assert (r.status_code, r.get_json()["error"], r.get_json()["field"]) == (422, "required", "contacts")


# ------------------------------------------------------------------ automatic code
def test_automatic_customer_code(client, admin):
    assert client.get(f"{V1}/customers/next-code").get_json() == {"cCode": "C-00001"}
    _new(client, "C-00002")  # typed by hand in the series: skipped
    first = client.post("/api/customers", json={**BASE, "cCode": ""}).get_json()["cCode"]
    second = client.post("/api/customers", json=BASE).get_json()["cCode"]
    assert (first, second) == ("C-00001", "C-00003")
    preview = client.get(f"{V1}/customers/next-code").get_json()["cCode"]
    assert preview == "C-00004"
    assert client.post("/api/customers", json={**BASE, "cCode": preview}).get_json()["cCode"] == "C-00004"
    assert _new(client, "typed-1")["cCode"] == "TYPED-1"  # a typed code is kept
    company = admin.get("/api/company").get_json()
    assert (company["cCustomerPrefix"], company["iCustomerDigits"]) == ("C-", 5)
    r = admin.put("/api/admin/company", json={**company, "cCustomerPrefix": "cl", "iCustomerDigits": 3})
    assert r.status_code == 200, r.get_json()
    assert client.get(f"{V1}/customers/next-code").get_json() == {"cCode": "CL005"}
    company = admin.get("/api/company").get_json()  # the save above changed its version
    r = admin.put("/api/admin/company", json={**company, "iCustomerDigits": 11})
    assert (r.status_code, r.get_json()["field"]) == (422, "iCustomerDigits")


# ------------------------------------------------------------------ roles: record scope and presets
def test_role_presets_and_record_scope_of_roles(admin):
    presets = {p["cPreset"]: p for p in admin.get(f"{V1}/roles/presets").get_json()}
    assert set(presets) == {"rep", "manager", "finance", "marketing", "owner"}
    assert [presets[k]["cRecordScope"] for k in ("rep", "manager", "finance", "marketing", "owner")] == [
        "own",
        "team",
        "all",
        "all",
        "all",
    ]
    assert "sales.customers:delete" not in presets["rep"]["permissions"]
    assert "sales.invoices:post" in presets["finance"]["permissions"]
    # the manager runs the CRM data of its team (wave 6): import, duplicates and merge, shared views, owner report
    for perm in (
        "crm.import:view",
        "crm.import:create",
        "crm.duplicates:view",
        "crm.duplicates:edit",
        "crm.duplicates:merge",
        "crm.pipeline:view",
        "crm.pipeline:edit_shared_views",
        "crm.report:view",
    ):
        assert perm in presets["manager"]["permissions"], perm
    assert "crm.pipeline:delete" not in presets["manager"]["permissions"]
    assert not any(p.startswith(("crm.import", "crm.duplicates")) for p in presets["rep"]["permissions"])
    roles = {r["cCode"]: r for r in admin.get("/api/roles").get_json()["items"]}
    assert roles["ADMIN"]["cRecordScope"] == "all" and roles["USER"]["cRecordScope"] == "all"  # migrated: all
    new = admin.post("/api/roles", json={"cCode": "PLAIN", "cDescFR": "Simple"}).get_json()
    assert new["cRecordScope"] == "own"  # a new role
    rep = admin.post("/api/roles", json={"cCode": "REP", "cPreset": "rep"}).get_json()
    assert (rep["cDescEN"], rep["cRecordScope"]) == ("Sales representative", "own")
    assert set(rep["permissions"]) == set(presets["rep"]["permissions"])
    assert admin.put("/api/roles/REP", json={"cRecordScope": "team"}).get_json()["cRecordScope"] == "team"
    assert admin.get("/api/roles/REP/history").get_json()[0]["details"]["cRecordScope"] == ["own", "team"]
    r = admin.put("/api/roles/REP", json={"cRecordScope": "mine"})
    assert (r.status_code, r.get_json()["error"], r.get_json()["field"]) == (422, "invalid_choice", "cRecordScope")
    r = admin.post("/api/roles", json={"cCode": "X1", "cPreset": "nope"})
    assert (r.status_code, r.get_json()["field"]) == (422, "cPreset")


def test_record_scope_own_against_all(app, admin, client):
    rep = _user_of_role(app, admin, "REP", "rita", cPreset="rep")
    boss = _user_of_role(app, admin, "FIN", "fred", cPreset="finance")  # finance: scope all
    _new(client, "mine-1", cSalesperson="Rita", cName="Rita Foods", cEmail="ap@ritafoods.example")
    _new(client, "theirs-1", cSalesperson="other", cName="Other Foods", cEmail="ap@otherfoods.example")
    _new(client, "nobody-1", cName="Nobody Foods")
    seen = {r["cCode"] for r in rep.get("/api/customers?size=500").get_json()["items"]}
    assert {"MINE-1", "NOBODY-1", "HOTEL-LAURIER"} <= seen and "THEIRS-1" not in seen  # own + unassigned
    all_seen = {r["cCode"] for r in boss.get("/api/customers?size=500").get_json()["items"]}
    assert {"MINE-1", "THEIRS-1", "NOBODY-1"} <= all_seen
    # one record outside the scope: 404 (not 403), for a read and a change
    assert rep.get("/api/customers/THEIRS-1").status_code == 404
    assert rep.put("/api/customers/THEIRS-1", json={"cNotes": "x"}).status_code == 404
    assert rep.get("/api/customers/MINE-1").status_code == 200
    assert boss.get("/api/customers/THEIRS-1").status_code == 200
    # the lookup and the duplicates go through the same scope
    assert "THEIRS-1" not in {x["code"] for x in rep.get("/api/lookups/customers").get_json()}
    assert rep.get(f"{V1}/customers/duplicates?email=ap@otherfoods.example").get_json() == []
    assert [h["cCode"] for h in boss.get(f"{V1}/customers/duplicates?email=ap@otherfoods.example").get_json()] == [
        "THEIRS-1"
    ]
    # the administrator and the API key see everything; widening the role widens what its users see
    assert admin.get("/api/customers/THEIRS-1").status_code == 200
    assert client.get("/api/customers/THEIRS-1").status_code == 200
    assert admin.put("/api/roles/REP", json={"cRecordScope": "all"}).status_code == 200
    assert rep.get("/api/customers/THEIRS-1").status_code == 200


@pytest.mark.parametrize("scope", ["own", "team"])
def test_team_scope_without_teams_is_own(app, admin, client, scope):
    """Until the CRM teams exist, a user belongs to no team: team = own + unassigned."""
    user = _user_of_role(app, admin, "SC-" + scope.upper(), "sam" + scope, cPreset="rep", cRecordScope=scope)
    _new(client, "team-1", cSalesperson="other", cTeam="EST")
    assert user.get("/api/customers/TEAM-1").status_code == 404
