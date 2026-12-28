"""The sign-up of the online service, the onboarding of a new company, the account export and the closing (decisions
0038 §4-§5, 0040 §8 and §10)."""

from __future__ import annotations

from ..model import Area, Op, obj

SIGNUP_OFF = (
    "Online service only: a single-client server (`ERP_TENANCY=single`) or `ERP_SIGNUP=0` answers 403 "
    "`signup_closed`."
)
VERIFIED_EX = {
    "account": {"id": 12, "name": "Érablière Nord inc."},
    "company": {"id": 31, "code": "ERABLIEREN", "name": "Érablière Nord inc."},
    "branch": {"id": 44, "code": "ERABLIEREN", "name": "Siège social"},
    "user": {"id": 87, "username": "marie", "name": "Marie Tremblay", "email": "marie@erabliere.example"},
    "onboarding": {"step": "company"},
}
ONBOARDING_EX = {
    "step": "needs",
    "steps": ["company", "needs", "plan", "first_session", "maestro"],
    "done": False,
    "company": {
        "name": "Érablière Nord inc.",
        "country": "CA",
        "province": "QC",
        "timezone": "America/Toronto",
        "currency": "CAD",
        "lang": "fr",
        "industry": "",
        "staffRange": "",
        "needs": [],
        "firstObjective": "",
    },
    "firstSession": "",
    "recommendation": None,
    "choices": {
        "provinces": ["QC", "ON", "NB", "NS", "PE", "NL", "MB", "SK", "AB", "BC", "YT", "NT", "NU"],
        "timezones": ["America/Toronto", "America/Halifax", "America/Vancouver"],
        "currencies": ["CAD", "USD"],
        "langs": ["fr", "en"],
        "industries": ["services", "retail", "manufacturing", "other"],
        "staffRanges": ["1", "2-5", "6-10", "11-20", "21-50", "51+"],
        "needs": ["contacts", "quotes", "invoicing", "inventory", "manufacturing"],
        "plans": ["free", "trial", "subscribe", "contact"],
        "firstSessions": ["clean", "demo"],
    },
}
RECOMMENDATION_EX = {
    "plan": "BUSINESS",
    "categories": ["sales", "supply"],
    "seats": 10,
    "extraSeats": 0,
    "assisted": False,
    "needs": {"quotes": "FREE", "inventory": "BUSINESS"},
    "coming": [],
}
EXPORT_EX = {
    "id": 5,
    "companyId": 31,
    "status": "ready",
    "size": 48213,
    "requestedBy": "marie",
    "createdAt": "2027-03-02T14:00:00+00:00",
    "expiresAt": "2027-03-09T14:01:00+00:00",
}


def areas() -> list[Area]:
    return [
        Area(
            "Sign-up",
            "A new client signs up alone (decision 0038 §4): the request is checked and kept 24 hours, a link is "
            "mailed (`<ERP_PUBLIC_URL>/signup.html#verify=<token>`) and only its verification creates the account, "
            "its company (with the starter data: units, currencies, payment terms, Canadian tax codes), the main "
            "branch, the owner and the Free plan, in one transaction. Open routes (no session, no key). " + SIGNUP_OFF,
            [
                Op(
                    "GET /api/public/config",
                    "Public configuration",
                    'What the public pages need: is the sign-up open, the Cloudflare Turnstile site key (`""`: no '
                    "captcha), the languages. `signupReady`: the terms and the privacy policy are in effect too "
                    "(before the operator publishes them a sign-up answers 503 `policies_not_published`). `login`: "
                    'what the sign-in asks, `"email"` in the online service, `"username"` on a single-client server.',
                    response={
                        "signup": True,
                        "signupReady": True,
                        "turnstileSiteKey": "",
                        "langs": ["fr", "en"],
                        "login": "email",
                    },
                ),
                Op(
                    "POST /api/signup",
                    "Sign up",
                    "The request of a new account: checked (password policy, policies accepted: the versions in effect "
                    "of `GET /api/legal/terms` and `/privacy`, captcha when configured), kept, and the link mailed. "
                    'The same answer when the e-mail already has an account (it gets an "you already have an '
                    'account" e-mail instead) or got 3 links this hour (nothing sent). Throttled per address '
                    "(`ERP_SIGNUP_IP_ATTEMPTS`, 5 per `ERP_LOGIN_IP_MINUTES`).",
                    body=obj(
                        {
                            "companyName": "string",
                            "province": "string QC (default), ON, ...",
                            "name": "string",
                            "email": "string",
                            "password": "string",
                            "lang": ("fr", "en"),
                            "locale": ("fr", "en"),
                            "accepted": "array [{policy, version}]",
                            "marketingConsent": "boolean",
                            "captcha": "string the Turnstile token",
                        },
                        ("companyName", "name", "email", "password", "accepted"),
                    ),
                    request={
                        "companyName": "Érablière Nord inc.",
                        "province": "QC",
                        "name": "Marie Tremblay",
                        "email": "marie@erabliere.example",
                        "password": "Sirop-d-erable-2027",
                        "lang": "fr",
                        "locale": "fr",
                        "accepted": [{"policy": "terms", "version": 1}, {"policy": "privacy", "version": 1}],
                        "marketingConsent": False,
                    },
                    status=202,
                    response={"status": "verification_sent"},
                    errors=(
                        "403 signup_closed",
                        "422 required/companyName",
                        "422 required/email",
                        "422 invalid_value/email",
                        "422 invalid_choice/province",
                        "422 password_short/password",
                        "422 password_weak/password",
                        "422 policy_acceptance_required/accepted",
                        "422 captcha_failed/captcha",
                        "429 too_many_attempts",
                        "503 policies_not_published",
                        "503 mail_not_configured",
                        "503 captcha_unavailable",
                    ),
                ),
                Op(
                    "POST /api/signup/resend",
                    "Send the link again",
                    "A new 24-hour link for the newest open request of the e-mail; the same answer whatever the e-mail.",
                    body=obj({"email": "string", "captcha": "string"}, ("email",)),
                    request={"email": "marie@erabliere.example"},
                    status=202,
                    response={"status": "verification_sent"},
                    errors=(
                        "403 signup_closed",
                        "422 required/email",
                        "422 invalid_value/email",
                        "422 captcha_failed/captcha",
                        "429 too_many_attempts",
                        "503 mail_not_configured",
                        "503 captcha_unavailable",
                    ),
                ),
                Op(
                    "POST /api/signup/verify",
                    "Verify the e-mail",
                    "Creates the account and signs its owner in (201). The same link verified again (a refresh, a "
                    "retry) answers 200 with the same rows and creates nothing (QA-25). The owner then goes through "
                    "the onboarding (`onboarding.step`).",
                    body=obj({"token": "string"}, ("token",)),
                    request={"token": "kJ3...the token of the link"},
                    status=201,
                    response=VERIFIED_EX,
                    errors=("403 signup_closed", "422 invalid_token/token", "409 duplicate/email"),
                ),
            ],
        ),
        Area(
            "Onboarding",
            "The steps of a new company after the sign-up (decision 0040 §10), kept on the company so the wizard resumes "
            "where it stopped: `company` -> `needs` -> `plan` -> `first_session` -> `maestro` -> `done`. "
            "`GET /api/auth/me` gives `onboarding` (the step, `null` when done) to an administrator of the online "
            "service. The account administrator; open with no plan.",
            [
                Op(
                    "GET /api/account/onboarding",
                    "Onboarding state",
                    "The current step, the answers so far, the choices, and the plan recommended from the needs "
                    "(`null` before the needs step). The recommendation never buys anything.",
                    response=ONBOARDING_EX,
                    errors=("404 not_found",),
                ),
                Op(
                    "PUT /api/account/onboarding/<step>",
                    "Save a step",
                    "The answers of a step; the company moves to the next step (never back; a step reached may be "
                    "saved again). `company`: `{name, country: CA, province, timezone, currency, lang}`; `needs`: "
                    "`{industry, staffRange, needs: [...], firstObjective}`; `plan`: `{choice: free | trial | "
                    "subscribe | contact}` (recorded only: the plan picker does it); `first_session`: `{choice: clean "
                    "| demo}` (demo loads the demo data in this company and marks the account as a demo; chosen once; only "
                    "into a company with no business data yet, else 409 `demo_needs_empty_company`, and the company "
                    "keeps its own name, address and tax numbers, decision 0044); "
                    "`maestro`: `{}`. Answers the state, as GET. Once the wizard is `done` (and for every company "
                    "made before the sign-up) every save answers 409 `invalid_status` (detail `done`); after the demo "
                    "first session the `company` step is closed (detail `first_session`). A signed-in person only "
                    "(an Agent Key gets 403); 404 outside the online service.",
                    path_enums={"step": ("company", "needs", "plan", "first_session", "maestro")},
                    body=obj({"choice": "string", "needs": "array", "industry": "string", "staffRange": "string"}),
                    request={"industry": "manufacturing", "staffRange": "6-10", "needs": ["quotes", "inventory"]},
                    response={**ONBOARDING_EX, "step": "plan", "recommendation": RECOMMENDATION_EX},
                    errors=(
                        "404 not_found",
                        "409 step_not_reached/step",
                        "409 invalid_status",
                        "409 already_chosen/choice",
                        "409 demo_needs_empty_company",
                        "422 required/needs",
                        "422 invalid_choice/needs",
                        "422 invalid_choice/province",
                        "422 invalid_choice/timezone",
                        "422 invalid_choice/choice",
                    ),
                ),
            ],
        ),
        Area(
            "Account data",
            "The export of a company's data (Law 25 portability) and the closing of the account (decision 0038 §5). "
            "Open with no plan and while the account is suspended. The purge: a closed account 30 days after its "
            "closing (cancelled until then; decision 0051); an account nobody signed in to for the platform's `inactive_purge_days` (365), mailed 30 and 7 "
            "days before. The account, its billing records and policy acceptances are kept; the business data goes.",
            [
                Op(
                    "GET /api/account/exports",
                    "List the exports",
                    "The exports of the account, newest first (`queued`, `ready`, `failed`, `expired` after 7 days).",
                    response=[EXPORT_EX],
                ),
                Op(
                    "POST /api/account/exports",
                    "Export a company",
                    "Queues the export of a company of the account (the current one by default): a zip with one "
                    "`.xlsx` per table, `data.json` and `account.json`, built within a minute. One at a time per "
                    "account. The account administrator.",
                    body=obj({"companyId": "integer"}),
                    request={"companyId": 31},
                    status=202,
                    response={"id": 6, "status": "queued"},
                    errors=("422 invalid_value/companyId", "422 unknown_ref/companyId", "429 too_many_attempts"),
                ),
                Op(
                    "GET /api/account/exports/<int:export_id>/file",
                    "Download an export",
                    "The zip of a ready export of the account (kept 7 days). The account administrator.",
                    media="application/zip",
                    response="(the zip file)",
                    errors=("404 not_found", "410 expired"),
                ),
                Op(
                    "POST /api/account/close",
                    "Close the account",
                    "The owner of the account, signed in (a session: keys get 403), types the account's name and their "
                    "password. The account becomes `closing` (reads and the account area only), its administrators are "
                    "mailed, and its data is purged on `purgeOn`, 30 days later (export it before). A wrong password "
                    "counts like a refused sign-in.",
                    body=obj({"confirm": "string the account's name", "password": "string"}, ("confirm", "password")),
                    request={"confirm": "Érablière Nord inc.", "password": "their password"},
                    status=202,
                    response={"status": "closing", "purgeOn": "2027-03-02"},
                    errors=(
                        "403 forbidden/owner",
                        "404 not_found",
                        "409 invalid_status",
                        "409 platform_account",
                        "422 invalid_value/confirm",
                        "422 required/password",
                        "422 bad_password/password",
                        "423 locked/password",
                        "429 too_many_attempts/password",
                    ),
                ),
                Op(
                    "POST /api/v1/account/close/cancel",
                    "Keep the account",
                    "The owner of a `closing` account cancels before `purgeOn`: the account goes back to the status it "
                    "had, and its administrators are mailed.",
                    response={"status": "active"},
                    errors=("403 forbidden/owner", "404 not_found", "409 invalid_status"),
                ),
            ],
        ),
    ]
