"""The record scope on the lead routes of the first CRM waves (decision 0039 §5, wave 7 task D): the list, one lead
(GET / PUT / DELETE and its actions), the timeline, the kanban and the won report go through the caller's scope
own / team / all like the routes of wave 6; one lead outside it answers 404 (never 403). The rows of the list and the
cards of the kanban carry `iDuplicates`, the open possible duplicates of the lead (crm_data, feature crm.advanced).

From "The contract of decision 0045" on: the CRM hardening, one section per point (C1 version, C2 / C3 scope, C4
permissions, C5 salespersons, C6 inactive references, C7 amounts, C8 conversion), then the isolation, the bounds, the
plan and the dates. The races are in tests/test_crm_concurrency.py.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from conftest import role
from sqlalchemy import func, select, text, update
from test_crm_import import _company_id, confirm, ready, rows_of
from test_users_saas import add_company

from powererp import database
from powererp.container import container_of
from powererp.core import permissions as P
from powererp.models import Role, User
from powererp.models.crm import crm_leads
from powererp.models.records import activities, record_messages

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


# ================================================================== The contract of decision 0045
ACTIVITIES = "/api/v1/activities"
SALESPERSONS = "/api/lookups/salespersons"


def _ok(r, status=200):
    assert r.status_code == status, (r.status_code, r.get_json())
    return r.get_json()


def _refused(r, status, error, field=None):
    """The answer is this error on this field (field None: the answer names none, or it is not part of the contract)."""
    body = r.get_json()
    assert (r.status_code, body.get("error")) == (status, error), (r.status_code, body)
    if field is not None:
        assert body.get("field") == field, body
    return body


def _lead(c, **body):
    return _ok(c.post(f"{API}/leads", json={"cName": "Prospect", **body}), 201)


def _item(c, no):
    return _ok(c.get(f"{API}/leads/{no}"))


def _act(c, no, **body):
    return _ok(c.post(f"{API}/leads/{no}/activities", json={"cSummary": "Call back", **body}), 201)


def _company():
    """The administrator's company (read in the database: after plan_tier there is no default tenant any more)."""
    with database.engine.connect() as con:
        return con.execute(text("SELECT min(id) FROM companies WHERE code = 'MAIN'")).scalar_one()


def _wrong(cases, call, expected):
    """The cases whose answer is not `expected(status, error, field)`, with that answer: [] when all are right. For
    the tables of inputs that change nothing (a test of its own for each would only be slower)."""
    out = []
    for case in cases:
        r = call(case)
        body = r.get_json()
        body = body if isinstance(body, dict) else {}
        got = (r.status_code, body.get("error"), body.get("field"))
        if not expected(case, *got):
            out.append((repr(case)[:90], got))
    return out


def _user_id(username):
    with database.session_scope() as s:
        return s.scalar(select(User.id).where(User.username == username))


def _deactivate(admin, username):
    _ok(admin.put(f"/api/users/{_user_id(username)}", json={"active": False}))


def _join(admin, team, *users, **fields):
    """The team has these members (and these other fields)."""
    _ok(admin.put(f"{API}/teams/{team}", json={"members": [{"cUser": u, "lActive": True} for u in users], **fields}))


def _set_lead(no, **columns):
    """Columns of a lead of the administrator's company written straight in the database (a state of older data)."""
    with database.engine.begin() as con:
        con.execute(
            update(crm_leads).where(crm_leads.c.company_id == _company(), crm_leads.c.no == no).values(**columns)
        )


def _count(table, **where):
    with database.engine.connect() as con:
        q = select(func.count()).select_from(table).where(*(table.c[k] == v for k, v in where.items()))
        return con.execute(q).scalar_one()


def _lead_id(no):
    with database.engine.connect() as con:
        q = select(crm_leads.c.id).where(crm_leads.c.company_id == _company(), crm_leads.c.no == no)
        return con.execute(q).scalar_one()


def _customers(c):
    return _ok(c.get("/api/customers?size=1"))["total"]


def _customer(c, code, **body):
    return _ok(c.post("/api/customers", json={"cCode": code, "cName": f"Name of {code}", **body}), 201)


def _mark_won(app, no, order):
    """An order confirmed from the opportunity (the orders wave calls the service, there is no route)."""
    with app.test_request_context(), database.unit_of_work():
        return container_of(app).get("crm").mark_won(no, order)


@pytest.fixture
def no_propagation(app, monkeypatch):
    """An unexpected exception is answered 500, as in production, instead of being raised in the test."""
    monkeypatch.setitem(app.config, "PROPAGATE_EXCEPTIONS", False)


# ------------------------------------------------------------------ permissions
LEAD_1, ACT_1 = f"{API}/leads/1", f"{ACTIVITIES}/1"
CRM_ROUTES = [
    # (method, path, the permissions that open it)
    ("get", f"{API}/leads", ["crm.pipeline:view"]),
    ("post", f"{API}/leads", ["crm.pipeline:create"]),
    ("get", LEAD_1, ["crm.pipeline:view"]),
    ("put", LEAD_1, ["crm.pipeline:edit"]),
    ("delete", LEAD_1, ["crm.pipeline:delete"]),
    ("post", f"{LEAD_1}/stage", ["crm.pipeline:edit"]),
    ("post", f"{LEAD_1}/convert", ["crm.pipeline:convert"]),
    ("post", f"{LEAD_1}/win", ["crm.pipeline:close"]),
    ("post", f"{LEAD_1}/lose", ["crm.pipeline:close"]),
    ("post", f"{LEAD_1}/restore", ["crm.pipeline:close"]),
    ("post", f"{LEAD_1}/assign", ["crm.pipeline:edit"]),
    ("get", f"{LEAD_1}/timeline", ["crm.pipeline:view"]),
    ("get", f"{LEAD_1}/history", ["crm.pipeline:view"]),
    ("get", f"{LEAD_1}/related", ["crm.pipeline:view"]),
    ("post", f"{LEAD_1}/messages", ["crm.pipeline:edit"]),
    ("get", f"{LEAD_1}/activities", ["crm.pipeline:view"]),
    ("post", f"{LEAD_1}/activities", ["crm.pipeline:edit"]),
    ("get", f"{API}/pipeline", ["crm.pipeline:view"]),
    ("get", f"{API}/reports/won", ["crm.pipeline:view"]),
    ("get", f"{API}/reports/owners", ["crm.report:view"]),
    ("get", ACTIVITIES, ["crm.activities:view"]),
    ("get", f"{ACTIVITIES}/reminders", ["crm.activities:view"]),
    # C4: the activities open with the screen of their record too
    ("get", ACT_1, ["crm.activities:view", "crm.pipeline:view"]),
    ("put", ACT_1, ["crm.activities:edit", "crm.pipeline:edit"]),
    ("delete", ACT_1, ["crm.activities:delete", "crm.pipeline:delete"]),
    ("post", f"{ACT_1}/done", ["crm.activities:edit", "crm.pipeline:edit"]),
    ("post", f"{ACT_1}/cancel", ["crm.activities:edit", "crm.pipeline:edit"]),
    ("get", f"{API}/teams", ["crm.teams:view"]),
    ("post", f"{API}/teams", ["crm.teams:create"]),
    ("put", f"{API}/teams/DIRECT", ["crm.teams:edit"]),
    ("delete", f"{API}/teams/DIRECT", ["crm.teams:delete"]),
    ("post", f"{API}/stages", ["crm.teams:create"]),
    ("post", f"{API}/tags", ["crm.setup:create"]),
    ("put", f"{API}/lost-reasons/PRICE", ["crm.setup:edit"]),
    ("delete", f"{API}/lost-reasons/PRICE", ["crm.setup:delete"]),
    ("post", "/api/v1/utm/sources", ["crm.setup:create"]),
    ("post", "/api/v1/activity-types", ["crm.setup:create"]),
    # the assignment, the scoring and the web form (0043)
    ("get", f"{API}/settings/assignment", ["crm.setup:view"]),
    ("put", f"{API}/settings/assignment", ["crm.setup:edit"]),
    ("post", f"{API}/assign", ["crm.setup:edit"]),
    ("get", f"{API}/settings/scoring", ["crm.setup:view"]),
    ("put", f"{API}/settings/scoring", ["crm.setup:edit"]),
    ("post", f"{API}/scoring/recompute", ["crm.setup:edit"]),
    ("get", f"{API}/settings/web-form", ["crm.setup:view"]),
    ("put", f"{API}/settings/web-form", ["crm.setup:edit"]),
    ("post", f"{API}/settings/web-form/token", ["crm.setup:edit"]),
    # the import, the duplicates and the merge
    ("get", "/api/v1/imports", ["crm.import:view"]),
    ("post", "/api/v1/imports", ["crm.import:create"]),
    ("get", "/api/v1/imports/1", ["crm.import:view"]),
    ("post", "/api/v1/imports/1/preview", ["crm.import:create"]),
    ("post", "/api/v1/imports/1/confirm", ["crm.import:create"]),
    ("get", f"{API}/duplicates", ["crm.duplicates:view"]),
    ("post", f"{API}/duplicates/scan", ["crm.duplicates:edit"]),
    ("post", f"{API}/duplicates/1/dismiss", ["crm.duplicates:edit"]),
    ("get", f"{LEAD_1}/duplicates", ["crm.pipeline:view"]),
    ("get", "/api/v1/customers/HOTEL-LAURIER/merge-preview?other=X", ["crm.duplicates:view"]),
    ("post", "/api/v1/customers/merge", ["crm.duplicates:merge"]),
]


def test_every_crm_route_refuses_a_role_without_its_action(crm, login):
    """A role with every CRM permission but those of the route: 403 forbidden, whether the record exists or not."""
    every = [p for p in P.all_permissions() if p.startswith("crm.")]
    clients, wrong = {}, []
    for method, path, needed in CRM_ROUTES:
        key = tuple(needed)
        if key not in clients:
            clients[key] = login([p for p in every if p not in needed])
        r = getattr(clients[key], method)(path, **({} if method == "get" else {"json": {}}))
        if (r.status_code, (r.get_json() or {}).get("error")) != (403, "forbidden"):
            wrong.append((method, path, r.status_code, r.get_json()))
    assert wrong == []


def test_an_activity_opens_with_the_pipeline_screen_alone(crm, login):
    """C4: crm.pipeline without any crm.activities permission reads, changes, finishes and cancels an activity."""
    rep = login(["crm.pipeline:view", "crm.pipeline:edit"])
    no = _lead(crm)["iNo"]
    one, two = _act(rep, no)["id"], _act(rep, no)["id"]
    assert _ok(rep.get(f"{ACTIVITIES}/{one}"))["id"] == one
    assert _ok(rep.put(f"{ACTIVITIES}/{one}", json={"cSummary": "Write"}))["cSummary"] == "Write"
    assert _ok(rep.post(f"{ACTIVITIES}/{one}/done", json={}))["activity"]["cStatus"] == "done"
    assert _ok(rep.post(f"{ACTIVITIES}/{two}/cancel"))["cStatus"] == "cancelled"


def test_an_activity_is_closed_to_a_role_with_neither_screen(crm, login):
    act = _act(crm, _lead(crm)["iNo"])["id"]
    nobody = login(["crm.setup:view", "sales.customers:view"])
    assert not _wrong(
        [("get", ""), ("put", ""), ("post", "/done"), ("post", "/cancel"), ("delete", "")],
        lambda c: getattr(nobody, c[0])(f"{ACTIVITIES}/{act}{c[1]}", **({} if c[0] == "get" else {"json": {}})),
        lambda _c, *got: got[:2] == (403, "forbidden"),
    )
    assert _ok(crm.get(f"{ACTIVITIES}/{act}"))["cStatus"] == "open"


# ------------------------------------------------------------------ C1: the version of a lead
def test_a_new_lead_has_version_1_and_its_etag(crm):
    r = crm.post(f"{API}/leads", json={"cName": "Versioned"})
    assert _ok(r, 201)["iVersion"] == 1 and r.headers["ETag"] == '"1"'
    r = crm.get(f"{API}/leads/{r.get_json()['iNo']}")
    assert _ok(r)["iVersion"] == 1 and r.headers["ETag"] == '"1"'


@pytest.mark.parametrize("header", [True, False], ids=["If-Match", "body"])
def test_a_put_with_the_current_version_passes_and_with_a_stale_one_is_409(crm, header):
    no = _lead(crm)["iNo"]

    def put(version, name):
        if header:
            return crm.put(f"{API}/leads/{no}", json={"cName": name}, headers={"If-Match": f'"{version}"'})
        return crm.put(f"{API}/leads/{no}", json={"cName": name, "iVersion": version})

    r = put(1, "First")
    assert _ok(r)["iVersion"] == 2 and r.headers["ETag"] == '"2"'
    assert _refused(put(1, "Second"), 409, "stale_version", "iVersion")["detail"] == "2"
    after = _item(crm, no)
    assert (after["cName"], after["iVersion"]) == ("First", 2)


def test_a_put_without_a_version_passes(crm):
    no = _lead(crm)["iNo"]
    assert _ok(crm.put(f"{API}/leads/{no}", json={"cName": "A"}))["iVersion"] == 2
    assert _ok(crm.put(f"{API}/leads/{no}", json={"cName": "B"}, headers={"If-Match": "*"}))["iVersion"] == 3


def test_a_malformed_version_is_422(crm):
    no = _lead(crm)["iNo"]
    cases = [
        ({"iVersion": "abc"}, {}, "iVersion"),
        ({"iVersion": -1}, {}, "iVersion"),
        ({"iVersion": [1]}, {}, "iVersion"),
        ({}, {"If-Match": "abc"}, "If-Match"),
        ({"iVersion": 1}, {"If-Match": '"2"'}, "iVersion"),  # the client contradicts itself
    ]
    assert not _wrong(
        cases,
        lambda c: crm.put(f"{API}/leads/{no}", json={"cName": "x", **c[0]}, headers=c[1]),
        lambda c, *got: got == (422, "invalid_value", c[2]),
    )
    assert _item(crm, no)["cName"] == "Prospect"


def test_each_action_adds_one_to_the_version(app, crm):
    no = _lead(crm, cTeam="DIRECT")["iNo"]
    steps = [
        ("convert", {}),
        ("lose", {"cLostReason": "PRICE"}),
        ("restore", {}),
        ("stage", {"cStage": "WON"}),
        ("restore", {}),
        ("win", {}),
        ("restore", {}),
    ]
    for version, (action, body) in enumerate(steps, 2):
        r = crm.post(f"{API}/leads/{no}/{action}", json=body)
        assert _ok(r)["iVersion"] == version, action
        assert r.headers["ETag"] == f'"{version}"', action
    assert _mark_won(app, no, 5012) == "won"
    assert _item(crm, no)["iVersion"] == len(steps) + 2
    assert _mark_won(app, no, 5013) == "already_won"  # nothing changed
    assert _item(crm, no)["iVersion"] == len(steps) + 2


def test_an_activity_and_a_note_leave_the_version(crm):
    no = _lead(crm)["iNo"]
    act = _act(crm, no)["id"]
    _ok(crm.post(f"{API}/leads/{no}/messages", json={"cBody": "Met them"}), 201)
    _ok(crm.post(f"{ACTIVITIES}/{act}/done", json={}))
    after = _item(crm, no)
    assert after["dLastActivity"] and after["iVersion"] == 1


def test_a_refused_change_leaves_the_version(crm):
    no = _lead(crm)["iNo"]
    _refused(crm.put(f"{API}/leads/{no}", json={"cName": ""}), 422, "required", "cName")
    _refused(crm.post(f"{API}/leads/{no}/restore"), 409, "invalid_status", "cStatus")
    assert _item(crm, no)["iVersion"] == 1


def test_a_reassignment_adds_one_to_the_version(crm, login):
    rep = _me(login(PIPE))
    no = _lead(crm)["iNo"]
    r = crm.post(f"{API}/leads/{no}/assign", json={"cSalesperson": rep})
    assert _ok(r)["iVersion"] == 2
    _refused(crm.put(f"{API}/leads/{no}", json={"cName": "Late", "iVersion": 1}), 409, "stale_version", "iVersion")


def test_the_assignment_rules_make_an_older_form_stale(crm, login):
    """ "Assign now" changes the lead a user has open: its save must not put the old salesperson back."""
    rep = _me(login(PIPE))
    opened = _lead(crm, cTeam="DIRECT")
    _join(crm, "DIRECT", rep, lAssignEnabled=True)
    _ok(crm.put(f"{API}/settings/assignment", json={"lEnabled": True, "cDefaultTeam": "DIRECT"}))
    assert _ok(crm.post(f"{API}/assign", json={}))["assigned"] >= 1
    after = _item(crm, opened["iNo"])
    assert (after["cSalesperson"], after["iVersion"]) == (rep, opened["iVersion"] + 1)
    _refused(crm.put(f"{API}/leads/{opened['iNo']}", json=opened), 409, "stale_version", "iVersion")
    assert _item(crm, opened["iNo"])["cSalesperson"] == rep


def test_a_merge_of_customers_adds_one_to_the_version_of_their_leads(crm):
    """The merge writes crm_leads.customer (0043 §4): a form opened before it would put the merged code back."""
    _customer(crm, "MRG-A")
    _customer(crm, "MRG-B")
    moved, kept = _lead(crm, cCustomer="MRG-B"), _lead(crm, cCustomer="MRG-A")
    body = {"master": "MRG-A", "others": ["MRG-B"], "versions": {"MRG-A": 0, "MRG-B": 0}}
    _ok(crm.post("/api/v1/customers/merge", json=body))
    after = _item(crm, moved["iNo"])
    assert (after["cCustomer"], after["iVersion"]) == ("MRG-A", 2)
    assert _item(crm, kept["iNo"])["iVersion"] == 1


# ------------------------------------------------------------------ C2: the record scope of the leads
@pytest.fixture
def sides(crm, login):
    """Two salespersons: rep (a client, of team EAST) and mate; one opportunity of each and nobody's, with amounts;
    theirs is in the team of rep, far in the team of nobody."""
    rep = login([*PIPE, "crm.pipeline:convert", "crm.activities:view", "crm.activities:edit", "crm.report:view"])
    mate = login(PIPE)
    names = _me(rep), _me(mate)
    _join(crm, "EAST", names[0])
    return {
        "rep": rep,
        "mate": mate,
        "rep_name": names[0],
        "mate_name": names[1],
        "mine": _opp(crm, cName="Mine", cSalesperson=names[0], dExpectedRevenue="1")["iNo"],
        "nobody": _opp(crm, cName="Nobody", dExpectedRevenue="10")["iNo"],
        "theirs": _opp(crm, cName="Theirs", cSalesperson=names[1], cTeam="EAST", dExpectedRevenue="100")["iNo"],
        "far": _opp(crm, cName="Far", cSalesperson=names[1], dExpectedRevenue="1000")["iNo"],
    }


SCOPES = [
    ("own", {"mine", "nobody"}),
    ("team", {"mine", "nobody", "theirs"}),
    ("all", {"mine", "nobody", "theirs", "far"}),
]
WORTH = {"mine": 1, "nobody": 10, "theirs": 100, "far": 1000}


@pytest.mark.parametrize("scope, seen", SCOPES)
def test_the_list_and_the_kanban_totals_count_only_the_scope(sides, scope, seen):
    rep = sides["rep"]
    _scope(sides["rep_name"], scope)
    assert _listed(rep) == ({sides[k] for k in seen}, len(seen))
    page = _ok(rep.get(f"{API}/leads?size=1&page=2"))
    assert (page["total"], len(page["items"])) == (len(seen), 1)
    stages = _ok(rep.get(f"{API}/pipeline"))["stages"]
    assert sum(st["count"] for st in stages) == len(seen)
    assert sum(float(t["dRevenue"]) for st in stages for t in st["totals"]) == sum(WORTH[k] for k in seen)


@pytest.mark.parametrize("scope, seen", SCOPES)
def test_the_won_and_owner_reports_sum_only_the_scope(crm, sides, scope, seen):
    for key in WORTH:
        _ok(crm.post(f"{API}/leads/{sides[key]}/win"))
    _scope(sides["rep_name"], scope)
    revenue = f"{sum(WORTH[k] for k in seen)}.00"
    won = _ok(sides["rep"].get(f"{API}/reports/won"))
    assert (won["count"], [t["dRevenue"] for t in won["byCurrency"]]) == (len(seen), [revenue])
    owners = _ok(sides["rep"].get(f"{API}/reports/owners"))
    assert (owners["scope"], [t["dWon"] for t in owners["totals"]]) == (scope, [revenue])


@pytest.mark.parametrize("scope, seen", SCOPES)
def test_a_filter_on_a_colleague_does_not_widen_the_scope(crm, sides, scope, seen):
    """Through the query, and through a shared saved view that names the colleague."""
    rep, mate = sides["rep"], sides["mate_name"]
    theirs = {sides[k] for k in seen & {"theirs", "far"}}
    view = {"screen": "crm.pipeline", "name": "Of mate", "shared": True, "filters": {"salesperson": mate}}
    _ok(crm.post("/api/v1/saved-views", json=view), 201)
    _scope(sides["rep_name"], scope)
    [saved] = _ok(rep.get("/api/v1/saved-views?screen=crm.pipeline"))["items"]
    assert saved["filters"] == {"salesperson": mate}
    assert _listed(rep, **saved["filters"]) == (theirs, len(theirs))
    owners = _ok(rep.get(f"{API}/reports/owners", query_string={"salesperson": mate}))["owners"]
    assert {o["cSalesperson"] for o in owners if o["byCurrency"]} == ({mate} if theirs else set())


def test_a_leader_who_is_not_a_member_sees_the_leads_of_the_team(crm, sides):
    rep, name = sides["rep"], sides["rep_name"]
    _scope(name, "team")
    _join(crm, "EAST")
    assert rep.get(f"{API}/leads/{sides['theirs']}").status_code == 404
    _join(crm, "EAST", cLeader=name)
    assert rep.get(f"{API}/leads/{sides['theirs']}").status_code == 200
    _ok(crm.put(f"{API}/teams/EAST", json={"lActive": False}))  # an inactive team gives nothing
    assert rep.get(f"{API}/leads/{sides['theirs']}").status_code == 404


def test_an_inactive_member_does_not_see_the_leads_of_the_team(crm, sides):
    _scope(sides["rep_name"], "team")
    _ok(crm.put(f"{API}/teams/EAST", json={"members": [{"cUser": sides["rep_name"], "lActive": False}]}))
    assert sides["rep"].get(f"{API}/leads/{sides['theirs']}").status_code == 404


def test_the_scope_ignores_the_case_of_the_names(crm, sides):
    rep, name = sides["rep"], sides["rep_name"]
    _set_lead(sides["mine"], salesperson=name.upper())
    assert sides["mine"] in _listed(rep)[0] and sides["mine"] in _cards(rep)
    assert _item(rep, sides["mine"])["cName"] == "Mine"
    _scope(name, "team")
    _set_lead(sides["theirs"], team="east")
    assert sides["theirs"] in _listed(rep)[0]
    assert _item(rep, sides["theirs"])["cName"] == "Theirs"


def test_a_write_outside_the_scope_is_404_like_an_unknown_lead(sides):
    """The two answers are the same, so nobody learns that the lead exists."""
    for path, body in (
        ("", {"cName": "x"}),
        ("/convert", {}),
        ("/assign", {"cSalesperson": "admin"}),
        ("/stage", {"cStage": "NOPE"}),
    ):
        call = sides["rep"].post if path else sides["rep"].put
        for no in (sides["far"], 999999):
            r = call(f"{API}/leads/{no}{path}", json=body)
            assert (r.status_code, r.get_json()) == (404, {"error": "not_found"}), (path, no)


def test_a_conversion_that_hands_the_lead_over_answers_it_once(crm, sides):
    no = _lead(crm, cTeam="DIRECT")["iNo"]
    r = sides["rep"].post(f"{API}/leads/{no}/convert", json={"cSalesperson": sides["mate_name"]})
    assert _ok(r)["cSalesperson"] == sides["mate_name"]
    assert sides["rep"].get(f"{API}/leads/{no}").status_code == 404
    assert _item(sides["mate"], no)["cType"] == "opportunity"


@pytest.mark.parametrize("route", ["create", "update", "convert"])
def test_a_customer_outside_the_scope_is_refused_without_its_name(crm, sides, route):
    _customer(crm, "ZQX-SECRET", cName="Zqxhidden Foods", cSalesperson=sides["mate_name"])
    rep, body = sides["rep"], {"cCustomer": "ZQX-SECRET"}
    no = _lead(crm, cSalesperson=sides["rep_name"], cTeam="DIRECT")["iNo"]
    r = {
        "create": lambda: rep.post(f"{API}/leads", json={"cName": "x", **body}),
        "update": lambda: rep.put(f"{API}/leads/{no}", json=body),
        "convert": lambda: rep.post(f"{API}/leads/{no}/convert", json={"action": "link", **body}),
    }[route]()
    _refused(r, 422, "unknown_ref", "cCustomer")
    assert "zqxhidden" not in r.get_data(as_text=True).lower()
    after = _item(rep, no)
    assert (after["cCustomer"], after["cPartnerName"], after["cType"]) == ("", "", "lead")


def test_a_customer_already_on_the_lead_is_not_checked_again(crm, sides):
    _customer(crm, "ZQX-SECRET", cSalesperson=sides["mate_name"])
    no = _lead(crm, cSalesperson=sides["rep_name"], cCustomer="ZQX-SECRET")["iNo"]
    r = sides["rep"].put(f"{API}/leads/{no}", json={"cName": "Renamed", "cCustomer": "zqx-secret"})
    assert _ok(r)["cName"] == "Renamed"


def test_no_quote_from_an_opportunity_outside_the_scope(crm, login):
    rep = login([*PIPE, "sales.quotes:view", "sales.quotes:create"])
    mate = _me(login(PIPE))
    far = _opp(crm, cSalesperson=mate, cCustomer="HOTEL-LAURIER")["iNo"]
    mine = _opp(crm, cSalesperson=_me(rep), cCustomer="HOTEL-LAURIER")["iNo"]
    lines = [{"cProduct": "TUBE-T8", "dQty": "1"}]
    _refused(rep.post("/api/v1/quotes", json={"iOpportunity": far, "lines": lines}), 422, "unknown_ref", "iOpportunity")
    assert rep.get(f"{API}/leads/{far}/quotes").status_code == 404
    assert _ok(crm.get(f"{API}/leads/{far}/quotes"))["total"] == 0
    assert _ok(rep.post("/api/v1/quotes", json={"iOpportunity": mine, "lines": lines}), 201)["iOpportunity"] == mine


# ------------------------------------------------------------------ C3: the record scope of the activities
@pytest.fixture
def tasks(crm, sides):
    """The activities of `sides`: given (rep's, on a lead it does not see), hidden (mate's, on that lead), around
    (mate's, on rep's lead) and team (mate's, on the lead of rep's team). The administrator has none."""
    rep, mate = sides["rep_name"], sides["mate_name"]
    return {
        **sides,
        "given": _act(crm, sides["far"], cAssignedUser=rep)["id"],
        "hidden": _act(crm, sides["far"], cAssignedUser=mate)["id"],
        "around": _act(crm, sides["mine"], cAssignedUser=mate)["id"],
        "team": _act(crm, sides["theirs"], cAssignedUser=mate)["id"],
    }


@pytest.mark.parametrize(
    "scope, seen",
    [
        ("own", {"given", "around"}),
        ("team", {"given", "around", "team"}),
        ("all", {"given", "around", "team", "hidden"}),
    ],
)
def test_everyones_activities_are_those_of_the_scope_and_pages_are_exact(tasks, scope, seen):
    rep = tasks["rep"]
    _scope(tasks["rep_name"], scope)
    page = _ok(rep.get(f"{ACTIVITIES}?user=*"))
    assert ({a["id"] for a in page["items"]}, page["total"]) == ({tasks[k] for k in seen}, len(seen))
    paged = []
    for n in range(1, len(seen) + 1):
        one = _ok(rep.get(f"{ACTIVITIES}?user=*&size=1&page={n}"))
        assert (one["total"], len(one["items"])) == (len(seen), 1)
        paged.append(one["items"][0]["id"])
    assert sorted(paged) == sorted(tasks[k] for k in seen)
    assert _ok(rep.get(f"{ACTIVITIES}?user=*&size=1&page={len(seen) + 1}"))["items"] == []


def test_the_counts_are_always_the_callers(tasks):
    for user in ({}, {"user": "*"}, {"user": tasks["mate_name"]}):
        page = _ok(tasks["rep"].get(ACTIVITIES, query_string=user))
        assert page["counts"] == {"overdue": 0, "today": 1, "planned": 0}, user


def test_the_counts_of_a_caller_with_no_activity_stay_at_zero(crm, tasks):
    page = _ok(crm.get(f"{ACTIVITIES}?user=*"))
    assert page["total"] == 4 and page["counts"] == {"overdue": 0, "today": 0, "planned": 0}


def test_an_activity_outside_the_scope_is_404(crm, login, tasks):
    rep = login([*PIPE, "crm.activities:view", "crm.activities:edit", "crm.activities:delete"])  # nothing of its own
    calls = [("get", ""), ("put", ""), ("post", "/cancel"), ("post", "/done"), ("delete", "")]
    assert not _wrong(
        calls,
        lambda c: getattr(rep, c[0])(
            f"{ACTIVITIES}/{tasks['hidden']}{c[1]}", **({"json": {"cSummary": "Hijacked"}} if c[0] != "get" else {})
        ),
        lambda _c, *got: got == (404, "not_found", None),
    )
    after = _ok(crm.get(f"{ACTIVITIES}/{tasks['hidden']}"))
    assert (after["cSummary"], after["cStatus"]) == ("Call back", "open")


def test_a_filter_on_a_lead_outside_the_scope_shows_only_ones_own(tasks):
    r = tasks["rep"].get(f"{ACTIVITIES}?user=*&model=crm_leads&resId={_lead_id(tasks['far'])}")
    assert [a["id"] for a in _ok(r)["items"]] == [tasks["given"]]


def test_an_assignee_finishes_its_activity_without_reaching_the_lead(crm, tasks):
    rep, far = tasks["rep"], tasks["far"]
    assert _ok(rep.get(f"{ACTIVITIES}/{tasks['given']}"))["id"] == tasks["given"]
    done = _ok(rep.post(f"{ACTIVITIES}/{tasks['given']}/done", json={"cFeedback": "Reached"}))["activity"]
    assert (done["cStatus"], done["cDoneBy"]) == ("done", tasks["rep_name"])
    assert _item(crm, far)["dLastActivity"]  # the hook of the lead is a system path
    for path in ("", "/timeline", "/activities"):
        assert rep.get(f"{API}/leads/{far}{path}").status_code == 404, path


# ------------------------------------------------------------------ C5: the salespersons
@pytest.fixture
def people(admin):
    """user(username, name, permissions, **fields): an active user with a role of its own."""

    def make(username, name, perms, **fields):
        role("RL-" + username, perms)
        body = {"username": username, "name": name, "role": "RL-" + username, "password": "Secret-123", **fields}
        return _ok(admin.post("/api/users", json=body), 201)

    return make


def test_salespersons_are_the_active_users_of_sales_and_crm_by_name(admin, people):
    people("zed", "Aline Roy", ["crm.pipeline:view"])
    people("mbenali", "Mohamed Benali", ["sales.customers:view"])
    people("abe", "Zoe Abel", ["crm.setup:view"])
    people("buyer", "Buyer Only", ["pur.po:view"])
    people("gone", "Gone Away", ["crm.pipeline:view"])
    _deactivate(admin, "gone")
    elsewhere = [{"companyId": add_company("ELSEWHERE")[0], "branchIds": []}]
    people("faraway", "Far Away", ["crm.pipeline:view"], allCompanies=False, companies=elsewhere)
    rows = _ok(admin.get(SALESPERSONS))
    assert all(set(r) == {"code", "label"} for r in rows)  # no e-mail, role nor any other field
    codes = [r["code"] for r in rows]
    assert "admin" in codes and not {"buyer", "gone", "faraway"} & set(codes)
    assert {"code": "mbenali", "label": "Mohamed Benali"} in rows
    assert [c for c in codes if c != "admin"] == ["zed", "mbenali", "abe"]
    assert [r["label"].lower() for r in rows] == sorted(r["label"].lower() for r in rows)


def test_salespersons_open_with_each_screen_that_shows_them(login):
    assert not _wrong(
        ["crm.pipeline", "crm.activities", "crm.teams", "crm.setup", "crm.report", "sales.customers"],
        lambda screen: login([f"{screen}:view"]).get(SALESPERSONS),
        lambda _screen, status, *_: status == 200,
    )


def test_salespersons_are_closed_to_the_other_screens(login):
    _refused(login(["crm.import:view", "crm.duplicates:view", "pur.po:view"]).get(SALESPERSONS), 403, "forbidden")


def test_salespersons_of_another_account_are_not_listed(admin, admin_b, tenants):
    assert "bossb" not in {r["code"] for r in _ok(admin.get(SALESPERSONS))}
    assert {r["code"] for r in _ok(admin_b.get(SALESPERSONS))} == {"bossb"}


def test_a_user_name_is_stored_with_the_case_of_its_account(crm, login):
    name = _me(login(PIPE))
    lead = _lead(crm, cSalesperson=name.upper())
    assert lead["cSalesperson"] == name
    assert _act(crm, lead["iNo"], cAssignedUser=name.upper())["cAssignedUser"] == name


# ------------------------------------------------------------------ C6: the inactive references
def test_a_lead_keeps_its_inactive_references_until_they_change(crm, login):
    rep = _me(login(PIPE))
    _ok(crm.post("/api/v1/utm/sources", json={"cCode": "FAIR", "cDescFR": "Salon"}), 201)
    no = _opp(crm, cSalesperson=rep, cSource="FAIR")["iNo"]
    _ok(crm.put(f"{API}/teams/DIRECT", json={"lActive": False}))
    _ok(crm.put("/api/v1/utm/sources/FAIR", json={"lActive": False}))
    _deactivate(crm, rep)
    kept = _item(crm, no)
    # the whole record sent back, as the screen does
    after = _ok(crm.put(f"{API}/leads/{no}", json={**kept, "cName": "Renamed"}))
    keys = ("cTeam", "cSource", "cSalesperson", "cStage")
    assert after["cName"] == "Renamed" and [after[k] for k in keys] == [kept[k] for k in keys]


@pytest.mark.parametrize("field", ["cTeam", "cSource", "cSalesperson"])
def test_an_inactive_reference_is_refused_when_it_is_new(crm, login, field):
    rep = _me(login(PIPE))
    _ok(crm.post("/api/v1/utm/sources", json={"cCode": "FAIR", "cDescFR": "Salon"}), 201)
    _ok(crm.put(f"{API}/teams/EAST", json={"lActive": False}))
    _ok(crm.put("/api/v1/utm/sources/FAIR", json={"lActive": False}))
    _deactivate(crm, rep)
    value = {"cTeam": "EAST", "cSource": "FAIR", "cSalesperson": rep}[field]
    no = _lead(crm)["iNo"]
    _refused(crm.put(f"{API}/leads/{no}", json={field: value}), 422, "unknown_ref", field)
    _refused(crm.post(f"{API}/leads", json={"cName": "x", field: value}), 422, "unknown_ref", field)


def test_an_activity_keeps_its_inactive_type_and_assignee_until_they_change(crm, login):
    rep = _me(login(PIPE))
    no = _lead(crm)["iNo"]
    act = _act(crm, no, cType="CALL", cAssignedUser=rep)
    _ok(crm.put("/api/v1/activity-types/CALL", json={"lActive": False}))
    _deactivate(crm, rep)
    body = {"cType": "CALL", "cAssignedUser": rep, "cSummary": "Changed"}
    assert _ok(crm.put(f"{ACTIVITIES}/{act['id']}", json=body))["cSummary"] == "Changed"
    other = _act(crm, no)["id"]
    _refused(crm.put(f"{ACTIVITIES}/{other}", json={"cType": "CALL"}), 422, "unknown_ref", "cType")
    _refused(crm.put(f"{ACTIVITIES}/{other}", json={"cAssignedUser": rep}), 422, "unknown_ref", "cAssignedUser")


@pytest.mark.parametrize(
    "default, assignee, expected", [("on", "on", "default"), ("", "on", "assignee"), ("", "off", "caller")]
)
def test_the_next_activity_goes_to_the_default_user_the_assignee_or_the_caller(crm, login, default, assignee, expected):
    owner, usual = _me(login(PIPE)), _me(login(PIPE))
    _ok(crm.put("/api/v1/activity-types/EMAIL", json={"cDefaultUser": usual if default else ""}))
    _ok(crm.put("/api/v1/activity-types/CALL", json={"cNextType": "EMAIL"}))
    act = _act(crm, _lead(crm)["iNo"], cType="CALL", cAssignedUser=owner)["id"]
    if assignee == "off":
        _deactivate(crm, owner)
    done = _ok(crm.post(f"{ACTIVITIES}/{act}/done", json={}))
    assert done["activity"]["cStatus"] == "done"
    assert done["next"]["cAssignedUser"] == {"default": usual, "assignee": owner, "caller": "admin"}[expected]


def _board(c, team="DIRECT"):
    return {st["cCode"]: st for st in _ok(c.get(f"{API}/pipeline?team={team}"))["stages"]}


def test_the_kanban_counts_every_open_opportunity(crm):
    """An inactive stage with open cards and the column without a code: the sum of the counts is the open total."""
    _ok(crm.post(f"{API}/stages", json={"cCode": "OLD", "cTeam": "DIRECT", "iSeq": 20}), 201)
    _opp(crm)
    old, lost = _opp(crm, cStage="OLD")["iNo"], _opp(crm)["iNo"]
    assert "" not in _board(crm)  # only when a card needs it
    _ok(crm.put(f"{API}/stages/OLD", json={"lActive": False}))
    _set_lead(lost, stage="")
    stages = _ok(crm.get(f"{API}/pipeline?team=DIRECT"))["stages"]
    assert stages[-1]["cCode"] == "" and [c["iNo"] for c in stages[-1]["cards"]] == [lost]
    board = {st["cCode"]: st for st in stages}
    assert [c["iNo"] for c in board["OLD"]["cards"]] == [old]
    assert (board["OLD"]["lActive"], board["NEW"]["lActive"], board["WON"]["lActive"]) == (False, True, True)
    opened = _ok(crm.get(f"{API}/leads?type=opportunity&status=open&team=DIRECT"))["total"]
    assert sum(st["count"] for st in stages) == opened == 3


def test_a_card_leaves_an_inactive_stage_and_never_enters_one(crm):
    _ok(crm.post(f"{API}/stages", json={"cCode": "OLD", "cTeam": "DIRECT", "iSeq": 20}), 201)
    no, other, astray = _opp(crm, cStage="OLD")["iNo"], _opp(crm)["iNo"], _opp(crm)["iNo"]
    _ok(crm.put(f"{API}/stages/OLD", json={"lActive": False}))
    _set_lead(astray, stage="")
    _refused(crm.post(f"{API}/leads/{other}/stage", json={"cStage": "OLD"}), 422, "unknown_ref", "cStage")
    _refused(crm.post(f"{API}/leads/{other}/stage", json={"cStage": ""}), 422, "required", "cStage")
    for card in (no, astray):
        assert _ok(crm.post(f"{API}/leads/{card}/stage", json={"cStage": "NEW"}))["cStage"] == "NEW"
    assert not {"OLD", ""} & set(_board(crm))  # an inactive stage with no card is gone


@pytest.mark.parametrize("route", ["create", "update", "convert"])
def test_an_opportunity_never_enters_a_team_without_an_open_stage(crm, route):
    _ok(crm.post(f"{API}/teams", json={"cCode": "BARE", "cDescFR": "Sans étape"}), 201)
    _ok(crm.post(f"{API}/stages", json={"cCode": "BAREWON", "cTeam": "BARE", "lWon": True}), 201)
    opp, lead = _opp(crm)["iNo"], _lead(crm)["iNo"]
    r = {
        "create": lambda: crm.post(f"{API}/leads", json={"cName": "x", "cType": "opportunity", "cTeam": "BARE"}),
        "update": lambda: crm.put(f"{API}/leads/{opp}", json={"cTeam": "BARE"}),
        "convert": lambda: crm.post(f"{API}/leads/{lead}/convert", json={"cTeam": "BARE"}),
    }[route]()
    _refused(r, 422, "required", "cStage")
    assert (_item(crm, opp)["cTeam"], _item(crm, lead)["cType"]) == ("DIRECT", "lead")


# ------------------------------------------------------------------ C7: the amounts
AMOUNTS = [
    # (currency, revenue, probability, shown revenue, shown weighted)
    ("CAD", "0.125", "100", "0.13", "0.13"),
    ("CAD", "0.25", "50", "0.25", "0.13"),
    ("CAD", "2.675", "10", "2.68", "0.27"),
    ("CAD", "1.005", "0", "1.01", "0.00"),
    ("JPY", "1000.5", "50", "1001", "500"),
    ("JPY", "101", "50", "101", "51"),
]


@pytest.mark.parametrize("currency, revenue, probability, shown, weighted", AMOUNTS)
def test_the_totals_round_half_up_to_the_decimals_of_the_currency(crm, currency, revenue, probability, shown, weighted):
    _ok(crm.post("/api/v1/currencies", json={"cCode": "JPY", "cDescFR": "Yen", "iDecimals": 0}), 201)
    no = _opp(crm, cCurrency=currency, dExpectedRevenue=revenue, dProbability=probability)["iNo"]
    assert _board(crm)["NEW"]["totals"] == [{"cCurrency": currency, "dRevenue": shown, "dWeighted": weighted}]
    _ok(crm.post(f"{API}/leads/{no}/win"))
    [won] = _ok(crm.get(f"{API}/reports/won"))["byCurrency"]
    assert (won["cCurrency"], won["dRevenue"]) == (currency, shown)


def test_the_exact_amounts_are_summed_then_rounded_once(crm):
    """Three times 0.005 is 0.015, shown 0.02: rounding each card first would give 0.03 (or 0.00)."""
    weighted = [_opp(crm, dExpectedRevenue="0.05", dProbability="10")["iNo"] for _ in range(3)]
    assert _board(crm)["NEW"]["totals"] == [{"cCurrency": "CAD", "dRevenue": "0.15", "dWeighted": "0.02"}]
    for no in weighted:
        _ok(crm.put(f"{API}/leads/{no}", json={"dExpectedRevenue": "0.005"}))
    assert [t["dRevenue"] for t in _board(crm)["NEW"]["totals"]] == ["0.02"]
    for no in weighted:
        _ok(crm.post(f"{API}/leads/{no}/win"))
    assert [t["dRevenue"] for t in _ok(crm.get(f"{API}/reports/won"))["byCurrency"]] == ["0.02"]


def test_the_currencies_of_a_stage_are_never_added(crm):
    _opp(crm, dExpectedRevenue="100", dProbability="50")
    _opp(crm, dExpectedRevenue="50.10", dProbability="10")
    _opp(crm, dExpectedRevenue="70", dProbability="20", cCurrency="USD")
    _opp(crm)  # no amount: counted, worth nothing
    new = _board(crm)["NEW"]
    assert new["count"] == 4 and new["totals"] == [
        {"cCurrency": "CAD", "dRevenue": "150.10", "dWeighted": "55.01"},
        {"cCurrency": "USD", "dRevenue": "70.00", "dWeighted": "14.00"},
    ]


# ------------------------------------------------------------------ C8: the conversion
PROSPECT = {
    "cTeam": "DIRECT",
    "cPartnerName": "Zqxconvert Foods",
    "cContactName": "Julie Roy",
    "cEmail": "julie@zqxconvert.example",
    "cPhone": "514 555-0101",
    "cAddress1": "1 rue du Port",
    "cAddress2": "bureau 2",
    "cCity": "Ottawa",
    "cProvince": "ON",
    "cZipCode": "K1A 0B1",
    "cCountry": "CA",
    "cLang": "en",
    "cCurrency": "USD",
}


def _convert(c, no, **body):
    return c.post(f"{API}/leads/{no}/convert", json=body)


def test_convert_without_an_action_makes_no_customer(crm):
    before = _customers(crm)
    for body in ({}, {"action": "none"}):
        opp = _ok(_convert(crm, _lead(crm, **PROSPECT)["iNo"], **body))
        assert (opp["cType"], opp["cStage"], opp["cCustomer"]) == ("opportunity", "NEW", "")
    assert _customers(crm) == before


@pytest.mark.parametrize("body", [{}, {"action": "none"}], ids=["absent", "none"])
def test_convert_without_an_action_keeps_the_customer_of_the_lead(crm, body):
    opp = _ok(_convert(crm, _lead(crm, **PROSPECT, cCustomer="HOTEL-LAURIER")["iNo"], **body))
    assert (opp["cType"], opp["cCustomer"]) == ("opportunity", "HOTEL-LAURIER")


@pytest.mark.parametrize("body", [{}, {"action": "link"}], ids=["absent", "link"])
def test_convert_links_an_existing_customer(crm, body):
    before = _customers(crm)
    opp = _ok(_convert(crm, _lead(crm, **PROSPECT)["iNo"], cCustomer="hotel-laurier", **body))
    assert (opp["cType"], opp["cCustomer"]) == ("opportunity", "HOTEL-LAURIER")
    assert _customers(crm) == before


def test_convert_creates_the_customer_with_the_data_of_the_prospect(crm, login):
    rep = _me(login(PIPE))
    before, code = _customers(crm), _ok(crm.get("/api/v1/customers/next-code"))["cCode"]
    opp = _ok(_convert(crm, _lead(crm, **PROSPECT, cSalesperson=rep)["iNo"], action="create"))
    assert (opp["cType"], opp["cStage"], opp["cCustomer"]) == ("opportunity", "NEW", code)  # the next of the sequence
    assert _customers(crm) == before + 1
    customer = _ok(crm.get(f"/api/customers/{code}"))
    assert customer["cName"] == "Zqxconvert Foods"
    same = ("cEmail", "cPhone", "cAddress1", "cAddress2", "cCity", "cProvince", "cZipCode", "cCountry", "cLang")
    assert {k: customer[k] for k in same} == {k: PROSPECT[k] for k in same}
    assert (customer["cCurrency"], customer["cSalesperson"], customer["cTeam"]) == ("USD", rep, "DIRECT")
    [contact] = customer["contacts"]
    assert (contact["cName"], contact["lPrimary"]) == ("Julie Roy", True)
    assert opp["cContactUid"] == contact["cUid"] != ""


def test_convert_creates_no_contact_without_a_contact_name(crm):
    opp = _ok(_convert(crm, _lead(crm, **{**PROSPECT, "cContactName": ""})["iNo"], action="create"))
    assert _ok(crm.get(f"/api/customers/{opp['cCustomer']}"))["contacts"] == [] and opp["cContactUid"] == ""


CONVERT_ERRORS = [
    # (fields of the lead, body, status, error, field)
    ({"cPartnerName": ""}, {"action": "create"}, 422, "required", "cPartnerName"),  # the contact's name is not taken
    ({"cCustomer": "HOTEL-LAURIER"}, {"action": "create"}, 409, "invalid_status", "cCustomer"),
    ({}, {"action": "link"}, 422, "required", "cCustomer"),
    ({}, {"action": "link", "cCustomer": "NOPE-ZQX"}, 422, "unknown_ref", "cCustomer"),
    ({}, {"cCustomer": "NOPE-ZQX"}, 422, "unknown_ref", "cCustomer"),
    # after the customer was made: everything goes back
    ({}, {"action": "create", "cStage": "NOPE"}, 422, "unknown_ref", "cStage"),
    ({}, {"action": "create", "cStage": "E1"}, 422, "stage_not_in_team", "cStage"),
    ({}, {"action": "create", "cTeam": "NOPE"}, 422, "unknown_ref", "cTeam"),
    ({}, {"action": "create", "cSalesperson": "nobody-here"}, 422, "unknown_ref", "cSalesperson"),
    ({"cEmail": "not-an-email"}, {"action": "create"}, 422, "invalid_email", None),
    ({}, {"action": "delete"}, 422, "invalid_choice", "action"),
]


@pytest.mark.parametrize("fields, body, status, error, field", CONVERT_ERRORS)
def test_a_refused_conversion_writes_nothing(crm, fields, body, status, error, field):
    no = _lead(crm, **{**PROSPECT, **fields})["iNo"]
    before, code = _customers(crm), _ok(crm.get("/api/v1/customers/next-code"))["cCode"]
    lead = _item(crm, no)
    _refused(_convert(crm, no, **body), status, error, field)
    assert _customers(crm) == before
    assert _ok(crm.get("/api/v1/customers/next-code"))["cCode"] == code  # the sequence went back too
    assert _item(crm, no) == lead
    assert _ok(crm.get(f"{API}/leads/{no}/timeline"))["items"] == []


@pytest.mark.parametrize(
    "missing, stage", [("sales.customers:create", "NEW"), ("crm.pipeline:close", "WON")], ids=["customers", "close"]
)
def test_convert_with_create_needs_both_permissions(crm, login, missing, stage):
    perms = {*PIPE, "crm.pipeline:convert", "sales.customers:view", "sales.customers:create"}
    no, before = _lead(crm, **PROSPECT)["iNo"], _customers(crm)
    _refused(_convert(login(perms - {missing}), no, action="create", cStage=stage), 403, "forbidden")
    assert (_customers(crm), _item(crm, no)["cType"]) == (before, "lead")
    opp = _ok(_convert(login(perms), no, action="create", cStage=stage))
    assert opp["cCustomer"] and opp["cStatus"] == ("won" if stage == "WON" else "open")


def _contacts_used(c):
    return _ok(c.get("/api/account/usage"))["limits"]["contacts"]["used"]


def _contacts_limit(plan_tier, c, free):
    """The company is on Team with `free` places left in its limit of active contacts."""
    plan_tier(_company(), "TEAM", features={"limit.contacts": 10_000})
    plan_tier(_company(), "TEAM", features={"limit.contacts": _contacts_used(c) + free})


def test_convert_with_create_passes_when_the_contacts_are_full(crm, plan_tier):
    """The prospect already counts as a contact: it becomes the customer, and the usage does not go up."""
    no, before = _lead(crm, **PROSPECT)["iNo"], _customers(crm)
    _contacts_limit(plan_tier, crm, free=0)
    used = _contacts_used(crm)
    assert _ok(_convert(crm, no, action="create"))["cCustomer"]
    assert (_customers(crm), _contacts_used(crm)) == (before + 1, used)


def test_a_new_customer_is_refused_when_the_contacts_are_full(crm, plan_tier):
    before = _customers(crm)
    _contacts_limit(plan_tier, crm, free=0)
    r = crm.post("/api/customers", json={"cCode": "ZQX-FULL", "cName": "One too many"})
    _refused(r, 409, "limit_reached", "contacts")
    assert _customers(crm) == before


# ------------------------------------------------------------------ the transitions
TRANSITIONS = [
    # (the actions that lead to the state, the action refused, its body)
    (["win"], "win", {}),
    (["win"], "lose", {"cLostReason": "PRICE"}),
    (["win"], "convert", {}),
    (["lose"], "lose", {"cLostReason": "PRICE"}),
    (["lose"], "win", {}),
    (["lose"], "stage", {"cStage": "NEW"}),
    ([], "restore", {}),
    ([], "convert", {}),
]


def test_a_transition_the_status_does_not_allow_is_409(crm):
    for path, action, body in TRANSITIONS:
        no = _opp(crm)["iNo"]
        for step in path:
            _ok(crm.post(f"{API}/leads/{no}/{step}", json={"cLostReason": "PRICE"}))
        before = _item(crm, no)
        r = crm.post(f"{API}/leads/{no}/{action}", json=body)
        assert (r.status_code, r.get_json().get("error")) == (409, "invalid_status"), (path, action, r.get_json())
        assert _item(crm, no) == before, (path, action)


def test_a_lead_won_by_an_order_is_not_deleted(app, crm):
    by_order, by_hand = _opp(crm)["iNo"], _opp(crm)["iNo"]
    assert _mark_won(app, by_order, 5012) == "won"
    _ok(crm.post(f"{API}/leads/{by_hand}/win"))
    _refused(crm.delete(f"{API}/leads/{by_order}"), 409, "in_use")
    assert _item(crm, by_order)["iWonOrder"] == 5012
    assert _ok(crm.delete(f"{API}/leads/{by_hand}")) == {"ok": True}


def test_a_change_of_team_moves_to_its_first_stage_and_keeps_a_manual_probability(crm):
    auto, manual = _opp(crm)["iNo"], _opp(crm, dProbability="70")["iNo"]
    moved = _ok(crm.put(f"{API}/leads/{auto}", json={"cTeam": "EAST"}))
    assert (moved["cStage"], moved["dProbability"], moved["lProbabilityManual"]) == ("E1", "50", False)
    moved = _ok(crm.put(f"{API}/leads/{manual}", json={"cTeam": "EAST"}))
    assert (moved["cStage"], moved["dProbability"], moved["lProbabilityManual"]) == ("E1", "70", True)
    _refused(crm.put(f"{API}/leads/{manual}", json={"cStage": "NEW"}), 422, "stage_not_in_team", "cStage")


# ------------------------------------------------------------------ the isolation of two companies
@pytest.fixture
def two(admin, admin_b, tenants):
    """The same masters in the companies A and B plus those only B has; B has more leads than A, so one of its
    numbers is no lead of A."""
    for c in (admin, admin_b):
        _ok(c.post(f"{API}/teams", json={"cCode": "DIRECT", "cDescFR": "Directes"}), 201)
        _ok(c.post(f"{API}/stages", json={"cCode": "NEW", "cTeam": "DIRECT"}), 201)
    for path, body in (
        ("crm/teams", {"cCode": "ONLYB"}),
        ("crm/stages", {"cCode": "STB", "cTeam": "DIRECT"}),
        ("crm/tags", {"cCode": "TAGB"}),
        ("crm/lost-reasons", {"cCode": "WHYB"}),
        ("utm/sources", {"cCode": "SRCB"}),
        ("utm/mediums", {"cCode": "MEDB"}),
        ("utm/campaigns", {"cCode": "CMPB"}),
        ("activity-types", {"cCode": "ACTB"}),
    ):
        _ok(admin_b.post(f"/api/v1/{path}", json={"cDescFR": "Seulement B", **body}), 201)
    _customer(admin_b, "CUSTB")
    a = _opp(admin, cName="Of A")["iNo"]
    [_opp(admin_b, cName="Zqxsecret of B") for _ in range(2)]
    b = _opp(admin_b, cName="Zqxsecret of B")["iNo"]
    assert b > a
    return admin, admin_b, a, b


def test_the_leads_of_another_company_are_never_reached(two):
    a, b, mine, theirs = two
    assert _listed(a) == ({mine}, 1)
    assert _cards(a) == {mine}
    for method, path in (
        ("get", ""), ("put", ""), ("delete", ""), ("get", "/timeline"), ("get", "/history"), ("get", "/related"),
        ("post", "/messages"), ("get", "/activities"), ("post", "/activities"), ("post", "/stage"), ("post", "/convert"),
        ("post", "/win"), ("post", "/lose"), ("post", "/restore"), ("post", "/assign"),
    ):  # fmt: skip
        body = {
            "cName": "x",
            "cBody": "x",
            "cSummary": "x",
            "cStage": "NEW",
            "cLostReason": "x",
            "cSalesperson": "admin",
        }
        r = getattr(a, method)(f"{API}/leads/{theirs}{path}", **({} if method in ("get", "delete") else {"json": body}))
        _refused(r, 404, "not_found")
    after = _item(b, theirs)
    assert (after["cName"], after["cStatus"], after["cStage"]) == ("Zqxsecret of B", "open", "NEW")
    assert _item(a, mine)["cName"] == "Of A"


def test_the_activities_of_another_company_are_never_reached(two):
    a, b, _mine, theirs = two
    act = _act(b, theirs, cSummary="Zqxsecret call")["id"]
    for method, path in (("get", ""), ("put", ""), ("delete", ""), ("post", "/done"), ("post", "/cancel")):
        r = getattr(a, method)(f"{ACTIVITIES}/{act}{path}", **({} if method in ("get", "delete") else {"json": {}}))
        _refused(r, 404, "not_found")
    for query in ({"user": "*"}, {"user": "bossb"}, {"user": "*", "model": "crm_leads", "resId": 1}):
        assert "Zqxsecret" not in a.get(ACTIVITIES, query_string={**query, "status": "all"}).get_data(as_text=True)
    assert _ok(b.get(f"{ACTIVITIES}/{act}"))["cStatus"] == "open"


def test_a_lead_never_names_a_record_of_another_company(two):
    a, b, *_ = two
    cases = [
        ({"cTeam": "ONLYB"}, "cTeam"),
        ({"cType": "opportunity", "cTeam": "DIRECT", "cStage": "STB"}, "cStage"),
        ({"tags": [{"cTag": "TAGB"}]}, "tags"),
        ({"cSource": "SRCB"}, "cSource"),
        ({"cMedium": "MEDB"}, "cMedium"),
        ({"cCampaign": "CMPB"}, "cCampaign"),
        ({"cCustomer": "CUSTB"}, "cCustomer"),
        ({"cSalesperson": "bossb"}, "cSalesperson"),
    ]

    def create(c):
        return lambda case: c.post(f"{API}/leads", json={"cName": "x", **case[0]})

    assert not _wrong(cases, create(a), lambda case, *got: got == (422, "unknown_ref", case[1]))
    assert not _wrong(cases, create(b), lambda _case, status, *_: status == 201)  # they exist there


def test_an_action_never_names_a_record_of_another_company(two):
    a, _b, mine, _theirs = two
    cases = [
        ("lose", {"cLostReason": "WHYB"}, "cLostReason"),
        ("activities", {"cSummary": "x", "cType": "ACTB"}, "cType"),
        ("activities", {"cSummary": "x", "cAssignedUser": "bossb"}, "cAssignedUser"),
        ("assign", {"cSalesperson": "bossb"}, "cSalesperson"),
    ]
    assert not _wrong(
        cases,
        lambda c: a.post(f"{API}/leads/{mine}/{c[0]}", json=c[1]),
        lambda c, *got: got == (422, "unknown_ref", c[2]),
    )


def test_a_sub_user_sees_the_leads_of_its_branch_and_of_the_whole_company(tenants, admin, sub_user):
    _scope(tenants.sub_user, "all")  # the branch alone limits it
    mine, other, company = (_lead(admin, cName=n)["iNo"] for n in ("X", "Y", "Company"))
    _set_lead(mine, branch_id=tenants.branch_x)
    _set_lead(other, branch_id=tenants.branch_y)
    acts = {no: _act(admin, no, cAssignedUser=tenants.sub_user)["id"] for no in (mine, other, company)}
    assert _listed(sub_user) == ({mine, company}, 2)
    assert sub_user.get(f"{API}/leads/{other}").status_code == 404
    page = _ok(sub_user.get(ACTIVITIES))
    assert ({a["id"] for a in page["items"]}, page["total"]) == ({acts[mine], acts[company]}, 2)
    assert page["counts"]["today"] == 2
    assert sub_user.post(f"{ACTIVITIES}/{acts[other]}/done", json={}).status_code == 404


# ------------------------------------------------------------------ bounds and invalid input
def test_the_page_is_kept_inside_its_limits(crm):
    for query, expected in (
        ("page=0", (1, 25)),
        ("page=-3", (1, 25)),
        ("size=-5", (1, 1)),
        ("size=9999", (1, 200)),
    ):
        out = _ok(crm.get(f"{API}/leads?{query}"))
        assert (out["page"], out["size"]) == expected, query


HUGE = "9" * 30
BAD_READS = [
    f"{API}/leads?page=x",
    f"{API}/leads?page=1.5",
    f"{API}/leads?size=x",
    f"{API}/leads?sort=nope",
    f"{API}/leads?sort=-",
    f"{API}/leads?type=nope",
    f"{API}/leads?status=nope",
    f"{API}/leads/<no>/timeline?limit=x",
    f"{API}/leads/<no>/timeline?before=a|b|c",
    f"{API}/leads/<no>/timeline?before=2026-01-01T00:00:00|0|1",
    f"{API}/reports/won?from=2026-02-30",
    f"{API}/reports/won?to=x",
    f"{ACTIVITIES}?page=x",
    f"{ACTIVITIES}?due=nope",
    f"{ACTIVITIES}?status=nope",
    f"{ACTIVITIES}?resId=x",
    f"{ACTIVITIES}?from=x",
]


def test_a_bad_parameter_is_422_with_its_name(crm):
    no = _lead(crm)["iNo"]
    assert not _wrong(
        BAD_READS,
        lambda url: crm.get(url.replace("<no>", str(no))),
        lambda _url, status, _error, field: status == 422 and field,
    )


EXTREME_READS = [
    f"{API}/leads?page={HUGE}",
    f"{API}/leads?q=%00",
    f"{API}/leads/{HUGE}",
    f"{API}/leads/<no>/timeline?before=2026-01-01T00:00:00%2B00:00|0|{HUGE}",
    f"{API}/reports/won?to=9999-12-31",
    f"{API}/reports/owners?to=9999-12-31",
    f"{ACTIVITIES}?page={HUGE}",
    f"{ACTIVITIES}?resId={HUGE}",
    f"{ACTIVITIES}/{HUGE}",
]


def test_an_extreme_parameter_is_never_a_500(crm, no_propagation):
    no = _lead(crm)["iNo"]
    assert not _wrong(
        EXTREME_READS, lambda url: crm.get(url.replace("<no>", str(no))), lambda _url, status, *_: status < 500
    )


INVALID_FIELDS = [
    # (body, error, field)
    ({"cName": None}, "required", "cName"),
    ({"cName": "   "}, "required", "cName"),
    ({"cType": "deal"}, "invalid_choice", "cType"),
    ({"cPriority": "9"}, "invalid_choice", "cPriority"),
    ({"cConsent": "maybe"}, "invalid_choice", "cConsent"),
    ({"cRecurringPlan": "weekly"}, "invalid_choice", "cRecurringPlan"),
    ({"dExpectedClose": "2026-02-30"}, "invalid_date", "dExpectedClose"),
    ({"dExpectedClose": "soon"}, "invalid_date", "dExpectedClose"),
    ({"dExpectedRevenue": "abc"}, "numeric", "dExpectedRevenue"),
    ({"dExpectedRevenue": "-0.01"}, "negative", "dExpectedRevenue"),
    ({"dRecurringRevenue": "-1"}, "negative", "dRecurringRevenue"),
    ({"dProbability": "100.01"}, "out_of_range", "dProbability"),
    ({"dProbability": "-1"}, "out_of_range", "dProbability"),
    ({"cCurrency": "C$"}, "invalid_value", "cCurrency"),
    ({"cCurrency": "CADD"}, "invalid_value", "cCurrency"),
    ({"tags": [{"cTag": "NOPE"}]}, "unknown_ref", "tags"),
    ({"cStage": "NEW"}, "invalid_value", "cStage"),  # a lead has no stage before its conversion
]


def test_an_invalid_field_is_422_on_create_and_on_update(crm):
    lead = _lead(crm)
    assert not _wrong(
        INVALID_FIELDS,
        lambda c: crm.post(f"{API}/leads", json={"cName": "x", **c[0]}),
        lambda c, *got: got == (422, c[1], c[2]),
    )
    assert not _wrong(
        [c for c in INVALID_FIELDS if c[2] != "cType"],  # a PUT never changes the type (its route: convert)
        lambda c: crm.put(f"{API}/leads/{lead['iNo']}", json=c[0]),
        lambda c, *got: got == (422, c[1], c[2]),
    )
    assert _item(crm, lead["iNo"]) == lead
    assert _ok(crm.get(f"{API}/leads"))["total"] == 1


def test_the_bounds_of_the_probability_are_taken(crm):
    for probability in ("0", "100", "0.5"):
        assert _opp(crm, dProbability=probability)["dProbability"] == probability


def test_a_body_that_is_not_an_object_is_400(crm):
    base = f"{API}/leads/{_opp(crm)['iNo']}"
    paths = [f"{API}/leads", *(f"{base}/{p}" for p in ("stage", "convert", "lose", "messages", "activities"))]
    assert not _wrong(
        [(url, payload) for url in paths for payload in ("[]", "null", "5", '"x"', "{bad", "")],
        lambda c: crm.post(c[0], data=c[1], content_type="application/json"),
        lambda _c, *got: got[:2] == (400, "invalid_body"),
    )


WRONG_TYPES = [
    {"cName": ["a"]}, {"cName": {"a": 1}}, {"cName": 5}, {"cName": True}, {"cTeam": {}}, {"cTeam": [1]},
    {"cCustomer": ["a"]}, {"cSalesperson": 5}, {"cType": ["lead"]}, {"cPriority": 2}, {"cEmail": 5}, {"cPhone": [5]},
    {"dExpectedRevenue": []}, {"dExpectedRevenue": True}, {"dExpectedRevenue": 1e300}, {"dProbability": {}},
    {"dExpectedClose": 20261201}, {"dExpectedClose": []}, {"iColor": [1]}, {"iColor": 10**11}, {"lOptOut": "yes?"},
    {"tags": None}, {"tags": "BIG"}, {"tags": {"cTag": "BIG"}}, {"tags": ["BIG"]}, {"tags": [None]}, {"tags": [5]},
    {"tags": [{"cTag": None}]}, {"tags": [{"cTag": ["x"]}]}, {"dExpectedRevenue": "9" * 140_000},
    {"cName": "nul \x00 inside"}, {"cName": "lone \ud800 surrogate"},
]  # fmt: skip


def test_a_wrong_type_is_never_a_500(crm, no_propagation):
    no = _lead(crm)["iNo"]
    for call in (
        lambda body: crm.post(f"{API}/leads", json={"cName": "x", **body}),
        lambda body: crm.put(f"{API}/leads/{no}", json=body),
    ):
        assert not _wrong(WRONG_TYPES, call, lambda _body, status, *_: status in (200, 201, 422))


WRONG_IN_ACTIONS = [
    ("activities", {"cSummary": ["a"]}),
    ("activities", {"cSummary": "x", "dDeadline": "nope"}),
    ("activities", {"cSummary": "x", "dRemindAt": "nope"}),
    ("activities", {"cSummary": "x", "dRemindAt": "0001-01-01T00:00:00+14:00"}),
    ("activities", {"cSummary": "x", "dRemindAt": "9999-12-31T23:59:59-12:00"}),
    ("activities", {"cSummary": "x", "cAssignedUser": [1]}),
    ("activities", {"cSummary": "nul \x00 inside"}),
    ("messages", {"cBody": ["a"]}),
    ("messages", {"cBody": "nul \x00 inside"}),
    ("stage", {"cStage": ["NEW"]}),
    ("lose", {"cLostReason": {"a": 1}}),
    ("convert", {"action": ["create"]}),
]


def test_a_wrong_type_in_an_action_is_never_a_500(crm, no_propagation):
    opp, lead = _opp(crm)["iNo"], _lead(crm, cTeam="DIRECT")["iNo"]
    assert not _wrong(
        WRONG_IN_ACTIONS,
        lambda c: crm.post(f"{API}/leads/{lead if c[0] == 'convert' else opp}/{c[0]}", json=c[1]),
        lambda _c, status, *_: status in (200, 201, 422),
    )


def test_a_long_text_is_kept_whole_up_to_its_limit(crm):
    name, notes = "é" * 200, "é" * 10_000
    lead = _item(crm, _lead(crm, cName=name, cNotes=notes)["iNo"])
    assert (lead["cName"], lead["cNotes"]) == (name, notes)
    for field, value in (("cName", name + "é"), ("cNotes", notes + "é")):
        r = crm.post(f"{API}/leads", json={"cName": "x", field: value})
        assert (r.status_code, r.get_json()["error"], r.get_json()["field"]) == (422, "out_of_range", field)


def test_the_search_is_literal(crm):
    """% _ and \\ are characters of the text searched, not wildcards."""
    bob, tree = 'O\'Neil "Bob"', "érable 東京 🍁"
    for name in ("Save 100% now", "Save 1000 now", "Code a_b", "Code axb", "Path c\\d", "Path cd", bob, tree):
        _lead(crm, cName=name)
    searches = {
        "100%": "Save 100% now", "a_b": "Code a_b", "c\\d": "Path c\\d", "O'Neil": bob, '"Bob"': bob,
        "ÉRABLE": tree, "東京": tree, "🍁": tree,
    }  # fmt: skip
    found = {q: [x["cName"] for x in _ok(crm.get(f"{API}/leads", query_string={"q": q}))["items"]] for q in searches}
    assert found == {q: [name] for q, name in searches.items()}


def test_html_is_escaped_where_it_is_html_and_kept_where_it_is_text(crm):
    script = "<script>alert('x')</script> & co"
    escaped = "&lt;script&gt;alert(&#x27;x&#x27;)&lt;/script&gt; &amp; co"
    lead = _lead(crm, cName=script)
    assert lead["cName"] == script  # plain text: the screen escapes it
    act = _act(crm, lead["iNo"], cSummary=script, cNote=script)
    assert (act["cSummary"], act["cNote"]) == (script, escaped)
    _ok(crm.post(f"{ACTIVITIES}/{act['id']}/done", json={"cFeedback": script}))
    items = _ok(crm.get(f"{API}/leads/{lead['iNo']}/timeline"))["items"]
    [done] = [i for i in items if i.get("cKind") == "activity_done"]
    assert done["cBody"] == f"{escaped}<br>{escaped}"


# ------------------------------------------------------------------ the idempotency key
def test_a_replayed_key_runs_an_action_once(crm):
    no = _opp(crm)["iNo"]
    key = {"Idempotency-Key": "win-once"}
    first = crm.post(f"{API}/leads/{no}/win", headers=key)
    again = crm.post(f"{API}/leads/{no}/win", headers=key)
    assert (_ok(first), again.headers["Idempotent-Replayed"]) == (_ok(again), "true")
    assert crm.post(f"{API}/leads/{no}/win").status_code == 409  # a call of its own


def test_a_key_sent_with_another_body_is_422(crm):
    key = {"Idempotency-Key": "create-once"}
    _ok(crm.post(f"{API}/leads", json={"cName": "One"}, headers=key), 201)
    _refused(crm.post(f"{API}/leads", json={"cName": "Two"}, headers=key), 422, "idempotency_mismatch")
    assert _ok(crm.get(f"{API}/leads"))["total"] == 1


def test_a_refused_call_frees_its_key(crm):
    key = {"Idempotency-Key": "convert-later"}
    no = _lead(crm, cTeam="DIRECT")["iNo"]
    _refused(crm.post(f"{API}/leads/{no}/convert", json={"cCustomer": "NOPE"}, headers=key), 422, "unknown_ref")
    assert _ok(crm.post(f"{API}/leads/{no}/convert", json={}, headers=key))["cType"] == "opportunity"


# ------------------------------------------------------------------ the plan ended
def _subscription(status):
    """The state of the company's plan (unpaid: its data can only be read)."""
    with database.engine.begin() as con:
        con.execute(
            text(
                "UPDATE account_subscriptions SET status = :s WHERE id = (SELECT max(id) FROM account_subscriptions "
                "WHERE company_id = :c AND kind = 'tier')"
            ),
            {"s": status, "c": _company()},
        )


def test_an_ended_plan_reads_and_does_not_write(app, crm, clock, plan_tier):
    no = _opp(crm)["iNo"]
    act = _act(crm, no, dRemindAt=clock.now().isoformat())["id"]
    plan_tier(_company(), "TEAM")
    _subscription("unpaid")
    for url in (
        f"{API}/leads", f"{API}/leads/{no}", f"{API}/leads/{no}/timeline", f"{API}/pipeline", f"{API}/reports/won",
        ACTIVITIES, f"{ACTIVITIES}/{act}", f"{ACTIVITIES}/reminders",
    ):  # fmt: skip
        _ok(crm.get(url))
    for method, url, body in (
        ("post", f"{API}/leads", {"cName": "x"}),
        ("put", f"{API}/leads/{no}", {"cName": "x"}),
        ("delete", f"{API}/leads/{no}", None),
        ("post", f"{API}/leads/{no}/win", {}),
        ("post", f"{API}/leads/{no}/stage", {"cStage": "WON"}),
        ("post", f"{API}/leads/{no}/messages", {"cBody": "x"}),
        ("post", f"{API}/leads/{no}/activities", {"cSummary": "x"}),
        ("put", f"{ACTIVITIES}/{act}", {"cSummary": "x"}),
        ("post", f"{ACTIVITIES}/{act}/done", {}),
        ("post", f"{API}/teams", {"cCode": "T2"}),
    ):
        _refused(getattr(crm, method)(url, **({} if body is None else {"json": body})), 403, "module_read_only")
    # the reminders pause with the plan and go on with it
    jobs = container_of(app).get("jobs")
    assert jobs.run("activities.reminders") == 0
    assert _ok(crm.get(f"{ACTIVITIES}/{act}"))["dReminded"] == ""
    _subscription("active")
    assert jobs.run("activities.reminders") == 1
    reminders = _ok(crm.get(f"{ACTIVITIES}/reminders"))
    assert set(reminders) == {"items"} and [a["id"] for a in reminders["items"]] == [act]


# ------------------------------------------------------------------ the dates around midnight in Toronto
@pytest.mark.parametrize(
    "last, first, day",
    [
        ("2026-12-10T04:59:59+00:00", "2026-12-10T05:00:00+00:00", "2026-12-09"),  # winter: UTC-5
        ("2026-07-01T03:59:59+00:00", "2026-07-01T04:00:00+00:00", "2026-06-30"),  # summer: UTC-4
    ],
)
def test_the_day_changes_at_midnight_of_the_business(crm, clock, last, first, day):
    clock.set(last)
    before, after = _opp(crm, dExpectedRevenue="1")["iNo"], _opp(crm, dExpectedRevenue="10")["iNo"]
    act = _act(crm, before)
    assert (act["dDeadline"], act["cState"]) == (day, "today")
    _ok(crm.post(f"{API}/leads/{before}/win"))
    clock.set(first)
    assert _ok(crm.get(f"{ACTIVITIES}/{act['id']}"))["cState"] == "overdue"
    assert _ok(crm.get(ACTIVITIES))["counts"] == {"overdue": 1, "today": 0, "planned": 0}
    _ok(crm.post(f"{API}/leads/{after}/win"))
    next_day = clock.today().isoformat()

    def won(**period):
        report = _ok(crm.get(f"{API}/reports/won", query_string=period))
        return [t["dRevenue"] for t in report["byCurrency"]]

    assert won(**{"from": day, "to": day}) == ["1.00"]
    assert won(**{"from": next_day, "to": next_day}) == ["10.00"]
    assert won(**{"from": day, "to": next_day}) == ["11.00"]


def test_the_list_by_state_agrees_with_the_state_shown(crm, clock):
    clock.set("2026-12-10T04:30:00+00:00")  # still December 9 in Toronto
    no, today = _lead(crm)["iNo"], clock.today()
    ids = {
        state: _act(crm, no, dDeadline=(today + timedelta(days=d)).isoformat())["id"]
        for state, d in (("overdue", -1), ("today", 0), ("planned", 1))
    }
    for state, act in ids.items():
        assert [(a["id"], a["cState"]) for a in _ok(crm.get(f"{ACTIVITIES}?due={state}"))["items"]] == [(act, state)]


# ------------------------------------------------------------------ the deletes
@pytest.mark.parametrize(
    "master, code, field",
    [
        ("crm/teams", "DIRECT", None),
        ("crm/stages", "NEW", None),
        ("crm/tags", "BIG", {"tags": [{"cTag": "BIG"}]}),
        ("utm/sources", "BIG", {"cSource": "BIG"}),
        ("utm/mediums", "BIG", {"cMedium": "BIG"}),
        ("utm/campaigns", "BIG", {"cCampaign": "BIG"}),
    ],
)
def test_a_master_a_lead_names_is_not_deleted(crm, master, code, field):
    if field is not None:
        _ok(crm.post(f"/api/v1/{master}", json={"cCode": code, "cDescFR": "Gros"}), 201)
    no = _opp(crm, **(field or {}))["iNo"]
    _refused(crm.delete(f"/api/v1/{master}/{code}"), 409, "in_use")
    _ok(crm.delete(f"{API}/leads/{no}"))
    assert _ok(crm.delete(f"/api/v1/{master}/{code}")) == {"ok": True}


def test_a_customer_a_lead_names_is_not_deleted(crm):
    _customer(crm, "ZQX-NAMED")
    no = _lead(crm, cCustomer="ZQX-NAMED")["iNo"]
    _refused(crm.delete("/api/customers/ZQX-NAMED"), 409, "in_use")
    _ok(crm.delete(f"{API}/leads/{no}"))
    _ok(crm.delete("/api/customers/ZQX-NAMED"))


def test_a_deleted_lead_takes_its_messages_and_activities(crm):
    gone, kept = _opp(crm)["iNo"], _opp(crm)["iNo"]
    for no in (gone, kept):
        _act(crm, no)
        _ok(crm.post(f"{API}/leads/{no}/messages", json={"cBody": "Met"}), 201)
    gone_id, kept_id = _lead_id(gone), _lead_id(kept)
    _ok(crm.delete(f"{API}/leads/{gone}"))
    for table in (activities, record_messages):
        assert _count(table, res_model="crm_leads", res_id=gone_id) == 0
        assert _count(table, res_model="crm_leads", res_id=kept_id) == 1
    assert _ok(crm.get(ACTIVITIES))["total"] == 1
