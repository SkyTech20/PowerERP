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
    """A new table that keeps who did something, or who is in charge of a record (salesperson, assignee, leader,
    author...), must be added to USER_COLUMNS (or the person stays named)."""
    from sqlalchemy import text

    from powererp import database
    from powererp.modules.privacy.service import DOC_KEYS, USER_COLUMNS

    with database.session_scope() as s:
        found = {
            (t, c)
            for t, c in s.execute(
                text(
                    "SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = current_schema() "
                    "AND (column_name IN ('user', 'username', 'by', 'actor', 'owner', 'author', 'assignee', 'approver') "
                    "OR column_name ~ '(^|_)(by|user|salesperson|leader)$')"
                )
            ).all()
        }
    # the values of a tracked change: a user name only for the user fields (no name of theirs tells it)
    changes = {("record_message_changes", "old_value"), ("record_message_changes", "new_value")}
    assert (found - {("users", "username")}) | changes == set(USER_COLUMNS)
    # every document of the CRM shows which record it is
    assert {t for t, _c in changes | found if t.startswith(("crm_leads", "crm_teams", "activit", "record_"))} <= set(
        DOC_KEYS
    )
    # a tracked field that holds a user name is one of the changes read (ROWS)
    from powererp.modules.crm.service import TRACKED
    from powererp.modules.privacy.service import ROWS

    users = {f for f in TRACKED if any(w in f for w in ("Salesperson", "User", "Leader", "Owner", "Assigned"))}
    assert users and all(f"'{f}'" in ROWS["record_message_changes"] for f in users)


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


# ---------------------------------------------------------------- the CRM (docs/decisions/0039 §7, 0045 C9)
CRM = "/api/v1/crm"
PERSON = {
    "cContactName": "Zoé D'Astous",
    "cPartnerName": "Toitures Zed",
    "cTitle": "Mme",
    "cFunction": "Buyer",
    "cEmail": "Zoe.Dastous@zed.example",
    "cPhone": "(514) 555-7133",
    "cMobile": "438 555-0144",
    "cWebsite": "https://zed.example",
    "cAddress1": "12 rue des Ormes",
    "cAddress2": "bureau 200",
    "cCity": "Laval",
    "cProvince": "QC",
    "cZipCode": "H7A 1A1",
    "cCountry": "CA",
    "cLang": "fr",
}
TRACES = ("astous", "zed.example", "555-7133", "5145557133", "555-0144", "4385550144", "rue des ormes", "toitures zed")


def _ok(r, status=200):
    assert r.status_code == status, r.get_json()
    return r.get_json()


def _lead(c, **body):
    return _ok(c.post(f"{CRM}/leads", json={"cName": "Roof of the plant", **PERSON, **body}), 201)


def _rows(query, **params):
    from sqlalchemy import text

    from powererp import database

    with database.engine.connect() as con:
        return [dict(r) for r in con.execute(text(query), params).mappings()]


def _run_sql(query, **params):
    from sqlalchemy import text

    from powererp import database

    with database.session_scope() as s:
        s.execute(text(query), params)


def _everything():
    """Every row of the tables that hold text, as one lower case string per table."""
    tables = [
        r["table_name"]
        for r in _rows("SELECT table_name FROM information_schema.tables WHERE table_schema = current_schema()")
    ]
    return {t: json.dumps(_rows(f'SELECT to_jsonb(x) AS j FROM "{t}" x'), ensure_ascii=False).lower() for t in tables}


def _named_in(traces, but=()):
    return {(t, w) for t, content in _everything().items() if t not in but for w in traces if w in content}


def test_anonymize_a_user_in_the_crm(app, admin):
    """The salesperson, assignee, author, leader and default user columns, the tracked changes, the messages of the
    assignment, and the JSON that names users."""
    from conftest import role

    role("PRIVREP", ["crm.pipeline:view", "crm.pipeline:create", "crm.pipeline:edit"])
    u = _user(admin, role="PRIVREP")
    name, uid = u["username"], u["id"]
    rep = app.test_client()
    _ok(rep.post("/api/auth/login", json={"username": name, "password": "Secret-123"}))
    team = {
        "cCode": "TPRIV",
        "cDescFR": "T",
        "cLeader": name,
        "lAssignEnabled": True,
        "members": [{"cUser": name, "lActive": True}],
    }
    _ok(admin.post(f"{CRM}/teams", json=team), 201)
    _ok(admin.post("/api/v1/activity-types", json={"cCode": "TPRIV", "cDescFR": "T", "cDefaultUser": name}), 201)
    rules = [{"cKind": "source", "cValue": "web", "cTeam": "", "cUser": name}]
    _ok(
        admin.put(f"{CRM}/settings/assignment", json={"lEnabled": True, "cDefaultTeam": "TPRIV", "rules": rules}),
    )
    view = {"screen": "crm.pipeline", "name": "Mine", "filters": {"salesperson": name, "stage": "NEW"}}
    _ok(admin.post("/api/v1/saved-views", json=view), 201)
    lead = _lead(admin)  # assigned by rotation: a system message names the user, an activity is theirs
    assert lead["cSalesperson"] == name
    no = lead["iNo"]
    _ok(rep.post(f"{CRM}/leads/{no}/messages", json={"cBody": "Called"}), 201)
    _ok(admin.put(f"{CRM}/leads/{no}", json={"cSalesperson": "admin"}))
    customer = {"cCode": "PRIV-SP", "cName": "S", "cTaxGroup": "QC", "cSalesperson": name}
    _ok(admin.post("/api/customers", json=customer), 201)

    docs = {(d["table"], d["column"]): d["records"] for d in _ok(admin.get(f"{URL}/user/{uid}"))["documents"]}
    assert {
        ("activities", "assigned_user"),
        ("activity_types", "default_user"),
        ("crm_assign_cursors", "last_user"),
        ("crm_teams", "leader"),
        ("customers", "salesperson"),
        ("record_messages", "author_user"),
        ("record_message_changes", "old_value"),
        ("record_message_changes", "new_value"),
    } <= set(docs)
    assert docs["crm_teams", "leader"] == ["TPRIV"] and docs["customers", "salesperson"] == ["PRIV-SP"]
    _ok(admin.put(f"/api/users/{uid}", json={**_ok(admin.get(f"/api/users/{uid}")), "active": False}))
    _ok(admin.post(f"{URL}/user/{uid}/anonymize"))
    # the audit log keeps the views of the file, never the name; nothing else of the database names the user
    assert _named_in([name]) == set()
    new = f"anon-{uid}"
    items = _ok(admin.get(f"{CRM}/leads/{no}/timeline"))["items"]
    changes = [c for i in items if i["type"] == "message" for c in i["changes"] if c["cField"] == "cSalesperson"]
    assert ("admin", new) in {(c["cNew"], c["cOld"]) for c in changes}
    assert any(i["type"] == "message" and new in i["cBody"] for i in items)  # "Assigned to ..."
    assert _ok(admin.get(f"{CRM}/settings/assignment"))["rules"][0] == {**rules[0], "cUser": new}
    [v] = [v for v in _rows("SELECT filters FROM saved_views WHERE name = 'Mine'")]
    assert v["filters"] == {"salesperson": new, "stage": "NEW"}


def test_a_former_user_known_only_by_the_crm(admin):
    _lead(admin)
    _run_sql("UPDATE crm_leads SET salesperson = 'zqgone'")
    [p] = _find(admin, "zqgone", "former")
    _ok(admin.post(f"{URL}/former/{p['ref']}/anonymize"))
    assert _find(admin, "zqgone") == []
    # a tracked change of another field is not a user name; the web form is not a person (0043)
    _run_sql("UPDATE crm_leads SET created_by = 'web', closed_by = 'web'")
    assert _find(admin, "web", "former") == []


def test_find_a_prospect_open_the_file_and_export(admin):
    from openpyxl import load_workbook

    lead = _lead(admin, cConsent="express", dConsentDate="2026-05-01", dExpectedRevenue="1200", cNotes="Two floors")
    no = lead["iNo"]
    _ok(admin.post(f"{CRM}/leads/{no}/messages", json={"cBody": "Spoke with Zoé"}), 201)
    _ok(admin.post(f"{CRM}/leads/{no}/activities", json={"cType": "CALL", "cSummary": "Call Zoé back"}), 201)
    for q in ("d'astous", "zoe.dastous@", "555-7133", "5145557133", "438 555", "toitures zed"):
        [p] = [p for p in admin.get(f"{URL}/search", query_string={"q": q}).get_json()["items"] if p["kind"] == "lead"]
        assert (p["ref"], p["name"], p["email"], p["phone"]) == (
            str(no),
            PERSON["cContactName"],
            PERSON["cEmail"],
            PERSON["cPhone"],
        ), q
        assert (p["where"], p["active"], p["anonymized"]) == (f"#{no} Roof of the plant", True, False)
    f = _ok(admin.get(f"{URL}/lead/{no}"))
    assert (f["canAnonymize"], f["refusal"]) == (True, None) and f["events"] >= 1
    i = f["identity"]
    assert (i["name"], i["company"], i["mobile"], i["address1"]) == (
        PERSON["cContactName"],
        PERSON["cPartnerName"],
        PERSON["cMobile"],
        PERSON["cAddress1"],
    )
    assert (i["consent"], i["consent_date"], i["opt_out"], i["notes"]) == ("express", "2026-05-01", False, "Two floors")
    assert {(d["table"], d["count"]) for d in f["documents"]} == {("record_messages", 1), ("activities", 1)}
    data = json.loads(admin.get(f"{URL}/lead/{no}/export").data)
    assert data["person"]["email"] == PERSON["cEmail"] and len(data["auditLog"]) == f["events"]
    assert {h["text"] or h["subject"] for h in data["history"]} == {"Spoke with Zoé", "Call Zoé back"}
    x = admin.get(f"{URL}/lead/{no}/export?format=xlsx&lang=fr")
    assert load_workbook(io.BytesIO(x.data)).sheetnames == ["Personne", "Documents", "Journal d'audit", "Historique"]
    for ref in ("999999", "0", "-1", "x", "99999999999999"):
        assert admin.get(f"{URL}/lead/{ref}").status_code == 404, ref
        assert admin.post(f"{URL}/lead/{ref}/anonymize").status_code == 404, ref


def test_anonymize_a_prospect_leaves_no_trace_and_keeps_the_figures(admin):
    old = {"cEmail": "zoe@old-dastous.example", "cName": "Roof - Toitures Zed (Zoé D'Astous)"}
    body = {
        "cType": "opportunity",
        "dExpectedRevenue": "1200",
        "dExpectedClose": "2027-01-15",
        "cReferredBy": "Zoé D'Astous",
    }
    r = admin.post(
        f"{CRM}/leads",
        json={**PERSON, **old, **body, "cConsent": "express", "dConsentDate": "2026-05-01"},
        headers={"Idempotency-Key": "lead-1"},
    )
    lead = _ok(r, 201)
    no = lead["iNo"]
    other = _lead(admin, cContactName="Paul Roy", cPartnerName="Roy inc.", cEmail="paul@roy.example", cPhone="", cMobile="",
                  cWebsite="", cAddress1="", cExternalId="EXT-2")  # fmt: skip
    notes = "Met D'ASTOUS, zoe.dastous@ZED.example, tel. 514.555.7133 or +1 (438) 555 0144; budget 1200, 2 floors"
    _ok(
        admin.put(
            f"{CRM}/leads/{no}", json={"cEmail": PERSON["cEmail"], "cNotes": notes, "cExternalId": PERSON["cEmail"]}
        )
    )
    said = "Zoé D'Astous <zoe@old-dastous.example> wants 2 floors\n12 rue des Ormes"
    _ok(admin.post(f"{CRM}/leads/{no}/messages", json={"cBody": said, "cSubject": "Mme D'Astous"}), 201)
    act = {"cType": "CALL", "cSummary": "Call Zoé D'Astous", "cNote": "5145557133", "dRemindAt": "2020-01-01T09:00"}
    ids = [_ok(admin.post(f"{CRM}/leads/{no}/activities", json=act), 201)["id"] for _ in range(2)]
    done = admin.post(
        f"/api/v1/activities/{ids[0]}/done", json={"cFeedback": "D'Astous agrees"}, headers={"Idempotency-Key": "act-1"}
    )
    _ok(done)
    _ok(
        admin.post(
            "/api/v1/saved-views",
            json={"screen": "crm.pipeline", "name": "Z", "filters": {"q": "zoe.dastous@ZED.example"}},
        ),
        201,
    )
    [row] = _rows("SELECT * FROM crm_leads WHERE no = :no AND email_norm = 'zoe.dastous@zed.example'", no=no)
    _run_sql(
        "INSERT INTO record_messages (company_id, res_model, res_id, kind, subject, body_html, author_email, author_name) "
        "VALUES (:c, 'crm_leads', :id, 'email_in', 'Hello', 'My daughter is ill', 'zoe.dastous@zed.example', 'Z. D.'), "
        "(:c, 'crm_leads', :id, 'email_in', 'Re', 'See D&#x27;Astous', 'aide@third.example', 'Aide')",
        c=row["company_id"],
        id=row["id"],
    )
    _run_sql(
        "INSERT INTO record_message_changes (message_id, field, old_value, new_value) SELECT max(id), 'cNotes', "
        "'Zoé D''Astous', 'C1' FROM record_messages",
    )
    _run_sql(
        "INSERT INTO outbox_events (company_id, type, payload, correlation_id, status, attempts, last_error, "
        "created_at, next_attempt_at) VALUES (:c, 'activity.reminder', CAST(:p AS jsonb), '', 'failed', 8, '', now(), now())",
        c=row["company_id"],
        p=json.dumps({"resModel": "crm_leads", "resId": str(row["id"]), "summary": "Call Zoé D'Astous"}),
    )
    [twin] = _rows("SELECT id FROM crm_leads WHERE external_id = 'EXT-2'")
    _run_sql(
        "INSERT INTO crm_duplicate_candidates (company_id, kind, record_a, record_b, reasons) "
        "VALUES (:c, 'lead', least(:a, :b), greatest(:a, :b), '[\"email\"]')",
        c=row["company_id"],
        a=row["id"],
        b=twin["id"],
    )
    before = _ok(admin.get(f"{CRM}/leads/{no}"))
    assert {t for t, _w in _named_in(TRACES)} >= {
        "crm_leads", "record_messages", "record_message_changes", "activities", "audit_log", "outbox_events",
        "idempotency_keys", "saved_views",
    }  # fmt: skip

    r = _ok(admin.post(f"{URL}/lead/{no}/anonymize"))
    assert (r["kind"], r["ref"], r["name"]) == ("lead", str(no), "Anonymized") and r["changed"] > 5
    assert _named_in((*TRACES, "daughter", "zoé")) == set()
    [kept] = _rows("SELECT * FROM crm_leads WHERE id = :id", id=row["id"])
    assert all(kept[c] == "" for c in ("email_norm", "phone_norm", "external_id", "contact_uid"))
    after = _ok(admin.get(f"{CRM}/leads/{no}"))
    gone = {**dict.fromkeys(PERSON, ""), "cEmailNorm": "", "cPhoneNorm": "", "cExternalId": ""}
    assert {k: after[k] for k in gone} == gone
    assert after["cName"] == "Roof - Anonymized (Anonymized)" and after["cReferredBy"] == "Anonymized"
    assert "budget 1200, 2 floors" in after["cNotes"]
    # the figures, the status, the dates, the proof of consent stay; no mail any more
    for k in ("iNo", "cType", "cStatus", "cStage", "cTeam", "cSalesperson", "dExpectedRevenue", "cCurrency", "dCreated",
              "dExpectedClose", "dProbability", "cConsent", "dConsentDate", "dLastActivity", "lActive"):  # fmt: skip
        assert after[k] == before[k], k
    assert after["lOptOut"] is True and before["lOptOut"] is False
    # it opens, lists, and is changed as any other
    items = _ok(admin.get(f"{CRM}/leads/{no}/timeline"))["items"]
    assert any("wants 2 floors" in i.get("cBody", "") for i in items) and "C1" in json.dumps(items)
    assert no in {x["iNo"] for x in _ok(admin.get(f"{CRM}/leads?size=200"))["items"]}
    assert _ok(admin.put(f"{CRM}/leads/{no}", json={"dExpectedRevenue": "1300"}))["dExpectedRevenue"] == "1300"
    # the other lead is as it was
    same = _ok(admin.get(f"{CRM}/leads/{other['iNo']}"))
    assert (same["cContactName"], same["cEmail"], same["lOptOut"]) == ("Paul Roy", "paul@roy.example", False)


def test_anonymize_a_prospect_twice_is_harmless(admin):
    no = _lead(admin)["iNo"]
    title = _lead(admin, **dict.fromkeys(PERSON, ""), cName="Zoé D'Astous")["iNo"]  # the title is its only name
    for n in (no, title):
        _ok(admin.post(f"{URL}/lead/{n}/anonymize"))
        first = _rows("SELECT * FROM crm_leads WHERE no = :n ORDER BY id", n=n)
        messages = len(_rows("SELECT id FROM record_messages"))
        f = _ok(admin.get(f"{URL}/lead/{n}"))
        assert (f["canAnonymize"], f["refusal"]) == (False, "already_anonymized")
        r = admin.post(f"{URL}/lead/{n}/anonymize")
        assert (r.status_code, r.get_json()["error"]) == (409, "already_anonymized")
        assert _rows("SELECT * FROM crm_leads WHERE no = :n ORDER BY id", n=n) == first
        assert len(_rows("SELECT id FROM record_messages")) == messages
    assert _ok(admin.get(f"{CRM}/leads/{no}"))["cName"] == "Roof of the plant"
    assert _ok(admin.get(f"{CRM}/leads/{title}"))["cName"] == "Anonymized"
    assert _find(admin, "astous") == []
    # a new person typed on the lead since: it can be anonymized again, and keeps its title
    _ok(admin.put(f"{CRM}/leads/{no}", json={"cEmail": "new@person.example"}))
    _ok(admin.post(f"{URL}/lead/{no}/anonymize"))
    lead = _ok(admin.get(f"{CRM}/leads/{no}"))
    assert (lead["cEmail"], lead["cName"]) == ("", "Roof of the plant")


def test_a_prospect_and_the_contact_of_its_customer_are_two_files(admin):
    contact = {"cName": PERSON["cContactName"], "cEmail": PERSON["cEmail"], "cPhone": PERSON["cPhone"]}
    body = {"cCode": "PRIV-ZED", "cName": "Toitures Zed", "cTaxGroup": "QC", "contacts": [contact]}
    _ok(admin.post("/api/customers", json=body), 201)
    a, b = (_lead(admin, cCustomer="PRIV-ZED", cName="Roof - Toitures Zed")["iNo"] for _ in range(2))
    found = _find(admin, "zoe.dastous")
    assert sorted((p["kind"], p["ref"]) for p in found if p["kind"] == "lead") == sorted(
        ("lead", str(n)) for n in (a, b)
    )
    [k] = [p for p in found if p["kind"] == "contact"]
    customer = _ok(admin.get("/api/customers/PRIV-ZED"))
    other = _ok(admin.get(f"{CRM}/leads/{b}"))
    # the lead: the customer, its contact, the other lead and what the audit log kept of them are untouched
    _ok(admin.post(f"{URL}/lead/{a}/anonymize"))
    lead = _ok(admin.get(f"{CRM}/leads/{a}"))
    assert (lead["cCustomer"], lead["cName"], lead["cEmail"]) == ("PRIV-ZED", "Roof - Toitures Zed", "")
    assert _ok(admin.get("/api/customers/PRIV-ZED")) == customer
    assert _ok(admin.get(f"{CRM}/leads/{b}")) == other
    [made] = [e for e in _ok(admin.get("/api/audit?size=500&q=PRIV-ZED"))["items"] if e["record"] == "PRIV-ZED"]
    assert made["details"]["sent"]["contacts"] == [contact]
    # the contact: the other lead keeps its prospect
    _ok(admin.post(f"{URL}/contact/{k['ref']}/anonymize"))
    assert _ok(admin.get("/api/customers/PRIV-ZED"))["contacts"] == []
    assert _ok(admin.get(f"{CRM}/leads/{b}")) == other
    assert [p["ref"] for p in _find(admin, "zoe.dastous")] == [str(b)]
    _ok(admin.post(f"{URL}/lead/{b}/anonymize"))  # the last one: nothing names the person any more
    assert _named_in(("astous", "zed.example", "555-7133", "5145557133")) == set()


def test_the_stored_import_rows_of_a_prospect_are_emptied(admin):
    import base64

    head = "ID externe;Titre;Contact;Courriel;Notes\n"
    rows = "Z1;Roof;Zoé D'Astous;zoe.dastous@zed.example;Hello\nZ2;Floor;Paul Roy;paul@roy.example;Bye\n"

    def upload(content):
        body = {"kind": "leads", "cFileName": "l.csv", "cContent": base64.b64encode(content.encode()).decode()}
        job = _ok(admin.post("/api/v1/imports", json=body, headers={"Idempotency-Key": uuid.uuid4().hex}), 201)
        fields = ("cExternalId", "cName", "cContactName", "cEmail", "cNotes")
        mapping = dict(zip(head.strip().split(";"), fields, strict=True))
        return _ok(admin.post(f"/api/v1/imports/{job['id']}/preview", json={"mapping": mapping}))["id"]

    made = upload(head + rows)
    items = _ok(admin.post(f"/api/v1/imports/{made}/confirm"))["rows"]["items"]
    waiting = upload(head + rows.replace("Z1", "Z8").replace("Z2", "Z9"))  # never confirmed: names no lead yet
    no = items[0]["cRecord"]
    [doc] = [d for d in _ok(admin.get(f"{URL}/lead/{no}"))["documents"] if d["table"] == "import_rows"]
    assert (doc["count"], doc["records"]) == (2, ["l.csv / 2"])
    _ok(admin.post(f"{URL}/lead/{no}/anonymize"))
    assert _named_in(("astous", "zed.example")) == set()
    for job in (made, waiting):
        first, second = _ok(admin.get(f"/api/v1/imports/{job}"))["rows"]["items"]
        assert first["data"] == {} and second["data"]["Courriel"] == "paul@roy.example"
    sent = [
        e["details"]["sent"] for e in _ok(admin.get("/api/audit?size=500"))["items"] if e["path"] == "/api/v1/imports"
    ]
    assert sent and {s["cContent"] for s in sent} == {"Anonymized"}  # base64 of the file: no text search finds it


def test_a_prospect_of_the_web_form(anon, admin):
    """What the prospect wrote is replaced whole; the submission keeps no key made from the fields nor address."""
    token = _ok(admin.put(f"{CRM}/settings/web-form", json={"lEnabled": True}))["cToken"]
    fields = {"cContactName": "Zoé D'Astous", "cEmail": "zoe.dastous@zed.example", "cNotes": "My daughter is ill"}
    _ok(anon.post("/api/v1/public/crm/web-leads", json={"token": token, **fields}), 201)
    [p] = _find(admin, "zoe.dastous", "lead")
    # the screen sends the whole form when it saves
    _ok(admin.put(f"{CRM}/leads/{p['ref']}", json={"cNotes": fields["cNotes"], "dExpectedRevenue": "5"}))
    _ok(admin.post(f"{URL}/lead/{p['ref']}/anonymize"))
    lead = _ok(admin.get(f"{CRM}/leads/{p['ref']}"))
    assert (lead["cName"], lead["cNotes"], lead["cCreatedBy"]) == ("Anonymized", "Anonymized", "web")
    [sent] = _rows("SELECT id, ip_hash, idem_key FROM crm_web_submissions WHERE lead_id IS NOT NULL")
    assert (sent["ip_hash"], sent["idem_key"]) == ("", f"anon:{sent['id']}")
    assert _named_in(("astous", "daughter")) == set()


@pytest.mark.parametrize("mode", ["single", "saas"])
def test_a_prospect_of_another_company_is_never_found_nor_changed(request, tenants, admin, admin_b, mode):
    """The same number in company A1, in A2 (the same account) and in account B: each one only from its company."""
    from test_tenancy import enter

    a2 = {"X-Company": str(tenants.a2.company_id)}
    no = 4242
    for c, headers, name in ((admin, {}, "Zqone"), (admin, a2, "Zqtwo"), (admin_b, {}, "Zqthree")):
        body = {
            "cName": "Same",
            "cContactName": f"{name} Person",
            "cEmail": f"{name}@same.example",
            "cPhone": "5145550177",
        }
        lead = _ok(c.post(f"{CRM}/leads", json=body, headers=headers), 201)
        _run_sql(
            "UPDATE crm_leads SET no = :no WHERE no = :was AND contact_name = :n",
            no=no,
            was=lead["iNo"],
            n=body["cContactName"],
        )
    enter(mode, request)

    def names(c, headers):
        r = c.get(f"{URL}/search?q=same.example", headers=headers)
        return [p["name"] for p in _ok(r)["items"] if p["kind"] == "lead"]

    def others():
        q = "SELECT * FROM crm_leads WHERE no = :no AND company_id <> :c ORDER BY id"
        log = "SELECT id, record, path, details FROM audit_log WHERE company_id <> :c AND details::text LIKE '%5145550177%'"
        return _rows(q, no=no, c=tenants.a.company_id), _rows(f"{log} ORDER BY id", c=tenants.a.company_id)

    assert names(admin, {}) == ["Zqone Person"] and names(admin, a2) == ["Zqtwo Person"]
    assert names(admin_b, {}) == ["Zqthree Person"]
    kept = others()
    assert [len(x) for x in kept] == [2, 2]
    export = admin.get(f"{URL}/lead/{no}/export").data.decode()
    assert "Zqone Person" in export and "Zqtwo" not in export and "Zqthree" not in export
    _ok(admin.post(f"{URL}/lead/{no}/anonymize"))
    assert others() == kept
    assert names(admin, {}) == [] and names(admin, a2) == ["Zqtwo Person"] and names(admin_b, {}) == ["Zqthree Person"]
    # a number only the other company has: not found
    _run_sql("UPDATE crm_leads SET no = 4243 WHERE no = 4242 AND company_id = :c", c=tenants.b.company_id)
    for path in ("", "/export"):
        assert admin.get(f"{URL}/lead/4243{path}").status_code == 404
    assert admin.post(f"{URL}/lead/4243/anonymize").status_code == 404


def test_a_prospect_whatever_the_salesperson_of_an_administrator_only(admin, login):
    """The record scope does not filter the module; it stays closed to who may see the lead."""
    no = _lead(admin, cSalesperson="admin")["iNo"]
    rep = login(["crm.pipeline:view", "crm.pipeline:edit"])
    assert rep.get(f"{URL}/lead/{no}").status_code == 403
    assert rep.post(f"{URL}/lead/{no}/anonymize").status_code == 403
    assert _find(admin, "zoe.dastous", "lead")


# ---------------------------------------------------------------- names are ordinary words (0045)
EMPTY = dict.fromkeys(PERSON, "")


def _prospect(c, **body):
    return _lead(c, **{**EMPTY, **body})["iNo"]


def _dump():
    """Every row of every table: {(table, its key): the row}."""
    names = "SELECT table_name FROM information_schema.tables WHERE table_schema = current_schema() ORDER BY 1"
    out = {}
    for t in (r["table_name"] for r in _rows(names)):
        for r in _rows(f'SELECT to_jsonb(x) AS j FROM "{t}" x'):
            out[t, str(r["j"].get("id") or json.dumps(r["j"], sort_keys=True))] = r["j"]
    return out


def _upload(admin, kind, mapping, *rows, key=None):
    import base64

    content = "\n".join([";".join(mapping), *rows]) + "\n"
    body = {"kind": kind, "cFileName": f"{kind}.csv", "cContent": base64.b64encode(content.encode()).decode()}
    headers = {"Idempotency-Key": key} if key else {}
    job = _ok(admin.post("/api/v1/imports", json=body, headers=headers), 201)["id"]
    _ok(admin.post(f"/api/v1/imports/{job}/preview", json={"mapping": mapping}))
    return job


def _data(admin, job):
    return [i["data"] for i in _ok(admin.get(f"/api/v1/imports/{job}"))["rows"]["items"]]


LEADS_CSV = {"Titre": "cName", "Contact": "cContactName", "Courriel": "cEmail", "Tél": "cPhone", "Ville": "cCity"}


def test_prospects_with_ordinary_names_change_nothing_else(app, admin):
    """Names that are words, codes, user names, HTML tags: only the rows of the leads themselves change."""
    for code in ("SALES", "NEW", "MARC"):
        body = {"cCode": code, "cName": "Marc Tremblay", "cTaxGroup": "QC", "contacts": [{"cName": "Marc"}]}
        _ok(admin.post("/api/customers", json=body), 201)
        _ok(admin.put(f"/api/customers/{code}", json={**body, "cName": "Sales"}))
    _ok(admin.post(f"{CRM}/teams", json={"cCode": "SALES", "cDescFR": "Sales"}), 201)
    for u in ("marc", "marc.tremblay", "will"):
        body = {"username": u, "name": "Marc Tremblay", "email": "", "password": "Secret-123"}
        _ok(admin.post("/api/users", json=body), 201)
        view = {"screen": "crm.pipeline", "name": u, "filters": {"salesperson": u, "q": "Marc", "team": "SALES"}}
        _ok(admin.post("/api/v1/saved-views", json=view), 201)
    other = _prospect(admin, cContactName="Marc Tremblay", cPartnerName="Sales", cEmail="else@else.example",
                      cNotes="Will, Marc, Br")  # fmt: skip
    _ok(admin.post(f"{CRM}/leads/{other}/messages", json={"cBody": "Marc Tremblay\nWill"}), 201)
    waiting = _upload(admin, "leads", LEADS_CSV, "Deck;Marc Tremblay;else@else.example;;Laval", "Door;Will;;;Marc")
    names = ("Marc", "Marc Tremblay", "Sales", "Customers", "New", "Will", "Li", "Br", "Api", "Lead", "Admin")
    mine = {}
    for i, name in enumerate(names):
        notes = f"{name} called. A new roof; he will call the sales admin; marc.tremblay; cc marc.other@else.example"
        no = _prospect(admin, cContactName=name, cEmail=f"p{i}@mine.example", cPhone=f"514 555 72{i:02}", cNotes=notes,
                       cSalesperson="marc.tremblay", cTeam="SALES")  # fmt: skip
        _ok(admin.put(f"{CRM}/leads/{no}", json={"cSalesperson": "marc"}))
        _ok(admin.post(f"{CRM}/leads/{no}/messages", json={"cBody": f"one\ntwo {name}"}), 201)
        mine[no] = name
    ids = {r["id"]: r["no"] for r in _rows("SELECT id, no FROM crm_leads") if r["no"] in mine}
    before = _dump()
    for no in mine:
        _ok(admin.post(f"{URL}/lead/{no}/anonymize"))
    after = _dump()
    changed = {k for k in before if after.get(k) != before[k]}
    for table, key in changed:
        row, new = before[table, key], after[table, key]
        if table == "crm_leads":
            assert row["id"] in ids
            assert (new["salesperson"], new["team"], new["stage"]) == (row["salesperson"], row["team"], row["stage"])
        elif table == "record_messages":
            assert row["res_id"] in ids and new["body_html"] == "one<br>two Anonymized"
        elif table == "audit_log":  # the events of these leads, never their path nor record
            assert row["path"].startswith(f"{CRM}/leads") and (new["path"], new["record"]) == (
                row["path"],
                row["record"],
            )
            assert int((row["path"].split("/") + [""] * 6)[5] or row["record"]) in mine
            assert new["details"]["sent"].get("cSalesperson") == row["details"]["sent"].get("cSalesperson")
        else:
            assert table in ("companies", "settings"), (table, row, new)  # a counter
    assert {t for t, _k in changed} >= {"crm_leads", "record_messages", "audit_log"}
    notes = {r["no"]: r["notes"] for r in _rows("SELECT no, notes FROM crm_leads")}
    for no, name in mine.items():
        said = "A new roof; he will call the sales admin; marc.tremblay; cc marc.other@else.example"
        assert notes[no] == f"Anonymized called. {said}", name
    assert _data(admin, waiting)[0]["Contact"] == "Marc Tremblay"


def test_the_variants_of_a_name_a_phone_and_an_email(admin):
    kept = "450 555-7133 ; zoe.d@q.example ; xz@q.example ; Astous ; 514 555-71330"
    said = [
        "Zoe Dastous", "ZOÉ D'ASTOUS", "D\u2019Astous", "Zoe\u0301", "D'Astous, Zoé", "l'avis d'Zoé D'Astous", "Z@Q.EXAMPLE",
        "514\u00a0555\u00a07133", "514.555.7133", "514/555/7133", "514\u2013555\u20137133", "+1 (514) 555-7133", "555-7133",
    ]  # fmt: skip
    no = _prospect(admin, cContactName="Zoé D'Astous", cEmail="z@q.example", cPhone="514-555-7133",
                   cNotes=" ; ".join([*said, kept]))  # fmt: skip
    _ok(admin.post(f"{CRM}/leads/{no}/messages", json={"cBody": "Zoé\nD'Astous & D\u2019Astous <b>"}), 201)
    _run_sql(
        "UPDATE record_messages SET body_html = body_html || ' D&rsquo;Astous <a href=\"mailto:z@q.example\">w</a>'"
    )
    _ok(admin.post(f"{URL}/lead/{no}/anonymize"))
    expected = ["Anonymized"] * len(said)
    expected[5] = "l'avis d'Anonymized"
    assert _ok(admin.get(f"{CRM}/leads/{no}"))["cNotes"] == " ; ".join([*expected, kept])
    [m] = _rows("SELECT body_html FROM record_messages WHERE kind = 'note'")
    assert m["body_html"] == "Anonymized<br> &amp; Anonymized &lt;b&gt; Anonymized <a>w</a>"


def test_only_the_rows_of_the_person_in_a_waiting_import(admin):
    rows = [
        "Same mail;;ZED@q.example;;",  # emptied
        "Same phone and name;zoe dastous;old@q.example;(514) 555-7133;",  # emptied: an older e-mail
        "Same phone alone;;;514.555.7133;",  # emptied
        "Shared phone;Paul Roy;paul@q.example;514 555-7133;Laval",  # only the phone
        "Shared mail;Paul Roy;zed@q.example;;Laval",  # only the e-mail
        "Quoted;Paul Roy;paul@q.example;;by zed@q.example",  # only the quote
        "Name alone;Zoé D'Astous;;;Sherbrooke",  # to check, as the next ones
        "Homonym;Zoé D'Astous;zoe@else.example;;Laval",
        "Homonym's phone;Zoé D'Astous;;450 555-7133;Laval",
        "A city;Paul Roy;paul@q.example;;Zoé D'Astous",
        "Code;Paul Roy;p@q.example;5145550000;zed",
    ]
    job = _upload(admin, "leads", LEADS_CSV, *rows, key="upload-1")
    before = _data(admin, job)
    no = _prospect(admin, cContactName="Zoé D'Astous", cEmail="zed@q.example", cPhone="514-555-7133")
    docs = _ok(admin.get(f"{URL}/lead/{no}"))["documents"]
    assert {d["column"]: d["count"] for d in docs} == {"lead": 3, "quote": 3, "check": 3}
    left = {x["table"]: x["count"] for x in _ok(admin.post(f"{URL}/lead/{no}/anonymize"))["left"]}
    # the three rows of the same name, the one with it as its city, the two with the phone or e-mail in its column
    assert left["import_rows"] == 6
    cells = [{**before[3], "Tél": ""}, {**before[4], "Courriel": ""}, {**before[5], "Ville": "by Anonymized"}]
    expected = [{}] * 3 + cells + before[6:]
    assert _data(admin, job) == expected
    [kept] = _rows("SELECT response FROM idempotency_keys WHERE key LIKE '%upload-1%'")
    assert [i["data"] for i in kept["response"]["rows"]["items"]] == expected
    counts = _ok(admin.post(f"/api/v1/imports/{job}/confirm"))["counts"]
    assert (counts["error"], counts["create"] + counts["flag"]) == (3, 8)  # the others are imported


def test_a_waiting_import_of_customers_and_contacts(admin):
    customers = {"Code": "cCode", "Nom": "cName", "Contact": "cContactName", "Mail": "cContactEmail", "Notes": "cNotes",
                 "Courriel": "cEmail"}  # fmt: skip
    a = _upload(
        admin, "customers", customers,
        "ZI1;Zed inc;Zed Zod;zed@q.example;Write to zed@q.example;info@zed.example",
        "ZI2;Zed Zod;Paul Roy;paul@q.example;;zed@q.example",
    )  # fmt: skip
    _ok(admin.post("/api/customers", json={"cCode": "ZI0", "cName": "Z", "cTaxGroup": "QC"}), 201)
    contacts = {"Client": "cCustomer", "Nom": "cName", "Courriel": "cEmail"}
    b = _upload(admin, "contacts", contacts, "ZI0;Zed Zod;zed@q.example", "ZI0;Zed Zod;zz@else.example")
    no = _prospect(admin, cContactName="Zed Zod", cEmail="zed@q.example")
    _ok(admin.post(f"{URL}/lead/{no}/anonymize"))
    one, two = _data(admin, a)
    assert one == {"Code": "ZI1", "Nom": "Zed inc", "Contact": "", "Mail": "", "Notes": "Write to Anonymized",
                   "Courriel": "info@zed.example"}  # fmt: skip
    assert two == {"Code": "ZI2", "Nom": "Zed Zod", "Contact": "Paul Roy", "Mail": "paul@q.example", "Notes": "",
                   "Courriel": ""}  # fmt: skip
    first, second = _data(admin, b)
    assert first == {} and second["Courriel"] == "zz@else.example"
    assert _ok(admin.post(f"/api/v1/imports/{a}/confirm"))["counts"]["create"] == 2  # both customers are imported


@pytest.mark.parametrize("holder", ["customer", "contact", "user", "lead", "nobody"])
def test_a_value_another_record_holds_stays_in_the_copies(admin, holder):
    """The e-mail and the phone are replaced in the other events only when no live record has them."""
    mail, phone = "shared@q.example", "514-555-7133"
    contact = {"cName": "Zed Zod", "cEmail": mail, "cPhone": "(514) 555 7133"}
    body = {"cCode": "HELD", "cName": "Zed Zod", "cTaxGroup": "QC", "cNotes": f"Write to {mail}", "contacts": [contact]}
    _ok(admin.post("/api/customers", json=body), 201)
    now = {**body, "cNotes": "", "contacts": [contact] if holder == "contact" else []}
    _ok(admin.put("/api/customers/HELD", json={**now, "cEmail": mail.upper() if holder == "customer" else ""}))
    if holder == "user":
        _user(admin, email=mail)
    if holder == "lead":
        _prospect(admin, cContactName="Other", cEmail=mail)
    no = _prospect(admin, cContactName="Zed Zod", cEmail=mail, cPhone=phone)
    _ok(admin.post(f"{URL}/lead/{no}/anonymize"))
    [made] = _rows("SELECT path, record, details FROM audit_log WHERE path = '/api/customers' AND record = 'HELD'")
    sent = made["details"]["sent"]
    assert (sent["cCode"], sent["cName"]) == ("HELD", "Zed Zod")  # the customer's own name is a business's
    gone = {"cName": "Anonymized", "cEmail": "Anonymized", "cPhone": "Anonymized"}
    if holder == "nobody":
        assert (sent["contacts"], sent["cNotes"]) == ([gone], "Write to Anonymized")
    elif holder == "contact":
        assert (sent["contacts"], sent["cNotes"]) == ([contact], body["cNotes"])
    else:  # the e-mail is held; the phone and the name with it are not: the phone is replaced
        assert sent["cNotes"] == body["cNotes"] and sent["contacts"][0]["cEmail"] == mail
        assert "7133" not in json.dumps(sent)


def test_the_file_of_a_prospect_never_selects_by_name_alone(admin):
    contacts = [{"cName": "Marc"}, {"cName": "Paul", "cEmail": "paul@q.example", "cPhone": "514-555-7133"}]
    _ok(
        admin.post("/api/customers", json={"cCode": "MARC", "cName": "Marc", "cTaxGroup": "QC", "contacts": contacts}),
        201,
    )
    no = _prospect(admin, cContactName="Marc", cEmail="marc@q.example", cPhone="514 555 7133")
    log = json.loads(admin.get(f"{URL}/lead/{no}/export").data)["auditLog"]
    assert {e["record"] for e in log if e["kind"] == "change"} == {str(no)}
    # a contact, as a prospect: the word is nobody's
    [k] = [p for p in _find(admin, "marc", "contact") if p["where"].startswith("MARC")]
    log = json.loads(admin.get(f"{URL}/contact/{k['ref']}/export").data)["auditLog"]
    assert {e["record"] for e in log} == {"MARC"}


def test_the_export_holds_only_the_data_of_the_person(admin):
    """A shared e-mail, an e-mail quoted in another lead's notes, a customer with two contacts: the content."""
    mine = _prospect(
        admin, cContactName="Zoé Zed", cEmail="info@acme.example", cPhone="5145557133", cNotes="Two floors"
    )
    paul = _prospect(
        admin, cContactName="Paul Roy", cEmail="info@acme.example", cPhone="4185550000", cNotes="Paul is ill"
    )
    _prospect(
        admin,
        cContactName="Ann Poe",
        cEmail="ann@poe.example",
        cNotes="Ann divorced; sent by zoe@old.example, 514 555-7133",
    )
    _ok(admin.put(f"{CRM}/leads/{mine}", json={"cEmail": "zoe@old.example"}))
    contacts = [
        {"cName": "Zoé Zed", "cEmail": "zoe@old.example", "cTitle": "Buyer"},
        {"cName": "Luc Third", "cEmail": "luc@third.example", "cPhone": "4185551234"},
    ]
    body = {"cCode": "CC", "cName": "Acme", "cTaxGroup": "QC", "cNotes": "Credit refused", "cEmail": "pay@acme.example",
            "contacts": contacts}  # fmt: skip
    _ok(admin.post("/api/customers", json=body), 201)
    [k] = _find(admin, "zoe@old", "contact")
    others = ("Paul", "4185550000", "Ann", "Luc", "third.example", "4185551234", "Credit", "pay@acme")

    def export(kind, ref):
        raw = admin.get(f"{URL}/{kind}/{ref}/export").data.decode()
        assert [w for w in others if w in raw] == [], kind
        x = io.BytesIO(admin.get(f"{URL}/{kind}/{ref}/export?format=xlsx").data)
        from openpyxl import load_workbook

        cells = " ".join(str(c) for ws in load_workbook(x) for r in ws.iter_rows(values_only=True) for c in r)
        assert [w for w in others if w in cells] == [], kind
        return json.loads(raw)["auditLog"]

    # the contact, whose e-mail the lead holds: only their own entry, of their own customer
    [event] = export("contact", k["ref"])
    assert event["details"] == {"sent": {"contacts": [contacts[0]]}} and event["record"] == "CC"
    # the lead, whose e-mail the contact holds: their own events, and the phone quoted by the other lead
    log = export("lead", mine)
    assert "Two floors" in json.dumps(log, ensure_ascii=False)
    [quoted] = [e for e in log if not e["record"]]
    assert quoted["details"] == {"sent": {"cNotes": "514 555-7133"}}
    assert (
        (quoted["path"], quoted["username"], quoted["ip"]) == ("", "", "")
        and quoted["at"]
        and quoted["event"] == "create"
    )
    # the contact gone, the e-mail is nobody else's: their entry of the customer, and the e-mail quoted
    _ok(admin.put("/api/customers/CC", json={**body, "contacts": contacts[1:]}))
    found = [e["details"]["sent"] for e in export("lead", mine) if not e["record"]]
    assert {"contacts": [contacts[0]]} in found and {"cNotes": "zoe@old.example, 514 555-7133"} in found
    assert len(found) == 2
    # a shared e-mail held by the other lead: no event of the other one
    _ok(admin.put(f"{CRM}/leads/{mine}", json={"cEmail": "info@acme.example", "cPhone": ""}))
    assert {e["record"] for e in export("lead", mine) if e["kind"] == "change"} == {str(mine)}
    assert paul != mine


def test_an_event_found_by_its_before_says_why(admin):
    no = _prospect(admin, cContactName="Zed Zod", cEmail="zed@q.example")
    c = _rows("SELECT company_id, account_id FROM audit_log ORDER BY id DESC LIMIT 1")[0]
    _run_sql(
        "INSERT INTO audit_log (at, username, kind, event, screen, method, path, record, status, ip, details, before, "
        "company_id, account_id) VALUES (now(), 'x', 'change', 'merge', 's', 'POST', '/x', 'A', 200, '', "
        '\'{"sent": {"cNotes": "secret"}}\', \'{"A": {"cName": "Acme", "cEmail": "zed@q.example"}}\', :c, :a)',
        c=c["company_id"],
        a=c["account_id"],
    )
    log = json.loads(admin.get(f"{URL}/lead/{no}/export").data)["auditLog"]
    assert [e["details"] for e in log if e["event"] == "merge"] == [{"before": {"A": {"cEmail": "zed@q.example"}}}]


def test_the_customer_and_its_other_contact_keep_their_audit_values(admin):
    """The own events of a contact: only the object that names them, even when another record has the same values."""
    both = {"cEmail": "info@acme.example", "cPhone": "4185551234"}
    contacts = [{"cName": "Zoé Zed", **both}, {"cName": "Luc Third", **both}]
    address = {"cCode": "MAIN", "cAddress1": "1 rue A", "cContact": "Ann Poe", "cPhone": "4185551234"}
    body = {"cCode": "CC", "cName": "Acme", "cTaxGroup": "QC", **both, "contacts": contacts, "addresses": [address]}
    _ok(admin.post("/api/customers", json=body), 201)
    q = "SELECT details->'sent' AS s FROM audit_log WHERE path = '/api/customers'"
    [k] = _find(admin, "zoé zed", "contact")
    left = _ok(admin.post(f"{URL}/contact/{k['ref']}/anonymize"))["left"]
    gone = {"cName": "Anonymized", "cEmail": "Anonymized", "cPhone": "Anonymized"}
    assert _rows(q)[0]["s"] == {**body, "contacts": [gone, contacts[1]]}
    assert {x["table"] for x in left} >= {"customers", "customers_contacts", "customers_addresses", "audit_log"}
    [a] = _find(admin, "ann poe", "shipto")
    _ok(admin.post(f"{URL}/shipto/{a['ref']}/anonymize"))
    address = {**address, "cContact": "Anonymized", "cPhone": "Anonymized"}
    assert _rows(q)[0]["s"] == {**body, "contacts": [gone, contacts[1]], "addresses": [address]}
    house = {
        "cCode": "WHP",
        "cNameFR": "W",
        "cManager": "Bob Wu",
        "cPhone": "4185551234",
        "cEmail": "info@acme.example",
    }
    _ok(admin.post("/api/warehouses", json=house), 201)
    [w] = _find(admin, "bob wu", "warehouse")
    _ok(admin.post(f"{URL}/warehouse/{w['ref']}/anonymize"))
    [sent] = _rows("SELECT details->'sent' AS s FROM audit_log WHERE path = '/api/warehouses' AND record = 'WHP'")
    assert sent["s"] == {**house, "cManager": "Anonymized", "cPhone": "Anonymized", "cEmail": "Anonymized"}


def test_a_deleted_activity_keeps_no_text(admin):
    no, other = (_prospect(admin, cContactName=n) for n in ("Zoé Zed", "Ann Poe"))
    for lead in (no, other):
        a = _ok(admin.post(f"{CRM}/leads/{lead}/activities", json={"cType": "CALL", "cSummary": "x"}), 201)["id"]
        _ok(admin.put(f"/api/v1/activities/{a}", json={"cSummary": "Zoé Zed is ill"}))
        _ok(admin.delete(f"/api/v1/activities/{a}"))
    left = _ok(admin.post(f"{URL}/lead/{no}/anonymize"))["left"]
    q = "SELECT details->'sent'->>'cSummary' AS s FROM audit_log WHERE path LIKE '/api/v1/activities/%' AND method = 'PUT'"
    assert [r["s"] for r in _rows(f"{q} ORDER BY id")] == ["Anonymized is ill", "Zoé Zed is ill"]
    assert {"table": "audit_log", "count": 1} in left  # the one of the other lead


def test_an_import_not_mapped_yet_is_only_listed(admin):
    import base64

    raw = base64.b64encode(b"Aa;Bb;Cc\nDeck;Zoe Zed;514 555-7133\nDoor;Paul;zoe@q.example\nWall;Ann;x\n").decode()
    job = _ok(admin.post("/api/v1/imports", json={"kind": "leads", "cFileName": "u.csv", "cContent": raw}), 201)["id"]
    before = _data(admin, job)
    no = _prospect(admin, cContactName="Zoé Zed", cEmail="zoe@q.example", cPhone="5145557133")
    [doc] = [d for d in _ok(admin.get(f"{URL}/lead/{no}"))["documents"] if d["table"] == "import_rows"]
    assert (doc["column"], doc["records"]) == ("check", ["u.csv / 2", "u.csv / 3"])
    left = _ok(admin.post(f"{URL}/lead/{no}/anonymize"))["left"]
    assert _data(admin, job) == before and {"table": "import_rows", "count": 2} in left


def test_what_is_left_is_told_by_place(admin):
    """Another record's notes are never changed, a view that searches the same name neither: the answer counts them."""
    said = "referred by zoe@q.example (514) 555-7133"
    other = _prospect(admin, cContactName="Ann Poe", cNotes=said)
    _ok(admin.post(f"{CRM}/leads/{other}/messages", json={"cBody": "Ask Zoé Zed"}), 201)
    view = {"screen": "crm.pipeline", "name": "Z", "filters": {"q": "Zoé Zed"}}
    _ok(admin.post("/api/v1/saved-views", json=view), 201)
    no = _prospect(admin, cContactName="Zoé Zed", cEmail="zoe@q.example", cPhone="5145557133", cNotes="Zoé Zed")
    docs = _ok(admin.get(f"{URL}/lead/{no}"))["documents"]
    assert [d["records"] for d in docs if (d["table"], d["column"]) == ("saved_views", "check")] == [["Z"]]
    left = {x["table"]: x["count"] for x in _ok(admin.post(f"{URL}/lead/{no}/anonymize"))["left"]}
    assert {t: left.get(t) for t in ("crm_leads", "record_messages", "saved_views")} == {
        "crm_leads": 1,
        "record_messages": 1,
        "saved_views": 1,
    }
    assert _ok(admin.get(f"{CRM}/leads/{other}"))["cNotes"] == said
    [v] = _rows("SELECT filters FROM saved_views")
    assert v["filters"] == {"q": "Zoé Zed"}
    alone = _prospect(admin, cContactName="Nobody Else", cEmail="alone@q.example", cPhone="4385550199")
    assert _ok(admin.post(f"{URL}/lead/{alone}/anonymize"))["left"] == []


@pytest.mark.parametrize(
    "contact, row, check",
    [
        ("Zoe Zed", "Deck;Zoe;zoe@q.example;;Laval", False),  # another name: only its e-mail goes
        ("Zoe Zed", "Deck;Zoe;;514 555-7133;Laval", False),
        ("Zoe Zed", "Deck;Zed Zoe;zoe@q.example;;Laval", True),  # the same words: not changed
        ("Zoe Zed", "Deck;Zed, Zoé;;;Laval", True),
        ("Marc", "Deck;Marc;;;Laval", True),
    ],
)
def test_the_import_rows_to_check_are_told_afterwards(admin, contact, row, check):
    job = _upload(admin, "leads", LEADS_CSV, row, "Wall;Ann Poe;ann@poe.example;;Laval")
    before = _data(admin, job)
    no = _prospect(admin, cContactName=contact, cEmail="zoe@q.example", cPhone="5145557133")
    [doc] = [d for d in _ok(admin.get(f"{URL}/lead/{no}"))["documents"] if d["table"] == "import_rows"]
    assert (doc["column"], doc["count"]) == ("check" if check else "quote", 1)
    left = _ok(admin.post(f"{URL}/lead/{no}/anonymize"))["left"]
    assert {"table": "import_rows", "count": 1} in left  # once, also when its text has the name or the e-mail
    after = _data(admin, job)
    assert after == before if check else after == [{**before[0], "Courriel": "", "Tél": ""}, before[1]]


def test_a_view_that_searches_a_name_of_one_word_is_told_afterwards(admin):
    for name, q in (("A", "marc"), ("B", "marcel")):
        view = {"screen": "crm.pipeline", "name": name, "filters": {"q": q}}
        _ok(admin.post("/api/v1/saved-views", json=view), 201)
    no = _prospect(admin, cContactName="Marc")
    assert _ok(admin.post(f"{URL}/lead/{no}/anonymize"))["left"] == [{"table": "saved_views", "count": 1}]


def test_the_events_of_a_user_keep_no_name_they_had(admin):
    """A change may send only some fields: the user name is not in it."""
    u = _user(admin, name="Jo Zyxel")
    other = _user(admin, name="Jo Qwertz")
    _ok(admin.put(f"/api/users/{u['id']}", json={"name": "Jo Qwertz", "lang": "fr"}))
    _ok(admin.put(f"/api/users/{u['id']}", json={"name": "Jo Qwertz", "email": "jo2@z.example"}))
    _ok(admin.put(f"/api/users/{other['id']}", json={"name": "Jo Qwertz"}))
    _deactivate(admin, u)
    _ok(admin.post(f"{URL}/user/{u['id']}/anonymize"))
    mine = _rows(
        "SELECT details, before, after FROM audit_log WHERE path LIKE :p OR details::text LIKE :n",
        p=f"/api/users/{u['id']}%",
        n=f"%anon-{u['id']}%",
    )
    assert len(mine) >= 4
    assert not [w for w in ("Zyxel", "Qwertz", "z.example", u["email"]) if w in json.dumps(mine, default=str)]
    kept = _rows("SELECT details->'sent' AS s FROM audit_log WHERE path = :p", p=f"/api/users/{other['id']}")
    assert kept[0]["s"]["name"] == "Jo Qwertz"  # another user of the same name


def test_the_retention_tells_once_what_is_left(admin, app, monkeypatch):
    contacts = [
        {"cName": "Zed Un", "cEmail": "z1@q.example"},
        {"cName": "Zed Deux", "cPhone": "514 555-7133"},
        {"cName": "Zed Trois", "cEmail": "z3@q.example"},
    ]
    body = {"cCode": "RC", "cName": "Acme", "cTaxGroup": "QC", "lActive": False, "contacts": contacts}
    _ok(admin.post("/api/customers", json=body), 201)
    _prospect(admin, cContactName="Ann", cNotes="by z1@q.example and (514) 555.7133")  # two of them: one row
    _prospect(admin, cContactName="Bob", cNotes="ask Zed Trois")
    svc = _service(app)
    calls, once = [], svc._left
    monkeypatch.setattr(svc, "_left", lambda *a, **k: calls.append(1) or once(*a, **k))
    done = _ok(admin.post(f"{URL}/retention/apply"))
    assert done["anonymized"] >= 3 and len(calls) == 1
    assert {"table": "crm_leads", "count": 2} in done["left"]
    assert _ok(admin.post(f"{URL}/retention/apply")) == {"ok": True, "anonymized": 0, "left": []}


def test_many_persons_are_looked_for_at_once(admin, app):
    from powererp import database
    from powererp.modules.privacy.matching import Person

    _prospect(admin, cContactName="Ann", cNotes="call 514-555-1499")
    phones = [f"514555{i:04d}" for i in range(1500)]
    person = Person.of([], [f"p{i}@q.example" for i in range(1500)], phones)
    svc = _service(app)
    with app.test_request_context(), database.owner_session():
        assert {x["table"]: x["count"] for x in svc._left(person, [])}["crm_leads"] == 1


def test_what_is_left_in_the_documents_of_the_warehouse(admin):
    """Free texts and contacts outside the CRM."""
    [c] = _rows("SELECT company_id FROM crm_leads UNION SELECT id FROM companies ORDER BY 1 LIMIT 1")
    places = {
        "stock_movements": "comment",
        "receptions": "comments",
        "purchase_orders": "buyer_name",
        "production_orders": "notes",
        "nonconformances": "description",
        "branches": "email",
    }
    for table, column in places.items():
        _run_sql(
            f"UPDATE {table} SET {column} = 'x zoe@q.example' WHERE id = (SELECT min(id) FROM {table} "
            "WHERE company_id = :c)",
            c=c["company_id"],
        )
    no = _prospect(admin, cContactName="Zoe Zed", cEmail="zoe@q.example")
    left = {x["table"]: x["count"] for x in _ok(admin.post(f"{URL}/lead/{no}/anonymize"))["left"]}
    rows = {t: _rows(f"SELECT count(*) AS n FROM {t} WHERE {c} LIKE '%zoe@q%'")[0]["n"] for t, c in places.items()}
    assert {t: left.get(t, 0) for t in places} == rows
    assert sum(rows.values()) >= 3


# how a phone is written in what the ERP kept: (the value, the key that holds it)
PHONE_FORMS = [
    ("5145557133", "cPhone"),
    ("514-555-7133", "cPhone"),
    ("(514) 555.7133", "cMobile"),
    ("+1 (514) 555-7133 poste 22", "cPhone"),
    ("1 514 555 7133 x204", "cPhone"),
    ("514/555/7133 #9", "cPhone"),
    ("Fax 514 555-7133", "cPhone"),
    ("51 45 55 71 33", "cPhone"),
    ("5 1 4 5 5 5 7 1 3 3", "cPhone"),
    ("514\u00a0555\u20117133", "cPhone"),
    ("514 - - - - 555 , , , , 7133", "cPhone"),
    ('514 "555" 7133', "cPhone"),
    ("514\n555\t7133", "cPhone"),
    ("514\u001f555\u000b7133", "cPhone"),
    ("call (514)    555 .. 7133 today", "cNotes"),
    ("call 1-514-555-7 1 3 3.", "cNotes"),
]


@pytest.mark.parametrize("value, key", PHONE_FORMS)
def test_every_form_of_a_phone_is_found_in_the_log(admin, value, key):
    no = _prospect(admin, cContactName="Zoe Zed", cPhone="514 555-7133")
    _run_sql(
        "INSERT INTO audit_log (at, username, kind, event, screen, method, path, record, status, ip, details, "
        "company_id, account_id) SELECT now(), 'x', 'change', 'edit', 's', 'PUT', '/api/things/1', 'T1', 200, '', "
        "CAST(:d AS jsonb), company_id, account_id FROM audit_log WHERE company_id IS NOT NULL ORDER BY id DESC LIMIT 1",
        d=json.dumps({"sent": {"cContactName": "Zoe Zed", key: value}}),
    )
    assert "/api/things/1" in {e["path"] for e in _ok(admin.get(f"{URL}/lead/{no}"))["recentEvents"]} or key == "cNotes"
    _ok(admin.post(f"{URL}/lead/{no}/anonymize"))
    [e] = _rows("SELECT details->'sent' AS s FROM audit_log WHERE path = '/api/things/1'")
    assert "Anonymized" in e["s"][key] and "555" not in e["s"][key]


def test_digits_of_other_values_are_not_read_as_a_phone():
    """The filter of the log: thousands of quantities and codes hold the ten digits in order, not one after the other."""
    from powererp.modules.privacy.matching import Person, phones_sql

    find = f"SELECT count(*) AS n FROM (SELECT lower(CAST(:d AS jsonb)::text) AS t) x WHERE {phones_sql('x.t')}"
    params = Person.of([], [], ["514 555-7133"]).sql_phones
    for doc, n in (
        ({"cPhone": "514 555-7133"}, 1),
        ({"a": ["514", "555", "7133"]}, 0),
        ({"dQty": 514, "dPrice": 5557133}, 0),
        ({"cItem": "a5b1c4", "lines": [{"dQty": 555}, {"dQty": 7133}]}, 0),
    ):
        assert _rows(find, d=json.dumps(doc), **params) == [{"n": n}], doc


def test_one_rule_for_a_phone_in_python_and_in_sql(admin):
    from powererp.modules.privacy.matching import phone_sql
    from powererp.modules.sales.normalize import normalize_phone

    values = [v for v, _key in PHONE_FORMS] + [
        "555-7133",
        "555-713 x22",
        "12 ext 3",
        "x5145557133",
        "#514 555 7133",
        "",
    ]
    values += ["514 555-7133 ext. 22 / 23", "extension 514-555-7133", "Exterior 514 555 7133 poste: 4 "]
    for v in values:
        assert _rows(f"SELECT {phone_sql('CAST(:v AS text)')} AS p", v=v) == [{"p": normalize_phone(v)}], v


def test_a_form_opened_before_cannot_write_the_data_back(admin):
    no = _prospect(admin, cContactName="Zed Zod", cEmail="zed@q.example", cNotes="Zed")
    form = _ok(admin.get(f"{CRM}/leads/{no}"))
    _ok(admin.post(f"{URL}/lead/{no}/anonymize"))
    before = _rows("SELECT * FROM crm_leads")
    r = admin.put(f"{CRM}/leads/{no}", json=form)
    assert (r.status_code, r.get_json()["error"]) == (409, "stale_version")
    assert _rows("SELECT * FROM crm_leads") == before and before[0]["version"] == form["iVersion"] + 1


def test_a_contact_with_an_ordinary_name_changes_no_other_record(admin):
    """The same rule for the contacts: only the events of their customer, or with their e-mail or phone."""
    for code in ("SALES", "OTHER"):
        contacts = [{"cName": "Sales", "cPhone": "514-555-7133" if code == "SALES" else ""}]
        body = {"cCode": code, "cName": "Sales", "cTaxGroup": "QC", "contacts": contacts}
        _ok(admin.post("/api/customers", json=body), 201)
    _ok(admin.post(f"{CRM}/teams", json={"cCode": "SALES", "cDescFR": "Sales"}), 201)
    q = "SELECT id, path, record, details FROM audit_log WHERE method = 'POST' ORDER BY id"
    before = _rows(q)
    [k] = [p for p in _find(admin, "sales", "contact") if p["where"].startswith("SALES")]
    _ok(admin.post(f"{URL}/contact/{k['ref']}/anonymize"))
    after = _rows(q)[: len(before)]
    [(was, now)] = [(a, b) for a, b in zip(before, after, strict=True) if a != b]
    was["details"]["sent"]["contacts"] = [{"cName": "Anonymized", "cPhone": "Anonymized"}]
    assert now == was and now["record"] == "SALES"


def test_a_user_name_inside_another_one(admin):
    """marc is not in marc.tremblay, and a code that is the same word as a user name is not the user."""
    ids = {}
    for u in ("marc", "marc.tremblay"):
        ids[u] = _user(admin, username=u)
    _ok(admin.post("/api/customers", json={"cCode": "MARC", "cName": "Marc", "cTaxGroup": "QC"}), 201)
    no = _prospect(admin, cContactName="X Y")
    [r] = _rows("SELECT id, company_id FROM crm_leads WHERE no = :no", no=no)
    said = "Assigned to marc.tremblay by marc; jean-marc, marc@x.example, d'marc."
    _run_sql(
        "INSERT INTO record_messages (company_id, res_model, res_id, kind, body_html) VALUES (:c, 'crm_leads', :i, 'system', :b)",
        c=r["company_id"],
        i=r["id"],
        b=said,
    )
    before = _rows("SELECT * FROM audit_log WHERE record = 'MARC'")
    _deactivate(admin, ids["marc"])
    _ok(admin.post(f"{URL}/user/{ids['marc']['id']}/anonymize"))
    [m] = _rows("SELECT body_html FROM record_messages WHERE res_id = :i AND kind = 'system'", i=r["id"])
    assert m["body_html"] == said.replace("by marc;", f"by anon-{ids['marc']['id']};")
    assert _rows("SELECT * FROM audit_log WHERE record = 'MARC'") == before and before
    assert _rows("SELECT 1 FROM users WHERE username = 'marc.tremblay'")


def test_the_notes_of_a_web_lead_are_replaced_whole(admin):
    """No copy of the prospect's message is kept to tell it from what the staff added: all the notes go."""
    no = _prospect(admin, cContactName="Zed Zod", cNotes="x")
    _run_sql("UPDATE crm_leads SET created_by = 'web', notes = 'My message' || chr(10) || 'staff: quoted 1200'")
    _ok(admin.post(f"{URL}/lead/{no}/anonymize"))
    assert _ok(admin.get(f"{CRM}/leads/{no}"))["cNotes"] == "Anonymized"


def test_anonymize_waits_for_an_activity_being_done(admin):
    """The lead is locked before its activities, as "done" does: no deadlock, both finish."""
    import threading
    import time

    from sqlalchemy import text

    from powererp import database

    no = _prospect(admin, cContactName="Zed Person", cEmail="z@q.example")
    a = _ok(admin.post(f"{CRM}/leads/{no}/activities", json={"cType": "CALL", "cSummary": "Call Zed Person"}), 201)
    out = {}
    with database.engine.connect() as con, con.begin():
        con.execute(text("SELECT 1 FROM crm_leads WHERE no = :n FOR UPDATE"), {"n": no})
        job = threading.Thread(target=lambda: out.update(r=admin.post(f"{URL}/lead/{no}/anonymize")))
        job.start()
        time.sleep(1)
        assert job.is_alive()  # it waits
        con.execute(text("UPDATE activities SET feedback = feedback WHERE id = :i"), {"i": a["id"]})
    job.join(30)
    assert out["r"].status_code == 200, out["r"].get_json()
    assert _rows("SELECT contact_name AS n FROM crm_leads") == [{"n": ""}]


def test_a_failure_in_the_middle_changes_nothing(admin, monkeypatch):
    from powererp.modules.privacy.leads import LeadPersons
    from powererp.modules.privacy.service import PrivacyService

    no = _prospect(admin, cContactName="Zed Zod", cEmail="zed@q.example", cNotes="Zed")
    _ok(admin.post(f"{CRM}/leads/{no}/messages", json={"cBody": "Zed"}), 201)
    _upload(admin, "leads", LEADS_CSV, "Deck;Zed Zod;zed@q.example;;")

    def fail(*_a, **_k):
        raise RuntimeError("in the middle")

    before = _dump()
    for owner, step in ((LeadPersons, "_audit"), (LeadPersons, "_lead"), (PrivacyService, "_scrub_log")):
        with monkeypatch.context() as m:
            m.setattr(owner, step, fail)
            with pytest.raises(RuntimeError):
                admin.post(f"{URL}/lead/{no}/anonymize")
        now = _dump()
        assert {k: now.get(k) for k in before} == before, step
    _ok(admin.post(f"{URL}/lead/{no}/anonymize"))
    assert _named_in(("zed zod", "zed@q")) == set()


def test_a_search_with_too_many_prospects_says_so(admin):
    no = _prospect(admin, cContactName="Many 000")
    columns = [
        r["column_name"]
        for r in _rows(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'crm_leads' AND is_generated = 'NEVER' "
            "AND table_schema = current_schema() AND column_name NOT IN ('id', 'no', 'contact_name')"
        )
    ]
    cols = ", ".join(f'"{c}"' for c in columns)

    def more(first, last):
        _run_sql(
            f"INSERT INTO crm_leads (no, contact_name, {cols}) SELECT 50000 + g, 'Many ' || g, {cols} "
            f"FROM crm_leads, generate_series({first}, {last}) g WHERE no = :no",
            no=no,
        )

    more(1, 199)
    r = _ok(admin.get(f"{URL}/search?q=many"))
    assert (len(r["items"]), r["more"]) == (200, False)
    more(200, 200)
    r = _ok(admin.get(f"{URL}/search?q=many"))
    assert (len(r["items"]), r["more"]) == (200, True)
    assert _ok(admin.get(f"{URL}/search?q=x")) == {"items": [], "more": False}
