"""Authentication, users and roles, Agent Keys, the API documentation, the audit log, personal data, backups, the
company profile, the system routes, the help and the indicators."""

from __future__ import annotations

from powererp.core import permissions

from ..model import Area, Op, P, load_examples, obj
from .crm import ACTIVITY_EXAMPLE, FUNNEL_STAGE

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PRIVACY_KINDS = ("user", "former", "contact", "shipto", "warehouse", "lead")
# the value lists of GET /api/lookups/<kind>: every list a screen reads (LOOKUP_SCREENS), and "roles" (the Role field
# of the users, administrators only); tests/test_apidocs.py checks them against the lists the server registers
LOOKUP_KINDS = tuple(sorted({*permissions.LOOKUP_SCREENS, "roles"}))
LANG = P("lang", "Language of the texts: `en` (default) or `fr`.", enum=("en", "fr"))
FROM_TO = (
    P("from", "First day, YYYY-MM-DD.", type="date"),
    P("to", "Last day, YYYY-MM-DD.", type="date"),
)


def areas() -> list[Area]:
    auth, users, keys, admin = (load_examples(n) for n in ("auth", "users", "agent_keys", "admin"))
    return [
        Area(
            "Authentication",
            "Sign in and out with a user name and password (the session cookie of the screens), the signed-in user, "
            "the language and the password of one's own account. Scripts and agents use a key instead (see "
            "*Authentication* above).",
            [
                Op(
                    "GET /api/health",
                    "Health check",
                    'Answers `{"ok": true}` while the server runs. Open: no authentication. For load balancers and '
                    "monitoring.",
                ),
                Op(
                    "POST /api/auth/login",
                    "Sign in",
                    "Checks the login name and password and opens a session: the answer sets the `powererp_session` "
                    "cookie (HttpOnly, 12 hours). `username` is the verified e-mail, or, in a single-client "
                    "deployment, the user name. Answers the user as `GET /api/auth/me`.\n\n"
                    "Five wrong passwords lock the account for 15 minutes (423 `locked`; `ERP_LOCKOUT_ATTEMPTS`, "
                    "`ERP_LOCKOUT_MINUTES`); too many failed sign-ins from one IP address within "
                    "`ERP_LOGIN_IP_MINUTES` answer 429 `too_many_attempts` (no `Retry-After` header: wait the "
                    "minutes) without checking the password.\n\nIn the example the `permissions` list of the "
                    "administrator is cut short: an administrator gets every permission.",
                    body=obj({"username": "string", "password": "string"}, ("username", "password")),
                    errors=("401 bad_login", "403 seat_suspended", "423 locked", "429 too_many_attempts"),
                ),
                Op(
                    "POST /api/auth/logout",
                    "Sign out",
                    "Ends every session of the user (this browser and the others) and clears the cookie. Open: "
                    'answers `{"ok": true}` even without a session.',
                ),
                Op(
                    "GET /api/auth/me",
                    "Signed-in user",
                    "The user of the session cookie, with the permissions of their role (`screen:action`) and "
                    "`isAdmin`; its `account`, the `company` and `branch` of the request (null when the user has no "
                    "branch left), the `companies` (with their active `branches`) it may switch to (never one "
                    "outside its list), `allCompanies`, `platform` (the platform operator) and `tenancy` (`single`, "
                    "`saas`). 401 `unauthorized` without a session. Keys have no person: they get 401 here. In the "
                    "example the administrator's `permissions` list is cut short (an administrator gets them all).",
                    errors=("403 context_forbidden",),
                ),
                Op(
                    "POST /api/auth/lang",
                    "Set my language",
                    "Remembers the language the signed-in user picked (`en` or `fr`).",
                    body=obj({"lang": ("en", "fr")}, ("lang",)),
                    errors=("422 invalid_choice/lang",),
                ),
                Op(
                    "POST /api/auth/password",
                    "Change my password",
                    "The signed-in user changes their own password. `current` is checked (five wrong ones lock the "
                    "account). The new password needs 10 characters or more, with letters and digits. The other "
                    "sessions of the user end; this one goes on.",
                    body=obj({"current": "string", "password": "string"}, ("current", "password")),
                    errors=(
                        "422 bad_password/current",
                        "422 password_short/password",
                        "422 password_weak/password",
                        "423 locked/current",
                        "429 too_many_attempts/current",
                    ),
                ),
            ],
            examples=auth,
        ),
        Area(
            "Users and roles",
            "The users of the ERP and the roles that give them their permissions (*Administration > Users*, "
            "*Administration > Roles*). Administrators only.",
            [
                Op(
                    "GET /api/users",
                    "List users",
                    "The users (never their password hash), sorted by user name.",
                    paged="list",
                    search=("username", "name", "email"),
                ),
                Op(
                    "POST /api/users",
                    "Create a user",
                    "Creates a user with a role and a first password (10 characters or more, letters and digits). "
                    "An Agent Key cannot send a password (403 `agent_no_password`): a user it creates has no "
                    "password until an administrator sets one on the screen (decision 0034), and it is never an "
                    "administrator (403 `agent_admin_protected`, decision 0051). The names `system`, "
                    "`api`, `agent` and `agent:<name>` are reserved.\n\n"
                    "Where it works (decision 0038): `allCompanies` (default, and always for the administrator "
                    "role) or the `companies` of a sub-user, `[{companyId, branchIds}]` (`branchIds: []` = every "
                    "branch of that company). In the online service (`ERP_TENANCY=saas`) the user is **invited**: no "
                    "`password` (422 `invalid_value/password`), an `email` is required and receives the link to "
                    "choose a password (7 days). Every active user counts in the plan's `max_users`.",
                    status=201,
                    body=obj(
                        {
                            "username": "string",
                            "name": "string",
                            "email": "string",
                            "role": "string The code of an active role.",
                            "password": "string",
                            "active": "boolean",
                            "lang": ("en", "fr"),
                            "allCompanies": "boolean",
                            "companies": {
                                "type": "array",
                                "items": {
                                    "type": "object",
                                    "properties": {
                                        "companyId": {"type": "integer"},
                                        "branchIds": {"type": "array", "items": {"type": "integer"}},
                                    },
                                },
                            },
                        },
                        ("username", "name", "role"),
                    ),
                    errors=(
                        "422 required/username",
                        "422 required/name",
                        "422 required/password",
                        "422 required/email",
                        "422 required/companies",
                        "422 invalid_value/username",
                        "422 invalid_value/password",
                        "422 invalid_value/email",
                        "400 invalid_body/role",
                        "400 invalid_body/companies",
                        "422 unknown_ref/companies",
                        "422 password_short/password",
                        "422 password_weak/password",
                        "403 agent_no_password/password",
                        "403 agent_admin_protected/role",
                        "409 duplicate/username",
                        "409 duplicate/email",
                        "409 limit_reached/max_users",
                        "503 mail_not_configured",
                    ),
                ),
                Op("GET /api/users/<int:user_id>", "Read a user", "One user, without the password hash."),
                Op(
                    "PUT /api/users/<int:user_id>",
                    "Update a user",
                    "Changes the fields sent (the user name cannot change). Sending `password` sets a new password "
                    "and ends the user's sessions; an Agent Key cannot send one, nor "
                    "make an administrator or change the e-mail, role or active state of one (403 "
                    "`agent_admin_protected`). The last active administrator cannot "
                    "lose the administrator role. `allCompanies` / `companies` as on creation (left out: kept); a new "
                    "`email` must be verified again; reactivating a user counts in `max_users`. Online service: the "
                    "owner of the account cannot be switched off (409 `owner_protected`/`active`) nor lose the "
                    "administrator role (409 `owner_protected`/`role`): it hands the account over first; only the owner "
                    "changes the owner's e-mail or password (409 `owner_protected`/`email`, `owner_protected`/`password`).",
                    body=obj(
                        {
                            "name": "string",
                            "email": "string",
                            "role": "string",
                            "password": "string",
                            "active": "boolean",
                            "lang": ("en", "fr"),
                        }
                    ),
                    errors=(
                        "422 required/name",
                        "422 required/companies",
                        "422 invalid_value/email",
                        "400 invalid_body/role",
                        "400 invalid_body/companies",
                        "422 unknown_ref/companies",
                        "422 password_short/password",
                        "422 password_weak/password",
                        "403 agent_no_password/password",
                        "403 agent_admin_protected/role",
                        "403 agent_admin_protected/email",
                        "403 agent_admin_protected/active",
                        "409 last_admin/role",
                        "409 owner_protected/role",
                        "409 owner_protected/active",
                        "409 owner_protected/email",
                        "409 owner_protected/password",
                        "409 limit_reached/max_users",
                    ),
                ),
                Op(
                    "DELETE /api/users/<int:user_id>",
                    "Delete a user",
                    "Deletes the user. Refused for oneself and for the last active administrator. A user who "
                    "accepted the terms or the privacy policy is kept as evidence, marked deleted (it can no longer "
                    "sign in; its user name and e-mail can be used again). Online service: the owner of the account "
                    "is never deleted (409 `owner_protected`): the owner hands the account over first "
                    "(`POST /api/account/owner`).",
                    errors=("403 agent_admin_protected", "409 self_delete", "409 last_admin", "409 owner_protected"),
                ),
                Op(
                    "POST /api/users/<int:user_id>/unlock",
                    "Unlock a user",
                    "Unlocks an account locked by wrong passwords and resets its failure count. Answers the user.",
                    errors=("403 agent_admin_protected",),
                ),
                Op(
                    "GET /api/permissions",
                    "Permission catalogue",
                    "The screens and actions a role can be given (`cScreen`, `cModule`, `actions`).",
                ),
                Op(
                    "GET /api/roles",
                    "List roles",
                    "Every role with its permissions (`screen:action`), its number of screens and users. All of them, "
                    "unless `page` or `size` is sent.",
                    paged="asked",
                ),
                Op(
                    "POST /api/roles",
                    "Create a role",
                    "Creates a role. `cCopyFrom` copies the permissions of another role; `permissions` sets them "
                    "(`screen:action` items of the catalogue); `cPreset` starts from a preset (see *Role presets*: "
                    "its descriptions, record scope and permissions, unless sent). `cRecordScope` (decision 0039 §5): "
                    "the sales / CRM records its users see, `own` (default: theirs and the unassigned ones), `team` "
                    "or `all`. The administrator role is built in (always `all`).",
                    status=201,
                    body=obj(
                        {
                            "cCode": "string Upper case letters, digits, - and _.",
                            "cDescFR": "string",
                            "cDescEN": "string",
                            "lActive": "boolean",
                            "cRecordScope": ("own", "team", "all"),
                            "cPreset": ("rep", "manager", "finance", "marketing", "owner"),
                            "cCopyFrom": "string A role to copy the permissions from.",
                            "permissions": {"type": "array", "items": {"type": "string"}},
                        },
                        ("cCode", "cDescFR"),
                    ),
                    request={
                        "cCode": "SUPERVISOR",
                        "cDescFR": "Superviseur de production",
                        "cDescEN": "Production supervisor",
                        "lActive": True,
                        "permissions": ["prod.orders:view", "prod.orders:release", "quality.lots:view"],
                    },
                    errors=(
                        "422 required/cCode",
                        "422 bad_code/cCode",
                        "422 required/cDescFR",
                        "422 invalid_choice/cRecordScope",
                        "422 invalid_choice/cPreset",
                        "422 invalid_value/cPreset",
                        "400 invalid_body/permissions",
                        "409 duplicate/cCode",
                    ),
                ),
                Op("GET /api/roles/<code>", "Read a role", "One role, with its permissions and its users."),
                Op(
                    "PUT /api/roles/<code>",
                    "Update a role",
                    "Changes the descriptions, `lActive`, `cRecordScope` and, when sent, the whole list of "
                    "`permissions`. Every change is kept in the role's history. The administrator role cannot change.",
                    body=obj(
                        {
                            "cDescFR": "string",
                            "cDescEN": "string",
                            "lActive": "boolean",
                            "cRecordScope": ("own", "team", "all"),
                            "permissions": {"type": "array", "items": {"type": "string"}},
                        }
                    ),
                    request={
                        "cDescEN": "Production supervisor",
                        "permissions": ["prod.orders:view", "prod.orders:release"],
                    },
                    errors=(
                        "422 required/cDescFR",
                        "422 invalid_choice/cRecordScope",
                        "400 invalid_body/permissions",
                        "409 admin_role",
                    ),
                ),
                Op(
                    "DELETE /api/roles/<code>",
                    "Delete a role",
                    "Deletes a role no user has. The administrator role cannot be deleted.",
                    errors=("409 admin_role", "409 in_use"),
                ),
                Op("GET /api/roles/<code>/history", "Role history", "The changes of a role, newest first."),
                Op(
                    "GET /api/v1/roles/presets",
                    "Role presets",
                    "The starting points of the sales roles (decision 0041 §12.2): sales representative (`own`), "
                    "manager (`team`), finance, marketing and owner (`all`), each with its record scope and "
                    "permissions. `POST /api/roles` with `cPreset` creates a role from one; it is then edited like "
                    "any other role.",
                    response=[
                        {
                            "cPreset": "rep",
                            "cDescFR": "Représentant des ventes",
                            "cDescEN": "Sales representative",
                            "cRecordScope": "own",
                            "permissions": ["sales.customers:create", "sales.customers:edit", "sales.customers:view"],
                        }
                    ],
                ),
            ],
            examples=users,
        ),
        Area(
            "Agent Keys",
            "Named API keys for scripts and AI agents (*Administration > API keys*, decision 0034). A key acts as an "
            "administrator `agent:<name>` and every call it makes is logged. Managed by a signed-in administrator "
            "only: a key cannot create, list or revoke keys.",
            [
                Op(
                    "GET /api/admin/agent-keys",
                    "List keys",
                    "The keys, newest first, with their status (`active`, `expired`, `revoked`), the first 8 "
                    "characters (`prefix`) and their last use. Never the key itself.",
                    params=(
                        P("q", "The keys whose name or prefix contains this text."),
                        P("status", "Only the keys with this status.", enum=("active", "expired", "revoked")),
                        P("page", "Page number, from 1.", type="integer"),
                        P("size", "Items per page (1 to 500, default 25).", type="integer"),
                    ),
                ),
                Op(
                    "POST /api/admin/agent-keys",
                    "Create a key",
                    "Creates a key and answers it **once** in `key` (`perp_ak_` + 43 characters): only its hash is "
                    "kept. `expiresAt` (YYYY-MM-DD, optional) is the last day the key works.\n\n"
                    "`scope` (decision 0038): `admin` (default) acts as an administrator; `services` has the rules of "
                    "`ERP_API_KEY` (no administrator route): the key of SkyAI in the online service. `companyId` / "
                    "`branchId`: where the key works by default (the request's company and its main branch when left "
                    "out); `X-Company` / `X-Branch` switch to another one of the account. The active keys count in "
                    "the plan's `max_agent_keys`.",
                    status=201,
                    body=obj(
                        {
                            "name": "string 1 to 60 characters: a letter or digit, then letters, digits, `.`, `_` or `-` "
                            "(`[A-Za-z0-9][A-Za-z0-9._-]{0,59}`; the audit names the calls agent:<name>).",
                            "expiresAt": "date",
                            "scope": ("admin", "services"),
                            "companyId": "integer",
                            "branchId": "integer",
                        },
                        ("name",),
                    ),
                    errors=(
                        "422 required/name",
                        "422 invalid_value/name",
                        "422 invalid_value/companyId",
                        "422 invalid_value/branchId",
                        "422 invalid_choice/scope",
                        "422 unknown_ref/companyId",
                        "422 unknown_ref/branchId",
                        "422 invalid_date/expiresAt",
                        "409 duplicate/name",
                        "409 limit_reached/max_agent_keys",
                    ),
                ),
                Op(
                    "POST /api/admin/agent-keys/<int:key_id>/revoke",
                    "Revoke a key",
                    "The key stops working at once (401 `invalid_key`). Its activity is kept.",
                    errors=("409 already_revoked",),
                ),
                Op(
                    "GET /api/admin/agent-keys/<int:key_id>/activity",
                    "Key activity",
                    "The calls the key made, newest first: method, path, query (secrets removed), status, IP, "
                    "duration and the record touched. With `key`, the key itself. Kept `ERP_AGENT_LOG_DAYS` days (365 "
                    "by default; 0 keeps it for good).",
                    params=(
                        *FROM_TO,
                        P("method", "Only this method.", enum=("GET", "POST", "PUT", "PATCH", "DELETE")),
                        P("status", "Only this status (`404`) or class (`4xx`).", example="4xx"),
                        P("path", "The calls whose path contains this text."),
                        P("page", "Page number, from 1.", type="integer"),
                        P("size", "Items per page (1 to 500, default 50).", type="integer"),
                    ),
                    errors=(
                        "422 invalid_choice/method",
                        "422 invalid_value/status",
                        "422 invalid_date/from",
                        "422 invalid_date/to",
                    ),
                ),
            ],
            examples=keys,
        ),
        Area(
            "API documentation",
            "This document, and the Postman collection and environment built from it (decision 0036). "
            "Administrators only. In the app, the page `/#/api-docs` shows it; it has no menu entry: type the "
            "address while signed in as an administrator.",
            [
                Op(
                    "GET /api/admin/api-docs/openapi.json",
                    "OpenAPI document",
                    "The OpenAPI 3.1 document of the whole API: this documentation. Generated from the routes of the "
                    "server, so it always matches the version that runs.",
                    response={"openapi": "3.1.0", "info": {"title": "PowerERP API", "version": "1.0"}, "paths": {}},
                ),
                Op(
                    "GET /api/admin/api-docs/postman-collection.json",
                    "Postman collection",
                    "A Postman (v2.1) collection of every operation, a folder per tag, with the saved example "
                    "answers. Its requests use the variables `{{base_url}}`, `{{agent_key}}` and `{{api_key}}`. "
                    "Answered as a download.",
                    response={
                        "info": {
                            "name": "PowerERP API",
                            "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json",
                        },
                        "item": [],
                    },
                ),
                Op(
                    "GET /api/admin/api-docs/postman-environment.json",
                    "Postman environment",
                    "A Postman environment with `base_url`, `agent_key` and `api_key` (the keys empty: paste yours). "
                    "Answered as a download.",
                    response={"name": "PowerERP", "values": [{"key": "base_url", "value": "http://localhost:5050"}]},
                ),
            ],
        ),
        Area(
            "Audit log",
            "Who did what and when (*Administration > Audit log*): the security events (sign-ins, "
            "locks, keys) and the changes made through the API. Administrators only.",
            [
                Op(
                    "GET /api/audit",
                    "List events",
                    "The events, newest first, filtered.",
                    params=(
                        *FROM_TO,
                        P("user", "Only this user name (`agent:<name>` for a key)."),
                        P("kind", "Only security events or changes.", enum=("security", "change")),
                        P("event", "Only this event (`login_ok`, `create`, ... see `/api/audit/filters`)."),
                        P("screen", "Only the changes of this screen (`pur.po`, ...)."),
                        P("q", "The events whose path, record or details contain this text."),
                        P("page", "Page number, from 1.", type="integer"),
                        P("size", "Items per page (1 to 500, default 50).", type="integer"),
                    ),
                    errors=("422 invalid_date/from",),
                ),
                Op(
                    "GET /api/audit/filters", "Filter values", "The users and events found in the log, for the filters."
                ),
                Op(
                    "GET /api/audit/export",
                    "Export events",
                    "The events of the same filters as an Excel file (`audit-log.xlsx`). The export itself is logged.",
                    params=(
                        *FROM_TO,
                        P("user", "User name."),
                        P("kind", "security or change.", enum=("security", "change")),
                        P("event", "Event."),
                        P("screen", "Screen."),
                        P("q", "Text."),
                        LANG,
                    ),
                    media=XLSX,
                    response_description="The Excel file.",
                ),
            ],
            examples=admin,
        ),
        Area(
            "Personal data",
            "Québec Law 25 (*Administration > Personal data*): find a person, see where their data is, "
            "export it, anonymize it, and the retention policy. Administrators only; every access is logged.",
            [
                Op(
                    "GET /api/privacy/search",
                    "Find a person",
                    "The users, former users, contacts, ship-to addresses and warehouses of the account, and the CRM leads "
                    "of the current company (kind `lead`, `ref` = the lead's number), whose name, e-mail or phone "
                    "contains `q` (2 characters at least). 200 leads and 200 other persons at most; `more` is true when the "
                    "list was cut.",
                    params=(P("q", "Text to find.", required=True),),
                ),
                Op(
                    "GET /api/privacy/<kind>/<ref>",
                    "Personal file",
                    "Where the data of one person is: their identity, the documents that name them (table, column, "
                    "records) and the number of audit events. `ref` is the `ref` of the search.",
                    path_enums={"kind": PRIVACY_KINDS},
                    path_params={"kind": "The kind of person.", "ref": "The `ref` of the search result."},
                ),
                Op(
                    "GET /api/privacy/<kind>/<ref>/export",
                    "Export a personal file",
                    "The personal file as a download: `format=json` (default) or `xlsx`.",
                    path_enums={"kind": PRIVACY_KINDS},
                    path_params={"kind": "The kind of person.", "ref": "The `ref` of the search result."},
                    params=(P("format", "File format.", enum=("json", "xlsx")), LANG),
                    response_description="The file (JSON, or Excel with format=xlsx).",
                ),
                Op(
                    "POST /api/privacy/<kind>/<ref>/<action>",
                    "Anonymize a person",
                    "`anonymize` empties the person's record and replaces the user name everywhere; in the audit log, the "
                    "e-mail and phone unless another record still has them, and the name only with one of them or in the "
                    "events of that record (the documents keep their amounts). Cannot be undone. An active user must be deactivated first; one "
                    "cannot anonymize oneself. A `lead`: its prospect fields are emptied, its texts and activities "
                    "cleaned (all the notes of a lead of the web form), the person's import rows emptied, also in an import "
                    "not confirmed yet, and it is opted out; its figures, status, dates and consent stay, and a linked customer "
                    "does not change. A row with only the same name, or its words in another order, is never changed: the "
                    "file lists it (`import_rows`, `check`). The answer gives `changed` and, but for a user, `left`: `[{table, count}]`, the rows where "
                    "the name, e-mail or phone can still be read, with the import rows and saved views to check.",
                    path_enums={"kind": PRIVACY_KINDS, "action": ("anonymize",)},
                    path_params={
                        "kind": "The kind of person.",
                        "ref": "The `ref` of the search result.",
                        "action": "`anonymize`.",
                    },
                    errors=(
                        "409 user_active",
                        "409 already_anonymized",
                        "409 cannot_anonymize_self",
                        "403 agent_admin_protected",
                    ),
                ),
                Op(
                    "GET /api/privacy/policy",
                    "Privacy policy",
                    "The person in charge of personal information, the hosting region and the retention period.",
                ),
                Op(
                    "PUT /api/privacy/policy",
                    "Save the privacy policy",
                    "Saves the policy. `iRetentionMonths`: the former users and contacts are anonymized this many "
                    "months after their last activity (1 to 600).",
                    body=obj(
                        {
                            "cOfficerName": "string",
                            "cOfficerTitle": "string",
                            "cOfficerEmail": "string",
                            "cHosting": "string",
                            "cRegion": "string",
                            "iRetentionMonths": "integer",
                        }
                    ),
                    request={
                        "cOfficerName": "Marie Gagnon",
                        "cOfficerTitle": "Responsable de la protection des renseignements personnels",
                        "cOfficerEmail": "vie.privee@example.com",
                        "cHosting": "AWS",
                        "cRegion": "ca-central-1",
                        "iRetentionMonths": 24,
                    },
                    errors=(
                        "422 invalid_email/cOfficerEmail",
                        "422 numeric/iRetentionMonths",
                        "422 out_of_range/iRetentionMonths",
                    ),
                ),
                Op(
                    "GET /api/privacy/retention",
                    "Due for anonymization",
                    "The people whose last activity is older than the retention period (`before`).",
                ),
                Op(
                    "POST /api/privacy/retention/<action>",
                    "Apply the retention",
                    "`apply` anonymizes every person listed by `GET /api/privacy/retention`. The answer gives `anonymized` "
                    "(how many) and `left`: `[{table, count}]`, once for all of them, the rows where the name, e-mail or "
                    "phone of one of them can still be read. An Agent Key gets 403 and nobody is anonymized when the list "
                    "has an administrator or a platform operator.",
                    path_enums={"action": ("apply",)},
                    path_params={"action": "`apply`."},
                    errors=("403 agent_admin_protected",),
                ),
            ],
            examples=admin,
        ),
        Area(
            "Backups",
            "Database backups (*Administration > Backups*): the schedule, a backup now, the files. A signed-in "
            "administrator only for the settings and the files (decision 0034: a key cannot download the data).",
            [
                Op(
                    "GET /api/admin/backup",
                    "Backup settings and files",
                    "The settings (`enabled`, `intervalHours`, `keep`, `path`), the next run, the status of the last "
                    "one and the backup files.",
                ),
                Op(
                    "PUT /api/admin/backup",
                    "Save the backup settings",
                    "Saves the schedule: `enabled`, `intervalHours` (1 to 720), `keep` (the number of files kept) "
                    "and `path`, the folder of the files (created when missing). `path` may be any local folder "
                    "outside the folder of PowerERP, or its own `backups/` folder (or a folder inside it); a network "
                    "path (`\\\\server\\share`, `//server/share`) and any other folder inside PowerERP's (its `static/` "
                    "folder is served to the browser) are refused with `folder_not_allowed`.",
                    body=obj({"enabled": "boolean", "intervalHours": "integer", "keep": "integer", "path": "string"}),
                    errors=(
                        "422 numeric",
                        "422 out_of_range",
                        "422 required/path",
                        "422 folder_not_allowed/path",
                        "422 folder_not_writable/path",
                    ),
                ),
                Op(
                    "POST /api/admin/backup/run",
                    "Back up now",
                    "Runs `pg_dump` now into `powererp-YYYYMMDD-HHMMSS.dump` (the time in UTC) in the backup folder, "
                    "removes the files beyond `keep`, and answers the new state: the settings, the `status` of the "
                    "last run (`lastRun`, `lastSuccess`, `lastFile`, `lastSize`, `lastError`, `lastErrorCode`, "
                    "`lastErrorPath`, `lastTrigger`, `removed`), the next scheduled run and the files. No body. "
                    "Can take long on a large database. A failure is also written to `status` (`lastError`).",
                    response={
                        "files": [
                            {
                                "name": "powererp-20261221-140512.dump",
                                "size": 1832211,
                                "date": "2026-12-21T14:05:13+00:00",
                            }
                        ],
                        "nextRun": None,
                        "settings": {"enabled": False, "intervalHours": 24, "keep": 7, "path": "/var/backups/powererp"},
                        "status": {
                            "lastRun": "2026-12-21T14:05:12+00:00",
                            "lastSuccess": "2026-12-21T14:05:12+00:00",
                            "lastFile": "powererp-20261221-140512.dump",
                            "lastSize": 1832211,
                            "lastError": "",
                            "lastErrorCode": "",
                            "lastErrorPath": "",
                            "lastTrigger": "manual",
                            "removed": [],
                        },
                    },
                    errors=(
                        "422 folder_not_allowed/path",
                        "422 folder_not_writable/path",
                        "409 backup_running",
                        "500 pg_dump_missing",
                        "500 backup_failed",
                    ),
                ),
                Op(
                    "GET /api/admin/backup/files/<name>",
                    "Download a backup",
                    "One backup file (a `pg_dump` custom-format file). The download is logged.",
                    path_params={"name": "The file name, as listed."},
                    media="application/octet-stream",
                    response_description="The backup file.",
                ),
            ],
            examples=admin,
        ),
        Area(
            "Company profile",
            "The company's name, address, tax numbers, currency and logo, printed on the sales invoices "
            "(*Administration > Company*). Anyone signed in reads it; administrators change it.",
            [
                Op(
                    "GET /api/company",
                    "Company profile",
                    "The company profile, with its version `iVersion` (+ 1 on each change, the logo included; 0 while it "
                    "was never saved).",
                ),
                Op(
                    "PUT /api/admin/company",
                    "Save the company profile",
                    "Saves the fields sent. `cCurrency` is a 3-letter code; `dMatchTolerancePct` the price tolerance of "
                    "the three-way match of supplier invoices. Send the `iVersion` read (or `If-Match`): 409 "
                    "`stale_version` when another change came first; without it the save is accepted as is.",
                    body={
                        "type": "object",
                        "description": "The fields of GET /api/company (not cLogo: see the logo routes).",
                    },
                    errors=(
                        "409 stale_version/iVersion",
                        "422 invalid_value/cCurrency",
                        "422 invalid_value/dMatchTolerancePct",
                    ),
                ),
                Op(
                    "GET /api/company/logo",
                    "Company logo",
                    "The logo as a PNG image. 404 `not_found` when none is set.",
                    media="image/png",
                    response_description="The PNG image.",
                ),
                Op(
                    "PUT /api/admin/company/logo",
                    "Set the logo",
                    "`cLogo`: a `data:` URL of an image (up to 5 MB); it is stored as PNG.",
                    body=obj({"cLogo": "string data:image/png;base64,..."}, ("cLogo",)),
                    errors=("422 logo_invalid/cLogo", "422 logo_too_big/cLogo"),
                ),
                Op("DELETE /api/admin/company/logo", "Remove the logo", "Removes the logo. Answers the profile."),
            ],
            examples=admin,
        ),
        Area(
            "System",
            "The dashboard figures, the value lists of the forms, and the demo data.",
            [
                Op(
                    "GET /api/summary",
                    "Dashboard figures",
                    "The figures of the dashboard, limited to the screens the caller may view.",
                ),
                Op(
                    "GET /api/v1/dashboard/sales",
                    "Sales dashboard",
                    "The open pipeline, the sales and the day of the caller. Only the blocks its role and the "
                    "company's plan may see are there: `pipeline` (`crm.pipeline:view`), `sales` "
                    "(`sales.invoices:view`), `myDay` (`crm.activities:view`). `cCurrency`, the company's main currency, is always there. `sales`: the "
                    "last 6 business months, oldest first, a month without a sale included: the posted invoices less "
                    "the credit notes, before taxes, by invoice date. `myDay`: the caller's open activities, overdue "
                    "or due today, the 6 oldest. The record scope of the caller applies (the sales: that of the "
                    "customers); two currencies are never added.",
                    response={
                        "cCurrency": "CAD",
                        "pipeline": {
                            "count": 1,
                            "totals": [{"cCurrency": "CAD", "dRevenue": "45000.00", "dWeighted": "18000.00"}],
                            "stages": [FUNNEL_STAGE],
                        },
                        "sales": {
                            "months": [
                                {"cMonth": "2026-07", "totals": []},
                                {"cMonth": "2026-08", "totals": [{"cCurrency": "CAD", "dAmount": "18250.00"}]},
                                {"cMonth": "2026-09", "totals": [{"cCurrency": "CAD", "dAmount": "22410.50"}]},
                                {"cMonth": "2026-10", "totals": []},
                                {"cMonth": "2026-11", "totals": [{"cCurrency": "CAD", "dAmount": "-120.00"}]},
                                {
                                    "cMonth": "2026-12",
                                    "totals": [
                                        {"cCurrency": "CAD", "dAmount": "31975.25"},
                                        {"cCurrency": "USD", "dAmount": "4100.00"},
                                    ],
                                },
                            ]
                        },
                        "myDay": {"overdue": 0, "today": 1, "items": [ACTIVITY_EXAMPLE]},
                    },
                ),
                Op(
                    "GET /api/lookups/<kind>",
                    "Value list",
                    "`{code, label}` items for a field of a form (suppliers, products, GL accounts...), searched with "
                    "`q`. At most 30 items (or the list's own limit), all of them with `all=1`. Some lists take more "
                    "parameters (`lang`, `cc1`, `supplier`...).",
                    path_enums={"kind": LOOKUP_KINDS},
                    path_params={"kind": "The list."},
                    params=(
                        P("q", "The items whose code or label contains this text."),
                        P("all", "`1`: every item, no limit."),
                        LANG,
                    ),
                ),
            ],
            examples=admin,
        ),
        Area(
            "Help",
            "The user manual shown by the help panel (`help/en`, `help/fr`): table of contents, pages, items and "
            "search. Anyone signed in; only the screens the caller may view.",
            [
                Op("GET /api/help/toc", "Table of contents", "Every help page with its sections.", params=(LANG,)),
                Op(
                    "GET /api/help/page/<screen>",
                    "Help page",
                    "Every item of the page of a screen (title, HTML, path). `untranslated` is true when the French "
                    "text is missing and English is shown.",
                    path_params={"screen": "The screen code, e.g. `pur.po`."},
                    params=(LANG,),
                ),
                Op(
                    "GET /api/help/item/<code>",
                    "Help item",
                    "One item (a field, a section) of the manual.",
                    path_params={"code": "The item code, e.g. `pur.po.cPO`."},
                    params=(LANG,),
                ),
                Op(
                    "GET /api/help/search",
                    "Search the help",
                    "The 30 best items for `q`, with a snippet.",
                    params=(P("q", "Words to find."), LANG),
                ),
            ],
            examples=admin,
        ),
        Area(
            "Reports",
            "Indicators across the modules.",
            [
                Op(
                    "GET /api/kpi/scor",
                    "SCOR indicators",
                    "The supply-chain indicators of a period, grouped by SCOR attribute (reliability, responsiveness, "
                    "agility, cost, assets): `value`, with the numerator `num` and denominator `den` it comes from. "
                    "The last 90 days by default.",
                    params=(*FROM_TO, P("horizon", "Days ahead for the forward-looking indicators.", type="integer")),
                    errors=("422 invalid_date/from", "422 invalid_period/from", "422 invalid_choice/horizon"),
                ),
            ],
            examples=admin,
        ),
    ]
