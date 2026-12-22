"""Administration > Personal data (Quebec Law 25, item 9): find a person, the file and its export, anonymize a user,
a former user and a contact, the retention rule, the policy, and the administrator only."""

import io
import json
import uuid

import pytest

URL = "/api/privacy"


def _user(admin, **extra):
    name = "p" + uuid.uuid4().hex[:8]
    body = {"username": name, "name": f"Jo {name}", "email": f"{name}@mail.example", "password": "Secret-123", **extra}
    r = admin.post("/api/users", json=body)
    assert r.status_code == 201, r.get_json()
    return r.get_json()


def _deactivate(admin, u):
    r = admin.put(f"/api/users/{u['id']}", json={**u, "active": False})
    assert r.status_code == 200, r.get_json()


def _find(admin, q, kind=None):
    items = admin.get(f"{URL}/search?q={q}").get_json()["items"]
    return [p for p in items if kind is None or p["kind"] == kind]


def test_find_a_user_open_the_file_and_export(app, admin):
    u = _user(admin)
    c = app.test_client()
    assert c.post("/api/auth/login", json={"username": u["username"], "password": "Secret-123"}).status_code == 200
    c.post("/api/auth/logout")
    assert _find(admin, "x") == []  # 2 characters at least
    [p] = _find(admin, u["username"], "user")
    assert (p["ref"], p["email"], p["active"]) == (str(u["id"]), u["email"], True)
    f = admin.get(f"{URL}/user/{u['id']}").get_json()
    assert f["identity"]["email"] == u["email"] and f["identity"]["username"] == u["username"]
    assert f["events"] >= 3 and {"login_ok", "logout"} <= {e["event"] for e in f["recentEvents"]}
    assert (f["canAnonymize"], f["refusal"]) == (False, "user_active")
    j = admin.get(f"{URL}/user/{u['id']}/export")
    assert j.status_code == 200 and "attachment" in j.headers["Content-Disposition"]
    data = json.loads(j.data)
    assert data["person"]["name"] == u["name"] and len(data["auditLog"]) == f["events"]
    x = admin.get(f"{URL}/user/{u['id']}/export?format=xlsx&lang=fr")
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(x.data))
    assert wb.sheetnames == ["Personne", "Documents", "Journal d'audit"]
    assert admin.get(f"{URL}/user/999999").status_code == 404
    assert admin.get(f"{URL}/nobody/1").status_code == 404


def test_anonymize_a_user_everywhere(app, admin):
    u = _user(admin)
    # the user signs a document: a nonconformance created with their session
    c = app.test_client()
    c.post("/api/auth/login", json={"username": u["username"], "password": "Secret-123"})
    r = admin.post(f"{URL}/user/{u['id']}/anonymize")
    assert (r.status_code, r.get_json()["error"]) == (409, "user_active")
    me = admin.get("/api/auth/me").get_json()
    assert admin.post(f"{URL}/user/{me['id']}/anonymize").get_json()["error"] in (
        "cannot_anonymize_self",
        "user_active",
    )
    _deactivate(admin, u)
    assert admin.get(f"{URL}/user/{u['id']}").get_json()["canAnonymize"] is True
    r = admin.post(f"{URL}/user/{u['id']}/anonymize")
    assert r.status_code == 200, r.get_json()
    new = f"anon-{u['id']}"
    assert r.get_json()["name"] == new and r.get_json()["changed"] > 0
    row = admin.get(f"/api/users/{u['id']}").get_json()
    assert (row["username"], row["name"], row["email"], row["active"]) == (new, "Anonymized", "", False)
    # nothing names the person any more: not the audit log, not what it kept of the changes
    log = admin.get("/api/audit?size=500").get_json()["items"]
    text = json.dumps(log)
    assert u["username"] not in text and u["email"] not in text and u["name"] not in text
    assert all(e["ip"] == "" for e in log if e["username"] == new)
    assert _find(admin, u["username"]) == []
    # the anonymization is kept, without the name
    [done] = [e for e in log if e["event"] == "anonymize"][:1]
    assert (done["screen"], done["record"]) == ("admin.privacy", f"user/{u['id']}")
    # cannot sign in, cannot be anonymized twice
    assert (
        app.test_client()
        .post("/api/auth/login", json={"username": u["username"], "password": "Secret-123"})
        .status_code
        == 401
    )
    r = admin.post(f"{URL}/user/{u['id']}/anonymize")
    assert r.get_json()["error"] == "already_anonymized"


def test_a_former_user_still_named_in_the_documents(app, admin):
    u = _user(admin)
    c = app.test_client()
    c.post("/api/auth/login", json={"username": u["username"], "password": "Secret-123"})
    assert admin.delete(f"/api/users/{u['id']}").status_code == 200
    [p] = _find(admin, u["username"], "former")
    assert p["ref"] == u["username"]
    f = admin.get(f"{URL}/former/{u['username']}").get_json()
    assert f["canAnonymize"] and f["events"] >= 1
    r = admin.post(f"{URL}/former/{u['username']}/anonymize")
    assert r.status_code == 200 and r.get_json()["name"].startswith("anon-")
    assert _find(admin, u["username"]) == []
    log = json.dumps(admin.get("/api/audit?size=500").get_json()["items"])
    assert u["username"] not in log  # not even in the path of the anonymization
    assert admin.get(f"{URL}/former/{u['username']}").status_code == 404


def test_anonymize_a_contact_and_a_ship_to_contact(client, admin):
    body = {
        "cCode": "PRIV-1",
        "cName": "Privacy test",
        "cTaxGroup": "QC",
        "addresses": [
            {
                "cCode": "MAIN",
                "cAddress1": "1 rue A",
                "cCity": "Laval",
                "cContact": "Marie Tremblay",
                "cPhone": "514-555-0101",
            }
        ],
        "contacts": [
            {"cName": "Luc Gagnon", "cTitle": "Buyer", "cEmail": "luc.gagnon@resto.example", "cPhone": "514-555-0199"}
        ],
    }
    assert client.post("/api/customers", json=body).status_code == 201
    [k] = _find(admin, "gagnon", "contact")
    assert (k["email"], k["where"]) == ("luc.gagnon@resto.example", "PRIV-1 Privacy test")
    f = admin.get(f"{URL}/contact/{k['ref']}").get_json()
    assert f["identity"]["customer"] == "PRIV-1" and f["events"] >= 1  # the creation of the customer names him
    assert admin.post(f"{URL}/contact/{k['ref']}/anonymize").status_code == 200
    assert client.get("/api/customers/PRIV-1").get_json()["contacts"] == []
    [a] = _find(admin, "marie tremblay", "shipto")
    assert admin.post(f"{URL}/shipto/{a['ref']}/anonymize").status_code == 200
    addr = client.get("/api/customers/PRIV-1").get_json()["addresses"][0]
    assert (addr["cContact"], addr["cPhone"], addr["cCity"]) == ("", "", "Laval")
    log = json.dumps(admin.get("/api/audit?size=500&q=PRIV-1").get_json()["items"])
    assert "Gagnon" not in log and "luc.gagnon" not in log and "514-555-0199" not in log and "Tremblay" not in log


def test_retention_lists_and_anonymizes_who_is_kept_too_long(client, admin, app):
    from datetime import date

    old = _user(admin)
    _deactivate(admin, old)
    body = {
        "cCode": "PRIV-OLD",
        "cName": "Closed",
        "cTaxGroup": "QC",
        "lActive": False,
        "contacts": [{"cName": "Ann Old"}],
    }
    assert client.post("/api/customers", json=body).status_code == 201
    # nobody is older than 24 months: the users were just created
    due = admin.get(f"{URL}/retention").get_json()
    assert due["months"] == 24 and str(old["id"]) not in {p["ref"] for p in due["items"] if p["kind"] == "user"}
    # the contact of an inactive customer without an invoice is due at once
    assert "Ann Old" in {p["name"] for p in due["items"]}
    # one year later with a retention of 1 month: the inactive user is due too
    svc = _service(app)
    svc._today = lambda: date.today().replace(year=date.today().year + 1)
    try:
        assert admin.put(f"{URL}/policy", json={"iRetentionMonths": "1"}).status_code == 200
        due = admin.get(f"{URL}/retention").get_json()
        assert str(old["id"]) in {p["ref"] for p in due["items"] if p["kind"] == "user"}
        r = admin.post(f"{URL}/retention/apply")
        assert r.status_code == 200 and r.get_json()["anonymized"] == len(due["items"])
        assert admin.get(f"{URL}/retention").get_json()["items"] == []
        assert admin.get(f"/api/users/{old['id']}").get_json()["username"] == f"anon-{old['id']}"
    finally:
        svc._today = date.today
        admin.put(f"{URL}/policy", json={"iRetentionMonths": "24"})


def _service(app):
    for fn in app.view_functions.values():
        for cell in getattr(fn, "__closure__", None) or ():
            if type(cell.cell_contents).__name__ == "PrivacyService":
                return cell.cell_contents
    raise AssertionError("no PrivacyService")


def test_the_policy_is_checked_and_kept(admin):
    p = {
        "cOfficerName": "Mohamed",
        "cOfficerTitle": "President",
        "cOfficerEmail": "privacy@shop.example",
        "cHosting": "Amazon Web Services",
        "cRegion": "ca-central-1 (Montreal)",
        "iRetentionMonths": "36",
    }
    r = admin.put(f"{URL}/policy", json=p)
    assert r.status_code == 200 and r.get_json()["iRetentionMonths"] == 36
    assert admin.get(f"{URL}/policy").get_json()["cRegion"] == "ca-central-1 (Montreal)"
    for bad, code in (
        ({"cOfficerEmail": "nope"}, "invalid_email"),
        ({"iRetentionMonths": "x"}, "numeric"),
        ({"iRetentionMonths": "0"}, "out_of_range"),
    ):
        r = admin.put(f"{URL}/policy", json={**p, **bad})
        assert (r.status_code, r.get_json()["error"]) == (422, code)
    admin.put(f"{URL}/policy", json={"iRetentionMonths": "24"})


@pytest.mark.parametrize(
    "method, path", [("get", "/search?q=jo"), ("get", "/policy"), ("get", "/retention"), ("post", "/retention/apply")]
)
def test_only_the_administrator(app, admin, method, path):
    u = _user(admin)
    other = app.test_client()
    other.post("/api/auth/login", json={"username": u["username"], "password": "Secret-123"})
    assert getattr(other, method)(URL + path).status_code == 403


def test_every_column_with_a_user_name_is_known(app, admin):
    """A new table that keeps who did something must be added to USER_COLUMNS (or the person stays named)."""
    from sqlalchemy import text

    from powererp import database
    from powererp.modules.privacy.service import USER_COLUMNS

    with database.session_scope() as s:
        found = {
            (t, c)
            for t, c in s.execute(
                text(
                    "SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = current_schema() "
                    "AND (column_name IN ('user', 'username', 'second_user', 'by') OR column_name LIKE '%\\_by')"
                )
            ).all()
        }
    assert found - {("users", "username")} == set(USER_COLUMNS)


# ---------------------------------------------------------------- docs/decisions/0014
def test_the_file_has_only_the_events_that_name_the_person(app, admin, client):
    """H4: a text search only narrows; an event is the person's when its record or a value sent is exactly theirs."""
    a = _user(admin)
    # another person's change whose text contains the name of A inside a longer value: not A's
    longer = {"cCode": "PRIV-LIKE", "cName": f"Shop of {a['name']} and sons", "cTaxGroup": "QC"}
    assert client.post("/api/customers", json=longer).status_code == 201
    exact = {"cCode": "PRIV-EXACT", "cName": "Exact", "cTaxGroup": "QC", "contacts": [{"cName": a["name"]}]}
    assert client.post("/api/customers", json=exact).status_code == 201
    data = json.loads(admin.get(f"{URL}/user/{a['id']}/export").data)
    records = {e["record"] for e in data["auditLog"]}
    assert "PRIV-EXACT" in records and "PRIV-LIKE" not in records


def test_former_is_never_a_user_that_exists_nor_the_erp_itself(admin):
    """M11: "former" anonymization of a live user name (or of system / api) would rename the user's history."""
    u = _user(admin)
    for name in (u["username"], u["username"].upper(), "admin", "api", "system"):
        assert admin.get(f"{URL}/former/{name}").status_code == 404, name
        assert admin.post(f"{URL}/former/{name}/anonymize").status_code == 404, name
    assert not [p for p in _find(admin, "api", "former") if p["ref"].lower() in ("api", "system")]


def test_reading_a_file_is_kept_in_the_audit_log(admin):
    """M12: opening and exporting a person's file are security events."""
    u = _user(admin)
    admin.get(f"{URL}/user/{u['id']}")
    admin.get(f"{URL}/user/{u['id']}/export?format=xlsx")
    log = admin.get("/api/audit?kind=security&size=50").get_json()["items"]
    seen = [(e["event"], e["record"], e["details"]) for e in log if e["event"].startswith("privacy_")]
    assert seen[:2] == [
        ("privacy_exported", str(u["id"]), {"kind": "user", "format": "xlsx"}),
        ("privacy_viewed", str(u["id"]), {"kind": "user"}),
    ]


def test_anonymize_uses_the_id_and_keeps_its_event_in_the_request(admin):
    """L16: the new name comes from the id, not from the text of the path; L15: the event is in the request's
    transaction (saved with the anonymization)."""
    u = _user(admin)
    _deactivate(admin, u)
    r = admin.post(f"{URL}/user/00{u['id']}/anonymize")
    assert r.status_code == 200 and r.get_json()["name"] == f"anon-{u['id']}" and r.get_json()["ref"] == str(u["id"])
    [done] = admin.get("/api/audit?event=anonymize").get_json()["items"][:1]
    assert done["record"] == f"user/{u['id']}"


def test_export_names_with_accents_and_quotes(admin):
    """L17: the file name is sent as RFC 5987 (filename*=UTF-8''...), never cut by a quote."""
    u = _user(admin, username='zoé"x' + uuid.uuid4().hex[:4])
    r = admin.get(f"{URL}/user/{u['id']}/export")
    assert r.status_code == 200
    cd = r.headers["Content-Disposition"]
    assert cd.startswith("attachment;") and "filename*=UTF-8''" not in cd  # the name is the id: plain ASCII
    other = admin.application.test_client()
    assert other.post("/api/auth/login", json={"username": u["username"], "password": "Secret-123"}).status_code == 200
    assert admin.delete(f"/api/users/{u['id']}").status_code == 200
    r = admin.get(f"{URL}/former/{u['username']}/export")
    assert r.status_code == 200, r.get_json()
    cd = r.headers["Content-Disposition"]
    assert "filename*=UTF-8''personal-data-former-zo%C3%A9%22x" in cd


def test_spreadsheet_export_never_runs_a_formula(admin):
    """H3: a name typed as a formula is written as text."""
    from openpyxl import load_workbook

    u = _user(admin, name='=HYPERLINK("http://evil.example","x")')
    x = admin.get(f"{URL}/user/{u['id']}/export?format=xlsx")
    ws = load_workbook(io.BytesIO(x.data))["Person"]
    values = {row[0].value: row[1].value for row in ws.iter_rows(max_col=2) if row[0].value}
    assert values["name"] == "'" + u["name"]


def test_the_events_of_a_file_are_bounded_and_newest_first(app, admin):
    """L1: the user's own events are read with a LIMIT, the others streamed; the newest `limit` of both are kept."""
    u = _user(admin)
    c = app.test_client()
    for _ in range(3):
        c.post("/api/auth/login", json={"username": u["username"], "password": "Secret-123"})
    svc = _service(app)
    with app.test_request_context("/api/privacy"):
        values = {u["username"].lower(), u["name"].lower()}
        every = svc._events(u["username"], values, 1000)
        two = svc._events(u["username"], values, 2)
    assert len(every) >= 4 and two == every[:2]  # 3 logins + the creation by the administrator
    assert [(e["at"], e["id"]) for e in every] == sorted(((e["at"], e["id"]) for e in every), reverse=True)
    assert any(e["username"] == "admin" for e in every)  # the creation names the user: found by the value


# ---------------------------------------------------------------- per account (docs/decisions/0038 §3)


def _b_contact(tenants):
    from sqlalchemy import text

    from powererp import database

    with database.engine.connect() as con:
        return con.execute(
            text(
                "SELECT k.id, k.name FROM customers_contacts k JOIN customers c ON c.id = k.parent_id "
                "WHERE c.company_id = :c AND k.name <> '' ORDER BY k.id LIMIT 1"
            ),
            {"c": tenants.b.company_id},
        ).first()


@pytest.mark.parametrize("mode", ["single", "saas"])
def test_search_and_files_stay_in_the_account(request, tenants, admin, admin_b, mode):
    """A's administrator never finds, opens nor anonymizes a person of account B (its users, the names written in
    its documents, its customers' contacts, its warehouse managers); B finds its own."""
    from conftest import MARK_B
    from test_tenancy import enter

    contact = _b_contact(tenants)
    assert contact is not None and MARK_B in contact.name
    enter(mode, request)
    assert _find(admin, MARK_B) == [] and _find(admin, "bossb") == []
    found = admin_b.get(f"{URL}/search?q={MARK_B}").get_json()["items"]
    assert {"contact"} <= {p["kind"] for p in found}
    assert [p for p in _find(admin_b, "bossb", "user")]
    for kind, ref in (("contact", contact.id), ("former", "bossb"), ("user", tenants.admin_b_id)):
        assert admin.get(f"{URL}/{kind}/{ref}").status_code == 404, (kind, ref)
        assert admin.post(f"{URL}/{kind}/{ref}/anonymize").status_code == 404, (kind, ref)
    assert _b_contact(tenants) == contact  # still there
    # the retention list: only A's persons
    due = admin.get(f"{URL}/retention").get_json()["items"]
    assert MARK_B not in json.dumps(due)


def test_the_policy_is_per_account_in_saas(request, tenants, admin, admin_b):
    """SaaS: each account keeps its own person in charge and retention rule (one setting per account); a new
    account starts from the defaults, never from another account's policy. Single tenancy keeps "privacy.policy"."""
    from sqlalchemy import delete
    from test_tenancy import enter

    from powererp import database
    from powererp.models import Setting

    enter("saas", request)
    try:
        r = admin.put(f"{URL}/policy", json={"cOfficerName": "Officer A", "iRetentionMonths": "36"})
        assert r.status_code == 200, r.get_json()
        b = admin_b.get(f"{URL}/policy").get_json()
        assert (b["cOfficerName"], b["iRetentionMonths"]) == ("", 24)
        assert (
            admin_b.put(f"{URL}/policy", json={"cOfficerName": "Officer B", "iRetentionMonths": "12"}).status_code
            == 200
        )
        a = admin.get(f"{URL}/policy").get_json()
        assert (a["cOfficerName"], a["iRetentionMonths"]) == ("Officer A", 36)
        assert admin_b.get(f"{URL}/retention").get_json()["months"] == 12
        with database.session_scope() as s:
            keys = set(s.scalars(Setting.__table__.select().with_only_columns(Setting.key)))
        assert {f"privacy.policy.{tenants.a.account_id}", f"privacy.policy.{tenants.b.account_id}"} <= keys
    finally:
        with database.session_scope() as s:
            s.execute(delete(Setting).where(Setting.key.like("privacy.policy.%")))
