"""The CRM (leads, opportunities, pipeline, masters) and the activities (follow-ups) of any record (decisions 0039,
0041; wave V2). Every route is under /api/v1."""

from __future__ import annotations

from ..model import IDEMPOTENCY_ERRORS, IDEMPOTENCY_KEY, IF_MATCH, Area, Op, P, crud, obj

NO = {"no": "The lead / opportunity number (`iNo`)."}
ACT = {"activity_id": "The activity id."}
LEAD = obj(
    {
        "cType": ("lead", "opportunity"),
        "cName": "string The title.",
        "cTeam": "string A sales team (its stages; a team that does not use leads makes opportunities).",
        "cStage": "string A stage of the team (opportunities only).",
        "cSalesperson": "string A user name.",
        "cPriority": ("0", "1", "2", "3"),
        "cCustomer": "string A customer code (empty for a prospect).",
        "cContactUid": "string The contact of the customer.",
        "cPartnerName": "string",
        "cContactName": "string",
        "cEmail": "string",
        "cPhone": "string",
        "cLang": "string",
        "cConsent": ("none", "implied", "express"),
        "dConsentDate": "date",
        "lOptOut": "boolean",
        "dExpectedRevenue": "decimal",
        "cCurrency": "string ISO 4217 (the company's when empty).",
        "dProbability": "decimal 0 to 100; typed = manual (lProbabilityManual).",
        "lProbabilityManual": "boolean false: back to the automatic probability (the stage's).",
        "cSource": "string A UTM source.",
        "cMedium": "string A UTM medium.",
        "cCampaign": "string A UTM campaign.",
        "dExpectedClose": "date",
        "cNotes": "string",
        "tags": {"type": "array", "items": obj({"cTag": "string"})},
    },
    ("cName",),
)
LEAD_ERRORS = (
    "422 required/cName",
    "422 unknown_ref/cTeam",
    "422 unknown_ref/cStage",
    "422 stage_not_in_team/cStage",
    "422 invalid_value/cStage",
    "403 forbidden/cStage",
    "422 unknown_ref/cSalesperson",
    "422 unknown_ref/cCustomer",
    "422 unknown_ref/cSource",
    "422 unknown_ref/cMedium",
    "422 unknown_ref/cCampaign",
    "422 unknown_ref/tags",
    "422 invalid_value/cCurrency",
    "422 negative/dExpectedRevenue",
    "422 out_of_range/dProbability",
    "422 invalid_choice/cType",
    "422 numeric/dExpectedRevenue",
    "422 invalid_date/dExpectedClose",
    "422 required/cStage",
    "422 out_of_range/cName",
    "422 out_of_range/cNotes",
)
NEXT_ACTIVITY = {
    "id": 5531,
    "cType": "CALL",
    "cSummary": "Call back about the demo",
    "dDeadline": "2026-12-22",
    "cState": "today",
}
LEAD_EXAMPLE = {
    "iNo": 1042,
    "iVersion": 4,
    "cType": "opportunity",
    "cName": "ERP for 3 plants",
    "cStatus": "open",
    "lActive": True,
    "cTeam": "DIRECT",
    "cStage": "PROPOSAL",
    "cSalesperson": "mbenali",
    "cPriority": "2",
    "cCustomer": "C0012",
    "cPartnerName": "Usinage Tremblay inc.",
    "cEmail": "julie@example.com",
    "cConsent": "express",
    "dExpectedRevenue": "45000.00",
    "cCurrency": "CAD",
    "dProbability": "40",
    "dAutoProbability": "40",
    "lProbabilityManual": False,
    "dExpectedClose": "2027-02-15",
    "cLostReason": "",
    "dCreated": "2026-11-02T10:14:00-05:00",
    "dConverted": "2026-11-05T09:00:00-05:00",
    "dClosed": "",
    "iWonOrder": 0,
    "branchId": None,
    "tags": [{"cTag": "MANUFACTURING"}],
    "nextActivity": NEXT_ACTIVITY,
}
FUNNEL_STAGE = {
    "cCode": "PROPOSAL",
    "cDescFR": "Proposition",
    "cDescEN": "Proposal",
    "lWon": False,
    "iPos": 1,
    "lActive": True,
    "count": 1,
    "totals": [{"cCurrency": "CAD", "dRevenue": "45000.00", "dWeighted": "18000.00"}],
}
LEAD_PUT = {
    **LEAD,
    "properties": {
        **LEAD["properties"],
        "iVersion": {"type": "integer", "description": "The version read: 409 `stale_version` when it changed since."},
    },
}
ACTIVITY = obj(
    {
        "cType": "string An activity type (its delay gives the default due date).",
        "cSummary": "string Required (the type's name when empty).",
        "cNote": "string",
        "cAssignedUser": "string A user name (the caller when empty).",
        "dDeadline": "date The due date.",
        "dRemindAt": "datetime When the assignee is reminded (no offset: the business time zone); empty = none.",
    }
)
ACTIVITY_EXAMPLE = {
    "id": 5531,
    "cResModel": "crm_leads",
    "iResId": 77,
    "cType": "CALL",
    "cSummary": "Call back about the demo",
    "cNote": "",
    "cAssignedUser": "mbenali",
    "dDeadline": "2026-12-22",
    "dRemindAt": "2026-12-22T09:00:00-05:00",
    "dReminded": "",
    "cStatus": "open",
    "cState": "today",
    "dDone": "",
    "cDoneBy": "",
    "cFeedback": "",
    "cCreatedBy": "mbenali",
    "dCreated": "2026-12-20T15:02:11-05:00",
    "branchId": None,
    "record": {"iNo": 1042, "cName": "ERP for 3 plants", "cType": "opportunity"},
}
ACTIVITY_ERRORS = (
    "422 required/cSummary",
    "422 unknown_ref/cType",
    "422 unknown_ref/cAssignedUser",
    "422 invalid_date/dDeadline",
    "422 invalid_value/dRemindAt",
)
STATE = "409 invalid_status/cStatus"
MASTER_ERRORS = ("422 invalid_choice", "422 numeric")


def areas() -> list[Area]:
    return [
        Area(
            "CRM",
            "The leads and opportunities (one record: converting a lead keeps its number, history and follow-ups), "
            "their pipeline, and the CRM lists (*CRM*; plan module `crm`). A won stage wins an opportunity; losing "
            "one needs a reason; an opportunity is won once, whatever the number of orders. Every lead route applies the "
            "caller's record scope (own / team / all of its role, decision 0039 §5): lists, the kanban and the won "
            "report hold only the leads in it, and one lead outside it answers 404 `not_found` (never 403). A lead has "
            "a version (`iVersion`, also the `ETag` of the answers), one more on each change.",
            [
                Op(
                    "GET /api/v1/crm/leads",
                    "List leads and opportunities",
                    "Filtered and paged in the database (header `X-Total-Count`), within the caller's record "
                    "scope. Each row has `nextActivity` (its earliest open activity, or null), `score` and `iDuplicates` (its open possible duplicates; 0 "
                    "without the plan feature `crm.advanced`).",
                    params=(
                        P("type", "lead or opportunity.", enum=("lead", "opportunity")),
                        P("team", "A sales team."),
                        P("stage", "A stage."),
                        P("salesperson", "A user name."),
                        P("status", "open, won or lost.", enum=("open", "won", "lost")),
                        P("active", "true (default: both), false, all."),
                        P("q", "Text in the title, company, contact, e-mail or phone."),
                        P("tag", "A tag."),
                        P(
                            "sort",
                            "iNo, cName, dCreated, dExpectedClose, dExpectedRevenue, cStage, cPriority, "
                            "cSalesperson; - in front: descending (default -iNo).",
                        ),
                        P("page", "Page (1 by default).", type="integer"),
                        P("size", "Rows per page (25 by default, 200 at most).", type="integer"),
                    ),
                    response={"total": 1, "page": 1, "size": 25, "items": [{**LEAD_EXAMPLE, "iDuplicates": 1}]},
                    errors=(
                        "422 invalid_choice/type",
                        "422 invalid_choice/status",
                        "422 invalid_choice/sort",
                        "422 invalid_value/page",
                    ),
                ),
                Op(
                    "POST /api/v1/crm/leads",
                    "Create a lead or an opportunity",
                    "A lead by default (an opportunity in the first stage of a team that does not use leads). The "
                    "probability is the stage's unless typed. A lead with no customer counts in the Free plan's limit "
                    "of active contacts (409 `limit_reached/contacts`).",
                    params=(IDEMPOTENCY_KEY,),
                    body=LEAD,
                    status=201,
                    response=LEAD_EXAMPLE,
                    errors=(*LEAD_ERRORS, "409 limit_reached/contacts", *IDEMPOTENCY_ERRORS),
                ),
                Op(
                    "GET /api/v1/crm/leads/<int:no>",
                    "Read a lead",
                    "With its tags and its next open activity (`nextActivity`).",
                    path_params=NO,
                    response=LEAD_EXAMPLE,
                ),
                Op(
                    "PUT /api/v1/crm/leads/<int:no>",
                    "Update a lead",
                    "Changes the fields sent of an open lead (won or lost: restore it first). `cType` changes only "
                    "by converting. Send the `iVersion` you read (body, or the header `If-Match`): when the lead has "
                    "changed since, nothing is saved (409 `stale_version`, `detail` its version). A team, salesperson "
                    "or other reference is checked only when it changes (one deactivated since can stay); the customer "
                    "must be one the caller may see. The changes of the stage, team, salesperson, customer, expected revenue, "
                    "probability and expected close are written on its history.",
                    path_params=NO,
                    params=(IF_MATCH,),
                    body=LEAD_PUT,
                    response=LEAD_EXAMPLE,
                    errors=(*LEAD_ERRORS, STATE, "409 stale_version/iVersion", "422 invalid_value/iVersion"),
                ),
                Op(
                    "DELETE /api/v1/crm/leads/<int:no>",
                    "Delete a lead",
                    "With its history and activities. One won by an order is kept.",
                    path_params=NO,
                    errors=("409 in_use",),
                ),
                Op(
                    "POST /api/v1/crm/leads/<int:no>/stage",
                    "Move an opportunity to a stage",
                    "The kanban's drag and drop: a stage of its team. A won stage wins it (probability 100), another "
                    "stage reopens one won by hand; both need `crm.pipeline:close` (else 403 forbidden, detail "
                    "`close_required`), as on PUT, convert and create.",
                    path_params=NO,
                    params=(IDEMPOTENCY_KEY,),
                    body=obj({"cStage": "string"}, ("cStage",)),
                    response=LEAD_EXAMPLE,
                    errors=(
                        "422 required/cStage",
                        "422 unknown_ref/cStage",
                        "422 stage_not_in_team/cStage",
                        "403 forbidden/cStage",
                        STATE,
                        *IDEMPOTENCY_ERRORS,
                    ),
                ),
                Op(
                    "POST /api/v1/crm/leads/<int:no>/convert",
                    "Qualify a lead",
                    "The lead becomes an opportunity (same number, history and activities), in the stage sent or "
                    "the first stage of its team. `action`: `link` to the existing customer `cCustomer`; `create` the "
                    "customer from the prospect (name, address, e-mail, phone, language, currency, salesperson, team, "
                    "and one primary contact when the lead has a contact name), which also needs "
                    "`sales.customers:create`; `none`. Without it: `link` when `cCustomer` is sent, else `none`. Any "
                    "refusal leaves nothing written.",
                    path_params=NO,
                    params=(IDEMPOTENCY_KEY,),
                    body=obj(
                        {
                            "action": ("create", "link", "none"),
                            "cTeam": "string",
                            "cSalesperson": "string",
                            "cCustomer": "string The customer to link.",
                            "cPartnerName": "string create: the customer's name (the lead's when absent).",
                            "cStage": "string",
                        }
                    ),
                    request={"action": "create", "cTeam": "DIRECT", "cSalesperson": "mbenali"},
                    response=LEAD_EXAMPLE,
                    errors=(
                        "422 invalid_choice/action",
                        "403 forbidden/action",
                        "409 invalid_status/cCustomer",
                        "422 required/cCustomer",
                        "422 required/cPartnerName",
                        "422 required/cStage",
                        "422 invalid_email/cEmail",
                        "409 limit_reached/contacts",
                        "409 invalid_status/cType",
                        "422 unknown_ref/cTeam",
                        "422 unknown_ref/cSalesperson",
                        "422 unknown_ref/cCustomer",
                        "422 stage_not_in_team/cStage",
                        "403 forbidden/cStage",
                        *IDEMPOTENCY_ERRORS,
                    ),
                ),
                Op(
                    "POST /api/v1/crm/leads/<int:no>/win",
                    "Mark won",
                    "Won by hand: the first won stage of its team, probability 100, no order (`iWonOrder` 0).",
                    path_params=NO,
                    params=(IDEMPOTENCY_KEY,),
                    response=LEAD_EXAMPLE,
                    errors=(STATE, *IDEMPOTENCY_ERRORS),
                ),
                Op(
                    "POST /api/v1/crm/leads/<int:no>/lose",
                    "Mark lost",
                    "Lost with a reason (always required) and a note: archived, probability 0, the reason kept.",
                    path_params=NO,
                    params=(IDEMPOTENCY_KEY,),
                    body=obj({"cLostReason": "string A lost reason.", "cCloseNote": "string"}, ("cLostReason",)),
                    response=LEAD_EXAMPLE,
                    errors=("422 required/cLostReason", "422 unknown_ref/cLostReason", STATE, *IDEMPOTENCY_ERRORS),
                ),
                Op(
                    "POST /api/v1/crm/leads/<int:no>/restore",
                    "Restore",
                    "A lost (or won by hand) lead back to open and active. One won by an order stays won.",
                    path_params=NO,
                    params=(IDEMPOTENCY_KEY,),
                    response=LEAD_EXAMPLE,
                    errors=(STATE, *IDEMPOTENCY_ERRORS),
                ),
                Op(
                    "GET /api/v1/crm/leads/<int:no>/timeline",
                    "History of a lead",
                    "Its messages (notes, field changes, activities done) and its activities, newest first. "
                    "`next`: give it as `before` for the next page (empty: no more).",
                    path_params=NO,
                    params=(
                        P("before", "The `next` of the previous page."),
                        P("limit", "Items per page (50 by default, 200 at most).", type="integer"),
                    ),
                    response={
                        "items": [
                            {
                                "type": "message",
                                "id": 812,
                                "cKind": "tracking",
                                "cSubject": "",
                                "cBody": "",
                                "cAuthor": "mbenali",
                                "dCreated": "2026-12-20T15:03:00-05:00",
                                "changes": [
                                    {
                                        "cField": "cStage",
                                        "cLabelKey": "crm.lead.cStage",
                                        "cOld": "NEW",
                                        "cNew": "PROPOSAL",
                                    }
                                ],
                            },
                            {"type": "activity", **ACTIVITY_EXAMPLE},
                        ],
                        "next": "",
                    },
                    errors=("422 invalid_value/before", "422 invalid_value/limit"),
                ),
                Op(
                    "POST /api/v1/crm/leads/<int:no>/messages",
                    "Add a note",
                    "An internal note on the lead's history (plain text).",
                    path_params=NO,
                    params=(IDEMPOTENCY_KEY,),
                    body=obj({"cBody": "string", "cSubject": "string"}, ("cBody",)),
                    status=201,
                    errors=("422 required/cBody", "422 out_of_range/cBody", *IDEMPOTENCY_ERRORS),
                ),
                Op(
                    "GET /api/v1/crm/leads/<int:no>/activities",
                    "Activities of a lead",
                    "Open, done and cancelled, newest first.",
                    path_params=NO,
                    response={"items": [ACTIVITY_EXAMPLE]},
                ),
                Op(
                    "POST /api/v1/crm/leads/<int:no>/activities",
                    "Plan a follow-up",
                    "An activity of the lead: its assignee (the caller by default), due date (today + the type's delay "
                    "by default) and reminder (sent once to the assignee when its time comes).",
                    path_params=NO,
                    params=(IDEMPOTENCY_KEY,),
                    body=ACTIVITY,
                    status=201,
                    response=ACTIVITY_EXAMPLE,
                    errors=(*ACTIVITY_ERRORS, *IDEMPOTENCY_ERRORS),
                ),
                Op(
                    "GET /api/v1/crm/pipeline",
                    "Pipeline (kanban)",
                    "The stages of a team (all when no team) with their open opportunities as light cards, the count "
                    "and the expected and weighted revenue per currency of each stage (the caller's record scope). A "
                    "card has `score` and `iDuplicates`. Every open opportunity is in one column: an inactive stage that "
                    "still has some comes with `lActive` false, and a last column with an empty `cCode` holds those "
                    "without a usable stage (only when there are some); neither takes a card. The totals have the "
                    "decimals of their currency. `iPos`: as in the funnel. `nextActivity`: the earliest open activity of the lead, whoever it is "
                    "assigned to (`cState`: `overdue`, `today` or `planned`), null without one.",
                    params=(P("team", "A sales team."), P("salesperson", "A user name.")),
                    response={
                        "team": "",
                        "salesperson": "",
                        "stages": [
                            {
                                **FUNNEL_STAGE,
                                "lFold": False,
                                "cards": [
                                    {
                                        "iNo": 1042,
                                        "cName": "ERP for 3 plants",
                                        "cPartnerName": "Usinage Tremblay inc.",
                                        "cCustomer": "C0012",
                                        "cSalesperson": "mbenali",
                                        "cPriority": "2",
                                        "iColor": 0,
                                        "cStage": "PROPOSAL",
                                        "dExpectedRevenue": "45000.00",
                                        "cCurrency": "CAD",
                                        "dProbability": "40",
                                        "dExpectedClose": "2027-02-15",
                                        "tags": [],
                                        "score": 60,
                                        "iDuplicates": 0,
                                        "nextActivity": NEXT_ACTIVITY,
                                    }
                                ],
                            }
                        ],
                    },
                ),
                Op(
                    "GET /api/v1/crm/reports/funnel",
                    "Funnel",
                    "The open opportunities per stage: count, expected and weighted revenue per currency, with the "
                    "columns of the kanban, in the same order (an inactive stage that still has some, and a last one "
                    "with an empty `cCode`, included). `iPos`: the position (from 0) of the stage among all the stages of the "
                    "company, inactive ones and other teams' included, whatever the filter; the number of stages for the "
                    "one with an empty `cCode`. The caller's record scope. Feature `crm.advanced`.",
                    params=(P("team", "A sales team."), P("salesperson", "A user name.")),
                    response={"stages": [FUNNEL_STAGE]},
                ),
                Op(
                    "GET /api/v1/crm/reports/won",
                    "Won opportunities",
                    "The leads won between two days, per currency: each counted once (won by hand or by its first "
                    "order; `byOrder`), their expected revenue.",
                    params=(
                        P("from", "First day.", type="date"),
                        P("to", "Last day.", type="date"),
                        P("team", "A sales team."),
                        P("salesperson", "A user name."),
                    ),
                    response={
                        "count": 1,
                        "byCurrency": [{"cCurrency": "CAD", "count": 1, "byOrder": 0, "dRevenue": "45000.00"}],
                    },
                    errors=("422 invalid_date/from", "422 invalid_date/to"),
                ),
                *crud(
                    "/api/v1/crm/teams",
                    "/api/v1/crm/teams/<path:key>",
                    "a sales team",
                    "sales teams",
                    description="A sales team with its `members` (user names). `lUseLeads`: its channels create "
                    "leads to qualify (default) rather than opportunities.",
                    create_errors=(
                        "422 unknown_ref/cLeader",
                        "422 unknown_ref/members",
                        "422 duplicate/members",
                        "422 negative/members",
                        "422 negative/dMonthlyTarget",
                        *MASTER_ERRORS,
                    ),
                ),
                *crud(
                    "/api/v1/crm/stages",
                    "/api/v1/crm/stages/<path:key>",
                    "a stage",
                    "stages",
                    description="A stage of the pipeline: of one team (`cTeam`) or of every team (empty). `lWon`: "
                    "reaching it wins the opportunity; `dDefaultProbability`: the automatic probability.",
                    create_errors=("422 unknown_ref/cTeam", "422 out_of_range/dDefaultProbability", *MASTER_ERRORS),
                ),
                *crud("/api/v1/crm/tags", "/api/v1/crm/tags/<path:key>", "a tag", "tags", create_errors=MASTER_ERRORS),
                *crud(
                    "/api/v1/crm/lost-reasons",
                    "/api/v1/crm/lost-reasons/<path:key>",
                    "a lost reason",
                    "lost reasons",
                    create_errors=MASTER_ERRORS,
                ),
                *crud(
                    "/api/v1/utm/sources",
                    "/api/v1/utm/sources/<path:key>",
                    "a source",
                    "sources",
                    description="Where a lead comes from (UTM source).",
                    create_errors=MASTER_ERRORS,
                ),
                *crud(
                    "/api/v1/utm/mediums",
                    "/api/v1/utm/mediums/<path:key>",
                    "a medium",
                    "mediums",
                    description="How it came (UTM medium).",
                    create_errors=MASTER_ERRORS,
                ),
                *crud(
                    "/api/v1/utm/campaigns",
                    "/api/v1/utm/campaigns/<path:key>",
                    "a campaign",
                    "campaigns",
                    description="The marketing campaign (UTM campaign).",
                    create_errors=MASTER_ERRORS,
                ),
            ],
        ),
        Area(
            "Activities",
            "The follow-ups of a record (a lead today): an assignee, a due date, a reminder, and their completion "
            "kept with who and when (*CRM > Activities*). Overdue, today and planned are computed against the "
            "business day. A caller whose role does not see every record (record scope own / team) has the activities "
            "assigned to it and those of the leads it may see; another one answers 404. One activity also opens with "
            "the permissions of the pipeline (`crm.pipeline`).",
            [
                Op(
                    "GET /api/v1/activities",
                    "List activities",
                    "The caller's open activities by default, due first, with the caller's own counts, whatever the "
                    "filter (`counts`: overdue, today, planned).",
                    params=(
                        P("user", "A user name; * = everyone's the caller may see (default: the caller's)."),
                        P("status", "open (default), done, cancelled, all.", enum=("open", "done", "cancelled", "all")),
                        P("due", "overdue, today or planned.", enum=("overdue", "today", "planned")),
                        P("model", "The table of the records (crm_leads)."),
                        P("resId", "The id of a record.", type="integer"),
                        P("from", "Due from this day.", type="date"),
                        P("to", "Due until this day.", type="date"),
                        P("page", "Page (1 by default).", type="integer"),
                        P("size", "Rows per page (50 by default, 200 at most).", type="integer"),
                    ),
                    response={
                        "total": 1,
                        "page": 1,
                        "size": 50,
                        "items": [ACTIVITY_EXAMPLE],
                        "counts": {"overdue": 0, "today": 1, "planned": 3},
                    },
                    errors=(
                        "422 invalid_choice/status",
                        "422 invalid_choice/due",
                        "422 invalid_value/resId",
                        "422 invalid_value/page",
                        "422 invalid_date/from",
                        "422 invalid_date/to",
                    ),
                ),
                Op(
                    "GET /api/v1/activities/reminders",
                    "My reminders",
                    "The caller's open activities whose reminder was sent: the in-app notifications.",
                    response={"items": [ACTIVITY_EXAMPLE]},
                ),
                Op(
                    "GET /api/v1/activities/<int:activity_id>",
                    "Read an activity",
                    path_params=ACT,
                    response=ACTIVITY_EXAMPLE,
                ),
                Op(
                    "PUT /api/v1/activities/<int:activity_id>",
                    "Update an activity",
                    "Changes the fields sent of an open activity. A new due date, reminder or assignee sends the "
                    "reminder again.",
                    path_params=ACT,
                    body=ACTIVITY,
                    response=ACTIVITY_EXAMPLE,
                    errors=(*ACTIVITY_ERRORS, STATE),
                ),
                Op(
                    "DELETE /api/v1/activities/<int:activity_id>",
                    "Delete an activity",
                    "An open activity only: a done or cancelled one is history.",
                    path_params=ACT,
                    errors=(STATE,),
                ),
                Op(
                    "POST /api/v1/activities/<int:activity_id>/done",
                    "Mark done",
                    "Kept with who and when and the feedback, written on its record's history; the type's next "
                    "activity is planned (`next`), for its default user, else the same assignee, else the caller.",
                    path_params=ACT,
                    params=(IDEMPOTENCY_KEY,),
                    body=obj({"cFeedback": "string"}),
                    response={"activity": {**ACTIVITY_EXAMPLE, "cStatus": "done", "cState": "done"}, "next": None},
                    errors=(STATE, *IDEMPOTENCY_ERRORS),
                ),
                Op(
                    "POST /api/v1/activities/<int:activity_id>/cancel",
                    "Cancel an activity",
                    "Kept, with who and when.",
                    path_params=ACT,
                    params=(IDEMPOTENCY_KEY,),
                    response={**ACTIVITY_EXAMPLE, "cStatus": "cancelled", "cState": "cancelled"},
                    errors=(STATE, *IDEMPOTENCY_ERRORS),
                ),
                *crud(
                    "/api/v1/activity-types",
                    "/api/v1/activity-types/<path:key>",
                    "an activity type",
                    "activity types",
                    description="Call, meeting, to-do...: the default delay of the due date (`iDelayDays` from today "
                    "or the previous deadline) and the activity planned next (`cNextType`).",
                    create_errors=("422 negative/iDelayDays", "422 unknown_ref/cNextType", *MASTER_ERRORS),
                ),
            ],
        ),
    ]
