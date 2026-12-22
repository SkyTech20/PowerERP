"""The terms of service and the privacy policy (decision 0038 §4b): the public texts, the acceptances of the signed-in
person and the operator's versions."""

from __future__ import annotations

from ..model import Area, Op, P, obj

POLICIES = ("terms", "privacy")
OPERATOR = (
    "Platform operator only: a session of a user with `platform_role = operator` (set by `flask platform-operator`); "
    "other users and every key get 403 `forbidden`."
)
PUBLIC_PARAMS = (
    P("locale", "Language of the text: `fr` (default, also for any other value) or `en`.", enum=("fr", "en")),
    P("version", "A published version (default: the one in effect).", type="integer"),
)
PUBLIC_EX = {
    "policy": "terms",
    "version": 2,
    "locale": "fr",
    "effectiveAt": "2027-02-01T05:00:00Z",
    "content": "<h1>Conditions d'utilisation</h1><p>En vigueur le 1er février 2027.</p>",
}
VERSION_EX = {
    "policy": "terms",
    "version": 3,
    "status": "draft",
    "contentFr": "<h1>Conditions d'utilisation</h1><p>En vigueur le [EFFECTIVE DATE].</p>",
    "contentEn": "<h1>Terms of service</h1><p>In effect on [EFFECTIVE DATE].</p>",
    "effectiveAt": None,
    "createdAt": "2027-01-10T15:02:11Z",
    "createdBy": "operator",
    "publishedAt": None,
    "publishedBy": "",
}
CONTENTS = obj({"contentFr": "string HTML of the French text", "contentEn": "string HTML of the English text"})
PATH = "/api/platform/policies/<any(terms, privacy):policy>/versions"


def _public(policy: str) -> Op:
    return Op(
        f"GET /api/legal/{policy}",
        "Read the " + ("terms of service" if policy == "terms" else "privacy policy"),
        "The version in effect (or the published `version` asked), sanitized; the language falls back to French. "
        "Open: the sign-up and the public pages read it.",
        params=PUBLIC_PARAMS,
        response={**PUBLIC_EX, "policy": policy},
        errors=("404 not_found", "422 invalid_value/version"),
    )


def areas() -> list[Area]:
    return [
        Area(
            "Legal policies",
            "The terms of service and the privacy policy, in French and English (French first). Every signed-in person "
            "must have accepted the version in effect of both: when a newer one is in effect every route but sign-in, "
            "`GET /api/auth/me` and `/api/legal/*` answers 403 `policy_acceptance_required` (detail: the "
            "`[{policy, version}]` to accept). Nothing published: no check. Keys have no person and are not checked.",
            [
                _public("terms"),
                _public("privacy"),
                Op(
                    "GET /api/legal/pending",
                    "Policies to accept",
                    "The versions in effect the signed-in person has not accepted yet (`[]`: nothing to accept). The "
                    "session cookie only.",
                    response=[{"policy": "terms", "version": 3, "effectiveAt": "2027-03-01T05:00:00Z"}],
                ),
                Op(
                    "POST /api/legal/accept",
                    "Accept a policy",
                    "The signed-in person accepts the version in effect of a policy, in the language read (kept as "
                    "evidence with the time, the address and the browser; never changed nor deleted). Accepting the "
                    "same version again changes nothing. The session cookie only.",
                    body=obj({"policy": POLICIES, "version": "integer", "locale": ("fr", "en")}, ("policy", "version")),
                    request={"policy": "terms", "version": 3, "locale": "fr"},
                    status=204,
                    errors=(
                        "422 invalid_choice/policy",
                        "422 invalid_choice/locale",
                        "422 invalid_value/version",
                        "409 not_current",
                    ),
                ),
            ],
        ),
        Area(
            "Platform: legal policies",
            "The versions of the terms of service and the privacy policy. A version is a French and an English text; a "
            "draft may be edited, a published version never is (a change is a new version). The first version may "
            "take effect at once; a later one after the notice delay of the platform settings (30 days by default), "
            "and the account administrators get a notice e-mail. `[EFFECTIVE DATE]` is replaced by the effective day "
            "at preview and publish; any other text in brackets is a placeholder. " + OPERATOR,
            [
                Op(
                    "GET /api/platform/policies",
                    "List the policies",
                    "Per policy: the version in effect, the one scheduled, the draft and the published versions.",
                    response=[
                        {
                            "policy": "terms",
                            "current": {"version": 2, "effectiveAt": "2027-02-01T05:00:00Z"},
                            "scheduled": None,
                            "draft": {"version": 3},
                            "history": [
                                {
                                    "version": 2,
                                    "publishedAt": "2027-01-01T14:00:00Z",
                                    "publishedBy": "operator",
                                    "effectiveAt": "2027-02-01T05:00:00Z",
                                }
                            ],
                        }
                    ],
                ),
                Op(
                    f"POST {PATH}",
                    "Create a draft",
                    "A new draft version (the next number). One draft per policy.",
                    path_enums={"policy": POLICIES},
                    body=CONTENTS,
                    request={"contentFr": VERSION_EX["contentFr"], "contentEn": VERSION_EX["contentEn"]},
                    response=VERSION_EX,
                    status=201,
                    errors=("409 draft_exists", "422 invalid_value/contentFr"),
                ),
                Op(
                    f"GET {PATH}/<int:version>",
                    "Read a version",
                    "Both texts (a draft as typed, a published version as served).",
                    path_enums={"policy": POLICIES},
                    response=VERSION_EX,
                    errors=("404 not_found",),
                ),
                Op(
                    f"PUT {PATH}/<int:version>",
                    "Edit a draft",
                    "The texts sent change (the other is kept).",
                    path_enums={"policy": POLICIES},
                    body=CONTENTS,
                    request={"contentFr": VERSION_EX["contentFr"]},
                    response=VERSION_EX,
                    errors=("404 not_found", "409 published", "422 invalid_value/contentFr"),
                ),
                Op(
                    f"DELETE {PATH}/<int:version>",
                    "Delete a draft",
                    "",
                    path_enums={"policy": POLICIES},
                    status=204,
                    errors=("404 not_found", "409 published"),
                ),
                Op(
                    f"POST {PATH}/<int:version>/preview",
                    "Preview a text",
                    "The text of one language as it will be served: `[EFFECTIVE DATE]` replaced by the day asked (else "
                    "the default of the publish), sanitized; and the placeholders left in it.",
                    path_enums={"policy": POLICIES},
                    body=obj({"locale": ("fr", "en"), "effectiveAt": "date"}),
                    request={"locale": "fr", "effectiveAt": "2027-03-01"},
                    response={
                        "html": "<h1>Conditions d'utilisation</h1><p>En vigueur le 1er mars 2027.</p>",
                        "placeholders": ["[LEGAL NAME]"],
                    },
                    errors=("404 not_found", "422 invalid_choice/locale", "422 invalid_date/effectiveAt"),
                ),
                Op(
                    f"POST {PATH}/<int:version>/publish",
                    "Publish a draft",
                    "Both texts are needed. `effectiveAt` (a day, the start of that day in `ERP_TIMEZONE`, or an "
                    "instant): by default at once for the first version of a policy, else at the end of the notice "
                    "delay; a later version earlier than that is 422 `notice_too_short`. The texts are sanitized and "
                    "kept; with placeholders left it answers 409 `placeholders_left` unless `confirmPlaceholders` is "
                    "true. `notified`: the notice e-mails queued for the account administrators (a later version; "
                    "none without a mail sender or `ERP_PUBLIC_URL`).",
                    path_enums={"policy": POLICIES},
                    body=obj({"effectiveAt": "date", "confirmPlaceholders": "boolean"}),
                    request={"effectiveAt": "2027-03-01"},
                    response={
                        **VERSION_EX,
                        "status": "published",
                        "contentFr": "<h1>Conditions d'utilisation</h1><p>En vigueur le 1er mars 2027.</p>",
                        "contentEn": "<h1>Terms of service</h1><p>In effect on March 1, 2027.</p>",
                        "effectiveAt": "2027-03-01T05:00:00Z",
                        "publishedAt": "2027-01-15T14:00:00Z",
                        "publishedBy": "operator",
                        "notified": 12,
                    },
                    errors=(
                        "404 not_found",
                        "409 published",
                        "422 required/contentFr",
                        "422 required/contentEn",
                        "422 invalid_date/effectiveAt",
                        "422 notice_too_short/effectiveAt",
                        "409 placeholders_left",
                    ),
                ),
            ],
        ),
    ]
