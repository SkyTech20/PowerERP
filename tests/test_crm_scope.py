"""The record scope on the lead routes of the first CRM waves (decision 0039 §5, wave 7 task D): the list, one lead
(GET / PUT / DELETE and its actions), the timeline, the kanban and the won report go through the caller's scope
own / team / all like the routes of wave 6; one lead outside it answers 404 (never 403). The rows of the list and the
cards of the kanban carry `iDuplicates`, the open possible duplicates of the lead (crm_data, feature crm.advanced).
"""

from __future__ import annotations

import pytest
from sqlalchemy import select, update
from test_crm_import import _company_id, confirm, ready, rows_of

from powererp import database
from powererp.models import Role, User

API = "/api/v1/crm"
PIPE = ["crm.pipeline:view", "crm.pipeline:create", "crm.pipeline:edit", "crm.pipeline:delete", "crm.pipeline:close"]


@pytest.fixture
def crm(admin):
    """Teams DIRECT and EAST, each with its stages (DIRECT: NEW, WON); lost reason PRICE."""
    posts = [
        ("teams", {"cCode": "DIRECT", "cDescFR": "Ventes directes", "members": []}),
        ("teams", {"cCode": "EAST", "cDescFR": "Est", "members": []}),
        ("stages", {"cCode": "NEW", "cTeam": "DIRECT", "iSeq": 10, "dDefaultProbability": "10"}),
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
    with database.session_scope() as s:
        role_id = s.scalar(select(User.role_id).where(User.username == username))
        s.execute(update(Role).where(Role.id == role_id).values(record_scope=scope))


def _opp(c, **body):
    r = c.post(f"{API}/leads", json={"cName": "Deal", "cType": "opportunity", "cTeam": "DIRECT", **body})
    assert r.status_code == 201, r.get_json()
    return r.get_json()


def _listed(c, **query):
    r = c.get(f"{API}/leads", query_string={"size": 200, **query})
    assert r.status_code == 200, r.get_json()
    return {x["iNo"] for x in r.get_json()["items"]}, r.get_json()["total"]


def _cards(c, team=""):
    r = c.get(f"{API}/pipeline", query_string={"team": team})
    assert r.status_code == 200, r.get_json()
    return {card["iNo"] for st in r.get_json()["stages"] for card in st["cards"]}


def test_old_lead_routes_follow_the_record_scope_own_team_all(app, crm, login):
    rep = login(PIPE)  # a new role: scope own
    rep_name = _me(rep)
    mate = login(PIPE)
    mate_name = _me(mate)
    mine = _opp(crm, cName="Mine", cSalesperson=rep_name)
    nobody = _opp(crm, cName="Nobody")
    theirs = _opp(crm, cName="Theirs", cSalesperson=mate_name, cTeam="EAST")
    won = _opp(crm, cName="Won theirs", cSalesperson=mate_name)
    assert crm.post(f"{API}/leads/{won['iNo']}/win").status_code == 200

    # own: the list, its total, the kanban and the won report hold the caller's leads and nobody's
    seen, total = _listed(rep)
    assert {mine["iNo"], nobody["iNo"]} <= seen and not {theirs["iNo"], won["iNo"]} & seen
    assert total == len(seen)
    assert theirs["iNo"] not in _cards(rep) and {mine["iNo"], nobody["iNo"]} <= _cards(rep)
    assert theirs["iNo"] not in _cards(rep, "EAST")
    assert rep.get(f"{API}/reports/won").get_json()["count"] == 0
    assert crm.get(f"{API}/reports/won").get_json()["count"] >= 1  # the administrator sees all

    # one lead outside the scope: 404 on every route of the lead, never 403, and nothing changed
    out = theirs["iNo"]
    for method, path, body in (
        ("get", f"{API}/leads/{out}", None),
        ("put", f"{API}/leads/{out}", {"cName": "Hijacked"}),
        ("get", f"{API}/leads/{out}/timeline", None),
        ("post", f"{API}/leads/{out}/messages", {"cBody": "hello"}),
        ("get", f"{API}/leads/{out}/activities", None),
        ("post", f"{API}/leads/{out}/activities", {"cSummary": "Call", "cAssignedUser": rep_name}),
        ("post", f"{API}/leads/{out}/stage", {"cStage": "E1"}),
        ("post", f"{API}/leads/{out}/win", {}),
        ("post", f"{API}/leads/{out}/lose", {"cLostReason": "PRICE"}),
        ("post", f"{API}/leads/{won['iNo']}/restore", {}),
        ("delete", f"{API}/leads/{out}", None),
    ):
        r = getattr(rep, method)(path, json=body) if body is not None else getattr(rep, method)(path)
        assert r.status_code == 404, (method, path, r.status_code, r.get_json())
        assert r.get_json()["error"] == "not_found"
    after = crm.get(f"{API}/leads/{out}").get_json()
    assert (after["cName"], after["cStatus"]) == ("Theirs", "open")
    assert rep.get(f"{API}/leads/{mine['iNo']}").status_code == 200
    assert rep.get(f"{API}/leads/{mine['iNo']}/timeline").status_code == 200
    assert rep.get(f"{API}/leads/{nobody['iNo']}").status_code == 200  # unassigned: everyone's

    # handing one of mine to a colleague answers the lead (it then leaves my scope)
    r = rep.put(f"{API}/leads/{mine['iNo']}", json={"cSalesperson": mate_name})
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["cSalesperson"] == mate_name
    assert rep.get(f"{API}/leads/{mine['iNo']}").status_code == 404
    # a lead I create for someone else is answered too
    r = rep.post(f"{API}/leads", json={"cName": "For mate", "cSalesperson": mate_name})
    assert r.status_code == 201, r.get_json()

    # team: + the leads of the teams the user is a member of
    assert crm.put(f"{API}/teams/EAST", json={"members": [{"cUser": rep_name, "lActive": True}]}).status_code == 200
    _scope(rep_name, "team")
    assert out in _listed(rep)[0] and out in _cards(rep, "EAST")
    assert rep.get(f"{API}/leads/{out}").status_code == 200
    assert mine["iNo"] not in _listed(rep)[0]  # DIRECT is not one of its teams
    # all: everything
    _scope(rep_name, "all")
    seen, _total = _listed(rep)
    assert {mine["iNo"], nobody["iNo"], theirs["iNo"], won["iNo"]} <= seen
    assert rep.get(f"{API}/reports/won").get_json()["count"] >= 1


def _flagged_pair(admin):
    """Two leads with the same e-mail through the import (flagged as possible duplicates): their numbers."""
    head = "External ID;Title;Company;Email;Phone\n"
    first = confirm(
        admin, ready(admin, (head + "SC-1;Zqxscope one;;dup@zqxscope.example;\n").encode(), kind="leads")["id"]
    )
    second = confirm(
        admin, ready(admin, (head + "SC-2;Zqxscope two;;dup@zqxscope.example;\n").encode(), kind="leads")["id"]
    )
    assert rows_of(second)[0]["cAction"] == "flag"
    return int(rows_of(first)[0]["cRecord"]), int(rows_of(second)[0]["cRecord"])


def test_the_list_and_the_kanban_carry_the_open_duplicates(crm):
    a, b = _flagged_pair(crm)
    single = _opp(crm, cName="Alone")["iNo"]
    rows = {x["iNo"]: x for x in crm.get(f"{API}/leads", query_string={"size": 200}).get_json()["items"]}
    assert (rows[a]["iDuplicates"], rows[b]["iDuplicates"], rows[single]["iDuplicates"]) == (1, 1, 0)
    # an opportunity on the kanban too
    r = crm.post(f"{API}/leads/{a}/convert", json={"cTeam": "DIRECT"})
    assert r.status_code == 200, r.get_json()
    cards = {c["iNo"]: c for st in crm.get(f"{API}/pipeline?team=DIRECT").get_json()["stages"] for c in st["cards"]}
    assert cards[a]["iDuplicates"] == 1 and cards[single]["iDuplicates"] == 0
    assert "score" in cards[a]
    # dismissed: no longer counted
    pair = next(
        p["id"]
        for p in crm.get("/api/v1/crm/duplicates?kind=lead").get_json()["items"]
        if {p["a"]["iNo"], p["b"]["iNo"]} == {a, b}
    )
    assert crm.post(f"/api/v1/crm/duplicates/{pair}/dismiss").status_code == 200
    rows = {x["iNo"]: x for x in crm.get(f"{API}/leads", query_string={"size": 200}).get_json()["items"]}
    assert rows[a]["iDuplicates"] == 0 and rows[b]["iDuplicates"] == 0


def test_the_duplicates_count_needs_the_advanced_crm(crm, clock, plan_tier):
    a, _b = _flagged_pair(crm)
    clock.set("2026-12-10T15:00:00+00:00")
    plan_tier.publish("TEAM")
    plan_tier(_company_id(), "FREE")
    rows = {x["iNo"]: x for x in crm.get(f"{API}/leads", query_string={"size": 200}).get_json()["items"]}
    assert rows[a]["iDuplicates"] == 0  # the Free plan has no crm.advanced: no count, the list still answers


def test_the_duplicates_badge_and_the_lead_form_list_follow_the_record_scope(crm, login):
    """iDuplicates counts only the pairs whose other lead is inside the caller's record scope, the same pairs the
    lead form's list (GET .../leads/<no>/duplicates) shows; a lead outside the scope has no list (404)."""
    a, b = _flagged_pair(crm)
    rep = login(PIPE)  # scope own
    rep_name = _me(rep)
    mate = _me(login(PIPE))
    _scope(rep_name, "own")
    assert crm.put(f"{API}/leads/{b}", json={"cSalesperson": mate}).status_code == 200
    rows = {x["iNo"]: x for x in rep.get(f"{API}/leads", query_string={"size": 200}).get_json()["items"]}
    assert b not in rows and rows[a]["iDuplicates"] == 0
    assert rep.get(f"{API}/leads/{a}/duplicates").get_json()["items"] == []
    assert rep.get(f"{API}/leads/{b}/duplicates").status_code == 404
    # the administrator (all) still sees the pair, and so does the rep once the other lead is in its scope
    admin_rows = {x["iNo"]: x for x in crm.get(f"{API}/leads", query_string={"size": 200}).get_json()["items"]}
    assert admin_rows[a]["iDuplicates"] == 1
    assert [i["iNo"] for i in crm.get(f"{API}/leads/{a}/duplicates").get_json()["items"]] == [b]
    assert crm.put(f"{API}/leads/{b}", json={"cSalesperson": rep_name}).status_code == 200
    rows = {x["iNo"]: x for x in rep.get(f"{API}/leads", query_string={"size": 200}).get_json()["items"]}
    assert rows[a]["iDuplicates"] == rows[b]["iDuplicates"] == 1
    assert [i["iNo"] for i in rep.get(f"{API}/leads/{a}/duplicates").get_json()["items"]] == [b]
