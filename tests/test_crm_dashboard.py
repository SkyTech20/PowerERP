"""The sales dashboard, the funnel and the next activity of a lead (docs/decisions/0046 D3).

- nextActivity on the cards of the kanban and the rows of the list: the earliest open activity, one query for all;
- GET /api/v1/crm/reports/funnel: the figures of the kanban, stage by stage;
- GET /api/v1/dashboard/sales: only the blocks the role and the plan may see are computed; the sales by business month
  (credit notes deducted, drafts left out, one total per currency); the day of the caller.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from conftest import role
from sqlalchemy import event, select, update
from test_crm_contacts import only_features

from powererp import database
from powererp.container import container_of
from powererp.core import permissions as P
from powererp.core import tenant
from powererp.models import Role, User
from powererp.models.crm import crm_leads
from powererp.models.master import SPECS
from powererp.models.records import activities

API = "/api/v1/crm"
DASH = "/api/v1/dashboard/sales"
FUNNEL = f"{API}/reports/funnel"
PIPE = ["crm.pipeline:view", "crm.pipeline:create", "crm.pipeline:edit"]
INVOICES = SPECS["sales_invoices"].table
STAGES = SPECS["crm_stages"].table


@pytest.fixture
def crm(admin):
    """Team DIRECT (stages NEW, PROPOSAL, WON) and team EAST (stage E1)."""
    posts = [
        ("teams", {"cCode": "DIRECT", "cDescFR": "Ventes directes", "members": []}),
        ("teams", {"cCode": "EAST", "cDescFR": "Est", "members": []}),
        ("stages", {"cCode": "NEW", "cTeam": "DIRECT", "iSeq": 10, "dDefaultProbability": "10"}),
        ("stages", {"cCode": "PROPOSAL", "cTeam": "DIRECT", "iSeq": 20, "dDefaultProbability": "40"}),
        ("stages", {"cCode": "WON", "cTeam": "DIRECT", "iSeq": 90, "lWon": True, "dDefaultProbability": "100"}),
        ("stages", {"cCode": "E1", "cTeam": "EAST", "iSeq": 10, "dDefaultProbability": "50"}),
    ]
    for path, body in posts:
        r = admin.post(f"{API}/{path}", json=body)
        assert r.status_code == 201, (path, r.get_json())
    return admin


def _ok(r):
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def _me(c):
    return c.get("/api/auth/me").get_json()["username"]


def _scope(username, scope):
    with database.session_scope() as s:
        role_id = s.scalar(select(User.role_id).where(User.username == username))
        s.execute(update(Role).where(Role.id == role_id).values(record_scope=scope))


def _opp(c, **body):
    r = c.post(f"{API}/leads", json={"cName": "Deal", "cType": "opportunity", "cTeam": "DIRECT", **body})
    assert r.status_code == 201, r.get_json()
    return r.get_json()


def _act(c, no, day, summary="Call", **body):
    r = c.post(f"{API}/leads/{no}/activities", json={"cSummary": summary, "dDeadline": day.isoformat(), **body})
    assert r.status_code == 201, r.get_json()
    return r.get_json()


def _cards(board):
    return {card["iNo"]: card for st in board["stages"] for card in st["cards"]}


def _customer(admin, code, **body):
    r = admin.post("/api/customers", json={"cCode": code, "cName": code, "cTaxGroup": "QC", **body})
    assert r.status_code == 201, r.get_json()


_no = iter(range(900_000, 999_999))


def _invoice(day, amount, currency="CAD", kind="invoice", status="posted", customer="HOTEL-LAURIER", **columns):
    """A sales document straight in the table: these tests are about the sums, not the posting."""
    with database.unit_of_work():
        t = tenant.current()
        no = next(_no)
        values = {
            "company_id": t.company_id,
            "branch_id": t.branch_id,
            "no": no,
            "type": kind,
            "status": status,
            "invoice_no": f"Z{no}" if status == "posted" else "",
            "customer": customer,
            "date": day,
            "sub_total": amount,
            "tax_total": "1",
            "total": str(float(amount) + 1),
            "currency": currency,
        }
        database.current().execute(INVOICES.insert().values(**{**values, **columns}))


@pytest.fixture
def no_invoices(app):
    with database.unit_of_work():
        container_of(app).get("sales_invoices").repo.clear()


# ------------------------------------------------------------------ nextActivity
def test_cards_and_rows_have_the_earliest_open_activity_whoever_has_it(crm, login, clock):
    mate = _me(login(PIPE))
    today = clock.today()
    late, due, planned, closed, none = (_opp(crm, cName=n)["iNo"] for n in ("late", "due", "planned", "closed", "none"))
    _act(crm, late, today + timedelta(days=5), "Later")
    first = _act(crm, late, today - timedelta(days=1), "Chase", cType="CALL", cAssignedUser=mate)
    _act(crm, due, today, "Today")
    _act(crm, planned, today + timedelta(days=1), "Tomorrow")
    done = _act(crm, closed, today - timedelta(days=9), "Done")
    assert crm.post(f"/api/v1/activities/{done['id']}/done").status_code == 200
    expected = {
        "id": first["id"],
        "cType": "CALL",
        "cSummary": "Chase",
        "dDeadline": (today - timedelta(days=1)).isoformat(),
        "cState": "overdue",
    }
    rows = {r["iNo"]: r for r in _ok(crm.get(f"{API}/leads?size=200"))["items"]}
    for found in (_cards(_ok(crm.get(f"{API}/pipeline"))), rows):
        assert found[late]["nextActivity"] == expected
        assert found[due]["nextActivity"]["cState"] == "today"
        assert found[planned]["nextActivity"]["cState"] == "planned"
        assert found[closed]["nextActivity"] is None and found[none]["nextActivity"] is None
    assert _ok(crm.get(f"{API}/leads/{late}"))["nextActivity"] == expected


def test_the_state_of_the_next_activity_follows_the_business_day(crm, clock):
    clock.set("2027-01-10T15:00:00+00:00")
    no = _opp(crm)["iNo"]
    _act(crm, no, clock.today())
    clock.set("2027-01-11T03:00:00+00:00")  # the 11th in UTC, still the 10th in Montréal
    assert _cards(_ok(crm.get(f"{API}/pipeline")))[no]["nextActivity"]["cState"] == "today"
    clock.set("2027-01-11T06:00:00+00:00")
    assert _cards(_ok(crm.get(f"{API}/pipeline")))[no]["nextActivity"]["cState"] == "overdue"


def _queries(fn, table):
    """How many statements read `table` during fn()."""
    seen = []

    def listen(_conn, _cursor, statement, *_args):
        if f"FROM {table}" in statement:
            seen.append(statement)

    event.listen(database.engine, "before_cursor_execute", listen)
    try:
        fn()
    finally:
        event.remove(database.engine, "before_cursor_execute", listen)
    return len(seen)


def test_the_next_activities_take_one_query_whatever_the_number_of_cards(crm, clock):
    for i in range(6):
        _act(crm, _opp(crm)["iNo"], clock.today() + timedelta(days=i))
    assert _queries(lambda: _ok(crm.get(f"{API}/pipeline")), "activities") == 1
    assert _queries(lambda: _ok(crm.get(f"{API}/leads?size=200")), "activities") == 1


# ------------------------------------------------------------------ the funnel
def _figures(stages):
    return [
        {k: s[k] for k in ("cCode", "cDescFR", "cDescEN", "lWon", "iPos", "lActive", "count", "totals")} for s in stages
    ]


def test_the_funnel_is_the_kanban_without_its_cards(crm):
    _opp(crm, dExpectedRevenue="1000.10", dProbability="33")
    _opp(crm, dExpectedRevenue="0.05", dProbability="50")
    _opp(crm, dExpectedRevenue="200", cCurrency="USD")
    _opp(crm)  # no amount
    _opp(crm, dExpectedRevenue="1500.5", cCurrency="JPY", dProbability="50", cStage="PROPOSAL")
    _opp(crm, cTeam="EAST", dExpectedRevenue="70")
    old = _opp(crm, dExpectedRevenue="9", cStage="PROPOSAL")
    lost = _opp(crm, dExpectedRevenue="5000")
    crm.post(f"{API}/lost-reasons", json={"cCode": "PRICE", "cDescFR": "Prix"})
    assert crm.post(f"{API}/leads/{lost['iNo']}/lose", json={"cLostReason": "PRICE"}).status_code == 200
    r = crm.post(f"{API}/leads", json={"cName": "A lead", "cType": "lead", "cTeam": "DIRECT", "dExpectedRevenue": "7"})
    assert r.status_code == 201
    # PROPOSAL is switched off with cards in it, and one card is in a stage that no longer exists
    with database.session_scope() as s:
        s.execute(update(STAGES).where(STAGES.c.code == "PROPOSAL").values(active=False))
        s.execute(update(crm_leads).where(crm_leads.c.no == old["iNo"]).values(stage="GONE"))
    for query in ("", "?team=DIRECT", "?team=east", "?salesperson=nobody"):
        funnel, board = _ok(crm.get(FUNNEL + query)), _ok(crm.get(f"{API}/pipeline{query}"))
        assert funnel == {"stages": _figures(board["stages"])}, query
    stages = {s["cCode"]: s for s in _ok(crm.get(f"{FUNNEL}?team=DIRECT"))["stages"]}
    assert list(stages) == ["NEW", "PROPOSAL", "WON", ""]
    assert stages["NEW"]["count"] == 4 and stages["PROPOSAL"]["lActive"] is False
    # 33 % of 1000.10 + 50 % of 0.05 = 330.058: the sum is rounded once; the currencies stay apart
    assert stages["NEW"]["totals"] == [
        {"cCurrency": "CAD", "dRevenue": "1000.15", "dWeighted": "330.06"},
        {"cCurrency": "USD", "dRevenue": "200.00", "dWeighted": "20.00"},
    ]
    assert (stages[""]["count"], stages["WON"]["count"]) == (1, 0)


def test_a_stage_keeps_its_position_whatever_is_left_out(crm):
    """iPos (the color of the stage on the screens): among all the stages of the company."""
    order = [s["cCode"] for s in _ok(crm.get(f"{API}/stages"))["items"]]
    assert sorted(order) == ["E1", "NEW", "PROPOSAL", "WON"]
    _opp(crm)
    _opp(crm, cTeam="EAST")

    def positions(query=""):
        board = _ok(crm.get(f"{API}/pipeline{query}"))["stages"]
        funnel = _ok(crm.get(FUNNEL + query))["stages"]
        found = {s["cCode"]: s["iPos"] for s in board}
        assert found == {s["cCode"]: s["iPos"] for s in funnel} and len(found) == len(board)
        return found

    everything = {code: i for i, code in enumerate(order)}
    assert positions() == everything
    with database.session_scope() as s:  # an inactive stage without a card is left out: the others do not move
        s.execute(update(STAGES).where(STAGES.c.code == "PROPOSAL").values(active=False))
    assert positions() == {k: v for k, v in everything.items() if k != "PROPOSAL"}
    assert positions("?team=EAST") == {"E1": everything["E1"]}
    assert positions("?team=DIRECT") == {k: everything[k] for k in ("NEW", "WON")}
    with database.session_scope() as s:
        s.execute(update(crm_leads).where(crm_leads.c.team == "EAST").values(stage="GONE"))
    assert positions("?team=EAST") == {"E1": everything["E1"], "": 4}
    dashboard = _ok(crm.get(DASH))["pipeline"]["stages"]
    assert {s["cCode"]: s["iPos"] for s in dashboard} == positions()


def test_the_funnel_follows_the_record_scope_and_its_screen(crm, login):
    rep, mate = login([*PIPE, "crm.report:view"]), _me(login(PIPE))
    name = _me(rep)
    _opp(crm, cSalesperson=name, dExpectedRevenue="100")
    _opp(crm, dExpectedRevenue="10")  # nobody's
    _opp(crm, cSalesperson=mate, cTeam="EAST", dExpectedRevenue="1000")

    def seen(query=""):
        return sum(s["count"] for s in _ok(rep.get(FUNNEL + query))["stages"])

    assert seen() == 2  # own
    assert crm.put(f"{API}/teams/EAST", json={"members": [{"cUser": name, "lActive": True}]}).status_code == 200
    _scope(name, "team")
    assert seen() == 3
    _scope(name, "all")
    assert (seen(), seen(f"?salesperson={mate}"), seen("?team=DIRECT")) == (3, 1, 2)
    assert login(PIPE).get(FUNNEL).status_code == 403


# ------------------------------------------------------------------ the dashboard: who sees what
def test_each_block_needs_its_permission_and_is_not_computed_without_it(app, admin, client, anon, login, monkeypatch):
    blocks = container_of(app).get("sales_dashboard")._blocks
    called = []
    for name, (screen, fn) in list(blocks.items()):
        monkeypatch.setitem(blocks, name, (screen, lambda n=name, f=fn: called.append(n) or f()))
    for perms, expected in (
        (["crm.pipeline:view"], {"pipeline"}),
        (["sales.invoices:view"], {"sales"}),
        (["crm.activities:view"], {"myDay"}),
        (["inv.items:view", "crm.report:view"], set()),
        (["crm.pipeline:view", "sales.invoices:view", "crm.activities:view"], {"pipeline", "sales", "myDay"}),
    ):
        c = login(perms)
        called.clear()
        assert set(_ok(c.get(DASH))) - {"cCurrency"} == expected == set(called), perms
    assert set(_ok(admin.get(DASH))) == set(_ok(client.get(DASH))) == {"cCurrency", "pipeline", "sales", "myDay"}
    assert anon.get(DASH).status_code == 401


def test_a_plan_without_the_feature_gets_neither_the_block_nor_its_queries(app, admin, plan_tier, monkeypatch):
    with database.unit_of_work():
        company = tenant.company_id()
    blocks = container_of(app).get("sales_dashboard")._blocks
    monkeypatch.setitem(blocks, "pipeline", ("crm.pipeline", lambda: pytest.fail("the pipeline was computed")))
    monkeypatch.setitem(blocks, "myDay", ("crm.activities", lambda: pytest.fail("the activities were computed")))
    only_features(plan_tier(company, "FREE"), "sales.invoices", "sales.contacts")
    assert set(_ok(admin.get(DASH))) == {"cCurrency", "sales"}


def test_the_main_currency_of_the_company_is_always_there(admin, login):
    nobody = login([])
    assert _ok(nobody.get(DASH)) == {"cCurrency": "CAD"}
    company = _ok(admin.get("/api/company"))
    _ok(admin.put("/api/admin/company", json={**company, "cCurrency": "USD"}))
    assert _ok(nobody.get(DASH)) == {"cCurrency": "USD"} and _ok(admin.get(DASH))["cCurrency"] == "USD"


# ------------------------------------------------------------------ the dashboard: the pipeline and the day
def test_the_pipeline_block_sums_the_funnel_in_the_scope_of_the_caller(crm, login):
    rep = login(PIPE)
    _opp(crm, cSalesperson=_me(rep), dExpectedRevenue="0.05", dProbability="10")  # 0.005 weighted
    _opp(crm, dExpectedRevenue="0.05", dProbability="10", cStage="PROPOSAL")  # 0.005: 0.01 together, not 0.02
    _opp(crm, dExpectedRevenue="30", cCurrency="USD")
    _opp(crm, cSalesperson=_me(login(PIPE)), dExpectedRevenue="500")
    mine = _ok(rep.get(DASH))["pipeline"]
    assert mine["count"] == 3
    assert mine["totals"] == [
        {"cCurrency": "CAD", "dRevenue": "0.10", "dWeighted": "0.01"},
        {"cCurrency": "USD", "dRevenue": "30.00", "dWeighted": "3.00"},
    ]
    everything = _ok(crm.get(DASH))["pipeline"]
    assert everything["count"] == 4 and everything["stages"] == _ok(crm.get(FUNNEL))["stages"]


def test_my_day_holds_the_first_six_open_activities_of_the_caller(crm, login, clock):
    me = login(["crm.activities:view"])
    name, today = _me(me), clock.today()
    # on a lead the caller does not see: the activity is its own all the same (0045 C3)
    no = _opp(crm, cName="Hidden", cSalesperson=_me(login(PIPE)))["iNo"]
    for days in (0, -3, -1, 0, -2, 0, 0, 4):
        _act(crm, no, today + timedelta(days=days), f"D{days}", cAssignedUser=name)
    done = _act(crm, no, today - timedelta(days=30), cAssignedUser=name)
    assert crm.post(f"/api/v1/activities/{done['id']}/done").status_code == 200
    _act(crm, no, today - timedelta(days=8), "Somebody else's")
    day = _ok(me.get(DASH))["myDay"]
    assert (day["overdue"], day["today"]) == (3, 4)
    assert [a["cSummary"] for a in day["items"]] == ["D-3", "D-2", "D-1", "D0", "D0", "D0"]
    listed = _ok(me.get("/api/v1/activities"))["items"]
    assert day["items"] == listed[:6]  # the shape and the order of GET /activities


# ------------------------------------------------------------------ the dashboard: the sales
def _months(c):
    return _ok(c.get(DASH))["sales"]["months"]


def test_the_sales_of_six_business_months_across_the_year(admin, clock, no_invoices):
    clock.set("2027-03-01T03:00:00+00:00")  # still February 28 in Montréal
    for day, amount in (
        ("2026-08-31", "999"),  # the month before the first one
        ("2026-09-01", "10"),
        ("2026-12-31", "20.10"),
        ("2027-01-01", "30"),
        ("2027-02-28", "40"),
        ("2027-03-01", "999"),
    ):
        _invoice(day, amount)
    assert _months(admin) == [
        {"cMonth": "2026-09", "totals": [{"cCurrency": "CAD", "dAmount": "10.00"}]},
        {"cMonth": "2026-10", "totals": []},
        {"cMonth": "2026-11", "totals": []},
        {"cMonth": "2026-12", "totals": [{"cCurrency": "CAD", "dAmount": "20.10"}]},
        {"cMonth": "2027-01", "totals": [{"cCurrency": "CAD", "dAmount": "30.00"}]},
        {"cMonth": "2027-02", "totals": [{"cCurrency": "CAD", "dAmount": "40.00"}]},
    ]
    clock.set("2027-03-01T06:00:00+00:00")
    assert [m["cMonth"] for m in _months(admin)][::5] == ["2026-10", "2027-03"]


def test_a_credit_note_is_deducted_in_its_own_month_and_a_draft_never_counts(admin, clock, no_invoices):
    clock.set("2026-12-15T15:00:00+00:00")
    _invoice("2026-11-20", "100")
    _invoice("2026-12-02", "50")
    _invoice("2026-12-03", "80", kind="credit")
    _invoice("2026-12-04", "1000", status="draft")
    _invoice("2026-12-04", "7", kind="credit", status="draft")
    assert _months(admin)[-2:] == [
        {"cMonth": "2026-11", "totals": [{"cCurrency": "CAD", "dAmount": "100.00"}]},
        {"cMonth": "2026-12", "totals": [{"cCurrency": "CAD", "dAmount": "-30.00"}]},
    ]


def test_a_real_invoice_and_its_credit_note_cancel_before_taxes(client, admin, clock, no_invoices):
    """Through the posting: the credit note is stored positive, the invoice (two lines) counted once."""
    clock.set("2026-11-23T15:00:00+00:00")
    lines = [{"cProduct": "TUBE-T8", "dQty": "10"}, {"cProduct": "TUBE-T8", "dQty": "2"}]
    inv = client.post("/api/sales-invoices", json={"cCustomer": "HOTEL-LAURIER", "lines": lines}).get_json()
    assert _months(admin)[-1]["totals"] == []  # a draft
    inv = _ok(client.post(f"/api/sales-invoices/{inv['iNo']}/post"))
    assert inv["dSubTotal"] != inv["dTotal"]
    assert _months(admin)[-1]["totals"] == [{"cCurrency": "CAD", "dAmount": inv["dSubTotal"]}]
    credit = client.post(f"/api/sales-invoices/{inv['iNo']}/credit").get_json()
    assert float(credit["dSubTotal"]) > 0
    _ok(client.post(f"/api/sales-invoices/{credit['iNo']}/post"))
    assert _months(admin)[-1]["totals"] == [{"cCurrency": "CAD", "dAmount": "0.00"}]


def test_two_currencies_are_never_added_and_keep_their_decimals(admin, clock, no_invoices):
    clock.set("2026-12-15T15:00:00+00:00")
    yen = admin.post("/api/v1/currencies", json={"cCode": "JPY", "cDescFR": "Yen", "iDecimals": 0, "lActive": True})
    assert yen.status_code == 201, yen.get_json()
    for amount, currency in (("10", "USD"), ("5.5", "CAD"), ("1200", "JPY"), ("2", "usd"), ("1", "")):
        _invoice("2026-12-01", amount, currency)  # no currency (an old row): the company's
    assert _months(admin)[-1]["totals"] == [
        {"cCurrency": "CAD", "dAmount": "6.50"},
        {"cCurrency": "JPY", "dAmount": "1200"},
        {"cCurrency": "USD", "dAmount": "12.00"},
    ]


def test_the_sales_follow_the_record_scope_of_the_customers(crm, login, clock, no_invoices):
    clock.set("2026-12-15T15:00:00+00:00")
    rep, mate = login(["sales.invoices:view"]), _me(login(PIPE))
    name = _me(rep)
    _customer(crm, "MINE", cSalesperson=name)
    _customer(crm, "FREE")
    _customer(crm, "EASTERN", cSalesperson=mate, cTeam="EAST")
    for code, amount in (("mine", "1"), ("FREE", "10"), ("EASTERN", "100"), ("DELETED", "1000")):
        _invoice("2026-12-01", amount, customer=code)

    def december():
        return _months(rep)[-1]["totals"][0]["dAmount"]

    assert december() == "11.00"
    assert crm.put(f"{API}/teams/EAST", json={"members": [{"cUser": name, "lActive": True}]}).status_code == 200
    _scope(name, "team")
    assert december() == "111.00"
    _scope(name, "all")
    assert december() == "1111.00"


def test_the_sales_of_a_merged_customer_follow_the_last_one_it_was_merged_into(crm, login, clock, no_invoices):
    """The issued invoices keep the code of the merged customer, whose row keeps its old salesperson."""
    clock.set("2026-12-15T15:00:00+00:00")
    rep, mate = login(["sales.invoices:view"]), login(["sales.invoices:view"])
    _customer(crm, "MERGE-C", cSalesperson=_me(rep), cTeam="EAST")
    _customer(crm, "MERGE-B", cSalesperson=_me(mate), cTeam="EAST")
    _customer(crm, "MERGE-A", cSalesperson=_me(mate), cTeam="EAST")
    for code, amount in (("MERGE-A", "100"), ("merge-b", "10"), ("MERGE-C", "1")):
        _invoice("2026-12-01", amount, customer=code)

    def december(c):
        return [x["dAmount"] for x in _months(c)[-1]["totals"]]

    assert (december(rep), december(mate)) == (["1.00"], ["110.00"])
    for master, other in (("MERGE-B", "MERGE-A"), ("MERGE-C", "MERGE-B")):  # A into B, then B into C
        versions = {c: crm.get(f"/api/customers/{c}").get_json()["iVersion"] for c in (master, other)}
        body = {"master": master, "others": [other], "versions": versions}
        _ok(crm.post("/api/v1/customers/merge", json=body, headers={"Idempotency-Key": f"dash-{other}"}))
    assert december(rep) == ["111.00"]
    assert december(mate) in ([], ["0.00"])


# ------------------------------------------------------------------ companies and branches
def test_no_figure_crosses_a_company_or_a_branch(app, tenants, clock):
    clock.set("2026-12-15T15:00:00+00:00")
    admin, sub, boss_b = (tenants.login(app, *who) for who in (("admin", "admin-test-pw"), ("subx",), ("bossb",)))
    day = clock.today()

    def figures(c):
        d = _ok(c.get(DASH))
        cad = {t["cCurrency"]: float(t["dAmount"]) for t in d["sales"]["months"][-1]["totals"]}.get("CAD", 0)
        return d["pipeline"]["count"], cad, d["myDay"]["overdue"] + d["myDay"]["today"]

    before = [figures(c) for c in (admin, sub, boss_b)]
    a = tenants.a.company_id
    _invoice(day, "5", company_id=a, branch_id=tenants.branch_x)
    _invoice(day, "70", company_id=a, branch_id=tenants.branch_y)
    _invoice(day, "900", company_id=tenants.b.company_id, branch_id=tenants.b.branch_id)
    rows = ((a, tenants.branch_x, 91), (a, tenants.branch_y, 92), (tenants.b.company_id, tenants.b.branch_id, 93))
    with database.session_scope() as s:
        for company, branch, no in rows:
            values = {"company_id": company, "branch_id": branch, "no": 990_000 + no, "name": "x"}
            q = crm_leads.insert().values(**values, type="opportunity", currency="CAD").returning(crm_leads.c.id)
            lead = s.execute(q).scalar_one()
            for user in ("admin", "subx", "bossb"):
                act = {"company_id": company, "branch_id": branch, "res_model": "crm_leads", "res_id": lead}
                s.execute(activities.insert().values(**act, assigned_user=user, summary="x", deadline=day))
    after = [figures(c) for c in (admin, sub, boss_b)]
    grown = [tuple(round(y - x, 2) for x, y in zip(b, f, strict=True)) for b, f in zip(before, after, strict=True)]
    assert grown == [(2, 75, 2), (1, 5, 1), (1, 900, 1)]


# ------------------------------------------------------------------ permissions, plan
def test_the_new_routes_and_what_they_need():
    assert P.required("crm.crm_funnel_report", "GET", {}) == ["crm.report:view"]
    assert P.features_needed("crm.crm_funnel_report", "GET", {}) == [("crm.advanced", "crm", "view")]
    assert P.features_needed("system.sales_dashboard", "GET", {}) is None  # each block checks its own
    role("NOTHING", [])  # a role without a permission still gets an answer
    assert P.allowed("system.sales_dashboard", "GET", {}, [], False)
