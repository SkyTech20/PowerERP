"""My plan (the account) and the platform operator's plans, accounts, subscriptions and settings (decision 0038)."""

from __future__ import annotations

from ..model import Area, Op, P, obj

INTERVAL = obj({"unit": ("day", "week", "month", "year"), "count": "integer 1 to 365"}, ("unit", "count"))
PRICE = obj(
    {
        "id": "integer The price to keep (absent: a new price).",
        "labelEn": "string",
        "labelFr": "string",
        "interval": INTERVAL,
        "amount": "decimal 0 or more, 2 decimals",
        "currency": ("CAD",),
        "active": "boolean",
        "sort": "integer",
        "stripePriceId": "string",
    },
    ("interval", "amount"),
)
PLAN_BODY = obj(
    {
        "code": "string `[A-Z0-9_-]{1,30}` (upper-cased; not changed by PUT)",
        "nameEn": "string",
        "nameFr": "string",
        "descEn": "string",
        "descFr": "string",
        "public": "boolean Shown in My plan.",
        "active": "boolean",
        "sort": "integer",
        "modules": {"type": "array", "items": {"type": "string"}, "description": "keys of GET /api/platform/modules"},
        "limits": {
            "type": "object",
            "description": "limit -> integer (-1 = unlimited), keys of GET /api/platform/limits",
        },
        "prices": {"type": "array", "items": PRICE},
    },
    ("code", "nameFr"),
)
PRICE_EX = {
    "id": 7,
    "labelEn": "Monthly",
    "labelFr": "Mensuel",
    "interval": {"unit": "month", "count": 1},
    "amount": "49.00",
    "currency": "CAD",
    "active": True,
    "sort": 1,
    "stripePriceId": "",
}
PLAN_EX = {
    "id": 3,
    "code": "CRM",
    "nameEn": "CRM",
    "nameFr": "GRC",
    "descEn": "",
    "descFr": "",
    "public": True,
    "active": True,
    "sort": 20,
    "modules": ["master", "crm"],
    "limits": {"max_users": 5},
    "prices": [
        PRICE_EX,
        {
            **PRICE_EX,
            "id": 8,
            "labelEn": "Yearly, 2 months free",
            "labelFr": "Annuel, 2 mois gratuits",
            "interval": {"unit": "year", "count": 1},
            "amount": "490.00",
            "sort": 2,
        },
    ],
}
SUB_EX = {
    "id": 5,
    "accountId": 12,
    "planId": 3,
    "priceId": 8,
    "planCode": "CRM",
    "planName": "GRC",
    "planNameEn": "CRM",
    "planNameFr": "GRC",
    "status": "active",
    "interval": {"unit": "year", "count": 1},
    "amount": "490.00",
    "currency": "CAD",
    "modules": ["master", "crm"],
    "limits": {"max_users": 5},
    "source": "manual",
    "currentPeriodStart": "2026-12-01T05:00:00Z",
    "currentPeriodEnd": "2027-12-01T05:00:00Z",
    "cancelAtPeriodEnd": False,
    "endedAt": None,
    "readOnlyUntil": None,
    "notes": "",
    "createdBy": "operator",
    "createdAt": "2026-12-01T14:03:00Z",
}
LIMITS_EX = {
    "max_branches": {"limit": 1, "used": 1},
    "max_companies": {"limit": 1, "used": 1},
    "max_users": {"limit": None, "used": 4},
    "max_agent_keys": {"limit": 2, "used": 0},
    "max_storage_mb": {"limit": None, "used": 0},
}
ACCOUNT_EX = {
    "id": 12,
    "name": "Érablière Nord",
    "status": "active",
    "createdAt": "2026-11-20T15:00:00Z",
    "modules": ["master", "crm"],
    "readOnly": {},
    "branches": {"limit": 1, "used": 1},
    "users": 4,
    "subscriptions": 1,
    "tiers": [
        {
            "companyId": 31,
            "company": "Érablière Nord",
            "planCode": "BUSINESS",
            "planNameEn": "Business",
            "planNameFr": "Opérations",
            "kind": "trial",
            "status": "trialing",
            "endsAt": "2027-01-21T15:04:00Z",
        }
    ],
    "platform": False,
    "purgeAfter": None,
}
SETTINGS_EX = {
    "readonlyDays": 365,
    "purgeDays": 365,
    "billingGraceDays": 7,
    "policyNoticeDays": 30,
    "mailDailyCap": 2000,
    "inactivePurgeDays": 365,
    "inactivePurgeNoticeDays": [30, 7],
    "turnstileSiteKey": "",
    "turnstileSecretSet": False,
    "mail": {
        "provider": "ses",
        "region": "ca-central-1",
        "accessKeyId": "AKIAEXAMPLEKEYID",
        "hasSecret": True,
        "host": "",
        "port": None,
        "security": "",
        "username": "",
        "hasPassword": False,
        "fromAddress": "no-reply@example.com",
        "fromName": "PowerERP",
    },
}
PLAN_ERRORS = (
    "422 required/code",
    "422 invalid_value/code",
    "422 required/nameFr",
    "422 required/modules",
    "422 invalid_value/modules",
    "422 unknown_module/modules",
    "422 unknown_limit/limits",
    "422 invalid_value/limits",
    "422 invalid_value/prices",
    "422 unknown_ref/prices",
    "422 invalid_choice/interval.unit",
    "422 invalid_value/interval.count",
    "422 required/amount",
    "422 invalid_value/amount",
    "422 negative/amount",
    "422 invalid_choice/currency",
    "422 invalid_value/sort",
    "422 required/prices",
)
OPERATOR = (
    "Platform operator only: a session of a user with `platform_role = operator` (set by `flask platform-operator`); "
    "other users and every key get 403 `forbidden`."
)


def areas() -> list[Area]:
    return [
        Area(
            "My plan",
            "The plans of the account (decision 0038): what it may use now (modules in write, modules read only after "
            "their plan ended, limits used), its subscriptions, and the plans it can ask for. Open with no plan (the "
            "account area). In single-client mode (`ERP_TENANCY=single`) every module is open and nothing is limited.",
            [
                Op(
                    "GET /api/account/plan",
                    "My plan",
                    "The account's subscriptions (newest first, with the snapshot of what was bought), the modules in "
                    "write (`modules`), those read only with their last day (`readOnly`), the limits (`limit: null` = "
                    "unlimited), the day the account's data will be purged when no plan writes (`purgeAfter`) and the "
                    "public plans with their active prices (`available`). Names and labels in the user's language "
                    "(or `lang`).",
                    params=(P("lang", "Language of the names: `fr` (default) or `en`.", enum=("fr", "en")),),
                    response={
                        "subscriptions": [SUB_EX],
                        "modules": ["master", "crm"],
                        "readOnly": {"prod": {"until": "2027-12-01"}},
                        "limits": LIMITS_EX,
                        "purgeAfter": None,
                        "available": [
                            {
                                "code": "PROD",
                                "name": "Production",
                                "description": "",
                                "modules": ["master", "inv", "prod"],
                                "limits": {},
                                "prices": [
                                    {
                                        "id": 7,
                                        "label": "Mensuel",
                                        "interval": {"unit": "month", "count": 1},
                                        "amount": "99.00",
                                        "currency": "CAD",
                                    }
                                ],
                            }
                        ],
                    },
                ),
                Op(
                    "GET /api/account/capabilities",
                    "Capabilities",
                    "What the company's plan opens now (decision 0040 §7, §14): the subscription, every feature of the "
                    "registry (`write`, `read` = read / export mode, `upgrade` = not in the plan, `unavailable` = not "
                    "released, `forbidden` = the role), the cheapest plan that opens each `upgrade` feature, the limits "
                    "(`limit: null` = unlimited) and the usage of the monthly meters; `screens` gives the same answer per "
                    "menu entry (the 0038 plans of the account included), `screenFeatures` the feature of each entry and `plans` "
                    "the names of the plans. The screens "
                    "never decide: the server checks every call again. Single-client mode: every released feature is "
                    "`write`, no subscription.",
                    params=(P("lang", "Language of the plan names: `fr` (default) or `en`.", enum=("fr", "en")),),
                    response={
                        "company": {"id": 31, "name": "Érablière Nord inc."},
                        "subscription": {
                            "plan": "FREE",
                            "kind": "tier",
                            "status": "active",
                            "interval": None,
                            "periodEnd": None,
                            "trialEndsAt": None,
                            "trialAvailable": True,
                            "readOnlyReason": None,
                            "pendingChange": None,
                            "cancelAtPeriodEnd": False,
                        },
                        "features": {
                            "sales.quotes": "write",
                            "sales.orders": "upgrade",
                            "module.37": "unavailable",
                            "module.13": "upgrade",
                        },
                        "upgrade": {"sales.orders": ["TEAM"], "module.13": ["BUSINESS"]},
                        "limits": {
                            "seats": {"limit": 1, "used": 1},
                            "warehouses": {"limit": 1, "used": 1},
                            "contacts": {"limit": 100, "used": 97},
                            "branches": {"limit": 1, "used": 1},
                        },
                        "usage": {
                            "quotes": {
                                "allowance": 10,
                                "used": 4,
                                "reserved": 0,
                                "remaining": 6,
                                "resetsAt": "2027-01-01T05:00:00Z",
                                "warning": False,
                            },
                            "ai_runs": {
                                "allowance": 3,
                                "used": 1,
                                "reserved": 0,
                                "remaining": 2,
                                "resetsAt": "2027-01-01T05:00:00Z",
                                "warning": False,
                                "packs": [],
                            },
                        },
                        "screens": {"sales.invoices": "write", "pur.po": "upgrade", "admin.companies": "write"},
                        "screenFeatures": {
                            "sales.invoices": "sales.invoices",
                            "pur.po": "module.13",
                            "admin.companies": "module.01",
                        },
                        "plans": {
                            "FREE": "Gratuit",
                            "TEAM": "Équipe",
                            "BUSINESS": "Opérations",
                            "INDUSTRY": "Industrie",
                        },
                    },
                    errors=("403 no_branch",),
                ),
                Op(
                    "POST /api/account/plan/request",
                    "Ask for a plan",
                    "The account administrator asks for a public plan at one of its active prices: the request is "
                    "kept (event `requested`) and the operator activates it (Stripe Checkout later). Answers 202.",
                    body=obj({"planCode": "string", "priceId": "integer"}, ("planCode", "priceId")),
                    status=202,
                    response={"status": "requested"},
                    errors=("404 not_found", "409 already_subscribed/planCode", "422 unknown_ref/priceId"),
                ),
                Op(
                    "GET /api/account/usage",
                    "Usage of the plan",
                    "The meters of the current company's plan (decision 0040 §6): `usage` per meter (`quotes`, "
                    "`invoices`, `ai_runs`; a meter the plan does not meter is left out) with its allowance, used, "
                    "reserved, remaining, reset instant and `warning` (80% or more taken: the in-app flag); `limits` "
                    "(the count limits, e.g. the Free plan's 100 active contacts); the buckets of now (included, then "
                    "the run packs) and the events, newest first, paged. Periods: Free = calendar month in the "
                    "company's time zone; paid = the monthly anniversary of the billing anchor; trial = the trial. "
                    "Open to every user of the company. In single-client mode (`ERP_TENANCY=single`) nothing is "
                    "metered: empty lists.",
                    params=(
                        P("meter", "Only this meter.", enum=("quotes", "invoices", "ai_runs")),
                        P("page", "Page of the events (from 1).", type="integer"),
                        P("size", "Events per page (1 to 500, default 25).", type="integer"),
                    ),
                    response={
                        "usage": {
                            "ai_runs": {
                                "allowance": 600,
                                "used": 80,
                                "reserved": 1,
                                "remaining": 519,
                                "resetsAt": "2027-01-15T05:00:00Z",
                                "warning": False,
                                "packs": [
                                    {"allowance": 100, "used": 0, "reserved": 0, "expiresAt": "2027-01-15T05:00:00Z"}
                                ],
                            }
                        },
                        "limits": {},
                        "buckets": [
                            {
                                "meter": "ai_runs",
                                "source": "paid",
                                "periodStart": "2026-12-15T05:00:00Z",
                                "periodEnd": "2027-01-15T05:00:00Z",
                                "allowance": 500,
                                "used": 80,
                                "reserved": 1,
                            },
                            {
                                "meter": "ai_runs",
                                "source": "pack",
                                "periodStart": "2026-12-20T14:00:00Z",
                                "periodEnd": "2027-01-15T05:00:00Z",
                                "allowance": 100,
                                "used": 0,
                                "reserved": 0,
                            },
                        ],
                        "events": [
                            {
                                "meter": "ai_runs",
                                "requestId": "run-7f3c",
                                "state": "consumed",
                                "refType": "",
                                "refId": "",
                                "at": "2026-12-21T15:04:00Z",
                            }
                        ],
                        "total": 81,
                        "page": 1,
                        "size": 25,
                    },
                    errors=("422 invalid_choice/meter",),
                ),
            ],
        ),
        Area(
            "Platform: plans",
            "The catalogs of modules and limits, and the plans the operator sells with their prices. A price that "
            "changes its amount, interval or currency becomes a new price (the old one is deactivated, kept for the "
            "subscriptions that have it); a price left out of the list is deactivated, never deleted. " + OPERATOR,
            [
                Op(
                    "GET /api/platform/modules",
                    "Module catalog",
                    "The modules a plan can unlock and the modules each one needs.",
                    response=[{"key": "crm", "nameEn": "CRM", "nameFr": "GRC", "requires": ["master"]}],
                ),
                Op(
                    "GET /api/platform/limits",
                    "Limit catalog",
                    "The limits a plan can set, with their default (when no plan of the account sets them); -1 = "
                    "unlimited. Limits of several plans add up.",
                    response=[{"key": "max_branches", "default": 1}],
                ),
                Op(
                    "GET /api/platform/plans",
                    "List plans",
                    "Every plan with its modules, limits and prices (inactive ones too), by sort then code.",
                    response=[PLAN_EX],
                ),
                Op(
                    "POST /api/platform/plans",
                    "Create a plan",
                    "A plan with neither module nor limit gives nothing (422 `required/modules`); an active, public "
                    "plan needs an active price.",
                    body=PLAN_BODY,
                    status=201,
                    request={k: v for k, v in PLAN_EX.items() if k != "id"},
                    response=PLAN_EX,
                    errors=(*PLAN_ERRORS, "409 duplicate/code"),
                ),
                Op("GET /api/platform/plans/<int:plan_id>", "Read a plan", "404 `not_found`.", response=PLAN_EX),
                Op(
                    "PUT /api/platform/plans/<int:plan_id>",
                    "Update a plan",
                    "The fields sent change (`modules`, `limits`, `prices`: the whole list). The subscriptions "
                    "already bought keep their snapshot.",
                    body=PLAN_BODY,
                    response=PLAN_EX,
                    errors=PLAN_ERRORS,
                ),
                Op(
                    "DELETE /api/platform/plans/<int:plan_id>",
                    "Delete a plan",
                    "Only a plan no account ever subscribed to; else 409 `in_use` (set `active: false`). Answers 204.",
                    status=204,
                    errors=("409 in_use",),
                ),
            ],
        ),
        Area(
            "Platform: accounts",
            "The accounts, their subscriptions and requests, and the operator's actions (activation by hand until "
            "Stripe). " + OPERATOR,
            [
                Op(
                    "GET /api/platform/accounts",
                    "List accounts",
                    "The accounts by name, with their modules, branches used and allowed, users and live 0038 "
                    "subscriptions; `tiers`: the SaaS v2 plan of each company (a tier or a trial, `endsAt` for a "
                    "trial); `platform`: the platform's own account (it holds an operator), not a client.",
                    params=(
                        P("q", "The accounts whose name contains this text."),
                        P("status", "Only this status.", enum=("active", "suspended", "closing", "closed")),
                        P("page", "Page number, from 1.", type="integer"),
                        P("size", "Items per page (1 to 100, default 25).", type="integer"),
                    ),
                    response={"total": 1, "page": 1, "size": 25, "items": [ACCOUNT_EX]},
                ),
                Op(
                    "GET /api/platform/accounts/<int:account_id>",
                    "Read an account",
                    "The account, the names of its companies, its limits, subscriptions, events (newest first) and "
                    "the plans it asked for and does not have. Never its business data.",
                    response={
                        **ACCOUNT_EX,
                        "lang": "fr",
                        "billingEmail": "",
                        "isDemo": False,
                        "closedAt": None,
                        "companies": [{"id": 31, "code": "ERABLE", "name": "Érablière Nord inc."}],
                        "limits": LIMITS_EX,
                        "subscriptions": [SUB_EX],
                        "events": [
                            {
                                "id": 9,
                                "subscriptionId": 5,
                                "at": "2026-12-01T14:03:00Z",
                                "event": "activated",
                                "fromStatus": "",
                                "toStatus": "active",
                                "by": "operator",
                                "details": {"priceId": 8},
                            }
                        ],
                        "requests": [],
                    },
                ),
                Op(
                    "POST /api/platform/accounts/<int:account_id>/subscriptions",
                    "Activate a plan",
                    "An active subscription of the account to the plan at this price, with the snapshot of the plan "
                    "now. `periodStart` (default now) and `periodEnd` (default: start + the price's interval) are a "
                    "day (midnight, business time zone) or an ISO instant. The modules of the account's live "
                    "subscriptions plus the plan's must hold their requirements.",
                    body=obj(
                        {
                            "planCode": "string",
                            "priceId": "integer",
                            "periodStart": "string",
                            "periodEnd": "string",
                            "notes": "string",
                        },
                        ("planCode", "priceId"),
                    ),
                    request={"planCode": "CRM", "priceId": 8, "notes": "Paid by cheque"},
                    status=201,
                    response=SUB_EX,
                    errors=(
                        "404 not_found",
                        "409 already_subscribed/planCode",
                        "409 inactive/planCode",
                        "409 module_requires/planCode",
                        "422 unknown_ref/priceId",
                        "422 invalid_date/periodStart",
                        "422 invalid_date/periodEnd",
                    ),
                ),
                Op(
                    "POST /api/platform/accounts/<int:account_id>/<any(suspend, resume):action>",
                    "Suspend or resume an account",
                    "`suspend`: every module of the account becomes read only (writes 403 `account_suspended`), the "
                    "account routes still answer; `resume` gives write access back. Answers the account.",
                    path_enums={"action": ("suspend", "resume")},
                    errors=("409 invalid_status",),
                ),
                Op(
                    "POST /api/platform/accounts/<int:account_id>/cancel-closing",
                    "Cancel the closing of an account",
                    "A `closing` account goes back to the status it had, its data is not purged and its administrators "
                    "are mailed. Answers the account; 409 `invalid_status` (detail = its status) when it is not closing.",
                    errors=("404 not_found", "409 invalid_status"),
                ),
                Op(
                    "POST /api/platform/subscriptions/<int:sub_id>/<any(suspend, resume, renew, cancel):action>",
                    "Act on a subscription",
                    "`suspend` (active, past due: read only from now), `resume` (suspended), `renew` (active, past "
                    "due: `{periodEnd}`, the new period starts at the end of the current one), `cancel` (`{atPeriodEnd: "
                    "true}` keeps it until the end of its period, else now). Optional `reason`. Answers the "
                    "subscription; 409 `invalid_status` (detail = its status) when the action does not apply.",
                    path_enums={"action": ("suspend", "resume", "renew", "cancel")},
                    body=obj({"reason": "string", "periodEnd": "string", "atPeriodEnd": "boolean"}),
                    response=SUB_EX,
                    errors=("409 invalid_status", "422 required/periodEnd", "422 invalid_date/periodEnd"),
                ),
            ],
        ),
        Area(
            "Platform: settings",
            "The settings of the online service: read-only and purge days, billing grace days, notice before a new "
            "legal policy, the Turnstile site key, the platform mail sender (SES or SMTP) and the daily cap of "
            'business mails per company. A secret not sent is kept, `""` clears it, it is never answered. ' + OPERATOR,
            [
                Op("GET /api/platform/settings", "Read the settings", "", response=SETTINGS_EX),
                Op(
                    "PUT /api/platform/settings",
                    "Save the settings",
                    "The settings sent change (the others are kept); an audit event `platform_settings` names the "
                    "fields changed (never a secret). Days 1 to 3650, cap 0 or more. SES needs `region`, "
                    "`accessKeyId` and `secretAccessKey`; SMTP `host`, `port` and `security`; both a `fromAddress`.",
                    body=obj(
                        {
                            "readonlyDays": "integer",
                            "purgeDays": "integer",
                            "billingGraceDays": "integer",
                            "policyNoticeDays": "integer",
                            "mailDailyCap": "integer",
                            "inactivePurgeDays": "integer 30 to 3650: days without any member login before the "
                            "account's data is purged (decision 0040 §8)",
                            "inactivePurgeNoticeDays": {
                                "type": "array",
                                "items": {"type": "integer"},
                                "description": "the notices before that purge, days ahead (at most 5, 1 to 3650)",
                            },
                            "turnstileSiteKey": "string",
                            "mail": obj(
                                {
                                    "provider": ("", "ses", "smtp"),
                                    "region": "string",
                                    "accessKeyId": "string",
                                    "secretAccessKey": "string",
                                    "host": "string",
                                    "port": "integer",
                                    "security": ("starttls", "ssl"),
                                    "username": "string",
                                    "password": "string",
                                    "fromAddress": "string",
                                    "fromName": "string",
                                }
                            ),
                        }
                    ),
                    request={"readonlyDays": 365, "mailDailyCap": 2000},
                    response=SETTINGS_EX,
                    errors=(
                        "422 invalid_value/readonlyDays",
                        "422 invalid_value/mailDailyCap",
                        "422 invalid_value/inactivePurgeDays",
                        "422 invalid_value/inactivePurgeNoticeDays",
                        "422 invalid_value/mail",
                        "422 invalid_choice/mail.provider",
                        "422 required/mail.accessKeyId",
                        "422 invalid_value/mail.region",
                        "422 required/mail.secretAccessKey",
                        "422 required/mail.host",
                        "422 invalid_value/mail.host",
                        "422 invalid_value/mail.port",
                        "422 invalid_choice/mail.security",
                        "422 required/mail.fromAddress",
                        "422 invalid_value/mail.fromAddress",
                        "503 secrets_unavailable/mail.secretAccessKey",
                        "503 secrets_unavailable/mail.password",
                    ),
                ),
                Op(
                    "POST /api/platform/settings/mail-test",
                    "Send a test mail",
                    "Sends a test message through the platform sender.",
                    body=obj({"to": "string"}, ("to",)),
                    response={"ok": True},
                    errors=("422 required/to", "400 mail_failed", "503 mail_not_configured"),
                ),
            ],
        ),
    ]
