"""PowerERP is SaaS only (docs/decisions/0044-saas-only.md, wave 8; UI tests A-07 and B-10).

- No company empties or replaces its data from the screens: POST /api/reset, POST /api/clear and GET /api/demo are gone
  (tests/test_demo_scenarios.py checks the 404); the life cycle stays internal (start-up seed, ERP_RESEED, tests).
- The onboarding's demo first session loads the demo data only into a company that holds no business data yet
  (409 demo_needs_empty_company otherwise, nothing loaded), and the company keeps its own identity: the header of its
  documents (name, address, NEQ...) and its tax registration numbers, never "Érablière Démo inc." and its numbers.
- The backups are platform operations: in SaaS mode a company administrator gets 403 on every backup route.
"""

from __future__ import annotations

import pytest
from sqlalchemy import update
from test_signup import online, rows_of, sign_up  # noqa: F401 (the fixture `online`)

from powererp import database
from powererp.core.errors import AppError
from powererp.models import Account, Company, User
from powererp.modules.system import DataLifecycle

DEMO_NAME = "Érablière Démo"
STEPS = (
    ("company", {"name": "Érablière Nord inc.", "province": "QC", "timezone": "America/Toronto"}),
    ("needs", {"needs": ["inventory"], "industry": "retail", "staffRange": "2-5"}),
    ("plan", {"choice": "free"}),
)


def _to_first_session(c):
    for step, payload in STEPS:
        r = c.put(f"/api/account/onboarding/{step}", json=payload)
        assert r.status_code == 200, (step, r.get_json())


# ---------------------------------------------------------------- B-10: the demo keeps the company's identity
def test_the_demo_first_session_keeps_the_company_identity(online):  # noqa: F811
    c, out, _token = sign_up(online)
    cid = out["company"]["id"]
    _to_first_session(c)
    own = {"cName": "Érablière Nord inc.", "cAddress1": "12, rang Nord", "cCity": "Lévis", "cNEQ": "1234567890"}
    r = c.put("/api/admin/company", json=own)
    assert r.status_code == 200, r.get_json()
    r = c.put("/api/account/onboarding/first_session", json={"choice": "demo"})
    assert r.status_code == 200, r.get_json()
    assert rows_of("products", cid) and rows_of("customers", cid)  # the demo data is there
    me = c.get("/api/company").get_json()
    assert {k: me[k] for k in own} == own
    assert me["cProvince"] == "QC" and me["cEmail"] == out["user"]["email"]  # from the sign-up
    assert me["cWebsite"] == "" and me["cPhone"] == "" and me["cInvoiceNoteFR"] == ""  # nothing of the demo company
    assert me["taxNumbers"] == []  # the demo company's GST / QST numbers are not the account's
    # a document of the demo data prints the account's name, not the demo company's
    invoices = c.get("/api/sales-invoices?size=5").get_json()["items"]
    assert invoices
    html = c.get(f"/api/sales-invoices/{invoices[0]['iNo']}/print").get_data(as_text=True)
    assert "Érablière Nord inc." in html and DEMO_NAME not in html
    assert "1234567890" in html


def test_the_demo_goes_only_into_an_empty_company(online):  # noqa: F811
    c, out, _token = sign_up(online)
    cid = out["company"]["id"]
    _to_first_session(c)
    r = c.post("/api/customers", json={"cCode": "MINE", "cName": "Mon client"})
    assert r.status_code == 201, r.get_json()
    r = c.put("/api/account/onboarding/first_session", json={"choice": "demo"})
    assert r.status_code == 409 and r.get_json() == {"error": "demo_needs_empty_company"}
    assert rows_of("products", cid) == []  # nothing loaded
    assert [r["code"] for r in rows_of("customers", cid)] == ["MINE"]  # its own data is kept
    with database.session_scope() as s:
        assert s.get(Account, out["account"]["id"]).is_demo is False
        assert s.get(Company, cid).first_session == ""
    assert c.get("/api/company").get_json()["cName"] == "Érablière Nord inc."
    # the clean first session is still open
    state = c.put("/api/account/onboarding/first_session", json={"choice": "clean"}).get_json()
    assert state["firstSession"] == "clean" and state["step"] == "maestro"


def test_a_new_company_holds_only_its_starter_data(online):  # noqa: F811
    """The starter data of the sign-up (units, currencies, tax codes, company profile...) is not business data: the
    demo may still go in."""
    from powererp.container import container_of
    from powererp.core import tenant

    _c, out, _token = sign_up(online)
    lifecycle = container_of(online).get("lifecycle")
    with database.unit_of_work(), tenant.use(out["company"]["id"]):
        assert lifecycle.has_data(starter=False) is False
        assert lifecycle.has_data() is True  # the start-up check counts them (decision 0006, unchanged)


class _Repo:
    def __init__(self, rows):
        self.rows = [dict(r) for r in rows]

    def all(self):
        return [dict(r) for r in self.rows]

    def clear(self):
        self.rows = []

    def replace_all(self, rows):
        self.rows = [dict(r) for r in rows]


def test_seed_company_keeps_the_identity_fields_and_blanks_the_demo_ones():
    lifecycle = DataLifecycle()
    profile = _Repo([{"cCode": "MAIN", "cName": "Mine", "cNEQ": "111", "iInvoiceStart": 5}])
    taxes = _Repo([{"cCode": "GST", "cRegistrationNo": "123 RT0001", "cGLCollected": ""}])
    products = _Repo([])
    demo_profile = {"cCode": "MAIN", "cName": DEMO_NAME, "cNEQ": "1170000003", "iInvoiceStart": 0}
    lifecycle.add(profile, "company_profile", [demo_profile])
    lifecycle.add(
        taxes,
        "inv_tax_codes",
        [
            {"cCode": "gst", "cRegistrationNo": "DEMO-GST", "cGLCollected": "2310"},
            {"cCode": "QST", "cRegistrationNo": "DEMO-QST", "cGLCollected": "2320"},
        ],
    )
    lifecycle.add(products, "products", [{"cCode": "SYRUP"}])
    lifecycle.starter("company_profile", "inv_tax_codes")
    lifecycle.keep_on_demo("company_profile", ("cName", "cNEQ"))
    lifecycle.keep_on_demo("inv_tax_codes", ("cRegistrationNo",))
    with pytest.raises(KeyError):
        lifecycle.keep_on_demo("nope", ("cName",))
    lifecycle.seed_company()
    assert profile.rows == [{"cCode": "MAIN", "cName": "Mine", "cNEQ": "111", "iInvoiceStart": 0}]
    # its own number kept (codes matched without case), the demo code it did not have: blank; the rest from the demo
    assert taxes.rows == [
        {"cCode": "gst", "cRegistrationNo": "123 RT0001", "cGLCollected": "2310"},
        {"cCode": "QST", "cRegistrationNo": "", "cGLCollected": "2320"},
    ]
    assert products.rows == [{"cCode": "SYRUP"}]
    # now it holds business data: never a second time
    with pytest.raises(AppError) as err:
        lifecycle.seed_company()
    assert (err.value.code, err.value.status) == ("demo_needs_empty_company", 409)


# ---------------------------------------------------------------- backups: platform operations only
BACKUP_ROUTES = (
    ("get", "/api/admin/backup"),
    ("put", "/api/admin/backup"),
    ("post", "/api/admin/backup/run"),
    ("get", "/api/admin/backup/files/powererp-x.dump"),
)


def test_a_company_administrator_gets_403_on_the_backups_in_saas(online, admin):  # noqa: F811
    for policy in ("terms", "privacy"):  # the platform's own administrator works (the legal gate passed)
        assert admin.post("/api/legal/accept", json={"policy": policy, "version": 1}).status_code == 204
    c, _out, _token = sign_up(online)
    assert c.get("/api/auth/me").get_json()["isAdmin"] is True
    for client in (c, admin):  # a signed-up account's administrator, the platform's own company administrator
        for method, url in BACKUP_ROUTES:
            r = getattr(client, method)(url, json={}) if method != "get" else client.get(url)
            assert r.status_code == 403 and r.get_json() == {"error": "forbidden"}, (method, url, r.status_code)
    # the platform operator reads them
    with database.session_scope() as s:
        s.execute(update(User).where(User.username == "admin").values(platform_role="operator"))
    assert admin.get("/api/admin/backup").status_code == 200
