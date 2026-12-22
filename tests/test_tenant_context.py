"""The tenant of a request (docs/decisions/0038 §2): X-Company / X-Branch checked against what the caller may use,
and every Store read / write kept on that company. A second company of the same account and a second account are
written straight in the database (their screens come with T4 / T7)."""

import pytest
from sqlalchemy import select, update

from powererp import database
from powererp.core import tenant
from powererp.models import Account, Branch, Company, User, UserCompany


def _company(account_id, code):
    """A company with its main branch; returns (company id, branch id)."""
    with database.session_scope() as s:
        c = Company(account_id=account_id, code=code, name=f"Company {code}")
        s.add(c)
        s.flush()
        b = Branch(company_id=c.id, code="HQ", name="Head office", is_main=True)
        s.add(b)
        s.flush()
        return c.id, b.id


@pytest.fixture
def main():
    with database.unit_of_work():
        return tenant.current()


@pytest.fixture
def second(main):
    """A second company of the same account (company id, its main branch id)."""
    return _company(main.account_id, "SECOND")


@pytest.fixture
def other_account():
    """A company of another account (company id, branch id)."""
    with database.session_scope() as s:
        a = Account(name="Other account")
        s.add(a)
        s.flush()
        account = a.id
    return _company(account, "OTHER")


def codes(c, **headers):
    r = c.get("/api/categories?size=500", headers=headers)
    assert r.status_code == 200, r.get_json()
    return {row["cCode"] for row in r.get_json()["items"]}


def test_headers_switch_the_company_and_each_company_sees_only_its_rows(admin, main, second):
    company, branch = second
    assert "BOUL" in codes(admin)  # no header: the main company, as before
    assert "BOUL" in codes(admin, **{"X-Company": str(main.company_id)})
    assert codes(admin, **{"X-Company": str(company)}) == set()  # master data is never shared
    r = admin.post("/api/categories", json={"cCode": "ONLY2", "cDescFR": "x"}, headers={"X-Company": str(company)})
    assert r.status_code == 201, r.get_json()
    assert codes(admin, **{"X-Company": str(company), "X-Branch": str(branch)}) == {"ONLY2"}
    assert "ONLY2" not in codes(admin)
    # the same code in the main company does not collide with the second one's
    assert admin.post("/api/categories", json={"cCode": "ONLY2", "cDescFR": "y"}).status_code == 201
    assert admin.get("/api/categories/ONLY2", headers={"X-Company": str(company)}).get_json()["cDescFR"] == "x"


def test_a_company_or_branch_outside_the_caller_is_context_forbidden(admin, main, second, other_account):
    company, branch = second
    for headers in (
        {"X-Company": str(other_account[0])},  # another account
        {"X-Branch": str(other_account[1])},
        {"X-Company": str(main.company_id), "X-Branch": str(branch)},  # a branch of another company
        {"X-Company": "999999999"},
        {"X-Company": "MAIN"},  # ids only
    ):
        r = admin.get("/api/categories", headers=headers)
        assert (r.status_code, r.get_json()) == (403, {"error": "context_forbidden"}), headers


def test_a_sub_user_works_only_in_its_companies(admin, login, main, second):
    company, branch = second
    user = login(["inv.setup:view"])
    username = "u1"  # the first user of the login fixture
    with database.session_scope() as s:
        uid = s.scalar(select(User.id).where(User.username == username))
        s.execute(update(User).where(User.id == uid).values(all_companies=False))
        s.add(UserCompany(account_id=main.account_id, user_id=uid, company_id=company, all_branches=True))
    admin.post("/api/categories", json={"cCode": "SUBCAT", "cDescFR": "x"}, headers={"X-Company": str(company)})
    assert codes(user) == {"SUBCAT"}  # no header: its only company
    r = user.get("/api/categories", headers={"X-Company": str(main.company_id)})
    assert (r.status_code, r.get_json()) == (403, {"error": "context_forbidden"})
    with database.session_scope() as s:  # its last company removed: no branch left
        s.query(UserCompany).filter(UserCompany.user_id == uid).delete()
    r = user.get("/api/categories")
    assert (r.status_code, r.get_json()) == (403, {"error": "no_branch"})
    assert user.get("/api/auth/me").status_code == 200  # the login still works


def test_the_api_key_of_a_single_deployment_stays_on_the_first_company(client, second):
    assert "BOUL" in codes(client, **{"X-Company": str(second[0])})  # headers ignored: one client per deployment


def test_an_inactive_branch_cannot_be_chosen(admin, second):
    company, branch = second
    with database.session_scope() as s:
        b = Branch(company_id=company, code="OLD", name="Closed", active=False)
        s.add(b)
        s.flush()
        old = b.id
    r = admin.get("/api/categories", headers={"X-Branch": str(old)})
    assert (r.status_code, r.get_json()) == (403, {"error": "context_forbidden"})
    assert admin.get("/api/categories", headers={"X-Branch": str(branch)}).status_code == 200
    with database.session_scope() as s:  # the company's only branch closed: nothing left in it
        s.execute(update(Branch).where(Branch.id == branch).values(active=False))
    r = admin.get("/api/categories", headers={"X-Company": str(company)})
    assert (r.status_code, r.get_json()) == (403, {"error": "no_branch"})
