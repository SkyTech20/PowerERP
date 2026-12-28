"""Branches API and the branch of the documents (docs/decisions/0038 sections 1, 3, 5 and 7): the branches of the
account's companies, the main branch rules, the delete refused while something names the branch, the limit
max_branches (SaaS only), branch_id on the documents, warehouses and movements, and the doc_prefix of the numbers."""

import pytest
from conftest import new_po, new_reception
from sqlalchemy import select, text, update

from powererp import database
from powererp.models import Branch, User, UserBranch, UserCompany

NEW = {"code": "QC", "name": "Québec", "address1": "12 rue Saint-Jean", "city": "Québec", "province": "QC",
       "postalCode": "G1R 1N8", "docPrefix": "QC", "timezone": None, "isMain": False, "active": True}  # fmt: skip


def main_branch(admin):
    [b] = [b for b in admin.get("/api/branches").get_json()["items"] if b["isMain"] and b["code"] == "MAIN"]
    return b


def create(admin, **over):
    body = {**NEW, "companyId": main_branch(admin)["companyId"], **over}
    r = admin.post("/api/branches", json=body)
    assert r.status_code == 201, r.get_json()
    return r.get_json()


def branch_of(table, where, **params):
    with database.session_scope() as s:
        return s.execute(text(f"SELECT branch_id FROM {table} WHERE {where}"), params).scalar_one()


@pytest.fixture
def saas(monkeypatch):
    """SaaS mode with a base plan that opens `master` (the module gate, decision 0038 §5) and sets no limit."""
    from test_companies import subscribe

    subscribe({})
    monkeypatch.setenv("ERP_TENANCY", "saas")


def test_the_list_gives_the_main_branch_of_the_company(admin):
    r = admin.get("/api/branches")
    assert r.status_code == 200
    page = r.get_json()
    assert set(page) == {"total", "page", "size", "items"} and page["total"] == 1
    b = page["items"][0]
    assert (b["code"], b["isMain"], b["active"], b["docPrefix"]) == ("MAIN", True, True, "")
    assert admin.get(f"/api/branches/{b['id']}").get_json() == b


def test_a_new_branch_answers_the_contract(admin):
    main = main_branch(admin)
    b = create(admin)
    assert b == {**NEW, "id": b["id"], "companyId": main["companyId"], "address2": "", "country": "CA",
                 "phone": "", "email": "", "iVersion": 1}  # fmt: skip
    assert admin.get(f"/api/branches?companyId={main['companyId']}&active=true").get_json()["total"] == 2
    assert admin.get("/api/branches?q=saint-j").get_json()["total"] == 1
    assert admin.get("/api/branches?companyId=999999").get_json()["total"] == 0
    # without companyId: the company of the request
    r = admin.post("/api/branches", json={**NEW, "code": "MTL"})
    assert r.status_code == 201 and r.get_json()["companyId"] == main["companyId"]


@pytest.mark.parametrize(
    "change, error",
    [
        ({"code": ""}, ("required", "code")),
        ({"code": "Q C"}, ("invalid_value", "code")),
        ({"name": ""}, ("required", "name")),
        ({"docPrefix": "qc"}, ("invalid_value", "docPrefix")),
        ({"docPrefix": "TOOLONG"}, ("invalid_value", "docPrefix")),
        ({"timezone": "Europe/Paris"}, ("invalid_choice", "timezone")),
        ({"province": "ZZ"}, ("invalid_choice", "province")),
        ({"email": "nope"}, ("invalid_value", "email")),
        ({"companyId": 999999}, ("unknown_ref", "companyId")),
        ({"companyId": "abc"}, ("invalid_value", "companyId")),
    ],
)
def test_a_branch_is_checked(admin, change, error):
    r = admin.post("/api/branches", json={**NEW, **change})
    assert r.status_code == 422 and (r.get_json()["error"], r.get_json()["field"]) == error


def test_the_code_is_unique_in_the_company(admin):
    create(admin)
    r = admin.post("/api/branches", json={**NEW, "code": "qc"})
    assert r.status_code == 409 and r.get_json() == {"error": "duplicate", "field": "code"}
    # the same code in another company is another branch
    other = admin.post("/api/companies", json={"code": "HOLD", "name": "Gestion"}).get_json()["id"]
    assert admin.post("/api/branches", json={**NEW, "companyId": other}).status_code == 201


def test_the_main_branch_stays_active_and_main(admin):
    main = main_branch(admin)
    r = admin.put(f"/api/branches/{main['id']}", json={"active": False})
    assert r.status_code == 409 and r.get_json() == {"error": "main_branch", "field": "active"}
    r = admin.put(f"/api/branches/{main['id']}", json={"isMain": False})
    assert r.status_code == 409 and r.get_json() == {"error": "main_branch", "field": "isMain"}
    assert admin.delete(f"/api/branches/{main['id']}").status_code == 409
    # another branch made main takes the flag over
    b = create(admin)
    r = admin.put(f"/api/branches/{b['id']}", json={"isMain": True})
    assert r.status_code == 200 and r.get_json()["isMain"] is True
    assert admin.get(f"/api/branches/{main['id']}").get_json()["isMain"] is False
    r = admin.put(f"/api/branches/{main['id']}", json={"companyId": 999999})
    assert r.status_code == 422 and r.get_json()["field"] == "companyId"


def test_an_edit_keeps_what_is_not_sent(admin):
    b = create(admin)
    r = admin.put(f"/api/branches/{b['id']}", json={"city": "Lévis", "timezone": "America/Toronto"})
    assert r.status_code == 200 and r.get_json() == {
        **b, "city": "Lévis", "timezone": "America/Toronto", "iVersion": b["iVersion"] + 1}  # fmt: skip
    assert admin.put("/api/branches/999999", json={"city": "x"}).status_code == 404


def test_a_branch_named_by_a_warehouse_is_not_deleted(admin):
    b = create(admin)
    unused = create(admin, code="SPARE")
    assert admin.delete(f"/api/branches/{unused['id']}").status_code == 204
    assert admin.get(f"/api/branches/{unused['id']}").status_code == 404
    with database.session_scope() as s:
        s.execute(text("UPDATE warehouses SET branch_id = :b WHERE lower(code) = 'ent-01'"), {"b": b["id"]})
    r = admin.delete(f"/api/branches/{b['id']}")
    assert r.status_code == 409 and r.get_json()["error"] == "in_use"
    assert admin.delete("/api/branches/999999").status_code == 404


def test_the_documents_are_in_the_branch_of_the_request(admin, client):
    main = main_branch(admin)
    b = create(admin)
    new_po(client, "990001")  # the API key: the company's main branch
    assert branch_of("purchase_orders", "po_no = :n", n="990001") == main["id"]
    # the tab works in the branch QC (X-Branch): its stock count is QC's
    r = admin.post("/api/stock-counts", json={"cWarehouse": "ENT-01"}, headers={"X-Branch": str(b["id"])})
    assert r.status_code == 201, r.get_json()
    assert branch_of("stock_counts", "no = :n", n=r.get_json()["iNo"]) == b["id"]
    r = admin.post("/api/stock-counts", json={"cWarehouse": "ENT-01"}, headers={"X-Branch": "999999"})
    assert r.status_code == 403 and r.get_json()["error"] == "context_forbidden"


def test_a_movement_is_in_the_branch_of_its_warehouse(admin, client):
    b = create(admin)
    with database.session_scope() as s:
        s.execute(text("UPDATE warehouses SET branch_id = :b WHERE lower(code) = 'ent-01'"), {"b": b["id"]})
    m = {"cType": "IN", "cProduct": "TUBE-T8", "dQty": "1", "cWarehouse": "ENT-01", "cLocation": "B-01-02-A",
         "dUnitCost": "40", "dDate": "2026-11-23"}  # fmt: skip
    r = client.post("/api/stock-movements", json=m)  # made in the main branch, into a warehouse of QC
    assert r.status_code == 201, r.get_json()
    assert branch_of("stock_movements", "no = :n", n=r.get_json()["iNo"]) == b["id"]


def test_the_branch_prefix_goes_in_front_of_the_company_numbers(admin, client):
    main = main_branch(admin)
    assert admin.put(f"/api/branches/{main['id']}", json={"docPrefix": "MTL"}).status_code == 200
    body = {"cCustomer": "HOTEL-LAURIER", "dDate": "2026-11-23", "lines": [{"cProduct": "TUBE-T8", "dQty": "1"}]}
    no = client.post("/api/sales-invoices", json=body).get_json()["iNo"]
    r = client.post(f"/api/sales-invoices/{no}/post")
    assert r.status_code == 200, r.get_json()
    first = r.get_json()["cInvoiceNo"]
    assert first.startswith("MTL-") and first[4:].isdigit()
    # the series stays the company's: the next one, without a prefix, goes on after it
    assert admin.put(f"/api/branches/{main['id']}", json={"docPrefix": ""}).status_code == 200
    no = client.post("/api/sales-invoices", json=body).get_json()["iNo"]
    assert client.post(f"/api/sales-invoices/{no}/post").get_json()["cInvoiceNo"] == str(int(first[4:]) + 1)


def only_in(login, branch, perms):
    """A sub-user that works only in that branch of its company."""
    user = login(perms)
    with database.session_scope() as s:
        uid = s.scalar(select(User.id).where(User.username == "u1"))
        account = s.scalar(select(User.account_id).where(User.id == uid))
        s.execute(update(User).where(User.id == uid).values(all_companies=False))
        s.add(UserCompany(account_id=account, user_id=uid, company_id=branch["companyId"], all_branches=False))
        s.flush()
        s.add(UserBranch(user_id=uid, company_id=branch["companyId"], branch_id=branch["id"]))
    return user


def test_a_number_of_another_branch_is_taken_for_the_whole_company(admin, client, login):
    b = create(admin)
    assert new_po(client, "990100").status_code == 201  # the main branch
    assert new_reception(client, "990101").status_code == 201
    user = only_in(login, b, ["pur.po:view", "pur.po:create", "pur.receptions:view", "pur.receptions:create"])
    assert user.get("/api/purchase-orders/990100").status_code == 404  # not one of its branches
    r = new_po(user, "990100")
    assert (r.status_code, r.get_json()) == (409, {"error": "duplicate", "field": "cPO"})
    r = new_reception(user, "990101")
    assert (r.status_code, r.get_json()) == (409, {"error": "duplicate", "field": "NoReception"})
    assert branch_of("purchase_orders", "po_no = :n", n="990100") != b["id"]  # left as it was


def test_a_document_is_numbered_with_the_prefix_of_its_own_branch(admin):
    main = main_branch(admin)
    b = create(admin)  # docPrefix QC
    assert admin.put(f"/api/branches/{main['id']}", json={"docPrefix": "MTL"}).status_code == 200
    body = {"cCustomer": "HOTEL-LAURIER", "dDate": "2026-11-23", "lines": [{"cProduct": "TUBE-T8", "dQty": "1"}]}
    no = admin.post("/api/sales-invoices", json=body, headers={"X-Branch": str(main["id"])}).get_json()["iNo"]
    # posted by someone working in QC: the invoice is MTL's, so is its number
    r = admin.post(f"/api/sales-invoices/{no}/post", headers={"X-Branch": str(b["id"])})
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["cInvoiceNo"].startswith("MTL-")


def test_single_tenancy_has_no_branch_limit(admin):
    for code in ("B1", "B2", "B3"):
        create(admin, code=code)


def test_saas_refuses_a_branch_over_the_plans_limit(admin, saas):
    r = admin.post("/api/branches", json=NEW)
    assert r.status_code == 409
    assert r.get_json() == {"error": "limit_reached", "field": "max_branches", "detail": {"limit": 1, "used": 1}}
    off = admin.post("/api/branches", json={**NEW, "active": False})
    assert off.status_code == 201, off.get_json()
    r = admin.put(f"/api/branches/{off.get_json()['id']}", json={"active": True})
    assert r.status_code == 409 and r.get_json()["field"] == "max_branches"
    # an edit that does not reactivate goes through over the limit
    assert admin.put(f"/api/branches/{off.get_json()['id']}", json={"city": "Lévis"}).status_code == 200
    from test_companies import subscribe

    subscribe({"max_branches": 2})
    assert admin.put(f"/api/branches/{off.get_json()['id']}", json={"active": True}).status_code == 200
    assert admin.post("/api/branches", json={**NEW, "code": "MTL"}).status_code == 409


def test_a_deleted_branch_leaves_no_default_behind(admin):
    b = create(admin)
    with database.session_scope() as s:
        s.execute(update(Branch).where(Branch.id == b["id"]).values(timezone="America/Halifax"))
    assert admin.delete(f"/api/branches/{b['id']}").status_code == 204
    with database.session_scope() as s:
        assert s.execute(select(Branch.id).where(Branch.id == b["id"])).first() is None


# ---------------------------------------------------------------- limits (decision 0038 §8, test 7)
def _signed_in(app):
    from conftest import ADMIN_PASSWORD

    c = app.test_client()
    assert c.post("/api/auth/login", json={"username": "admin", "password": ADMIN_PASSWORD}).status_code == 200
    return c


def test_two_branches_created_at_once_at_the_limit_minus_one(app, monkeypatch):
    """The account row is locked before the count: one creation gets the last place, the other 409."""
    import threading

    from test_companies import subscribe

    clients = [_signed_in(app), _signed_in(app)]  # signed in before SaaS: the login is by e-mail there
    subscribe({"max_branches": 2})  # the main branch is the first
    monkeypatch.setenv("ERP_TENANCY", "saas")
    start, answers = threading.Barrier(2), {}

    def create_one(i):
        start.wait()
        r = clients[i].post("/api/branches", json={**NEW, "code": f"C{i}", "docPrefix": f"C{i}"})
        answers[i] = (r.status_code, r.get_json())

    threads = [threading.Thread(target=create_one, args=(i,)) for i in (0, 1)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    statuses = sorted(status for status, _body in answers.values())
    assert statuses == [201, 409], answers
    [refused] = [body for status, body in answers.values() if status == 409]
    assert refused == {"error": "limit_reached", "field": "max_branches", "detail": {"limit": 2, "used": 2}}
    with database.session_scope() as s:
        assert s.execute(text("SELECT count(*) FROM branches WHERE code IN ('C0', 'C1')")).scalar_one() == 1


def test_over_the_limit_after_a_downgrade_a_creation_is_refused_and_an_edit_goes_through(admin, monkeypatch):
    from sqlalchemy import update as sql_update
    from test_companies import subscribe

    from powererp.models import AccountSubscription

    subscribe({"max_branches": 3})
    monkeypatch.setenv("ERP_TENANCY", "saas")
    one, two = create(admin, code="B1", docPrefix="B1"), create(admin, code="B2", docPrefix="B2")
    with database.session_scope() as s:  # the plan changes to one branch: the account keeps its three
        s.execute(sql_update(AccountSubscription).values(limits={"max_branches": 1}))
    r = admin.post("/api/branches", json={**NEW, "code": "B3", "docPrefix": "B3"})
    assert r.get_json() == {"error": "limit_reached", "field": "max_branches", "detail": {"limit": 1, "used": 3}}
    r = admin.put(f"/api/branches/{one['id']}", json={"city": "Lévis", "name": "Lévis"})
    assert r.status_code == 200 and r.get_json()["city"] == "Lévis"
    assert admin.put(f"/api/branches/{two['id']}", json={"active": False}).status_code == 200  # down to two
    r = admin.put(f"/api/branches/{two['id']}", json={"active": True})  # still over: not reactivated
    assert r.get_json() == {"error": "limit_reached", "field": "max_branches", "detail": {"limit": 1, "used": 2}}
    assert admin.get(f"/api/branches/{one['id']}").status_code == 200
