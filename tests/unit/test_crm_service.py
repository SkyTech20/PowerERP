"""Unit tests of the CRM and activity services (decisions 0039 §2, 0041 §2) on memory repositories: no Flask, no
database."""

from datetime import timedelta

import pytest
from sqlalchemy import column, select
from sqlalchemy.dialects import postgresql

from powererp.core import clock
from powererp.core import permissions as P
from powererp.core.errors import AppError
from powererp.core.record_scope import EVERYTHING, RecordScope
from powererp.models.records import activities as activities_table
from powererp.modules.common.registry import ReferenceRegistry
from powererp.modules.crm.assign import AssignmentService
from powererp.modules.crm.repository import like_text
from powererp.modules.crm.service import TeamService, phone_norm
from powererp.modules.records.repository import _access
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
        lambda user: user,
    )
    assert sorted(teams.teams_of("rep")) == ["DIRECT", "SOLO"]
    assert teams.teams_of("Boss ") == ["DIRECT"]
    assert teams.teams_of("admin") == []


# ------------------------------------------------------------------ hardening (decision 0045)
def _opp(crm, **body):
    return crm["leads"].create({"cName": "Alpha", "cType": "opportunity", "cTeam": "DIRECT", **body})


def _master(crm, name, code, **values):
    """Change a master behind the service's back (deactivated by somebody else since)."""
    repo = crm["masters"][name].repo
    repo.update({**repo.get(code), **values}, [code])


def _type(crm, code, **values):
    repo = crm["types"].repo
    repo.update({**repo.get(code), **values}, [code])


def _own(user):
    return RecordScope("own", user)


def test_c1_the_version_rises_with_each_change_and_a_stale_save_is_refused(crm):
    leads = crm["leads"]
    lead = leads.create({"cName": "Alpha", "cTeam": "DIRECT"})
    no = lead["iNo"]
    assert lead["iVersion"] == 1
    assert leads.update(no, {"cName": "Beta", "iVersion": 1})["iVersion"] == 2
    with pytest.raises(AppError) as e:
        leads.update(no, {"cName": "Gamma", "iVersion": 1})
    assert (e.value.code, e.value.field, e.value.status, e.value.detail) == ("stale_version", "iVersion", 409, "2")
    assert _error(leads.update, no, {"cName": "Gamma"}, '"1"') == ("stale_version", "iVersion", 409)
    assert leads.item(no)["cName"] == "Beta"
    assert leads.update(no, {"cName": "Gamma"}, '"2"')["iVersion"] == 3
    assert leads.update(no, {"cName": "Gamma"})["iVersion"] == 3  # nothing changed; no version sent: accepted
    assert leads.convert(no, {})["iVersion"] == 4
    assert leads.move(no, "PROPOSAL")["iVersion"] == 5
    assert leads.win(no)["iVersion"] == 6
    assert leads.restore(no)["iVersion"] == 7
    assert leads.lose(no, "PRICE")["iVersion"] == 8
    assert leads.mark_won(no, 5) == "won"
    assert leads.item(no)["iVersion"] == 9


def test_c1_an_activity_or_a_score_does_not_change_the_version(crm):
    leads = crm["leads"]
    no = leads.create({"cName": "Alpha"})["iNo"]
    act = leads.plan_activity(no, {"cSummary": "x"})
    crm["activities"].done(act["id"])
    assert leads.item(no)["dLastActivity"] and leads.item(no)["iVersion"] == 1
    leads.scorer = lambda row: 42
    saved = leads.update(no, {})
    assert (saved["score"], saved["iVersion"]) == (42, 1)


def test_c2_a_hand_over_answers_then_the_lead_is_gone_and_the_system_still_reaches_it(crm):
    leads, user = crm["leads"], crm["user"]
    user["scope"] = _own("rep")
    no = _opp(crm, cSalesperson="rep")["iNo"]
    act = leads.plan_activity(no, {"cSummary": "x", "cAssignedUser": "rep"})
    out = leads.update(no, {"cSalesperson": "BOSS"})
    assert out["cSalesperson"] == "boss"  # the case of the account (C5)
    assert _error(leads.item, no) == ("not_found", None, 404)
    assert _error(leads.note, no, {"cBody": "x"}) == ("not_found", None, 404)
    assert leads.create({"cName": "For a colleague", "cSalesperson": "boss"})["cSalesperson"] == "boss"
    crm["activities"].done(act["id"])  # its assignee, although the lead is outside its scope
    assert leads.mark_won(no, 3) == "won"


def test_c2_a_customer_outside_the_scope_is_unknown_and_its_name_is_not_copied(crm):
    leads = crm["leads"]
    crm["customers"].update(
        {"C1": {"cCode": "C1", "cName": "Seen"}, "C2": {"cCode": "C2", "cName": "x", "hidden": True}}
    )
    no = leads.create({"cName": "Alpha", "cCustomer": "c1"})["iNo"]
    assert leads.item(no)["cPartnerName"] == "Seen"
    assert _error(leads.create, {"cName": "Beta", "cCustomer": "C2"}) == ("unknown_ref", "cCustomer", 422)
    assert _error(leads.update, no, {"cCustomer": "C2"}) == ("unknown_ref", "cCustomer", 422)
    crm["customers"]["C1"]["hidden"] = True  # it left the scope since: the lead is still saved
    assert leads.update(no, {"cCustomer": "C1", "cName": "Gamma"})["cName"] == "Gamma"


def test_c3_an_activity_is_seen_by_its_assignee_or_with_its_record(crm):
    leads, acts, user = crm["leads"], crm["activities"], crm["user"]
    mine = leads.create({"cName": "Mine", "cSalesperson": "rep"})["iNo"]
    other = leads.create({"cName": "Other", "cSalesperson": "boss"})["iNo"]
    on_mine = leads.plan_activity(mine, {"cSummary": "a", "cAssignedUser": "boss"})["id"]
    hidden = leads.plan_activity(other, {"cSummary": "b", "cAssignedUser": "boss"})["id"]
    assigned = leads.plan_activity(other, {"cSummary": "c", "cAssignedUser": "rep"})["id"]
    assert acts.search({"user": "*"})["total"] == 3
    user["scope"] = _own("rep")
    page = acts.search({"user": "*"})
    assert (page["total"], {a["id"] for a in page["items"]}) == (2, {on_mine, assigned})
    assert acts.search({"user": "boss"})["total"] == 1
    for call in (acts.item, acts.delete, acts.done, acts.cancel):
        assert _error(call, hidden) == ("not_found", None, 404)
    assert _error(acts.update, hidden, {"cSummary": "z"}) == ("not_found", None, 404)
    assert acts.update(on_mine, {"cSummary": "z"})["cSummary"] == "z"
    assert acts.done(assigned)["activity"]["cStatus"] == "done"


def test_c3_the_condition_of_the_activities_is_in_the_sql():
    where = _access(activities_table, ("Rep", {"crm_leads": lambda col: col.in_(select(column("lead_id")))}))
    sql = str(where[0].compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
    assert "lower(activities.assigned_user) = 'rep' OR" in sql and "activities.res_id IN (SELECT lead_id)" in sql
    assert _access(activities_table, None) == []


def test_c3_the_counts_are_the_callers_own_whatever_the_filter(crm):
    leads, acts = crm["leads"], crm["activities"]
    no = leads.create({"cName": "Alpha"})["iNo"]
    for who in ("boss", "boss", "rep"):
        leads.plan_activity(no, {"cSummary": "x", "cAssignedUser": who})
    for who in ("boss", "*", "rep"):
        assert acts.search({"user": who})["counts"] == {"overdue": 0, "today": 1, "planned": 0}, who


def test_c4_the_pipeline_opens_an_activity_and_the_audit_still_names_the_activities_screen():
    for endpoint, method, action in (
        ("records.activity_item", "GET", "view"),
        ("records.activity_item", "PUT", "edit"),
        ("records.activity_item", "DELETE", "delete"),
        ("records.activity_done", "POST", "edit"),
        ("records.activity_cancel", "POST", "edit"),
    ):
        # the first one is the screen of the audit log: an activity's id must not be read as a lead's number
        assert P.required(endpoint, method, {}) == [f"crm.activities:{action}", f"crm.pipeline:{action}"]
    assert not P.allowed("records.activities_list", "GET", {}, ["crm.pipeline:view"], False)
    assert not P.allowed("records.activity_done", "POST", {}, ["crm.pipeline:view"], False)


def test_c5_the_salespersons_are_read_by_the_screens_that_pick_one():
    for screen in ("crm.pipeline", "crm.activities", "crm.teams", "crm.setup", "crm.report", "sales.customers"):
        assert P.lookup_allowed("salespersons", [f"{screen}:view"], False)
    assert not P.lookup_allowed("salespersons", ["crm.pipeline:edit", "sales.invoices:view"], False)


def test_c6_a_lead_of_an_inactive_team_or_user_can_be_saved_but_not_given_to_one(crm):
    leads = crm["leads"]
    no = leads.create({"cName": "Alpha", "cTeam": "DIRECT", "cSalesperson": "boss"})["iNo"]
    _master(crm, "teams", "DIRECT", lActive=False)
    crm["users"].discard("boss")
    saved = leads.update(no, {"cName": "Beta", "cTeam": "direct", "cSalesperson": "BOSS"})
    assert (saved["cName"], saved["cTeam"], saved["cSalesperson"]) == ("Beta", "DIRECT", "boss")
    assert leads.convert(no, {})["cStage"] == "NEW"
    other = leads.create({"cName": "Other"})["iNo"]
    assert _error(leads.update, other, {"cTeam": "DIRECT"}) == ("unknown_ref", "cTeam", 422)
    assert _error(leads.update, other, {"cSalesperson": "boss"}) == ("unknown_ref", "cSalesperson", 422)


def test_c6_a_team_keeps_its_inactive_members_and_takes_no_new_one(crm):
    teams = crm["masters"]["teams"]
    member = {"iCapacity": 0, "lPaused": False, "lActive": True}
    team = teams.update(["DIRECT"], {"cLeader": "BOSS", "members": [{**member, "cUser": "Rep"}]})
    assert (team["cLeader"], team["members"][0]["cUser"]) == ("boss", "rep")
    crm["users"] -= {"boss", "rep"}
    again = teams.update(["DIRECT"], {"cDescFR": "X", "cLeader": "boss", "members": [{**member, "cUser": "rep"}]})
    assert (again["cDescFR"], again["cLeader"]) == ("X", "boss")
    assert _error(teams.update, ["SOLO"], {"cLeader": "boss"}) == ("unknown_ref", "cLeader", 422)
    new = {"members": [{**member, "cUser": "rep"}, {**member, "cUser": "ghost"}]}
    assert _error(teams.update, ["DIRECT"], new) == ("unknown_ref", "members", 422)


def test_c6_the_next_activity_goes_to_an_active_user(crm):
    leads, acts, user = crm["leads"], crm["activities"], crm["user"]
    no = leads.create({"cName": "Alpha"})["iNo"]

    def chained(assignee="boss"):
        act = leads.plan_activity(no, {"cType": "CALL", "cAssignedUser": assignee})
        return act["id"]

    user["name"] = "admin"
    first = chained()
    assert acts.done(first)["next"]["cAssignedUser"] == "boss"
    _type(crm, "EMAIL", cDefaultUser="rep")
    assert acts.done(chained())["next"]["cAssignedUser"] == "rep"
    third = chained()
    crm["users"] -= {"rep", "boss"}
    assert acts.done(third)["next"]["cAssignedUser"] == "admin"
    crm["users"].add("boss")
    fourth = chained()
    crm["users"].discard("boss")
    user["name"] = "api"  # not a user: nobody active is left, the activity keeps its assignee
    assert acts.done(fourth)["next"]["cAssignedUser"] == "boss"


def test_c6_an_activity_keeps_an_inactive_assignee_and_type(crm):
    leads, acts = crm["leads"], crm["activities"]
    no = leads.create({"cName": "Alpha"})["iNo"]
    act = leads.plan_activity(no, {"cType": "CALL", "cAssignedUser": "boss"})
    crm["users"].discard("boss")
    _type(crm, "CALL", lActive=False)
    saved = acts.update(act["id"], {"cType": "call", "cAssignedUser": "BOSS", "cSummary": "z"})
    assert (saved["cType"], saved["cAssignedUser"], saved["cSummary"]) == ("CALL", "boss", "z")
    other = leads.plan_activity(no, {"cSummary": "x"})["id"]
    assert _error(acts.update, other, {"cAssignedUser": "boss"}) == ("unknown_ref", "cAssignedUser", 422)
    assert _error(acts.update, other, {"cType": "CALL"}) == ("unknown_ref", "cType", 422)


def test_c6_an_inactive_default_user_of_the_type_leaves_the_activity_to_the_caller(crm):
    no = crm["leads"].create({"cName": "Alpha"})["iNo"]
    _type(crm, "CALL", cDefaultUser="gone")
    assert crm["leads"].plan_activity(no, {"cType": "CALL"})["cAssignedUser"] == "rep"


def test_c6_every_open_opportunity_is_in_one_column_of_the_kanban(crm):
    leads = crm["leads"]
    new, proposal, lost = (_opp(crm)["iNo"] for _ in range(3))
    leads.move(proposal, "PROPOSAL")
    board = leads.pipeline("DIRECT", "")["stages"]
    assert [(s["cCode"], s["lActive"], s["count"]) for s in board] == [
        ("NEW", True, 2),
        ("PROPOSAL", True, 1),
        ("WON", True, 0),
    ]
    _master(crm, "stages", "PROPOSAL", lActive=False)
    crm["leads_repo"].update(lost, {"cStage": ""})
    for team in ("DIRECT", ""):
        board = {s["cCode"]: s for s in leads.pipeline(team, "")["stages"]}
        assert (board["PROPOSAL"]["lActive"], board["PROPOSAL"]["count"]) == (False, 1)
        assert list(board)[-1] == "" and [c["iNo"] for c in board[""]["cards"]] == [lost]
        assert board[""]["lActive"] is False
        assert sum(s["count"] for s in board.values()) == 3
    assert _error(leads.move, new, "PROPOSAL") == ("unknown_ref", "cStage", 422)  # nothing goes in
    assert leads.move(proposal, "NEW")["cStage"] == leads.move(lost, "NEW")["cStage"] == "NEW"  # both come out
    assert [s["cCode"] for s in leads.pipeline("DIRECT", "")["stages"]] == ["NEW", "WON"]


def test_c6_an_opportunity_does_not_enter_a_team_without_an_open_stage(crm):
    leads = crm["leads"]
    no = _opp(crm)["iNo"]
    lead = leads.create({"cName": "Lead"})["iNo"]
    _master(crm, "stages", "SOLO1", lActive=False)
    refused = ("required", "cStage", 422)
    assert _error(leads.update, no, {"cTeam": "SOLO"}) == refused
    assert _error(leads.create, {"cName": "x", "cTeam": "SOLO"}) == refused
    assert _error(leads.convert, lead, {"cTeam": "SOLO"}) == refused
    assert leads.item(no)["cTeam"] == "DIRECT"
    # nor through an assignment rule, which leaves the lead as it is (its savepoint: tests/test_crm_assignment.py)
    rules = AssignmentService.__new__(AssignmentService)
    rules.leads, rules.teams, rules.user_exists = leads, leads.teams, lambda user: True
    cfg = {"rules": [{"cKind": "source", "cValue": "web", "cTeam": "SOLO", "cUser": "boss"}]}
    assert _error(rules._assign, {**leads.item(no), "cSource": "web"}, cfg) == refused
    assert leads.item(no)["cSalesperson"] == ""


def test_c7_the_totals_are_rounded_half_up_to_the_decimals_of_their_currency(crm):
    leads = crm["leads"]
    for currency, revenue in (("CAD", "0.25"), ("JPY", "5"), ("KWD", "1.0005")):
        _opp(crm, cCurrency=currency, dExpectedRevenue=revenue)  # weighted: 10 %
    _opp(crm, cCurrency="CAD", dExpectedRevenue="0.20")
    totals = {t["cCurrency"]: t for t in leads.pipeline("DIRECT", "")["stages"][0]["totals"]}
    assert (totals["CAD"]["dRevenue"], totals["CAD"]["dWeighted"]) == ("0.45", "0.05")  # 0.045, not 0.04
    assert (totals["JPY"]["dRevenue"], totals["JPY"]["dWeighted"]) == ("5", "1")  # 0.5, not 0
    assert totals["KWD"]["dRevenue"] == "1.001"
    leads.win(3)
    assert leads.won_report({})["byCurrency"][0]["dRevenue"] == "1.001"


def test_c8_a_conversion_creates_the_customer_and_its_contact(crm):
    leads = crm["leads"]
    lead = leads.create(
        {
            "cName": "ERP",
            "cTeam": "DIRECT",
            "cSalesperson": "boss",
            "cPartnerName": "Usinage inc.",
            "cContactName": "Julie",
            "cFunction": "Buyer",
            "cEmail": "j@x.ca",
            "cMobile": "514-555-0101",
            "cAddress1": "1 rue A",
            "cCity": "Laval",
            "cProvince": "QC",
            "cLang": "FR-CA",
            "cCurrency": "USD",
        }
    )
    out = leads.convert(lead["iNo"], {"action": "create"})
    assert (out["cType"], out["cCustomer"], out["cContactUid"]) == ("opportunity", "C-00001", "uid-1")
    assert crm["created"] == [
        {
            "cName": "Usinage inc.",
            "cPhone": "514-555-0101",
            "cSalesperson": "boss",
            "cLang": "fr",
            "cAddress1": "1 rue A",
            "cCity": "Laval",
            "cProvince": "QC",
            "cEmail": "j@x.ca",
            "cCurrency": "USD",
            "cTeam": "DIRECT",
            "contacts": [
                {
                    "cEmail": "j@x.ca",
                    "cPhone": "",
                    "cMobile": "514-555-0101",
                    "cName": "Julie",
                    "cTitle": "Buyer",
                    "lPrimary": True,
                }
            ],
        }
    ]


def test_c8_a_conversion_refused_creates_no_customer(crm):
    leads, user = crm["leads"], crm["user"]
    no = leads.create({"cName": "ERP", "cTeam": "DIRECT", "cContactName": "Julie"})["iNo"]
    create = {"action": "create"}
    assert _error(leads.convert, no, create) == ("required", "cPartnerName", 422)  # never the contact's by itself
    assert _error(leads.convert, no, {"action": "nope"}) == ("invalid_choice", "action", 422)
    assert _error(leads.convert, no, {"action": "link"}) == ("required", "cCustomer", 422)
    named = {**create, "cPartnerName": "Julie"}
    assert _error(leads.convert, no, {**named, "cStage": "SOLO1"}) == ("stage_not_in_team", "cStage", 422)
    user["customers"] = False
    assert _error(leads.convert, no, named) == ("forbidden", "action", 403)
    user["customers"] = True
    crm["customers"]["C1"] = {"cCode": "C1", "cName": "Seen"}
    linked = leads.create({"cName": "Linked", "cTeam": "DIRECT", "cCustomer": "C1"})["iNo"]
    assert _error(leads.convert, linked, named) == ("invalid_status", "cCustomer", 409)
    assert crm["created"] == [] and leads.item(no)["cType"] == "lead"
    assert leads.convert(no, named)["cPartnerName"] == "Julie"


def test_c8_without_an_action_a_customer_sent_is_linked(crm):
    leads = crm["leads"]
    crm["customers"]["C1"] = {"cCode": "C1", "cName": "Seen"}
    ids = [leads.create({"cName": "x", "cTeam": "DIRECT"})["iNo"] for _ in range(3)]
    assert leads.convert(ids[0], {"cCustomer": "c1"})["cCustomer"] == "C1"
    assert leads.convert(ids[1], {})["cCustomer"] == ""
    assert leads.convert(ids[2], {"action": "none", "cCustomer": "C1"})["cCustomer"] == ""
    assert crm["created"] == []
    linked = leads.create({"cName": "x", "cTeam": "DIRECT", "cCustomer": "C1"})["iNo"]
    assert leads.convert(linked, {"action": "none"})["cCustomer"] == "C1"  # none keeps the one it has


def test_the_routes_answer_the_whole_lead_with_its_version(admin):
    """What the screens rely on: each POST answers the lead as GET does, the kanban's columns, the reminders."""
    api = "/api/v1/crm"

    def post(path, status=200, **body):
        r = admin.post(f"{api}/{path}", json=body)
        assert r.status_code == status, r.get_json()
        return r

    post("teams", 201, cCode="T1", cDescFR="T", cDescEN="T", lUseLeads=True)
    for n, (code, won) in enumerate((("S1", False), ("S2", False), ("SW", True)), 1):
        post("stages", 201, cCode=code, cDescFR=code, cDescEN=code, iSeq=n, cTeam="T1", lWon=won)
    post("lost-reasons", 201, cCode="R1", cDescFR="R", cDescEN="R")
    no = post("leads", 201, cName="Alpha", cTeam="T1").get_json()["iNo"]
    steps = (
        ("convert", {}),
        ("stage", {"cStage": "S2"}),
        ("win", {}),
        ("restore", {}),
        ("lose", {"cLostReason": "R1"}),
        ("restore", {}),
    )
    for version, (action, body) in enumerate(steps, 2):
        r = post(f"leads/{no}/{action}", **body)
        assert (r.get_json()["iVersion"], r.headers["ETag"]) == (version, f'"{version}"'), action
        assert r.get_json() == admin.get(f"{api}/leads/{no}").get_json(), action
    stale = admin.put(f"{api}/leads/{no}", json={"cName": "Beta"}, headers={"If-Match": '"1"'})
    assert (stale.status_code, stale.get_json()["error"], stale.get_json()["detail"]) == (409, "stale_version", "7")
    stage = admin.get(f"{api}/leads/{no}").get_json()["cStage"]
    assert admin.put(f"{api}/stages/{stage}", json={"lActive": False}).status_code == 200
    columns = admin.get(f"{api}/pipeline?team=T1").get_json()["stages"]
    assert all(isinstance(c["lActive"], bool) for c in columns)
    assert [(c["lActive"], c["count"]) for c in columns if c["cCode"] == stage] == [(False, 1)]
    assert admin.get("/api/v1/activities/reminders").get_json() == {"items": []}
    assert {"code": "admin", "label": "Administrator"} in admin.get("/api/lookups/salespersons").get_json()


def test_the_default_summary_is_in_the_callers_language(crm):
    leads, acts, user = crm["leads"], crm["activities"], crm["user"]
    no = leads.create({"cName": "Alpha"})["iNo"]
    _type(crm, "CALL", cDescEN="Call")
    user["lang"] = "en"
    act = leads.plan_activity(no, {"cType": "CALL"})
    assert act["cSummary"] == "Call"
    assert acts.done(act["id"])["next"]["cSummary"] == "Courriel"  # no English name: the French one
    user["lang"] = "fr"
    assert leads.plan_activity(no, {"cType": "CALL"})["cSummary"] == "Appel"


def test_a_reminder_is_found_behind_many_activities_without_one(crm):
    leads, acts = crm["leads"], crm["activities"]
    no = leads.create({"cName": "Alpha"})["iNo"]
    for n in range(201):
        leads.plan_activity(no, {"cSummary": f"t{n}"})
    later = (clock.today() + timedelta(days=5)).isoformat()
    due = leads.plan_activity(no, {"cSummary": "last", "dDeadline": later, "dRemindAt": clock.now().isoformat()})
    assert acts.remind_company() == 1
    assert [a["id"] for a in acts.reminders()] == [due["id"]]


@pytest.mark.parametrize(
    ("typed", "kept"),
    [
        ("514-555-0101 ext 204", "5145550101"),
        ("514-555-0101 ext. 204", "5145550101"),
        ("(514) 555-0101 x204", "5145550101"),
        ("514 555 0101 poste 12", "5145550101"),
        ("514.555.0101 #7", "5145550101"),
        ("514-555-0101ext204", "5145550101"),
        ("514-555-0101 EXTENSION: 204 ", "5145550101"),
        ("+1 (514) 555-0101", "5145550101"),
        ("514-555 x 0101", "5145550101"),  # not an extension: too few digits before it
        ("", ""),
    ],
)
def test_the_normalized_phone_ignores_the_extension(typed, kept):
    assert phone_norm(typed) == kept


def test_the_search_takes_percent_and_underscore_as_typed():
    assert like_text("50%_a\\b") == "%50\\%\\_a\\\\b%"


def test_long_texts_are_refused_unless_they_were_already_there(crm):
    leads = crm["leads"]
    assert _error(leads.create, {"cName": "x" * 201}) == ("out_of_range", "cName", 422)
    no = leads.create({"cName": "x" * 200})["iNo"]
    assert _error(leads.update, no, {"cNotes": "x" * 10_001}) == ("out_of_range", "cNotes", 422)
    assert _error(leads.note, no, {"cBody": "x" * 10_001}) == ("out_of_range", "cBody", 422)
    crm["leads_repo"].update(1, {"cNotes": "y" * 20_000})
    assert leads.update(no, {"cName": "Beta", "cNotes": "y" * 20_000})["cName"] == "Beta"


def test_the_scope_all_reads_every_activity(crm):
    assert crm["user"]["scope"] is EVERYTHING and crm["activities"]._access() is None


def test_the_exact_amounts_are_summed_before_the_rounding(crm):
    for _ in range(3):
        _opp(crm, dExpectedRevenue="0.05")  # weighted 0.005 each: 0.015 in all
    assert crm["leads"].pipeline("DIRECT", "")["stages"][0]["totals"][0]["dWeighted"] == "0.02"


def test_c8_the_prospect_leaves_the_contacts_limit_before_its_customer_is_counted(crm):
    """The customer takes the place of the prospect: a full plan does not refuse the conversion."""
    leads, repo = crm["leads"], crm["leads_repo"]
    no = leads.create({"cName": "ERP", "cTeam": "DIRECT", "cPartnerName": "Usinage inc."})["iNo"]
    create, prospects = leads.refs["create_customer"], []

    def counted(payload):
        prospects.append([r["iNo"] for r in repo.rows if r["cStatus"] == "open" and not r["cCustomer"]])
        return create(payload)

    leads.refs = {**leads.refs, "create_customer": counted}
    assert leads.convert(no, {"action": "create"})["cCustomer"] == "C-00001"
    assert prospects == [[]]


@pytest.mark.parametrize("tags", ["BIG", {"cTag": "BIG"}, ["BIG"], [None], [5]])
def test_tags_that_are_not_a_list_of_objects_are_refused(crm, tags):
    leads = crm["leads"]
    assert _error(leads.create, {"cName": "x", "tags": tags}) == ("invalid_value", "tags", 422)
    no = leads.create({"cName": "x", "tags": [{"cTag": "BIG"}]})["iNo"]
    assert _error(leads.update, no, {"tags": tags}) == ("invalid_value", "tags", 422)
    assert leads.update(no, {"tags": None})["tags"] == []


def test_numbers_and_dates_out_of_reach_are_refused(crm):
    leads, acts = crm["leads"], crm["activities"]
    huge = "9" * 30
    no = leads.create({"cName": "x"})["iNo"]
    for field, value in (("iColor", 10**11), ("iColor", "9" * 400), ("dExpectedRevenue", "9" * 140_000)):
        assert _error(leads.update, no, {field: value}) == ("numeric", field, 422)
    assert leads.update(no, {"dExpectedRevenue": "9" * 40})["dExpectedRevenue"] == "9" * 40
    assert _error(leads.search, {"page": huge}) == ("invalid_value", "page", 422)
    assert _error(leads.timeline, no, {"limit": huge}) == ("invalid_value", "limit", 422)
    for cursor in (f"2026-01-01T00:00:00+00:00|0|{huge}", "9999-12-31T23:59:59-12:00|0|1"):
        assert _error(leads.timeline, no, {"before": cursor}) == ("invalid_value", "before", 422)
    assert _error(acts.search, {"page": huge}) == ("invalid_value", "page", 422)
    assert _error(acts.search, {"resId": huge}) == ("invalid_value", "resId", 422)
    assert _error(leads.won_report, {"to": "9999-12-31"}) == ("invalid_date", "to", 422)
    for at in ("0001-01-01T00:00:00+14:00", "9999-12-31T23:59:59-12:00"):
        got = _error(leads.plan_activity, no, {"cSummary": "x", "dRemindAt": at})
        assert got == ("invalid_value", "dRemindAt", 422)
    _type(crm, "CALL", iDelayDays=2_000_000_000)
    assert _error(leads.plan_activity, no, {"cType": "CALL"}) == ("invalid_date", "dDeadline", 422)


def test_a_text_the_database_cannot_keep_is_422_on_its_field(admin):
    for body, field in (
        ({"cName": "nul \x00"}, "cName"),
        ({"cName": "lone \ud800"}, "cName"),
        ({"cName": "x", "tags": [{"cTag": "a\x00"}]}, "tags"),
    ):
        r = admin.post("/api/v1/crm/leads", json=body)
        assert (r.status_code, r.get_json()) == (422, {"error": "invalid_value", "field": field})
    r = admin.get("/api/v1/crm/leads?q=%00")
    assert (r.status_code, r.get_json()) == (422, {"error": "invalid_value", "field": "q"})
    assert admin.get(f"/api/v1/crm/leads/{'9' * 30}").status_code == 404
    assert admin.get(f"/api/v1/activities/{'9' * 30}").status_code == 404
    assert admin.get("/api/v1/crm/reports/owners?to=9999-12-31").get_json()["field"] == "to"


def test_an_activity_of_a_lead_deleted_meanwhile_is_404(crm):
    leads, acts = crm["leads"], crm["activities"]
    no = leads.create({"cName": "Alpha"})["iNo"]
    act = leads.plan_activity(no, {"cSummary": "x"})["id"]
    crm["leads_repo"].rows.clear()
    assert _error(acts.done, act) == ("not_found", None, 404)
    assert acts.repo.get(act)["status"] == "open" and crm["messages"].rows == []


def test_a_note_and_an_activity_lock_their_lead(crm, monkeypatch):
    """A delete at the same time waits, or is seen (the race itself: tests/test_crm_concurrency.py)."""
    leads, repo = crm["leads"], crm["leads_repo"]
    no, read, locks = leads.create({"cName": "Alpha"})["iNo"], repo.get, []
    monkeypatch.setattr(repo, "get", lambda no, lock=False: locks.append(lock) or read(no, lock))
    leads.note(no, {"cBody": "x"})
    leads.plan_activity(no, {"cSummary": "x"})
    assert locks == [True, True]


def test_the_decimals_of_a_currency_are_read_once_per_call(crm):
    leads, asked = crm["leads"], []
    for stage in ("NEW", "PROPOSAL"):
        for currency in ("CAD", "JPY"):
            leads.move(_opp(crm, cCurrency=currency, dExpectedRevenue="10")["iNo"], stage)
    decimals = leads.refs["decimals"]
    leads.refs = {**leads.refs, "decimals": lambda cur: asked.append(cur) or decimals(cur)}
    leads.pipeline("DIRECT", "")
    assert sorted(asked) == ["CAD", "JPY"]


# ------------------------------------------------------------------ decision 0046 D3
def test_the_funnel_has_the_columns_and_figures_of_the_kanban(crm):
    leads = crm["leads"]
    _opp(crm, dExpectedRevenue="0.05")  # 10 %: 0.005 weighted
    _opp(crm, dExpectedRevenue="30", cCurrency="USD")
    leads.move(_opp(crm, dExpectedRevenue="8")["iNo"], "PROPOSAL")
    _master(crm, "stages", "PROPOSAL", lActive=False)
    funnel, board = leads.funnel(), leads.pipeline("", "")["stages"]
    assert funnel["count"] == 3
    assert funnel["stages"] == [{k: v for k, v in s.items() if k in funnel["stages"][0]} for s in board]
    assert [t["cCurrency"] for t in funnel["totals"]] == ["CAD", "USD"]
    assert funnel["totals"][0]["dRevenue"] == "8.05"


def test_a_card_has_the_earliest_open_activity_of_its_lead(crm):
    leads, today = crm["leads"], clock.today()
    no, other = _opp(crm)["iNo"], _opp(crm)["iNo"]
    for days in (3, -1, 0):
        leads.plan_activity(no, {"cSummary": f"D{days}", "dDeadline": (today + timedelta(days=days)).isoformat()})
    cards = {c["iNo"]: c["nextActivity"] for s in leads.pipeline("", "")["stages"] for c in s["cards"]}
    assert (cards[no]["cSummary"], cards[no]["cState"], cards[other]) == ("D-1", "overdue", None)


def test_my_day_is_the_callers_overdue_then_todays_activities(crm):
    leads, today = crm["leads"], clock.today()
    no, me = _opp(crm)["iNo"], crm["user"]["name"]
    other = next(u for u in crm["users"] if u != me)
    for days, who in ((0, me), (-2, me), (1, me), (-9, other)):
        day = (today + timedelta(days=days)).isoformat()
        leads.plan_activity(no, {"cSummary": f"D{days}", "dDeadline": day, "cAssignedUser": who})
    day = crm["activities"].my_day()
    assert (day["overdue"], day["today"], [a["cSummary"] for a in day["items"]]) == (1, 1, ["D-2", "D0"])
