"""CRM (decisions 0039 §2, 0041 §2; wave V2): leads and opportunities, stages, loss reasons, won once, follow-up
activities with their due date, reminder and completion, and the timeline. QA-02 and QA-03 of the client's test plan.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from powererp import database
from powererp.container import container_of
from powererp.models import OutboxEvent

API = "/api/v1/crm"
ACTIVITIES = "/api/v1/activities"
PIPELINE_PERMS = ["crm.pipeline:view", "crm.pipeline:create", "crm.pipeline:edit"]


@pytest.fixture
def crm(admin):
    """A team DIRECT (with leads) and its stages NEW, PROPOSAL, WON; a team SOLO without leads and its stage; a stage
    of every team QUALIF; lost reasons PRICE and TIMING (inactive); a source WEB; a tag BIG."""
    posts = [
        ("teams", {"cCode": "DIRECT", "cDescFR": "Ventes directes", "cDescEN": "Direct sales", "members": []}),
        ("teams", {"cCode": "SOLO", "cDescFR": "Solo", "lUseLeads": False}),
        ("stages", {"cCode": "NEW", "cTeam": "DIRECT", "iSeq": 10, "dDefaultProbability": "10"}),
        ("stages", {"cCode": "PROPOSAL", "cTeam": "DIRECT", "iSeq": 20, "dDefaultProbability": "40"}),
        ("stages", {"cCode": "WON", "cTeam": "DIRECT", "iSeq": 90, "lWon": True, "dDefaultProbability": "100"}),
        ("stages", {"cCode": "SOLO1", "cTeam": "SOLO", "iSeq": 10, "dDefaultProbability": "20"}),
        ("stages", {"cCode": "QUALIF", "iSeq": 15, "dDefaultProbability": "25"}),
        ("lost-reasons", {"cCode": "PRICE", "cDescFR": "Prix", "cDescEN": "Price"}),
        ("lost-reasons", {"cCode": "TIMING", "cDescFR": "Moment", "lActive": False}),
        ("tags", {"cCode": "BIG", "cDescFR": "Gros"}),
    ]
    for path, body in posts:
        r = admin.post(f"{API}/{path}", json=body)
        assert r.status_code == 201, (path, r.get_json())
    assert admin.post("/api/v1/utm/sources", json={"cCode": "WEB", "cDescFR": "Site"}).status_code == 201
    return admin


def _lead(c, **body):
    r = c.post(f"{API}/leads", json={"cName": "ERP for 3 plants", **body})
    assert r.status_code == 201, r.get_json()
    return r.get_json()


def _opportunity(c, **body):
    return _lead(c, **{"cType": "opportunity", "cTeam": "DIRECT", "dExpectedRevenue": "45000", **body})


def _timeline(c, no):
    r = c.get(f"{API}/leads/{no}/timeline")
    assert r.status_code == 200, r.get_json()
    return r.get_json()["items"]


def _changes(items, field):
    return [ch for it in items if it["type"] == "message" for ch in it["changes"] if ch["cField"] == field]


# ------------------------------------------------------------------ QA-02: lead -> follow-up -> overdue -> qualify
def test_qa02_follow_up_becomes_overdue_for_its_assignee_then_the_lead_is_qualified(app, crm, login, clock):
    rep = login([*PIPELINE_PERMS, "crm.pipeline:convert", "crm.activities:view", "crm.activities:edit"])
    me = rep.get("/api/auth/me").get_json()["username"]
    lead = _lead(crm, cTeam="DIRECT", cPartnerName="Usinage Tremblay", cEmail=" Julie@Example.com ", cSource="WEB")
    assert (lead["cType"], lead["cStatus"], lead["cStage"], lead["cEmailNorm"]) == (
        "lead",
        "open",
        "",
        "julie@example.com",
    )
    no = lead["iNo"]

    today = clock.today()
    due = today + timedelta(days=1)
    r = crm.post(
        f"{API}/leads/{no}/activities",
        json={
            "cType": "CALL",
            "cSummary": "Call back",
            "cAssignedUser": me,
            "dDeadline": due.isoformat(),
            "dRemindAt": f"{due.isoformat()}T09:00:00",
        },
    )
    assert r.status_code == 201, r.get_json()
    act = r.get_json()
    assert (act["cState"], act["cAssignedUser"], act["dReminded"]) == ("planned", me, "")
    assert crm.get(f"{API}/leads/{no}").get_json()["nextActivity"]["id"] == act["id"]

    mine = rep.get(ACTIVITIES).get_json()
    assert [a["id"] for a in mine["items"]] == [act["id"]]
    assert mine["counts"] == {"overdue": 0, "today": 0, "planned": 1}
    assert mine["items"][0]["record"] == {"iNo": no, "cName": "ERP for 3 plants", "cType": "lead"}
    jobs = container_of(app).get("jobs")
    assert jobs.run("activities.reminders") == 0  # not due yet
    assert rep.get(f"{ACTIVITIES}/reminders").get_json()["items"] == []

    clock.advance(days=3)
    assert jobs.run("activities.reminders") == 1
    assert jobs.run("activities.reminders") == 0  # sent once
    reminders = rep.get(f"{ACTIVITIES}/reminders").get_json()["items"]
    assert [a["id"] for a in reminders] == [act["id"]] and reminders[0]["dReminded"]
    with database.session_scope() as s:
        events = s.scalars(select(OutboxEvent).where(OutboxEvent.type == "activity.reminder")).all()
        assert [(e.payload["activity"], e.payload["user"]) for e in events] == [(str(act["id"]), me)]

    overdue = rep.get(f"{ACTIVITIES}?due=overdue").get_json()
    assert [(a["id"], a["cState"]) for a in overdue["items"]] == [(act["id"], "overdue")]
    assert overdue["counts"]["overdue"] == 1
    assert crm.get(f"{ACTIVITIES}?due=overdue").get_json()["items"] == []  # another user's: not in my list
    assert [a["id"] for a in crm.get(f"{ACTIVITIES}?due=overdue&user={me}").get_json()["items"]] == [act["id"]]

    # qualified: the same record becomes an opportunity in the first stage of its team, its follow-up stays
    r = rep.post(f"{API}/leads/{no}/convert", json={"cSalesperson": me})
    assert r.status_code == 200, r.get_json()
    opp = r.get_json()
    assert (opp["iNo"], opp["cType"], opp["cStage"], opp["cSalesperson"]) == (no, "opportunity", "NEW", me)
    assert opp["dConverted"] and opp["dProbability"] == "10"
    assert rep.post(f"{API}/leads/{no}/convert", json={}).status_code == 409  # once

    r = rep.post(f"{ACTIVITIES}/{act['id']}/done", json={"cFeedback": "Interested, send a proposal"})
    assert r.status_code == 200, r.get_json()
    done = r.get_json()["activity"]
    assert (done["cStatus"], done["cState"], done["cDoneBy"], done["cFeedback"]) == (
        "done",
        "done",
        me,
        "Interested, send a proposal",
    )
    assert rep.post(f"{ACTIVITIES}/{act['id']}/done", json={}).status_code == 409
    assert rep.get(ACTIVITIES).get_json()["counts"] == {"overdue": 0, "today": 0, "planned": 0}
    history = rep.get(f"{ACTIVITIES}?status=done").get_json()["items"]
    assert [a["id"] for a in history] == [act["id"]]
    assert crm.get(f"{API}/leads/{no}").get_json()["dLastActivity"]

    items = _timeline(rep, no)
    kinds = {it.get("cKind") for it in items if it["type"] == "message"}
    assert {"activity_done", "tracking"} <= kinds
    assert [(c["cOld"], c["cNew"]) for c in _changes(items, "cType")] == [("lead", "opportunity")]
    assert [it["id"] for it in items if it["type"] == "activity"] == [act["id"]]


def test_reminder_is_sent_again_when_the_due_date_moves_and_a_done_activity_is_history(app, crm, clock):
    no = _lead(crm)["iNo"]
    act = crm.post(
        f"{API}/leads/{no}/activities", json={"cSummary": "Send the brochure", "dRemindAt": clock.now().isoformat()}
    ).get_json()
    assert act["cAssignedUser"] == "admin" and act["dDeadline"] == clock.today().isoformat()
    jobs = container_of(app).get("jobs")
    assert jobs.run("activities.reminders") == 1
    assert crm.get(f"{ACTIVITIES}/{act['id']}").get_json()["dReminded"]
    tomorrow = (clock.today() + timedelta(days=1)).isoformat()
    r = crm.put(f"{ACTIVITIES}/{act['id']}", json={"dDeadline": tomorrow})
    assert r.status_code == 200 and r.get_json()["dReminded"] == ""
    assert jobs.run("activities.reminders") == 1
    assert crm.post(f"{ACTIVITIES}/{act['id']}/cancel").get_json()["cStatus"] == "cancelled"
    assert crm.put(f"{ACTIVITIES}/{act['id']}", json={"cSummary": "x"}).status_code == 409
    assert crm.delete(f"{ACTIVITIES}/{act['id']}").status_code == 409
    r = crm.post(f"{API}/leads/{no}/activities", json={"cAssignedUser": "nobody-here", "cSummary": "x"})
    assert (r.status_code, r.get_json()) == (422, {"error": "unknown_ref", "field": "cAssignedUser"})
    r = crm.post(f"{API}/leads/{no}/activities", json={})
    assert (r.status_code, r.get_json()["field"]) == (422, "cSummary")


def test_activity_types_give_the_due_date_and_chain_the_next_activity(crm, clock):
    assert crm.put("/api/v1/activity-types/CALL", json={"cNextType": "EMAIL"}).status_code == 200
    no = _lead(crm)["iNo"]
    act = crm.post(f"{API}/leads/{no}/activities", json={"cType": "CALL"}).get_json()
    assert (act["cSummary"], act["dDeadline"]) == ("Appel", (clock.today() + timedelta(days=2)).isoformat())
    nxt = crm.post(f"{ACTIVITIES}/{act['id']}/done", json={}).get_json()["next"]
    assert (nxt["cType"], nxt["dDeadline"]) == ("EMAIL", (clock.today() + timedelta(days=2)).isoformat())
    r = crm.put("/api/v1/activity-types/CALL", json={"cNextType": "NOPE"})
    assert (r.status_code, r.get_json()["error"]) == (422, "unknown_ref")


# ------------------------------------------------------------------ QA-03: lost reason required, won once
def test_qa03_lost_needs_a_reason_the_reason_is_kept_and_won_is_counted_once(app, crm, login):
    opp = _opportunity(crm)
    no = opp["iNo"]
    assert (opp["cStage"], opp["dProbability"], opp["lProbabilityManual"]) == ("NEW", "10", False)

    r = crm.post(f"{API}/leads/{no}/lose", json={"cCloseNote": "too expensive"})
    assert (r.status_code, r.get_json()) == (422, {"error": "required", "field": "cLostReason"})
    r = crm.post(f"{API}/leads/{no}/lose", json={"cLostReason": "TIMING"})  # inactive
    assert (r.status_code, r.get_json()) == (422, {"error": "unknown_ref", "field": "cLostReason"})
    assert crm.get(f"{API}/leads/{no}").get_json()["cStatus"] == "open"

    r = crm.post(f"{API}/leads/{no}/lose", json={"cLostReason": "price", "cCloseNote": "too expensive"})
    assert r.status_code == 200, r.get_json()
    lost = crm.get(f"{API}/leads/{no}").get_json()
    assert (lost["cStatus"], lost["lActive"], lost["cLostReason"], lost["cCloseNote"], lost["dProbability"]) == (
        "lost",
        False,
        "PRICE",
        "too expensive",
        "0",
    )
    assert lost["dClosed"] and lost["cClosedBy"] == "admin"
    assert [(c["cOld"], c["cNew"]) for c in _changes(_timeline(crm, no), "cLostReason")] == [("", "PRICE")]
    assert crm.post(f"{API}/leads/{no}/lose", json={"cLostReason": "PRICE"}).status_code == 409
    assert crm.put(f"{API}/leads/{no}", json={"cName": "x"}).status_code == 409  # closed: restore it first
    assert crm.delete(f"{API}/lost-reasons/PRICE").status_code == 409  # a lead keeps it
    assert [r["iNo"] for r in crm.get(f"{API}/leads?status=lost").get_json()["items"]] == [no]
    assert crm.get(f"{API}/leads?active=true").get_json()["total"] == 0

    restored = crm.post(f"{API}/leads/{no}/restore").get_json()
    assert (restored["cStatus"], restored["lActive"], restored["cLostReason"], restored["dProbability"]) == (
        "open",
        True,
        "",
        "10",
    )

    # won by an order (the orders wave calls mark_won): once, whatever the number of orders
    crm_service = container_of(app).get("crm")
    with app.test_request_context(), database.unit_of_work():
        assert crm_service.mark_won(no, 5012) == "won"
    with app.test_request_context(), database.unit_of_work():
        assert crm_service.mark_won(no, 5013) == "already_won"
    won = crm.get(f"{API}/leads/{no}").get_json()
    assert (won["cStatus"], won["cStage"], won["iWonOrder"], won["dProbability"]) == ("won", "WON", 5012, "100")
    assert crm.post(f"{API}/leads/{no}/restore").get_json()["error"] == "invalid_status"  # the order is evidence
    assert crm.post(f"{API}/leads/{no}/stage", json={"cStage": "NEW"}).status_code == 409

    # another one won by hand (crm.pipeline:close), counted once too
    other = _opportunity(crm, cName="Second", dExpectedRevenue="1000")["iNo"]
    viewer = login(PIPELINE_PERMS)
    assert viewer.post(f"{API}/leads/{other}/win").status_code == 403
    closer = login([*PIPELINE_PERMS, "crm.pipeline:close"])
    r = closer.post(f"{API}/leads/{other}/win")
    assert r.status_code == 200 and (r.get_json()["cStatus"], r.get_json()["iWonOrder"]) == ("won", 0)
    assert closer.post(f"{API}/leads/{other}/win").status_code == 409

    report = crm.get(f"{API}/reports/won").get_json()
    assert report == {
        "count": 2,
        "byCurrency": [{"cCurrency": "CAD", "count": 2, "byOrder": 1, "dRevenue": "46000.00"}],
    }


def test_stages_of_the_team_and_the_won_stage(crm):
    opp = _opportunity(crm)
    no = opp["iNo"]
    r = crm.post(f"{API}/leads/{no}/stage", json={"cStage": "SOLO1"})
    assert (r.status_code, r.get_json()) == (422, {"error": "stage_not_in_team", "field": "cStage", "detail": "SOLO"})
    r = crm.post(f"{API}/leads/{no}/stage", json={"cStage": "QUALIF"})  # a stage of every team
    assert r.status_code == 200 and (r.get_json()["cStage"], r.get_json()["dProbability"]) == ("QUALIF", "25")
    won = crm.post(f"{API}/leads/{no}/stage", json={"cStage": "WON"}).get_json()
    assert (won["cStatus"], won["dProbability"], won["iWonOrder"]) == ("won", "100", 0)
    back = crm.post(f"{API}/leads/{no}/stage", json={"cStage": "PROPOSAL"}).get_json()
    assert (back["cStatus"], back["dProbability"], back["dClosed"]) == ("open", "40", "")
    moves = [(c["cOld"], c["cNew"]) for c in _changes(_timeline(crm, no), "cStage")]
    assert moves == [("WON", "PROPOSAL"), ("QUALIF", "WON"), ("NEW", "QUALIF")]

    # a manual probability stays across stages until put back to automatic
    assert crm.put(f"{API}/leads/{no}", json={"dProbability": "70"}).get_json()["lProbabilityManual"] is True
    assert crm.post(f"{API}/leads/{no}/stage", json={"cStage": "NEW"}).get_json()["dProbability"] == "70"
    auto = crm.put(f"{API}/leads/{no}", json={"lProbabilityManual": False}).get_json()
    assert (auto["lProbabilityManual"], auto["dProbability"]) == (False, "10")

    lead = _lead(crm, cTeam="DIRECT")["iNo"]
    assert crm.post(f"{API}/leads/{lead}/stage", json={"cStage": "NEW"}).status_code == 409  # convert it first
    solo = _lead(crm, cTeam="SOLO")  # a team without leads makes opportunities
    assert (solo["cType"], solo["cStage"]) == ("opportunity", "SOLO1")

    board = crm.get(f"{API}/pipeline?team=DIRECT").get_json()
    assert [s["cCode"] for s in board["stages"]] == ["NEW", "QUALIF", "PROPOSAL", "WON"]
    new = board["stages"][0]
    assert (new["count"], new["totals"]) == (
        1,
        [{"cCurrency": "CAD", "dRevenue": "45000.00", "dWeighted": "4500.00"}],
    )
    assert [c["iNo"] for c in new["cards"]] == [no]


def test_a_won_stage_needs_the_close_permission(crm, login):
    """Entering a won stage wins the opportunity and leaving it reopens a won one: crm.pipeline:close, as /win and
    /restore (0041 §2.5), whatever the route (stage, PUT, convert, create)."""
    editor = login([*PIPELINE_PERMS, "crm.pipeline:convert"])
    closer = login([*PIPELINE_PERMS, "crm.pipeline:close"])
    no = _opportunity(crm)["iNo"]

    refused = editor.post(f"{API}/leads/{no}/stage", json={"cStage": "WON"})
    assert (refused.status_code, refused.get_json()["error"]) == (403, "forbidden")
    assert editor.put(f"{API}/leads/{no}", json={"cStage": "WON"}).status_code == 403
    lead = _lead(crm, cTeam="DIRECT")["iNo"]
    assert editor.post(f"{API}/leads/{lead}/convert", json={"cStage": "WON"}).status_code == 403
    r = editor.post(f"{API}/leads", json={"cName": "x", "cType": "opportunity", "cTeam": "DIRECT", "cStage": "WON"})
    assert r.status_code == 403
    after = crm.get(f"{API}/leads/{no}").get_json()
    assert (after["cStatus"], after["cStage"]) == ("open", "NEW")
    assert crm.get(f"{API}/reports/won").get_json()["count"] == 0

    assert editor.post(f"{API}/leads/{no}/stage", json={"cStage": "PROPOSAL"}).status_code == 200  # an open stage
    assert closer.post(f"{API}/leads/{no}/stage", json={"cStage": "WON"}).get_json()["cStatus"] == "won"
    assert editor.post(f"{API}/leads/{no}/stage", json={"cStage": "NEW"}).status_code == 403  # no reopening
    assert crm.get(f"{API}/leads/{no}").get_json()["cStatus"] == "won"
    assert closer.post(f"{API}/leads/{no}/stage", json={"cStage": "NEW"}).get_json()["cStatus"] == "open"


def test_create_checks_and_list(crm):
    for body, field in (
        ({"cName": ""}, "cName"),
        ({"cTeam": "NOPE"}, "cTeam"),
        ({"cSalesperson": "nobody-here"}, "cSalesperson"),
        ({"cCustomer": "NOPE-CUST"}, "cCustomer"),
        ({"cSource": "NOPE"}, "cSource"),
        ({"tags": [{"cTag": "NOPE"}]}, "tags"),
        ({"cCurrency": "dollars"}, "cCurrency"),
        ({"dExpectedRevenue": "-1"}, "dExpectedRevenue"),
        ({"dProbability": "101"}, "dProbability"),
        ({"cPriority": "9"}, "cPriority"),
    ):
        r = crm.post(f"{API}/leads", json={"cName": "x", **body})
        assert r.status_code == 422 and r.get_json()["field"] == field, (body, r.get_json())

    a = _lead(crm, cName="Alpha", tags=[{"cTag": "big"}, {"cTag": "BIG"}], cPhone="+1 (514) 555-0101")
    assert (a["tags"], a["cPhoneNorm"], a["cCurrency"]) == ([{"cTag": "BIG"}], "5145550101", "CAD")
    _opportunity(crm, cName="Beta")
    page = crm.get(f"{API}/leads?q=alp")
    assert page.headers["X-Total-Count"] == "1" and [r["cName"] for r in page.get_json()["items"]] == ["Alpha"]
    assert [r["cName"] for r in crm.get(f"{API}/leads?type=opportunity").get_json()["items"]] == ["Beta"]
    assert [r["cName"] for r in crm.get(f"{API}/leads?tag=BIG").get_json()["items"]] == ["Alpha"]
    assert [r["cName"] for r in crm.get(f"{API}/leads?sort=cName").get_json()["items"]] == ["Alpha", "Beta"]
    assert crm.get(f"{API}/leads?sort=nope").status_code == 422
    assert crm.get(f"{API}/leads/999999").status_code == 404
    assert crm.delete(f"{API}/tags/BIG").status_code == 409
    assert crm.delete(f"{API}/teams/DIRECT").status_code == 409
    assert crm.delete(f"{API}/leads/{a['iNo']}").status_code == 200
    assert crm.get(f"{API}/leads/{a['iNo']}").status_code == 404


def test_a_note_and_the_timeline_pages(crm):
    no = _lead(crm)["iNo"]
    r = crm.post(f"{API}/leads/{no}/messages", json={"cBody": "<b>Met</b> at the fair\nCall in May"})
    assert r.status_code == 201
    assert r.get_json()["cBody"] == "&lt;b&gt;Met&lt;/b&gt; at the fair<br>Call in May"
    assert crm.post(f"{API}/leads/{no}/messages", json={"cBody": " "}).status_code == 422
    for n in range(3):
        crm.post(f"{API}/leads/{no}/activities", json={"cSummary": f"Task {n}"})
    first = crm.get(f"{API}/leads/{no}/timeline?limit=2").get_json()
    assert len(first["items"]) == 2 and first["next"]
    rest = crm.get(f"{API}/leads/{no}/timeline", query_string={"limit": 10, "before": first["next"]}).get_json()
    assert rest["next"] == ""
    seen = [(i["type"], i["id"]) for i in first["items"] + rest["items"]]
    assert len(seen) == len(set(seen)) == 4
    assert crm.get(f"{API}/leads/{no}/timeline?before=garbage").status_code == 422


def test_idempotent_create_and_the_permissions(crm, login):
    key = {"Idempotency-Key": "lead-create-1"}
    one = crm.post(f"{API}/leads", json={"cName": "Once"}, headers=key)
    two = crm.post(f"{API}/leads", json={"cName": "Once"}, headers=key)
    assert one.status_code == two.status_code == 201
    assert one.get_json()["iNo"] == two.get_json()["iNo"] and two.headers["Idempotent-Replayed"] == "true"
    assert crm.get(f"{API}/leads?q=Once").get_json()["total"] == 1

    reader = login(["crm.pipeline:view"])
    assert reader.get(f"{API}/leads").status_code == 200
    assert reader.post(f"{API}/leads", json={"cName": "x"}).status_code == 403
    assert reader.get(f"{API}/teams").status_code == 403  # crm.teams
    assert reader.get("/api/lookups/crm_stages").status_code == 200
    assert reader.get(ACTIVITIES).status_code == 403  # crm.activities
