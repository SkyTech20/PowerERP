"""CRM saved views, timelines, related panel and owner report (decisions 0039 T6, 0041 §2.3 and §2.5; wave W2 task B).

- saved views: private to their owner, shared with the company or one team (edit_shared_views), validated against
  the screen's allow-list (422 invalid_filter), one default per owner, another user's private view is 404;
- the timeline of a lead (messages, activities, audit) and of a customer (+ its documents), newest first, paged
  without a duplicate, each source shown only with the permission of its screen;
- the related panel: customer, contacts, other open opportunities per currency, activities, invoices;
- the owner report: sums per owner and currency, won / lost in the period once, overdue activities, record scope
  own / team / all; tenant isolation of the saved views.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select, update

from powererp import database
from powererp.models import Role, User

API = "/api/v1/crm"
VIEWS = "/api/v1/saved-views"
PIPE = ["crm.pipeline:view", "crm.pipeline:create", "crm.pipeline:edit"]


@pytest.fixture
def crm(admin):
    """Team DIRECT (stages NEW, PROPOSAL, WON), team EAST (stage E1), lost reason PRICE."""
    posts = [
        ("teams", {"cCode": "DIRECT", "cDescFR": "Ventes directes", "members": []}),
        ("teams", {"cCode": "EAST", "cDescFR": "Est", "members": []}),
        ("stages", {"cCode": "NEW", "cTeam": "DIRECT", "iSeq": 10, "dDefaultProbability": "10"}),
        ("stages", {"cCode": "PROPOSAL", "cTeam": "DIRECT", "iSeq": 20, "dDefaultProbability": "40"}),
        ("stages", {"cCode": "WON", "cTeam": "DIRECT", "iSeq": 90, "lWon": True, "dDefaultProbability": "100"}),
        ("stages", {"cCode": "E1", "cTeam": "EAST", "iSeq": 10, "dDefaultProbability": "50"}),
        ("lost-reasons", {"cCode": "PRICE", "cDescFR": "Prix"}),
    ]
    for path, body in posts:
        r = admin.post(f"{API}/{path}", json=body)
        assert r.status_code == 201, (path, r.get_json())
    return admin


def _me(c):
    return c.get("/api/auth/me").get_json()["username"]


def _scope(username, scope):
    """The record scope of the role of this user."""
    with database.session_scope() as s:
        role_id = s.scalar(select(User.role_id).where(User.username == username))
        s.execute(update(Role).where(Role.id == role_id).values(record_scope=scope))


def _members(admin, team, *users):
    r = admin.put(f"{API}/teams/{team}", json={"members": [{"cUser": u, "lActive": True} for u in users]})
    assert r.status_code == 200, r.get_json()


def _opp(c, **body):
    r = c.post(f"{API}/leads", json={"cName": "Deal", "cType": "opportunity", "cTeam": "DIRECT", **body})
    assert r.status_code == 201, r.get_json()
    return r.get_json()


# ------------------------------------------------------------------ saved views
def test_saved_views_private_shared_and_validated(crm, login):
    rep = login(PIPE)
    other = login(PIPE)
    boss = login([*PIPE, "crm.pipeline:edit_shared_views"])
    _members(crm, "EAST", _me(rep))
    body = {
        "screen": "crm.pipeline",
        "name": "My big deals",
        "filters": {"mode": "list", "type": "opportunity", "status": "open", "q": "plant", "stage": ""},
        "sort": "-dExpectedRevenue",
        "columns": ["iNo", "cName", "dExpectedRevenue"],
        "isDefault": True,
    }
    r = rep.post(VIEWS, json=body)
    assert r.status_code == 201, r.get_json()
    mine = r.get_json()
    assert mine["filters"] == {"mode": "list", "type": "opportunity", "status": "open", "q": "plant"}  # "" dropped
    assert (mine["shared"], mine["mine"], mine["isDefault"], mine["team"]) == (False, True, True, "")
    # private: the other users neither see it nor reach it
    assert other.get(f"{VIEWS}?screen=crm.pipeline").get_json()["items"] == []
    assert other.put(f"{VIEWS}/{mine['id']}", json={"name": "x"}).status_code == 404
    assert boss.delete(f"{VIEWS}/{mine['id']}").status_code == 404
    # one default per owner and screen; the same name again is 409 (ignoring case)
    second = rep.post(VIEWS, json={**body, "name": "Second", "isDefault": True}).get_json()
    listed = {v["name"]: v["isDefault"] for v in rep.get(f"{VIEWS}?screen=crm.pipeline").get_json()["items"]}
    assert listed == {"My big deals": False, "Second": True}
    r = rep.post(VIEWS, json={**body, "name": "my BIG deals"})
    assert (r.status_code, r.get_json()["error"], r.get_json()["field"]) == (409, "duplicate", "name")
    # the allow-list of the screen
    for bad, field in (
        ({"filters": {"nope": "1"}}, "nope"),
        ({"filters": {"status": "maybe"}}, "status"),
        ({"filters": {"q": {"$ne": 1}}}, "q"),
        ({"sort": "password"}, "sort"),
        ({"columns": ["iNo", "cSecret"]}, "columns"),
    ):
        r = rep.post(VIEWS, json={**body, "name": "bad", **bad})
        assert (r.status_code, r.get_json()["error"], r.get_json()["field"]) == (422, "invalid_filter", field), bad
    assert rep.post(VIEWS, json={**body, "name": " "}).get_json()["field"] == "name"
    assert rep.post(VIEWS, json={**body, "screen": "admin.users"}).status_code == 422
    # sharing needs edit_shared_views
    r = rep.post(VIEWS, json={**body, "name": "For all", "shared": True})
    assert (r.status_code, r.get_json()["field"]) == (403, "shared")
    company = boss.post(VIEWS, json={**body, "name": "Company view", "shared": True, "isDefault": False}).get_json()
    east = boss.post(VIEWS, json={**body, "name": "East view", "shared": True, "team": "east"}).get_json()
    assert (company["shared"], company["team"], east["team"]) == (True, "", "east")
    r = boss.post(VIEWS, json={**body, "name": "Ghost team", "shared": True, "team": "NOPE"})
    assert (r.status_code, r.get_json()["error"]) == (422, "unknown_ref")
    names = [v["name"] for v in rep.get(f"{VIEWS}?screen=crm.pipeline").get_json()["items"]]
    assert names == ["My big deals", "Second", "East view", "Company view"]  # mine, my team's, the company's
    assert [v["name"] for v in other.get(f"{VIEWS}?screen=crm.pipeline").get_json()["items"]] == ["Company view"]
    # a shared view is changed / deleted only by a user who may edit the shared views
    assert rep.put(f"{VIEWS}/{company['id']}", json={"name": "Mine now"}).status_code == 403
    assert rep.delete(f"{VIEWS}/{company['id']}").status_code == 403
    r = boss.put(f"{VIEWS}/{company['id']}", json={"name": "Company pipeline", "sort": "cName"})
    assert r.status_code == 200 and (r.get_json()["name"], r.get_json()["sort"]) == ("Company pipeline", "cName")
    assert r.get_json()["filters"] == company["filters"]  # not sent: kept
    assert rep.put(f"{VIEWS}/{second['id']}", json={"isDefault": False}).get_json()["isDefault"] is False
    assert rep.delete(f"{VIEWS}/{second['id']}").get_json() == {"ok": True}
    # the view permission of the screen
    nobody = login(["crm.activities:view"])
    assert nobody.get(f"{VIEWS}?screen=crm.pipeline").status_code == 403
    assert nobody.post(VIEWS, json=body).status_code == 403


def test_saved_views_need_a_person(client):
    """The API key has no person to keep a view for."""
    assert client.get(f"{VIEWS}?screen=crm.pipeline").status_code == 403


def test_saved_views_are_per_tenant(app, admin, admin_b, tenants):
    v = admin.post(VIEWS, json={"screen": "crm.pipeline", "name": "A only", "shared": True}).get_json()
    assert admin_b.get(f"{VIEWS}?screen=crm.pipeline").get_json()["items"] == []
    assert admin_b.put(f"{VIEWS}/{v['id']}", json={"name": "taken"}).status_code == 404
    assert admin_b.delete(f"{VIEWS}/{v['id']}").status_code == 404
    assert [x["name"] for x in admin.get(f"{VIEWS}?screen=crm.pipeline").get_json()["items"]] == ["A only"]


# ------------------------------------------------------------------ timelines
def test_lead_history_merges_messages_activities_and_audit_newest_first(crm):
    no = _opp(crm, dExpectedRevenue="1000")["iNo"]
    assert crm.post(f"{API}/leads/{no}/messages", json={"cBody": "Met at the fair"}).status_code == 201
    assert crm.post(f"{API}/leads/{no}/activities", json={"cSummary": "Call back"}).status_code == 201
    assert crm.post(f"{API}/leads/{no}/stage", json={"cStage": "PROPOSAL"}).status_code == 200
    r = crm.get(f"{API}/leads/{no}/history")
    assert r.status_code == 200, r.get_json()
    items = r.get_json()["items"]
    types = {i["type"] for i in items}
    assert types == {"message", "activity", "audit"}
    ops = [i["cOp"] for i in items if i["type"] == "audit"]
    assert ops[0] == "stage" and ops[-1] == "create"  # newest first
    assert "messages" not in ops and "activities" not in ops  # shown by their own items
    stage = [c for i in items if i["type"] == "message" for c in i["changes"] if c["cField"] == "cStage"]
    assert [(c["cOld"], c["cNew"]) for c in stage] == [("NEW", "PROPOSAL")]
    # paged: no item twice, none lost
    seen, before = [], ""
    while True:
        page = crm.get(f"{API}/leads/{no}/history", query_string={"limit": 2, "before": before}).get_json()
        seen += [(i["type"], i["id"]) for i in page["items"]]
        before = page["next"]
        if not before:
            break
    assert len(seen) == len(set(seen)) == len(items)
    assert crm.get(f"{API}/leads/{no}/history?before=garbage").status_code == 422
    assert crm.get(f"{API}/leads/999999/history").status_code == 404


def test_customer_timeline_and_related_panel_follow_the_permissions(crm, client, login):
    inv = client.post(
        "/api/sales-invoices",
        json={"cCustomer": "hotel-laurier", "dDate": "2026-11-23", "lines": [{"cProduct": "tube-t8", "dQty": "2"}]},
    )
    assert inv.status_code == 201, inv.get_json()
    one = _opp(crm, cName="Lobby lights", cCustomer="HOTEL-LAURIER", dExpectedRevenue="1000", cCurrency="CAD")
    _opp(crm, cName="Rooms", cCustomer="HOTEL-LAURIER", dExpectedRevenue="500", dProbability="20", cCurrency="CAD")
    _opp(crm, cName="Annex", cCustomer="HOTEL-LAURIER", dExpectedRevenue="300", cCurrency="USD")
    crm.post(f"{API}/leads/{one['iNo']}/messages", json={"cBody": "Visit on Monday"})

    rel = crm.get(f"{API}/leads/{one['iNo']}/related").get_json()
    assert rel["customer"]["cCode"] == "HOTEL-LAURIER"
    opps = rel["opportunities"]
    assert opps["count"] == 2 and "Lobby lights" not in [o["cName"] for o in opps["items"]]  # not itself
    assert {(c["cCurrency"], c["dRevenue"], c["dWeighted"]) for c in opps["byCurrency"]} == {
        ("CAD", "500.00", "100.00"),
        ("USD", "300.00", "30.00"),  # never added across currencies
    }
    assert rel["invoices"]["count"] >= 1 and rel["invoices"]["items"][0]["cCurrency"]
    tl = crm.get("/api/v1/customers/HOTEL-LAURIER/timeline").get_json()["items"]
    assert {"message", "audit", "document"} <= {i["type"] for i in tl}
    assert any(i["type"] == "message" and i.get("record", {}).get("cName") == "Lobby lights" for i in tl)
    summary = crm.get("/api/v1/customers/HOTEL-LAURIER/summary").get_json()
    assert summary["opportunities"]["count"] == 3

    # a user of the pipeline without the invoices: no invoices, no documents
    rep = login(["crm.pipeline:view"])
    # (a role of login() is own: these leads have no owner, so they are seen)
    rel = rep.get(f"{API}/leads/{one['iNo']}/related").get_json()
    assert "invoices" not in rel and rel["opportunities"]["count"] == 2
    tl = rep.get("/api/v1/customers/HOTEL-LAURIER/timeline").get_json()["items"]
    assert "document" not in {i["type"] for i in tl}
    assert rep.get("/api/v1/customers/NOPE/timeline").status_code == 404
    assert login(["crm.activities:view"]).get(f"{API}/leads/{one['iNo']}/related").status_code == 403


def test_related_panel_hides_a_customer_outside_the_record_scope(crm, client, login):
    """An 'own' rep whose lead points to another rep's customer: the customer is 404 on its own summary, so the
    related panel of the lead shows only its code, without contacts or invoices (0041 §2.5)."""
    body = {
        "cCode": "theirs-1",
        "cName": "Other Foods",
        "cTaxGroup": "QC",
        "cSalesperson": "someone-else",
        "contacts": [{"cName": "Paul Secret", "cEmail": "paul@otherfoods.example", "cPhone": "514-555-0101"}],
    }
    r = client.post("/api/customers", json=body)
    assert r.status_code == 201, r.get_json()
    rep = login([*PIPE, "sales.customers:view", "sales.invoices:view"])
    me = _me(rep)
    _scope(me, "own")
    lead = _opp(crm, cName="Their deal", cCustomer="THEIRS-1", cSalesperson=me, dExpectedRevenue="100")
    other = _me(login(PIPE))
    _opp(crm, cName="Hidden deal", cCustomer="THEIRS-1", cSalesperson=other, dExpectedRevenue="900")
    assert rep.get("/api/v1/customers/THEIRS-1/summary").status_code == 404
    rel = rep.get(f"{API}/leads/{lead['iNo']}/related")
    assert rel.status_code == 200, rel.get_json()
    rel = rel.get_json()
    assert rel["customer"] == {"cCode": "THEIRS-1"} and rel["contacts"] == []
    assert "invoices" not in rel and "Paul Secret" not in str(rel)
    assert rel["opportunities"]["count"] == 0  # the other rep's lead is not counted either
    full = crm.get(f"{API}/leads/{lead['iNo']}/related").get_json()  # the admin (scope all) sees everything
    assert full["customer"]["cName"] == "Other Foods" and full["contacts"][0]["cName"] == "Paul Secret"


def test_weighted_amounts_round_half_away_from_zero(crm):
    """1000.50 x 33 % = 330.165 -> 330.17 (CONTRIBUTING.md money rule), not the half-even 330.16."""
    one = _opp(crm, cName="Base", cCustomer="HOTEL-LAURIER", dExpectedRevenue="10")
    _opp(crm, cName="Odd", cCustomer="HOTEL-LAURIER", dExpectedRevenue="1000.50", dProbability="33")
    opps = crm.get(f"{API}/leads/{one['iNo']}/related").get_json()["opportunities"]
    assert [(c["dRevenue"], c["dWeighted"]) for c in opps["byCurrency"]] == [("1000.50", "330.17")]


def test_a_prospect_is_related_by_email(crm):
    a = _opp(crm, cName="First", cEmail="Julie@Example.com", dExpectedRevenue="10")
    _opp(crm, cName="Second", cEmail="julie@example.com", dExpectedRevenue="20")
    _opp(crm, cName="Other", cEmail="paul@example.com", dExpectedRevenue="40")
    rel = crm.get(f"{API}/leads/{a['iNo']}/related").get_json()
    assert rel["customer"] is None and rel["contacts"] == []
    assert [o["cName"] for o in rel["opportunities"]["items"]] == ["Second"]


# ------------------------------------------------------------------ the owner report
def test_owner_report_sums_per_owner_and_currency_within_the_record_scope(app, crm, login, clock):
    rep = login([*PIPE, "crm.pipeline:close", "crm.report:view"])
    rep_name = _me(rep)
    mate = login([*PIPE, "crm.report:view"])
    mate_name = _me(mate)
    _opp(crm, cSalesperson=rep_name, dExpectedRevenue="1000", dProbability="50")
    _opp(crm, cSalesperson=rep_name, dExpectedRevenue="200", cCurrency="USD")  # NEW: 10 %
    won = _opp(crm, cSalesperson=rep_name, dExpectedRevenue="700")
    lost = _opp(crm, cSalesperson=mate_name, dExpectedRevenue="300", cTeam="EAST")
    _opp(crm, cSalesperson=mate_name, dExpectedRevenue="900", cTeam="EAST", dProbability="10")
    _opp(crm, dExpectedRevenue="50")  # nobody's
    assert crm.post(f"{API}/leads/{won['iNo']}/win").status_code == 200
    assert crm.post(f"{API}/leads/{lost['iNo']}/lose", json={"cLostReason": "PRICE"}).status_code == 200
    late = crm.post(
        f"{API}/leads/{won['iNo']}/activities",
        json={
            "cSummary": "Thank them",
            "cAssignedUser": rep_name,
            "dDeadline": (clock.today() - timedelta(days=2)).isoformat(),
        },
    )
    assert late.status_code == 201, late.get_json()

    today = clock.today().isoformat()
    r = crm.get(f"{API}/reports/owners", query_string={"from": today, "to": today})
    assert r.status_code == 200, r.get_json()
    rep_all = r.get_json()
    assert rep_all["scope"] == "all"
    by = {o["cSalesperson"]: o for o in rep_all["owners"]}
    assert [o["cSalesperson"] for o in rep_all["owners"]] == sorted([rep_name, mate_name]) + [""]  # nobody's last
    cad = {x["cCurrency"]: x for x in by[rep_name]["byCurrency"]}
    assert (cad["CAD"]["openCount"], cad["CAD"]["dOpen"], cad["CAD"]["dWeighted"]) == (1, "1000.00", "500.00")
    assert (cad["CAD"]["wonCount"], cad["CAD"]["dWon"]) == (1, "700.00")
    assert (cad["USD"]["openCount"], cad["USD"]["dOpen"], cad["USD"]["dWeighted"]) == (1, "200.00", "20.00")
    assert by[rep_name]["overdue"] == 1 and rep_all["overdue"] == 1
    m = by[mate_name]["byCurrency"][0]
    assert (m["openCount"], m["dOpen"], m["lostCount"], m["dLost"]) == (1, "900.00", 1, "300.00")
    totals = {t["cCurrency"]: t for t in rep_all["totals"]}
    assert (totals["CAD"]["dOpen"], totals["CAD"]["openCount"], totals["USD"]["dOpen"]) == ("1950.00", 3, "200.00")
    # a period without the closing: won / lost leave, the open pipeline stays
    old = crm.get(f"{API}/reports/owners", query_string={"to": "2020-01-01"}).get_json()
    assert all(x["wonCount"] == 0 and x["lostCount"] == 0 for o in old["owners"] for x in o["byCurrency"])
    # filters
    only = crm.get(f"{API}/reports/owners", query_string={"team": "east"}).get_json()
    assert [o["cSalesperson"] for o in only["owners"]] == [mate_name]

    # record scope own: the caller's leads and nobody's
    mine = rep.get(f"{API}/reports/owners").get_json()
    assert mine["scope"] == "own" and {o["cSalesperson"] for o in mine["owners"]} == {rep_name, ""}
    # team: + the leads of its teams
    _members(crm, "EAST", rep_name)
    _scope(rep_name, "team")
    team = rep.get(f"{API}/reports/owners").get_json()
    assert team["scope"] == "team" and {o["cSalesperson"] for o in team["owners"]} == {rep_name, mate_name, ""}
    _scope(rep_name, "all")
    assert {o["cSalesperson"] for o in rep.get(f"{API}/reports/owners").get_json()["owners"]} == {
        rep_name,
        mate_name,
        "",
    }
    # out of scope: 404 on the lead panels; the report needs its screen
    _scope(rep_name, "own")
    assert rep.get(f"{API}/leads/{lost['iNo']}/history").status_code == 404
    assert rep.get(f"{API}/leads/{lost['iNo']}/related").status_code == 404
    assert login(PIPE).get(f"{API}/reports/owners").status_code == 403
    r = crm.get(f"{API}/reports/owners", query_string={"from": "2027-02-01", "to": "2027-01-01"})
    assert (r.status_code, r.get_json()["error"]) == (422, "invalid_range")
