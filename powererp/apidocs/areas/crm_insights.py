"""The CRM around a lead and a customer (timelines, related panels), the owner report and the saved views of the list
screens (decisions 0039 T6, 0041 §2.3 and §2.5; wave W2 task B). Every route is under /api/v1."""

from __future__ import annotations

from ..model import Area, Op, P, obj

NO = {"no": "The lead / opportunity number (`iNo`)."}
CODE = {"code": "The customer code."}
PAGING = (
    P("before", "The `next` of the previous page."),
    P("limit", "Items per page (50 by default, 200 at most).", type="integer"),
)
PAGING_ERRORS = ("422 invalid_value/before", "422 invalid_value/limit")
TIMELINE_EXAMPLE = {
    "items": [
        {
            "type": "document",
            "id": 311,
            "cDocType": "invoice",
            "iNo": 311,
            "cInvoiceNo": "F-2027-0042",
            "cStatus": "posted",
            "dDate": "2027-01-12",
            "dTotal": "51738.75",
            "cCurrency": "CAD",
            "dCreated": "2027-01-12T10:15:00-05:00",
            "dPosted": "2027-01-12T10:20:00-05:00",
        },
        {
            "type": "audit",
            "id": 9021,
            "cScreen": "crm.pipeline",
            "cEvent": "close",
            "cOp": "win",
            "cRecord": "1042",
            "cAuthor": "mbenali",
            "dCreated": "2027-01-10T16:02:00-05:00",
        },
        {
            "type": "message",
            "id": 812,
            "cKind": "tracking",
            "cSubject": "",
            "cBody": "",
            "cAuthor": "mbenali",
            "dCreated": "2027-01-10T16:02:00-05:00",
            "changes": [{"cField": "cStage", "cLabelKey": "crm.lead.cStage", "cOld": "PROPOSAL", "cNew": "WON"}],
            "record": {"iNo": 1042, "cName": "ERP for 3 plants", "cType": "opportunity"},
        },
    ],
    "next": "2027-01-10T21:02:00+00:00|0|812",
}
SUMMARY_EXAMPLE = {
    "customer": {
        "cCode": "C0012",
        "cName": "Usinage Tremblay inc.",
        "cStatus": "active",
        "cEmail": "ap@tremblay.example.com",
        "cPhone": "418-555-0142",
        "cCity": "Québec",
        "cCurrency": "CAD",
        "cSalesperson": "mbenali",
        "lCreditHold": False,
    },
    "contacts": [
        {
            "cUid": "6f1d2c3b-0e8a-4f1d-9d6f-5f0c7a522b1e",
            "cName": "Julie Tremblay",
            "cTitle": "Mme",
            "cEmail": "julie@tremblay.example.com",
            "cPhone": "418-555-0143",
            "cMobile": "",
            "lPrimary": True,
            "lBilling": False,
        }
    ],
    "opportunities": {
        "count": 1,
        "byCurrency": [{"cCurrency": "CAD", "count": 1, "dRevenue": "12000.00", "dWeighted": "4800.00"}],
        "items": [
            {
                "iNo": 1050,
                "cName": "Second plant",
                "cStage": "PROPOSAL",
                "cSalesperson": "mbenali",
                "dExpectedRevenue": "12000.00",
                "cCurrency": "CAD",
                "dProbability": "40",
            }
        ],
    },
    "activities": {"open": 2, "overdue": 1},
    "invoices": {
        "count": 1,
        "byCurrency": [{"cCurrency": "CAD", "posted": 1, "drafts": 0, "dInvoiced": "51738.75"}],
        "items": [
            {
                "iNo": 311,
                "cDocType": "invoice",
                "cInvoiceNo": "F-2027-0042",
                "cStatus": "posted",
                "dDate": "2027-01-12",
                "dTotal": "51738.75",
                "cCurrency": "CAD",
            }
        ],
    },
}
VIEW = obj(
    {
        "screen": "string The screen (menu key), e.g. `crm.pipeline`.",
        "name": "string Unique per owner and screen, ignoring case (80 characters at most).",
        "filters": {"type": "object", "description": "Filter -> value; only the filters the screen accepts."},
        "sort": "string A sort key of the screen (`-` in front: descending).",
        "columns": {"type": "array", "items": {"type": "string"}, "description": "The columns shown, in order."},
        "isDefault": "boolean The view the screen opens with (one per owner and screen).",
        "shared": "boolean Shared with the company (or `team`): needs `<screen>:edit_shared_views`.",
        "team": "string A sales team: the shared view is shown to its members only (empty: the whole company).",
    },
    ("screen", "name"),
)
VIEW_EXAMPLE = {
    "id": 7,
    "screen": "crm.pipeline",
    "name": "My big deals",
    "filters": {"mode": "list", "type": "opportunity", "status": "open", "salesperson": "mbenali"},
    "sort": "-dExpectedRevenue",
    "columns": ["iNo", "cName", "cStage", "dExpectedRevenue", "dExpectedClose"],
    "isDefault": True,
    "shared": False,
    "team": "",
    "mine": True,
    "createdBy": "mbenali",
}
VIEW_ERRORS = (
    "422 required/name",
    "422 invalid_value/name",
    "422 invalid_choice/screen",
    "422 invalid_filter",
    "422 invalid_filter/sort",
    "422 invalid_filter/columns",
    "422 unknown_ref/team",
    "403 forbidden/screen",
    "403 forbidden/shared",
    "409 duplicate/name",
)


def areas() -> list[Area]:
    return [
        Area(
            "CRM timelines and reports",
            "The history of a lead or a customer in one list, the related panel of the lead form, the owner report "
            "(*CRM*; the report is feature `crm.advanced`). Each source is shown only when the caller may see its "
            "screen; the leads are limited to the caller's record scope (own / team / all): a lead or a customer "
            "outside it answers 404.",
            [
                Op(
                    "GET /api/v1/crm/leads/<int:no>/history",
                    "Timeline of a lead",
                    "Its notes, e-mails and field changes (stage, owner, revenue...), its activities (open, done, "
                    "cancelled) and the changes of the audit log (created, edited, moved, won, lost...), newest "
                    "first. `type`: `message`, `activity` or `audit`. `next`: give it as `before` for the next page.",
                    path_params=NO,
                    params=PAGING,
                    response={"items": TIMELINE_EXAMPLE["items"][1:], "next": ""},
                    errors=PAGING_ERRORS,
                ),
                Op(
                    "GET /api/v1/crm/leads/<int:no>/related",
                    "Related panel of a lead",
                    "Its customer and the customer's contacts (primary first), the other open opportunities of the "
                    "customer (of the same e-mail for a prospect) with their value per currency, the open and "
                    "overdue activities, and the customer's invoices (with `sales.invoices:view` only).",
                    path_params=NO,
                    response={"iNo": 1042, **SUMMARY_EXAMPLE},
                ),
                Op(
                    "GET /api/v1/customers/<code>/timeline",
                    "Timeline of a customer",
                    "The messages and activities of its leads, the audit of the customer (with `sales.customers:view`) "
                    "and of its leads, and its sales documents (invoices, credit notes; with `sales.invoices:view`), "
                    "newest first. `type`: `message`, `activity`, `audit` or `document`.",
                    path_params=CODE,
                    params=PAGING,
                    response=TIMELINE_EXAMPLE,
                    errors=PAGING_ERRORS,
                ),
                Op(
                    "GET /api/v1/customers/<code>/summary",
                    "Related panel of a customer",
                    "As the related panel of a lead, for the customer: contacts, open opportunities, activities, "
                    "invoices. Amounts per currency, never added across currencies.",
                    path_params=CODE,
                    response=SUMMARY_EXAMPLE,
                ),
                Op(
                    "GET /api/v1/crm/reports/owners",
                    "Pipeline by owner",
                    "Per owner (salesperson) and currency: the open pipeline (open opportunities: count, expected and "
                    "weighted value), the won and the lost leads closed in the period (count, value; each lead once), "
                    "and the overdue CRM activities per assignee. The leads of the caller's record scope only. "
                    "`totals`: per currency.",
                    params=(
                        P("from", "First day of the period (closing date of won / lost).", type="date"),
                        P("to", "Last day of the period.", type="date"),
                        P("team", "A sales team."),
                        P("salesperson", "A user name."),
                    ),
                    response={
                        "from": "2027-01-01",
                        "to": "2027-03-31",
                        "team": "",
                        "salesperson": "",
                        "scope": "all",
                        "owners": [
                            {
                                "cSalesperson": "mbenali",
                                "overdue": 1,
                                "byCurrency": [
                                    {
                                        "cCurrency": "CAD",
                                        "openCount": 3,
                                        "dOpen": "82000.00",
                                        "dWeighted": "31400.00",
                                        "wonCount": 1,
                                        "dWon": "45000.00",
                                        "lostCount": 1,
                                        "dLost": "8000.00",
                                    }
                                ],
                            }
                        ],
                        "totals": [
                            {
                                "cCurrency": "CAD",
                                "openCount": 3,
                                "dOpen": "82000.00",
                                "dWeighted": "31400.00",
                                "wonCount": 1,
                                "dWon": "45000.00",
                                "lostCount": 1,
                                "dLost": "8000.00",
                            }
                        ],
                        "overdue": 1,
                    },
                    errors=("422 invalid_date/from", "422 invalid_date/to", "422 invalid_range/to"),
                ),
            ],
        ),
        Area(
            "Saved views",
            "Named filters, sort and columns of a list screen (decision 0041 §2.3): private to their owner, or shared "
            "with the company or one sales team by a user who may edit the shared views. Needs the view permission "
            "of the screen; a key (API key, Agent Key) has no person and gets 403.",
            [
                Op(
                    "GET /api/v1/saved-views",
                    "Saved views of a screen",
                    "The caller's own views, then those of its teams, then the company's.",
                    params=(P("screen", "The screen, e.g. `crm.pipeline`.", required=True),),
                    response={"items": [VIEW_EXAMPLE]},
                    errors=("422 invalid_choice/screen", "403 forbidden/screen"),
                ),
                Op(
                    "POST /api/v1/saved-views",
                    "Save a view",
                    "A new view of the screen; `isDefault` makes it the one the screen opens with (the previous "
                    "default of the same owner is unset).",
                    body=VIEW,
                    status=201,
                    request={k: v for k, v in VIEW_EXAMPLE.items() if k not in ("id", "mine", "createdBy")},
                    response=VIEW_EXAMPLE,
                    errors=VIEW_ERRORS,
                ),
                Op(
                    "PUT /api/v1/saved-views/<int:view_id>",
                    "Change a view",
                    "The fields sent (the others are kept). A shared view: with `edit_shared_views` only.",
                    path_params={"view_id": "The view id."},
                    body=VIEW,
                    response=VIEW_EXAMPLE,
                    errors=VIEW_ERRORS,
                ),
                Op(
                    "DELETE /api/v1/saved-views/<int:view_id>",
                    "Delete a view",
                    "One of the caller's, or a shared one (with `edit_shared_views`).",
                    path_params={"view_id": "The view id."},
                    response={"ok": True},
                    errors=("403 forbidden/shared",),
                ),
            ],
        ),
    ]
