"""Account access (docs/decisions/0038): the company / branch a tab works in, the password reset and the invitation
links, the marketing consent (CASL)."""

from __future__ import annotations

from ..model import Area, Op, obj

ME_EXAMPLE = {
    "id": 7,
    "username": "marie",
    "name": "Marie Tremblay",
    "email": "marie@example.com",
    "role": "ADMIN",
    "isAdmin": True,
    "lang": "fr",
    "active": True,
    "allCompanies": True,
    "emailVerified": True,
    "marketingConsent": False,
    "permissions": ["gl.accounts:view"],
    "account": {"id": 12, "name": "Érablière Nord", "status": "active"},
    "company": {"id": 31, "code": "ERABLIERE", "name": "Érablière Nord inc."},
    "branch": {"id": 44, "code": "MTL", "name": "Montréal"},
    "companies": [
        {
            "id": 31,
            "code": "ERABLIERE",
            "name": "Érablière Nord inc.",
            "branches": [{"id": 44, "code": "MTL", "name": "Montréal"}, {"id": 45, "code": "QC", "name": "Québec"}],
        }
    ],
    "platform": False,
    "tenancy": "saas",
}


def areas() -> list[Area]:
    return [
        Area(
            "Account access",
            "Where a signed-in user works (company and branch of the tab), the links e-mailed to reset a password or "
            "to accept an invitation, and the consent to marketing e-mails (CASL). The links open "
            "`<ERP_PUBLIC_URL>/signup.html#reset=<token>` or `#invite=<token>`; a token is single use (reset: 24 "
            "hours, invitation: 7 days). Without a mail sender or without `ERP_PUBLIC_URL` the mail routes answer "
            "503 `mail_not_configured` before anything is written.",
            [
                Op(
                    "POST /api/auth/context",
                    "Switch company and branch",
                    "The company / branch this tab works in from now on (the switcher). The screens then send the "
                    "ids in `X-Company` / `X-Branch` on every call, checked the same way (403 `context_forbidden`). "
                    "`remember` keeps the branch as the user's default for the next sign-in. Answers the body of "
                    "`GET /api/auth/me`. The session cookie only.",
                    body=obj(
                        {
                            "companyId": "integer",
                            "branchId": "integer Optional: the main branch (or the first one allowed) when left out.",
                            "remember": "boolean",
                        },
                        ("companyId",),
                    ),
                    request={"companyId": 31, "branchId": 45, "remember": True},
                    response=ME_EXAMPLE,
                    errors=(
                        "422 required/companyId",
                        "422 invalid_value/companyId",
                        "422 invalid_value/branchId",
                        "403 context_forbidden",
                        "403 no_branch",
                        "409 inactive/branchId",
                    ),
                ),
                Op(
                    "PUT /api/auth/marketing-consent",
                    "Marketing e-mails consent",
                    "The signed-in user's consent to marketing e-mails (CASL): `true` keeps the time of the consent, "
                    "`false` withdraws it. Never a condition of anything. The session cookie only.",
                    body=obj({"consent": "boolean"}, ("consent",)),
                    request={"consent": True},
                    status=204,
                    response_description="Saved (no body).",
                    errors=("422 invalid_value/consent",),
                ),
                Op(
                    "POST /api/auth/password-reset",
                    "Ask for a password reset",
                    "Open. E-mails a reset link (24 hours, single use) to the user whose verified e-mail this is (in a "
                    "single-client deployment, also the only active user with this e-mail). The same answer whether "
                    "the e-mail is known or not; at most 3 links an hour per user. `captcha`: the Turnstile token "
                    "when the platform has a site key.",
                    body=obj({"email": "string", "captcha": "string"}, ("email",)),
                    request={"email": "marie@example.com"},
                    status=202,
                    response={"status": "reset_sent"},
                    response_description="Accepted: a link is sent when the e-mail is known.",
                    errors=(
                        "422 required/email",
                        "422 invalid_value/email",
                        "422 captcha_failed",
                        "503 mail_not_configured",
                    ),
                ),
                Op(
                    "POST /api/auth/password-reset/confirm",
                    "Set a new password from a reset link",
                    "Open. The token of the link and the new password (10 characters or more). Every session of the "
                    "user ends, the lock after wrong passwords is lifted and the other reset links stop working.",
                    body=obj({"token": "string", "password": "string"}, ("token", "password")),
                    request={"token": "<the token of the link>", "password": "Nouveau-mot-2027"},
                    status=204,
                    response_description="Saved (no body).",
                    errors=(
                        "422 invalid_token/token",
                        "422 password_short/password",
                        "422 password_weak/password",
                    ),
                ),
                Op(
                    "POST /api/auth/invite/accept",
                    "Accept an invitation",
                    "Open. The invited user chooses its password, which verifies its e-mail (its sign-in from then "
                    "on). In the online service it also accepts the current terms of service and privacy policy "
                    "(`accepted`, the versions shown) and may check the marketing consent box (unchecked by "
                    "default). Signed in afterwards: the answer sets the session cookie.",
                    body=obj(
                        {
                            "token": "string",
                            "password": "string",
                            "accepted": {
                                "type": "array",
                                "items": {
                                    "type": "object",
                                    "properties": {"policy": {"type": "string"}, "version": {"type": "integer"}},
                                },
                            },
                            "locale": ("fr", "en"),
                            "marketingConsent": "boolean",
                        },
                        ("token", "password"),
                    ),
                    request={
                        "token": "<the token of the link>",
                        "password": "Nouveau-mot-2027",
                        "accepted": [{"policy": "terms", "version": 2}, {"policy": "privacy", "version": 1}],
                        "locale": "fr",
                        "marketingConsent": False,
                    },
                    status=204,
                    response_description="Accepted and signed in (no body).",
                    errors=(
                        "422 invalid_token/token",
                        "422 password_short/password",
                        "422 password_weak/password",
                        "422 policy_acceptance_required/accepted",
                        "409 duplicate/email",
                    ),
                ),
                Op(
                    "POST /api/users/<int:user_id>/invite",
                    "Send the invitation again",
                    "Account administrator. E-mails a new invitation link (7 days) to a user of the account whose "
                    "e-mail is not verified yet (the first link was lost or expired); the links sent before stop "
                    "working. The mail goes out once the request is committed. A user whose e-mail is verified "
                    "already signs in: a forgotten password is a password reset. In a single-client deployment only a "
                    "user without a password is invited (409 `password_set` otherwise). Kept in the audit log "
                    "(`invite_sent`).",
                    status=202,
                    response={"status": "invitation_sent"},
                    response_description="Accepted: the invitation is sent.",
                    errors=(
                        "422 required/email",
                        "404 not_found",
                        "409 inactive",
                        "409 already_verified/email",
                        "409 password_set",
                        "503 mail_not_configured",
                    ),
                ),
            ],
        )
    ]
