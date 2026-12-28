"""Companies, branches and their mail settings (decision 0038): the account administrator's screens."""

from __future__ import annotations

from ..model import IF_MATCH, VERSION_ERRORS, Area, Op, P, obj

COMPANY = {
    "id": 31,
    "code": "NORD",
    "name": "Érablière Nord inc.",
    "legalName": "Érablière Nord inc.",
    "bn": "123456789",
    "gstNumber": "123456789RT0001",
    "qstNumber": "1234567890TQ0001",
    "neq": "1234567890",
    "province": "QC",
    "currency": "CAD",
    "timezone": None,
    "active": True,
    "iVersion": 3,
}
BRANCH = {
    "id": 45,
    "companyId": 31,
    "code": "QC",
    "name": "Québec",
    "address1": "12 rue Saint-Jean",
    "address2": "",
    "city": "Québec",
    "province": "QC",
    "postalCode": "G1R 1N8",
    "country": "CA",
    "phone": "",
    "email": "",
    "docPrefix": "QC",
    "timezone": None,
    "isMain": False,
    "active": True,
    "iVersion": 3,
}
MAIL = {
    "useOwn": True,
    "smtpHost": "smtp.example.com",
    "smtpPort": 587,
    "smtpSecurity": "starttls",
    "smtpUsername": "factures@example.com",
    "fromAddress": "factures@example.com",
    "fromName": "Érablière Nord",
    "imapHost": "",
    "imapPort": None,
    "imapSecurity": "ssl",
    "imapUsername": "",
    "hasSmtpPassword": True,
    "hasImapPassword": False,
    "iVersion": 3,
}
NOT_TYPED = ("id", "iVersion")
VERSION = "integer: the version read (or `If-Match`); a change only"
VERSIONED = (
    " Send the `iVersion` read (or `If-Match`): 409 `stale_version` when another change came first; without it the "
    "save is accepted as is (decision 0051)."
)

COMPANY_BODY = obj(
    {
        "code": "string, 1 to 20 characters: a letter or digit, then letters, digits, `_`, `.` or `-` (unique in "
        "the account, ignoring case)",
        "name": "string, up to 200 characters",
        "legalName": "string, up to 200 characters",
        "bn": "string: 9 digits (spaces and dashes ignored)",
        "gstNumber": "string: BN + RT + 4 digits",
        "qstNumber": "string: 10 digits + TQ + 4 digits",
        "neq": "string: 10 digits",
        "province": "string: QC, ON, NB, NS, PE, NL, MB, SK, AB, BC, YT, NT, NU (default QC)",
        "currency": "string: CAD",
        "timezone": "string: a time zone of Canada (America/Toronto...); null or empty = ERP_TIMEZONE",
        "active": "boolean",
        "iVersion": VERSION,
    },
    ("code", "name"),
)
COMPANY_ERRORS = (
    "422 required/code",
    "422 invalid_value/code",
    "422 required/name",
    "422 invalid_value/name",
    "422 invalid_value/legalName",
    "422 invalid_value/bn",
    "422 invalid_value/gstNumber",
    "422 invalid_value/qstNumber",
    "422 invalid_value/neq",
    "422 invalid_choice/province",
    "422 invalid_choice/currency",
    "422 invalid_choice/timezone",
    "409 duplicate/code",
    "409 limit_reached/max_companies",
    "409 limit_reached/seats",
)
BRANCH_BODY = obj(
    {
        "companyId": "integer: a company of the account (default: the company of the request); never changes",
        "code": "string, 1 to 20 characters (unique in the company, ignoring case)",
        "name": "string, up to 200 characters",
        "address1": "string",
        "address2": "string",
        "city": "string",
        "province": "string: a province or territory of Canada, or empty",
        "postalCode": "string",
        "country": "string: CA",
        "phone": "string",
        "email": "string: an e-mail address, or empty",
        "docPrefix": "string: `[A-Z0-9]{0,6}`, put in front of the document numbers given in the branch (`QC-` + "
        "number); the series stays the company's",
        "timezone": "string: a time zone of Canada; null or empty = the company's",
        "isMain": "boolean: the company's main branch (one per company; making another one main moves the flag)",
        "active": "boolean",
        "iVersion": VERSION,
    },
    ("code", "name"),
)
BRANCH_ERRORS = (
    "422 required/code",
    "422 invalid_value/code",
    "422 required/name",
    "422 invalid_value/name",
    "422 invalid_value/email",
    "422 invalid_choice/province",
    "422 invalid_choice/country",
    "422 invalid_value/docPrefix",
    "422 invalid_choice/timezone",
    "409 duplicate/code",
    "409 main_branch/active",
    "409 limit_reached/max_branches",
)
MAIL_BODY = obj(
    {
        "useOwn": "boolean: send the company's mails with its own server (else the platform sender)",
        "smtpHost": "string (required when useOwn)",
        "smtpPort": "integer 1 to 65535, or null (587 with starttls, 465 with ssl)",
        "smtpSecurity": "string: starttls or ssl",
        "smtpUsername": "string",
        "smtpPassword": 'string: not sent = kept, "" = cleared; kept encrypted, never returned',
        "fromAddress": "string: an e-mail address",
        "fromName": "string",
        "imapHost": "string (kept for later: CRM mail capture)",
        "imapPort": "integer 1 to 65535, or null",
        "imapSecurity": "string: starttls or ssl",
        "imapUsername": "string",
        "imapPassword": 'string: not sent = kept, "" = cleared',
        "iVersion": VERSION,
    }
)


def areas() -> list[Area]:
    return [
        Area(
            "Companies and branches",
            "The companies of the account (legal entities: BN, GST / QST numbers, NEQ) and their branches "
            "(établissements), decision 0038. A company or branch of another account answers 404. Creating or "
            "reactivating one is refused over the limits of the account's plans (409 `limit_reached`, SaaS mode "
            "only); what already exists stays usable.",
            [
                Op(
                    "GET /api/companies",
                    "List companies",
                    "Every company of the account, active or not, by code.",
                    response=[COMPANY],
                ),
                Op(
                    "POST /api/companies",
                    "Create a company",
                    "A new company of the account, with its main branch (of the company's code) (not counted against "
                    "`max_branches`). Its master data starts empty: it is never shared with the other companies. "
                    "Online service: an active company starts on the Free plan, and the users of the account who work "
                    "in every company take a seat there at once: over its `limit.seats`, 409 `limit_reached`/`seats` "
                    "(detail `{limit, used}`; nothing is created).",
                    status=201,
                    body=COMPANY_BODY,
                    request={k: v for k, v in COMPANY.items() if k not in NOT_TYPED},
                    response=COMPANY,
                    errors=COMPANY_ERRORS,
                ),
                Op("GET /api/companies/<int:company_id>", "Read a company", response=COMPANY),
                Op(
                    "PUT /api/companies/<int:company_id>",
                    "Change a company",
                    "A field not sent keeps its value. Reactivating counts as creating (`max_companies`, and the seats "
                    "of the users of every company: 409 `limit_reached`/`seats`). The last "
                    "active company of the account cannot be deactivated (409 `in_use`/`active`, detail "
                    "`last_company`)." + VERSIONED,
                    params=(IF_MATCH,),
                    body=COMPANY_BODY,
                    request={k: v for k, v in COMPANY.items() if k != "id"},
                    response=COMPANY,
                    errors=(*COMPANY_ERRORS, "409 in_use/active", *VERSION_ERRORS),
                ),
                Op(
                    "GET /api/branches",
                    "List branches",
                    "The branches of the account's companies, by company and code.",
                    params=(
                        P("companyId", "Only the branches of this company.", type="integer"),
                        P("active", "Only the active (`true`) or inactive (`false`) branches.", type="boolean"),
                        P("q", "The branches whose code, name, city, address or prefix contains this text."),
                        P("sort", "A field of the branch."),
                        P("dir", "Sort direction.", enum=("asc", "desc")),
                        P("page", "Page number, from 1.", type="integer"),
                        P("size", "Items per page (1 to 500, default 25).", type="integer"),
                    ),
                    response={"total": 1, "page": 1, "size": 25, "items": [BRANCH]},
                ),
                Op(
                    "POST /api/branches",
                    "Create a branch",
                    "A new branch of a company of the account. Over `max_branches`: 409 "
                    '`{"error": "limit_reached", "field": "max_branches", "detail": {"limit": 1, "used": 1}}`.',
                    status=201,
                    body=BRANCH_BODY,
                    request={k: v for k, v in BRANCH.items() if k not in NOT_TYPED},
                    response=BRANCH,
                    errors=(*BRANCH_ERRORS, "422 unknown_ref/companyId", "422 invalid_value/companyId"),
                ),
                Op("GET /api/branches/<int:branch_id>", "Read a branch", response=BRANCH),
                Op(
                    "PUT /api/branches/<int:branch_id>",
                    "Change a branch",
                    "A field not sent keeps its value. The main branch stays active and main (make another branch "
                    "main instead: 409 `main_branch`); reactivating counts as creating (`max_branches`)." + VERSIONED,
                    params=(IF_MATCH,),
                    body=BRANCH_BODY,
                    request={k: v for k, v in BRANCH.items() if k != "id"},
                    response=BRANCH,
                    errors=(*BRANCH_ERRORS, "409 main_branch/isMain", "422 invalid_value/companyId", *VERSION_ERRORS),
                ),
                Op(
                    "DELETE /api/branches/<int:branch_id>",
                    "Delete a branch",
                    "Only a branch nothing names: a document, a warehouse, a stock movement or an Agent Key keeps it "
                    "(409 `in_use`: deactivate it instead). The main branch cannot be deleted.",
                    status=204,
                    errors=("409 in_use", "409 main_branch"),
                ),
                Op(
                    "GET /api/companies/<int:company_id>/mail",
                    "Read the mail settings",
                    "The company's own mail server (SMTP to send, IMAP kept for later). Passwords are never "
                    "returned: `hasSmtpPassword`, `hasImapPassword`.",
                    response=MAIL,
                ),
                Op(
                    "PUT /api/companies/<int:company_id>/mail",
                    "Change the mail settings",
                    'A field not sent keeps its value; a password not sent is kept, `""` clears it. Passwords are '
                    "kept encrypted with `ERP_SECRETS_KEY` (503 `secrets_unavailable` without it, `field`: the password). "
                    "The SMTP server must have a public address and a mail port, 25, 465, 587 or 2525 (422 "
                    "`mail_server_refused`; decision 0051)." + VERSIONED + " Settings never saved are version 0.",
                    params=(IF_MATCH,),
                    body=MAIL_BODY,
                    request={**{k: v for k, v in MAIL.items() if not k.startswith("has")}, "smtpPassword": "secret"},
                    response=MAIL,
                    errors=(
                        "422 required/smtpHost",
                        "422 invalid_value/smtpPort",
                        "422 invalid_value/imapPort",
                        "422 invalid_choice/smtpSecurity",
                        "422 invalid_choice/imapSecurity",
                        "422 invalid_value/fromAddress",
                        "422 invalid_value/smtpHost",
                        "422 mail_server_refused/smtpHost",
                        "422 mail_server_refused/smtpPort",
                        "503 secrets_unavailable/smtpPassword",
                        "503 secrets_unavailable/imapPassword",
                        *VERSION_ERRORS,
                    ),
                ),
                Op(
                    "POST /api/companies/<int:company_id>/mail/test",
                    "Send a test e-mail",
                    "Sends a test message with the company's own server. 400 `mail_failed` when it "
                    "fails (its answer is in the server's log only); 503 `mail_not_configured` when the company has no server of "
                    "its own.",
                    body=obj({"to": "string: an e-mail address"}, ("to",)),
                    request={"to": "marie@example.com"},
                    response={"ok": True},
                    errors=(
                        "422 required/to",
                        "422 invalid_value/to",
                        "422 mail_server_refused/smtpHost",
                        "422 mail_server_refused/smtpPort",
                        "400 mail_failed",
                        "503 mail_not_configured",
                    ),
                ),
            ],
        )
    ]
