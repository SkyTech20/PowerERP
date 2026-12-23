"""The Business trial and the seats of a company (decision 0040 sections 4 and 5)."""

from __future__ import annotations

from ..model import Area, Op, P, obj

SEATS_EX = {
    "limit": 1,
    "used": 1,
    "suspended": 1,
    "choiceNeeded": True,
    "ownerId": 1,
    "members": [
        {
            "userId": 1,
            "username": "marie",
            "name": "Marie Tremblay",
            "email": "marie@erabliere-nord.ca",
            "lastLogin": "2027-01-20T13:02:00Z",
            "owner": True,
            "seatState": "active",
            "suspendedReason": None,
        },
        {
            "userId": 8,
            "username": "luc",
            "name": "Luc Gagnon",
            "email": "luc@erabliere-nord.ca",
            "lastLogin": "2027-01-19T18:40:00Z",
            "owner": False,
            "seatState": "suspended",
            "suspendedReason": "trial_expired",
        },
    ],
}
TRIAL_EX = {
    "plan": "BUSINESS",
    "planName": "Opérations",
    "kind": "trial",
    "status": "trialing",
    "trialAvailable": False,
    "trialPlan": {"code": "BUSINESS", "name": "Opérations", "days": 30},
    "trial": {
        "plan": "BUSINESS",
        "planName": "Opérations",
        "status": "trialing",
        "startedAt": "2026-12-22T15:04:00Z",
        "endsAt": "2027-01-21T15:04:00Z",
        "endedAt": None,
        "daysLeft": 7,
        "notice": "d23",
        "aiRuns": {"allowance": 30, "used": 4, "reserved": 0},
    },
    "readOnlyReason": None,
    "readOnlyUntil": None,
    "seats": {**SEATS_EX, "limit": 10, "used": 2, "suspended": 0, "choiceNeeded": False},
    "owner": {"userId": 1, "name": "Marie Tremblay"},
    "isOwner": True,
}
OWNER_EX = {"owner": {"userId": 8, "name": "Luc Gagnon"}, "isOwner": False}
SAAS_ONLY = (
    "Online service only (`ERP_TENANCY=saas`); a single-client server answers 404 `not_found` (GET /api/account/trial: "
    "`{}`). Acts on the current company of the context (`X-Company`)."
)


def areas() -> list[Area]:
    return [
        Area(
            "My plan: trial and seats",
            "The 30-day Business trial of a company on the Free plan (no card, once per company), its notices on days "
            "7, 23 and 28, its end back to Free (the features outside Free become read and export only; the seats "
            "over the Free limit are suspended, the owner always keeps one), and the seats of the company: who holds "
            "one, who is suspended, and the owner's choice. " + SAAS_ONLY,
            [
                Op(
                    "GET /api/account/trial",
                    "Trial status",
                    "Every user: the tier of the company (`plan`, `kind` `tier` or `trial`, `status`), whether the "
                    "owner can start a trial (`trialAvailable`) and the plan it gives (`trialPlan` `{code, name, days}`, null without "
                    "one in the catalog), the trial when there is one (`status` `trialing`, "
                    "`expired` or `converted`; `daysLeft`, the last notice sent `d7` / `d23` / `d28` for the banner, "
                    "the trial's runs), the read / export mode after it (`readOnlyReason` `trial_expired` until "
                    "`readOnlyUntil`), the seats (their `members` and `ownerId` for an administrator only), the owner "
                    "of the account (`owner` `{userId, name}`) and whether the caller is it (`isOwner`: only the owner "
                    "starts the trial and chooses the seats).",
                    params=(P("lang", "Language of the plan names: `fr` (default) or `en`.", enum=("fr", "en")),),
                    response=TRIAL_EX,
                ),
                Op(
                    "POST /api/account/trial",
                    "Start the Business trial",
                    "The account administrator (a person) starts the trial of the current company: the Free "
                    "subscription ends (event `replaced`), a `trial` subscription `trialing` on the published Business "
                    "version (10 seats, 2 warehouses, agents A1-A6), and a separate bucket of 30 AI runs for the whole "
                    "trial (no pack, no extra seat or warehouse). The Free buckets of the month are kept for after the "
                    "trial. Answers 201.",
                    body=obj({}),
                    request={},
                    status=201,
                    response={
                        "plan": "BUSINESS",
                        "status": "trialing",
                        "startedAt": "2026-12-22T15:04:00Z",
                        "endsAt": "2027-01-21T15:04:00Z",
                        "aiRuns": {"allowance": 30, "used": 0},
                    },
                    errors=(
                        "404 not_found",
                        "403 forbidden/owner",
                        "409 trial_used",
                        "409 not_free",
                        "409 trial_unavailable",
                    ),
                ),
                Op(
                    "GET /api/account/seats",
                    "Seats of the company",
                    "The account administrator: the seat limit of the company's tier (`null` = unlimited), the active "
                    "seats, the members in the order they keep a seat (the owner, then the most recently signed in), "
                    "and `choiceNeeded` while members suspended at the end of the trial wait for the owner's choice.",
                    response=SEATS_EX,
                    errors=("404 not_found",),
                ),
                Op(
                    "PUT /api/account/seats",
                    "Choose who keeps a seat",
                    "The account administrator (a person): the members listed keep (or get back) a seat, every other "
                    "internal member of the company is suspended (`suspendedReason` `seat_limit`; their sessions end, "
                    "their data stays). The owner must be listed; at most the limit (`detail`).",
                    body=obj(
                        {"keepUserIds": {"type": "array", "items": {"type": "integer"}, "description": "user ids"}},
                        ("keepUserIds",),
                    ),
                    request={"keepUserIds": [1]},
                    response=SEATS_EX,
                    errors=(
                        "404 not_found",
                        "403 forbidden/owner",
                        "422 required/keepUserIds",
                        "422 invalid_value/keepUserIds",
                        "422 unknown_ref/keepUserIds",
                    ),
                ),
                Op(
                    "GET /api/account/owner",
                    "Owner of the account",
                    "Every user: who owns the account (`owner` `{userId, name}`, null when the account has no active "
                    "administrator) and whether the caller is it (`isOwner`). The owner is stored at the sign-up "
                    "verification; only the owner starts the trial, chooses the seats and hands the account over, and "
                    "another administrator cannot switch the owner off, demote or delete it (409 `owner_protected`).",
                    response=OWNER_EX,
                    errors=("404 not_found",),
                ),
                Op(
                    "POST /api/account/owner",
                    "Hand the account over",
                    "The owner (a person) makes another active administrator of the account, who signs in with a "
                    "password, the owner. Audited (`owner_transferred`, from / to). The previous owner stays an "
                    "administrator.",
                    body=obj({"userId": {"type": "integer", "description": "the new owner"}}, ("userId",)),
                    request={"userId": 8},
                    response={"owner": {"userId": 8, "name": "Luc Gagnon"}, "isOwner": False},
                    errors=(
                        "404 not_found",
                        "403 forbidden/owner",
                        "422 required/userId",
                        "422 invalid_value/userId",
                        "422 unknown_ref/userId",
                    ),
                ),
            ],
        ),
    ]
