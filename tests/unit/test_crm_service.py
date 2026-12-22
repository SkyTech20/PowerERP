"""Unit tests of the CRM and activity services (decisions 0039 §2, 0041 §2) on memory repositories: no Flask, no
database."""

from datetime import timedelta

import pytest

from powererp.core import clock
from powererp.core.errors import AppError
from powererp.modules.common.registry import ReferenceRegistry
from powererp.modules.crm.service import TeamService
from tests.unit.crm_memory import build
from tests.unit.helpers import memory


@pytest.fixture
def crm():
    return build()


def _error(fn, *args):
    with pytest.raises(AppError) as e:
        fn(*args)
    return e.value.code, e.value.field, e.value.status


def test_a_lead_is_numbered_normalised_and_its_team_decides_its_type(crm):
    leads = crm["leads"]
    lead = leads.create({"cName": "Alpha", "cTeam": "direct", "cEmail": " A@B.CA ", "cPhone": "1-514-555-0101"})
    assert (lead["iNo"], lead["cType"], lead["cTeam"], lead["cStage"]) == (1, "lead", "DIRECT", "")
    assert (lead["cEmailNorm"], lead["cPhoneNorm"], lead["cCurrency"]) == ("a@b.ca", "5145550101", "CAD")
    solo = leads.create({"cName": "Beta", "cTeam": "SOLO"})
    assert (solo["iNo"], solo["cType"], solo["cStage"], solo["dProbability"]) == (2, "opportunity", "SOLO1", "20")
    assert _error(leads.create, {"cName": "x", "cTeam": "DIRECT", "cStage": "NEW"}) == ("invalid_value", "cStage", 422)
    assert _error(leads.create, {"cName": "x", "cSalesperson": "ghost"}) == ("unknown_ref", "cSalesperson", 422)
    assert _error(leads.create, {"cName": "x", "dProbability": "150"}) == ("out_of_range", "dProbability", 422)


def test_losing_needs_an_active_reason_and_keeps_it(crm):
    leads = crm["leads"]
    no = leads.create({"cName": "Alpha", "cType": "opportunity", "cTeam": "DIRECT"})["iNo"]
    assert _error(leads.lose, no, "") == ("required", "cLostReason", 422)
    assert _error(leads.lose, no, "NOPE") == ("unknown_ref", "cLostReason", 422)
    lost = leads.lose(no, "price", "budget")
    assert (lost["cStatus"], lost["lActive"], lost["cLostReason"], lost["cCloseNote"]) == (
        "lost",
        False,
        "PRICE",
        "budget",
    )
    assert _error(leads.lose, no, "PRICE") == ("invalid_status", "cStatus", 409)
    restored = leads.restore(no)
    assert (restored["cStatus"], restored["lActive"], restored["cLostReason"]) == ("open", True, "")


def test_won_by_an_order_once_and_kept(crm):
    leads = crm["leads"]
    no = leads.create({"cName": "Alpha", "cType": "opportunity", "cTeam": "DIRECT", "dExpectedRevenue": "100"})["iNo"]
    assert leads.mark_won(no, 7) == "won"
    assert leads.mark_won(no, 8) == "already_won"
    won = leads.item(no)
    assert (won["cStatus"], won["cStage"], won["iWonOrder"], won["dProbability"]) == ("won", "WON", 7, "100")
    assert _error(leads.restore, no) == ("invalid_status", "cStatus", 409)
    assert _error(leads.delete, no) == ("in_use", None, 409)
    report = leads.won_report({})
    assert report["byCurrency"] == [{"cCurrency": "CAD", "count": 1, "byOrder": 1, "dRevenue": "100.00"}]


def test_moving_stages_tracks_the_change_and_checks_the_team(crm):
    leads = crm["leads"]
    no = leads.create({"cName": "Alpha", "cType": "opportunity", "cTeam": "DIRECT"})["iNo"]
    assert _error(leads.move, no, "SOLO1") == ("stage_not_in_team", "cStage", 422)
    moved = leads.move(no, "PROPOSAL")
    assert (moved["cStage"], moved["dProbability"]) == ("PROPOSAL", "40")
    changes = [
        (c["field"], c["old_value"], c["new_value"])
        for m in crm["messages"].rows
        for c in m["changes"]
        if c["field"] == "cStage"
    ]
    assert changes == [("cStage", "NEW", "PROPOSAL")]


def test_a_won_stage_wins_or_reopens_only_with_the_close_permission(crm):
    leads, user = crm["leads"], crm["user"]
    no = leads.create({"cName": "Alpha", "cType": "opportunity", "cTeam": "DIRECT"})["iNo"]
    user["close"] = False
    assert _error(leads.move, no, "WON") == ("forbidden", "cStage", 403)
    assert _error(leads.update, no, {"cStage": "WON"}) == ("forbidden", "cStage", 403)
    lead = leads.create({"cName": "Beta", "cTeam": "DIRECT"})["iNo"]
    assert _error(leads.convert, lead, {"cStage": "WON"}) == ("forbidden", "cStage", 403)
    new = {"cName": "x", "cType": "opportunity", "cTeam": "DIRECT", "cStage": "WON"}
    assert _error(leads.create, new) == ("forbidden", "cStage", 403)
    assert leads.move(no, "PROPOSAL")["cStatus"] == "open"
    user["close"] = True
    assert leads.move(no, "WON")["cStatus"] == "won"
    user["close"] = False
    assert _error(leads.move, no, "NEW") == ("forbidden", "cStage", 403)
    assert leads.item(no)["cStatus"] == "won"
    assert leads.mark_won(no, 9) == "already_won"  # the orders wave needs no permission


def test_an_activity_is_due_overdue_reminded_once_and_done_with_its_history(crm):
    leads, acts = crm["leads"], crm["activities"]
    no = leads.create({"cName": "Alpha"})["iNo"]
    lead_id = leads.lead_id(no)
    due = clock.today() + timedelta(days=1)
    act = leads.plan_activity(
        no,
        {"cType": "CALL", "cAssignedUser": "rep", "dDeadline": due.isoformat(), "dRemindAt": clock.now().isoformat()},
    )
    assert (act["cState"], act["cAssignedUser"], act["cSummary"]) == ("planned", "rep", "Appel")
    assert acts.remind_company() == 1
    assert acts.remind_company() == 0
    assert crm["published"] == [
        (
            "activity.reminder",
            {
                "activity": str(act["id"]),
                "user": "rep",
                "resModel": "crm_leads",
                "resId": str(lead_id),
                "deadline": due.isoformat(),
                "summary": "Appel",
            },
        )
    ]
    later = due + timedelta(days=2)
    acts.update(act["id"], {"dDeadline": later.isoformat()})
    assert crm["acts"].rows[0]["reminded_at"] is None  # a new due date reminds again

    crm["acts"].rows[0]["deadline"] = clock.today() - timedelta(days=1)
    assert acts.item(act["id"])["cState"] == "overdue"
    crm["user"]["name"] = "rep"
    assert acts.search({"due": "overdue"})["counts"]["overdue"] == 1
    crm["user"]["name"] = "admin"
    assert acts.search({"due": "overdue"})["items"] == []

    result = acts.done(act["id"], "ok")
    assert (result["activity"]["cStatus"], result["activity"]["cDoneBy"]) == ("done", "admin")
    assert result["next"]["cType"] == "EMAIL"  # CALL chains EMAIL
    assert _error(acts.done, act["id"]) == ("invalid_status", "cStatus", 409)
    kinds = [m["kind"] for m in crm["messages"].rows]
    assert "activity_done" in kinds
    assert leads.item(no)["dLastActivity"]


def test_an_activity_needs_a_summary_and_a_known_assignee(crm):
    leads = crm["leads"]
    no = leads.create({"cName": "Alpha"})["iNo"]
    assert _error(leads.plan_activity, no, {}) == ("required", "cSummary", 422)
    assert _error(leads.plan_activity, no, {"cSummary": "x", "cAssignedUser": "ghost"}) == (
        "unknown_ref",
        "cAssignedUser",
        422,
    )


def test_a_note_is_escaped_and_the_timeline_pages(crm):
    leads = crm["leads"]
    no = leads.create({"cName": "Alpha"})["iNo"]
    assert _error(leads.note, no, {"cBody": "  "}) == ("required", "cBody", 422)
    note = leads.note(no, {"cBody": "<i>hi</i>\nthere"})
    assert note["cBody"] == "&lt;i&gt;hi&lt;/i&gt;<br>there"
    for n in range(3):
        leads.plan_activity(no, {"cSummary": f"t{n}"})
    first = leads.timeline(no, {"limit": "2"})
    rest = leads.timeline(no, {"limit": "10", "before": first["next"]})
    seen = [(i["type"], i["id"]) for i in first["items"] + rest["items"]]
    assert len(seen) == len(set(seen)) == 4 and rest["next"] == ""
    assert _error(leads.timeline, no, {"before": "nope"}) == ("invalid_value", "before", 422)


def test_for_quote_is_the_hook_of_the_quotes_wave(crm):
    leads = crm["leads"]
    no = leads.create({"cName": "Alpha", "cType": "opportunity", "cTeam": "DIRECT"})["iNo"]
    assert _error(leads.for_quote, no) == ("required", "cCustomer", 422)
    leads.lose(no, "PRICE")
    assert _error(leads.for_quote, no) == ("invalid_status", "cStatus", 409)


def test_teams_of_gives_the_active_teams_a_user_leads_or_belongs_to():
    member = {"iCapacity": 0, "lPaused": False}
    teams = TeamService(
        memory(
            [
                {
                    "cCode": "DIRECT",
                    "cLeader": "boss",
                    "lActive": True,
                    "members": [{**member, "cUser": "rep", "lActive": True}],
                },
                {
                    "cCode": "SOLO",
                    "cLeader": "",
                    "lActive": True,
                    "members": [{**member, "cUser": "REP", "lActive": True}],
                },
                {"cCode": "OLD", "cLeader": "rep", "lActive": False, "members": []},
                {
                    "cCode": "GONE",
                    "cLeader": "",
                    "lActive": True,
                    "members": [{**member, "cUser": "rep", "lActive": False}],
                },
            ]
        ),
        ReferenceRegistry(),
        lambda user: True,
    )
    assert sorted(teams.teams_of("rep")) == ["DIRECT", "SOLO"]
    assert teams.teams_of("Boss ") == ["DIRECT"]
    assert teams.teams_of("admin") == []
