"""The CRM automation (decisions 0039 §2.4, §2.7, §2.8 and 0041 §2, wave W2 task C): assignment rules, lead scoring
and the public web-to-lead form. Feature `crm.advanced` (Team and above)."""

from __future__ import annotations

from ..model import IDEMPOTENCY_ERRORS, IDEMPOTENCY_KEY, Area, Op, obj

NO = {"no": "The lead / opportunity number (`iNo`)."}
PLAN = "Feature `crm.advanced` of the company's plan (Team and above): 403 `upgrade_required` otherwise (SaaS)."
ASSIGNMENT = {
    "lEnabled": True,
    "cDefaultTeam": "DIRECT",
    "lNotify": True,
    "rules": [
        {"cKind": "territory", "cValue": "QC,NB", "cTeam": "EST", "cUser": ""},
        {"cKind": "source", "cValue": "web", "cTeam": "", "cUser": "julie"},
    ],
}
ASSIGNMENT_ANSWER = {**ASSIGNMENT, "warnings": [{"error": "unknown_ref", "field": "cUser", "detail": "julie"}]}
ASSIGNMENT_BODY = obj(
    {
        "lEnabled": "boolean The rules run on every new unassigned lead.",
        "cDefaultTeam": "string The team of a lead no rule takes and that has no team.",
        "lNotify": "boolean The assignee gets an activity due today with a reminder (default true).",
        "rules": {
            "type": "array",
            "items": obj(
                {
                    "cKind": ("territory", "source"),
                    "cValue": "string Provinces or source codes, comma separated.",
                    "cTeam": "string The team the lead goes to (round robin in it).",
                    "cUser": "string A user who gets the lead (wins over the team's round robin).",
                },
                ("cKind", "cValue"),
            ),
        },
    }
)
SCORING_RULES = [
    {"cKind": "field", "cField": "cEmail", "iPoints": 10},
    {"cKind": "source", "cValue": "web", "iPoints": 20},
    {"cKind": "value", "dMin": "10000", "iPoints": 25},
    {"cKind": "recency", "iDays": 7, "iPoints": 25},
]
SCORING_BODY = obj(
    {
        "rules": {
            "type": "array",
            "items": obj(
                {
                    "cKind": ("source", "territory", "value", "recency", "field"),
                    "cValue": "string source / territory: codes, comma separated.",
                    "dMin": "decimal value: the expected revenue at least.",
                    "iDays": "integer recency: the last activity (else the creation) within these days (1-3650).",
                    "cField": "string field: a lead field that must be filled in (cEmail, cPhone, cPartnerName...).",
                    "iPoints": "integer -100 to 100.",
                },
                ("cKind", "iPoints"),
            ),
        }
    }
)
SCORING_ERRORS = (
    "400 invalid_body/rules",
    "422 out_of_range/rules",
    "422 invalid_choice/cKind",
    "422 required/cValue",
    "422 invalid_choice/cField",
    "422 invalid_value/dMin",
    "422 invalid_value/iPoints",
    "422 out_of_range/iPoints",
    "422 invalid_value/iDays",
    "422 out_of_range/iDays",
)
WEB_FORM = {
    "lEnabled": True,
    "cTeam": "DIRECT",
    "cConsentFR": "",
    "cConsentEN": "",
    "iRatePerHour": 30,
    "cToken": "wf_12_9fK2hQ0wYc4dPz7xLmN1aBvR3sT8uE5o",
    "cEndpoint": "https://erp.example.ca/api/v1/public/crm/web-leads",
    "lCaptcha": False,
    "refused": {"count": 0, "dLast": ""},
    "warnings": [],
    "snippetFR": '<form class="powererp-lead" data-endpoint="https://erp.example.ca/api/v1/public/crm/web-leads" ...',
    "snippetEN": '<form class="powererp-lead" data-endpoint="https://erp.example.ca/api/v1/public/crm/web-leads" ...',
}


def areas() -> list[Area]:
    return [
        Area(
            "CRM automation",
            "Who gets a new lead (rules by territory and source, round robin in a team, manual reassignment), its "
            "score (0-100, `score` on the lead), and the web form a company puts on its site (*CRM > CRM setup*: "
            "Assignment, Scoring, Web form). " + PLAN,
            [
                Op(
                    "GET /api/v1/crm/settings/assignment",
                    "Assignment rules",
                    "The rules in their order; the first that matches a new unassigned lead decides (territory: its "
                    "province; source: its UTM source). No rule matched: its team, else the default team. A team "
                    "shares its leads by round robin among its active, not paused members with an active account "
                    "(alphabetical, fair when leads arrive at the same time), within their capacity of leads per 30 days (0 = no cap), when "
                    "the team has `lAssignEnabled`. `warnings`: the teams and users of the settings that are no longer "
                    "active, `[{error, field, detail}]` with `unknown_ref` and `cDefaultTeam`, `cTeam` or `cUser`; they "
                    "take no lead.",
                    response=ASSIGNMENT_ANSWER,
                ),
                Op(
                    "PUT /api/v1/crm/settings/assignment",
                    "Save the assignment rules",
                    "Checked and kept; they apply to the leads created from now on (and to *Assign now*). A team or a "
                    "user is checked active when it changes: one that is inactive since does not block the save, it is "
                    "in `warnings`.",
                    body=ASSIGNMENT_BODY,
                    request=ASSIGNMENT,
                    response=ASSIGNMENT_ANSWER,
                    errors=(
                        "400 invalid_body/rules",
                        "422 out_of_range/rules",
                        "422 unknown_ref/cDefaultTeam",
                        "422 invalid_choice/cKind",
                        "422 required/cValue",
                        "422 required/cTeam",
                        "422 unknown_ref/cTeam",
                        "422 unknown_ref/cUser",
                    ),
                ),
                Op(
                    "POST /api/v1/crm/assign",
                    "Assign now",
                    "The open, active, unassigned leads of the caller's branches (oldest first; one team or all) go "
                    "through the rules: `assigned` (100 at most, among 500 read), `left` (no member could take them) and `failed` "
                    "(refused by a rule: the others go on). `iNext` is 0 when every lead was read, else the `after` "
                    "of the next call.",
                    params=(IDEMPOTENCY_KEY,),
                    body=obj(
                        {"team": "string A team (empty: every lead).", "after": "integer The `iNext` of the last call."}
                    ),
                    request={"team": ""},
                    response={"assigned": 12, "left": 1, "failed": 0, "iNext": 0},
                    errors=("409 invalid_status/lEnabled", "422 invalid_value/after", *IDEMPOTENCY_ERRORS),
                ),
                Op(
                    "POST /api/v1/crm/leads/<int:no>/assign",
                    "Reassign a lead",
                    "Manual override: the salesperson (and optionally the team) of an open lead. Written on its "
                    "history with who did it; the new assignee gets an activity when the settings say so. A lead "
                    "outside the caller's record scope answers 404.",
                    path_params=NO,
                    params=(IDEMPOTENCY_KEY,),
                    body=obj({"cSalesperson": "string A user name.", "cTeam": "string A team."}, ("cSalesperson",)),
                    request={"cSalesperson": "julie", "cTeam": "EST"},
                    response={"iNo": 1042, "cSalesperson": "julie", "cTeam": "EST", "score": 60},
                    errors=(
                        "422 required/cSalesperson",
                        "422 unknown_ref/cSalesperson",
                        "422 unknown_ref/cTeam",
                        "409 invalid_status/cStatus",
                        *IDEMPOTENCY_ERRORS,
                    ),
                ),
                Op(
                    "GET /api/v1/crm/settings/scoring",
                    "Scoring rules",
                    "Each rule adds its points when it matches; the score is the sum kept between 0 and 100, stored "
                    "on the lead (`score`) and computed again each time the lead is saved. No rule: the scores stay. "
                    "`suggested`: a starting set the screen offers.",
                    response={"rules": SCORING_RULES, "suggested": SCORING_RULES},
                ),
                Op(
                    "PUT /api/v1/crm/settings/scoring",
                    "Save the scoring rules",
                    "At most 50 rules. The leads are scored again when they are saved, or all at once with "
                    "`POST /api/v1/crm/scoring/recompute`.",
                    body=SCORING_BODY,
                    request={"rules": SCORING_RULES},
                    response={"rules": SCORING_RULES, "suggested": SCORING_RULES},
                    errors=SCORING_ERRORS,
                ),
                Op(
                    "POST /api/v1/crm/scoring/recompute",
                    "Score every open lead again",
                    "The recency rule moves with time: this scores every open lead now. `updated`: the leads whose "
                    "score changed; `scored`: the leads read.",
                    response={"updated": 14, "scored": 230},
                ),
                Op(
                    "GET /api/v1/crm/settings/web-form",
                    "Web form",
                    "The public form of the company: on / off, the team of its leads, the consent texts (FR / EN; "
                    "a default text when empty), the rate per hour, its token and address, the HTML snippet to paste "
                    "on the site (FR / EN), and the requests refused in the last 30 days because the plan's "
                    "contacts were full. `warnings`: what is wrong with the settings, `[{error, field, detail}]`: "
                    "`unknown_ref` / `cTeam` (the team was deactivated) or `required` / `cStage` (the team has no "
                    "open stage). The form still takes the requests, without the team.",
                    response=WEB_FORM,
                ),
                Op(
                    "PUT /api/v1/crm/settings/web-form",
                    "Save the web form",
                    "Turning it on the first time makes its token.",
                    body=obj(
                        {
                            "lEnabled": "boolean",
                            "cTeam": "string A team (empty: none; the assignment rules decide).",
                            "cConsentFR": "string The consent text of the French form (1,000 characters at most).",
                            "cConsentEN": "string The consent text of the English form.",
                            "iRatePerHour": "integer Requests a company takes an hour (1-1000, default 30).",
                        }
                    ),
                    request={"lEnabled": True, "cTeam": "DIRECT", "iRatePerHour": 30},
                    response=WEB_FORM,
                    errors=(
                        "422 unknown_ref/cTeam",
                        "422 invalid_value/iRatePerHour",
                        "422 out_of_range/iRatePerHour",
                        "422 out_of_range/cConsentFR",
                        "422 out_of_range/cConsentEN",
                    ),
                ),
                Op(
                    "POST /api/v1/crm/settings/web-form/token",
                    "New web form token",
                    "The old token (and the snippet with it) stops working at once: paste the new snippet.",
                    response=WEB_FORM,
                ),
                Op(
                    "POST /api/v1/public/crm/web-leads",
                    "Web form request (public)",
                    "The form of the company's site: open, no session (the answers carry "
                    "`Access-Control-Allow-Origin: *`). JSON, or a form post (multipart / urlencoded, no preflight). "
                    "Creates one lead (source `web`, the form's team, consent `express` when `consent` is ticked) "
                    "per idempotency key (`idempotencyKey` or the `Idempotency-Key` header; without one, the same "
                    "fields the same day are one request): a retry answers the same and creates nothing. The answer "
                    "never tells whether an e-mail is known. The honeypot `website_url` must stay empty (filled: the "
                    "same success, nothing created). A wrong or old token, a form turned off, or a plan without "
                    "`crm.advanced`: 404. Over the form's rate per hour, 20 posts an hour from one address, or 10 "
                    "times the rate of posts refused by the captcha or the field checks: 429 (a retry with its key "
                    "answers before the captcha). When "
                    "the plan's contacts are full: 200 with `ok` false and a neutral message, nothing created, and "
                    "the company's administrators are e-mailed (once a day).",
                    body=obj(
                        {
                            "token": "string The form's token.",
                            "idempotencyKey": "string",
                            "cContactName": "string",
                            "cPartnerName": "string",
                            "cEmail": "string An e-mail or a phone is required.",
                            "cPhone": "string",
                            "cCity": "string",
                            "cProvince": "string",
                            "cNotes": "string",
                            "consent": "boolean The consent box was ticked.",
                            "lang": ("fr", "en"),
                            "website_url": "string The honeypot: leave empty.",
                            "cf-turnstile-response": "string The Turnstile token, when the platform has a captcha.",
                        },
                        ("token",),
                    ),
                    request={
                        "token": "wf_12_9fK2hQ0wYc4dPz7xLmN1aBvR3sT8uE5o",
                        "idempotencyKey": "5f0c3a52-8f8e-4d51-9a43-3b0c1f2b7e10",
                        "cContactName": "Julie Tremblay",
                        "cPartnerName": "Usinage Tremblay inc.",
                        "cEmail": "julie@example.com",
                        "consent": True,
                        "lang": "fr",
                    },
                    status=201,
                    response={"ok": True, "message": "Merci! Nous vous répondrons bientôt."},
                    errors=(
                        "404 not_found",
                        "422 required/cEmail",
                        "422 invalid_value/cEmail",
                        "422 captcha_failed/captcha",
                        "429 too_many_attempts",
                        "503 captcha_unavailable",
                    ),
                ),
            ],
        )
    ]
