"""The quotes 09A (decision 0041 §4, §13; wave W3): the quote and its revisions, the discount approval, sending,
acceptance, decline, revisions and the PDF. Every route is under /api/v1. The public buyer link (/q/<token>) is a page
outside the API (not documented here)."""

from __future__ import annotations

from ..model import IDEMPOTENCY_ERRORS, IDEMPOTENCY_KEY, IF_MATCH, VERSION_ERRORS, Area, Op, P, obj

ID = {"quote_id": "The quote's id (`id`)."}
REV = {**ID, "number": "The revision number (`iRevision`)."}
IK = "422 required/Idempotency-Key"
LINE = obj(
    {
        "cLineType": ("product", "service", "section", "note"),
        "cProduct": "string",
        "cDescription": "string The product's description in the quote's language when empty.",
        "dQty": "decimal More than zero.",
        "cUOM": "string The product's sales unit when empty.",
        "dPrice": "decimal The price resolver's when empty (a price sent back unchanged keeps its source).",
        "dDiscountPct": "decimal 0 to 100 (the resolver's when empty).",
        "cGL": "string",
        "cCC1": "string",
        "cCC2": "string",
        "cProject": "string",
    }
)
QUOTE_BODY = obj(
    {
        "cCustomer": "string Required (the opportunity's customer when `iOpportunity` is given).",
        "iOpportunity": "integer An open opportunity (`iNo`): its customer, contact, currency, language, "
        "salesperson, team and campaign are taken.",
        "cContactUid": "string A contact of the customer.",
        "cLang": ("fr", "en"),
        "cSalesperson": "string",
        "cTeam": "string",
        "cReference": "string",
        "dDate": "date Today (company time) when empty.",
        "dValidUntil": "date The date plus the validity days of the settings when empty.",
        "cShipTo": "string",
        "cTermCode": "string",
        "cDeliveryTerms": "string",
        "cTermsText": "string",
        "cNotes": "string Internal notes (never shown to the buyer).",
        "cCustomerNotes": "string",
        "iVersion": "integer PUT: the version read (or If-Match).",
        "cPricedFor": "string The customer the prices of the lines were made for (empty: the quote's). Not stored. "
        "Send `cPriceSource` = `manual` on a line whose price you change, or leave `cPricedFor` out.",
        "lines": {"type": "array", "items": LINE},
    },
    ("cCustomer",),
)
LINE_ERRORS = (
    "422 required/cCustomer",
    "422 unknown_ref/cCustomer",
    "422 inactive/cCustomer",
    "422 unknown_ref/cShipTo",
    "422 unknown_ref/cTermCode",
    "422 unknown_ref/cContactUid",
    "422 invalid_choice/cLang",
    "422 invalid_date/dDate",
    "422 out_of_range/dValidUntil",
    "422 invalid_value/lines",
    "422 invalid_choice/lines",
    "422 required/lines",
    "422 unknown_ref/lines",
    "422 not_sellable/lines",
    "422 positive/lines",
    "422 negative/lines",
    "422 out_of_range/lines",
    "422 below_min_price/lines",
    "422 no_tax_rate/lines",
)
LINE_VIEW = {
    "id": 12,
    "iSeq": 1,
    "cLineType": "product",
    "cProduct": "TUBE-T8",
    "cDescription": "Tube DEL T8",
    "dQty": "12",
    "cUOM": "UN",
    "dPrice": "100.0000",
    "dDiscountPct": "10",
    "dNetPrice": "90.0000",
    "dAmount": "1080.00",
    "cTaxGroup": "QC",
    "cPriceSource": "manual",
    "cPriceRule": "",
    "cGL": "",
    "cCC1": "",
    "cCC2": "",
    "cProject": "",
    "taxes": [
        {"cTaxCode": "TPS", "dRate": "5", "dBase": "1080.00", "dTax": "54.00"},
        {"cTaxCode": "TVQ", "dRate": "9.975", "dBase": "1080.00", "dTax": "107.73"},
    ],
}
REVISION_VIEW = {
    "id": 7,
    "iRevision": 1,
    "cStatus": "draft",
    "cReference": "",
    "dDate": "2026-12-15",
    "dValidUntil": "2027-01-14",
    "cBillTo": "HOTEL-LAURIER",
    "cShipTo": "",
    "cTermCode": "N30",
    "cTermDesc": "Net 30 days",
    "dSubTotal": "1200.00",
    "dDiscountTotal": "120.00",
    "dTaxTotal": "161.73",
    "dTotal": "1241.73",
    "dMaxDiscountPct": "10",
    "lApprovalRequired": False,
    "dApprovalThreshold": "15",
    "cApprovalStatus": "not_required",
    "lApprovalStale": False,
    "cApprovedBy": "",
    "dSent": "",
    "dAccepted": "",
    "cAcceptedBy": "",
    "cAcceptMethod": "",
    "cPdfSha256": "",
    "hasPdf": False,
    "iVersion": 1,
    "lines": [LINE_VIEW],
}
QUOTE_VIEW = {
    "id": 3,
    "cQuoteNo": "Q-00001",
    "cCustomer": "HOTEL-LAURIER",
    "cCustomerName": "Hôtel Laurier",
    "cContactUid": "",
    "iOpportunity": 0,
    "cSalesperson": "admin",
    "cTeam": "",
    "cCurrency": "CAD",
    "cLang": "fr",
    "iCurrentRevision": 1,
    "cStatus": "draft",
    "iVersion": 1,
    "revision": REVISION_VIEW,
    "revisions": [{"iRevision": 1, "cStatus": "draft", "dTotal": "1241.73", "dSent": "", "hasPdf": False}],
}
ACTION = obj(
    {"revision": "integer The revision number acted on (the current one).", "iVersion": "integer"}, ("revision",)
)
ACTION_ERRORS = (
    IK,
    *IDEMPOTENCY_ERRORS,
    *VERSION_ERRORS,
    "422 required/revision",
    "422 invalid_value/revision",
    "422 unknown_ref/revision",
    "409 revision_superseded/revision",
    "409 already_accepted/revision",
    "409 invalid_state/cStatus",
)


def areas() -> list[Area]:
    return [
        Area(
            "Quotes",
            "Quotes and their revisions (*Sales > Quotes*, decision 0041 §4). One state machine: Draft, Pending "
            "approval, Approved, Sent, Accepted / Declined / Expired, Superseded. The server calculates every line, "
            "tax and total (the client's totals are never read); amounts are strings with the currency's decimals. "
            "A change is checked against the quote's `iVersion` (or `If-Match`, the `ETag` of the read): 409 "
            "`stale_version`. The actions marked with `Idempotency-Key` require it. Free plan: the quotes created "
            "count against the month's quota (409 `quota_exhausted`; a deleted quote is not given back); the "
            "discount approval needs the *Automations and approvals* feature and the buyer links the portal feature "
            "(Team and up). A user whose role sees its own (or its team's) records sees only those quotes (404).",
            [
                Op(
                    "GET /api/v1/quotes",
                    "List quotes",
                    "The quotes of the caller's record scope with the current revision's total, date and validity.",
                    params=(
                        P("status", "A status of the quote."),
                        P("customer", "A customer code."),
                        P("salesperson", "A salesperson."),
                        P("opportunity", "An opportunity number.", type="integer"),
                        P("q", "Searches the number, the customer and its name."),
                        P("sort", "A field, `-` first for descending (`-id` by default)."),
                        P("page", "The page (1 by default).", type="integer"),
                        P("size", "Items per page (25 by default, 200 at most).", type="integer"),
                    ),
                    response={"total": 1, "page": 1, "size": 25, "items": [{"id": 3, "cQuoteNo": "Q-00001"}]},
                    errors=("422 invalid_value/page",),
                ),
                Op(
                    "POST /api/v1/quotes",
                    "Create a quote",
                    "A new quote with its revision 1 in draft, numbered now (`SALES_QUOTE`, the branch's prefix). "
                    "With `iOpportunity` the opportunity's customer, contact, currency, language, salesperson, team "
                    "and campaign are taken, and the quote shows on the opportunity "
                    "(`GET /api/v1/crm/leads/<no>/quotes`). Send an `Idempotency-Key` to retry safely (decision 0042).",
                    params=(IDEMPOTENCY_KEY,),
                    body=QUOTE_BODY,
                    response=QUOTE_VIEW,
                    status=201,
                    errors=(
                        *LINE_ERRORS,
                        "422 invalid_value/iOpportunity",
                        "422 unknown_ref/iOpportunity",
                        "409 invalid_status",
                        "409 quota_exhausted",
                        "403 no_branch",
                        *IDEMPOTENCY_ERRORS,
                    ),
                ),
                Op(
                    "POST /api/v1/quotes/calc",
                    "Calculate a quote",
                    "The revision as the server would calculate it, without saving: a line error, a missing price "
                    "or tax rate is a warning (`warnings`) and the line counts for nothing. `id`: an existing quote "
                    "(its customer, currency and stored prices).",
                    body=QUOTE_BODY,
                    response={**REVISION_VIEW, "cCurrency": "CAD", "warnings": []},
                    errors=(
                        "422 required/cCustomer",
                        "422 unknown_ref/cCustomer",
                        "422 invalid_value/lines",
                        "422 invalid_value/iOpportunity",
                        "422 unknown_ref/iOpportunity",
                        "409 invalid_status",
                    ),
                ),
                Op("GET /api/v1/quotes/<int:quote_id>", "Read a quote", path_params=ID, response=QUOTE_VIEW),
                Op(
                    "PUT /api/v1/quotes/<int:quote_id>",
                    "Save the draft revision",
                    "The header and the lines of the current revision while it is Draft or Approved (an approved "
                    "revision goes back to Draft and its approval no longer matches: send answers `approval_stale` "
                    "until it is approved again, unless no approval is needed any more). The version is required. "
                    "Another customer (decision 0050): its currency, language, terms, taxes and prices; the answer has "
                    "`customerChange` (see the update of a sales invoice).",
                    path_params=ID,
                    params=(IF_MATCH,),
                    body=QUOTE_BODY,
                    response=QUOTE_VIEW,
                    errors=(*LINE_ERRORS, *VERSION_ERRORS, "422 invalid_value/cCustomer", "409 invalid_state/cStatus"),
                ),
                Op(
                    "DELETE /api/v1/quotes/<int:quote_id>",
                    "Delete a quote",
                    "A quote never sent. Its number stays used and the Free quota is not given back.",
                    path_params=ID,
                    params=(IF_MATCH,),
                    response={"ok": True},
                    errors=(*VERSION_ERRORS, "409 invalid_state/cStatus"),
                ),
                Op(
                    "POST /api/v1/quotes/<int:quote_id>/submit",
                    "Submit for approval",
                    "A draft whose largest discount is above the threshold (*Sales settings*, 15 % by default) goes "
                    "to Pending approval. Plan: *Automations and approvals*.",
                    path_params=ID,
                    params=(IDEMPOTENCY_KEY, IF_MATCH),
                    body=ACTION,
                    response=QUOTE_VIEW,
                    errors=ACTION_ERRORS,
                ),
                Op(
                    "POST /api/v1/quotes/<int:quote_id>/approve",
                    "Approve",
                    "Approves a pending revision: its content hash (`cApprovalHash`) is recorded; a later change of "
                    "the lines, prices, discounts, currency or terms makes it stale. The author of the revision "
                    "cannot approve it (403 `self_approval`) unless account owner or administrator.",
                    path_params=ID,
                    params=(IDEMPOTENCY_KEY, IF_MATCH),
                    body=ACTION,
                    response=QUOTE_VIEW,
                    errors=(*ACTION_ERRORS, "403 self_approval/revision"),
                ),
                Op(
                    "POST /api/v1/quotes/<int:quote_id>/reject",
                    "Reject",
                    "Sends a pending revision back to Draft with the reason.",
                    path_params=ID,
                    params=(IDEMPOTENCY_KEY, IF_MATCH),
                    body=obj({"revision": "integer", "reason": "string Required.", "iVersion": "integer"}),
                    response=QUOTE_VIEW,
                    errors=(*ACTION_ERRORS, "422 required/reason"),
                ),
                Op(
                    "POST /api/v1/quotes/<int:quote_id>/send",
                    "Send",
                    "Renders and stores the PDF of the revision, freezes what it shows (the snapshot), and e-mails it "
                    "to each recipient with the PDF attached and, on Team and up, a link of its own to view and "
                    "accept (`<ERP_PUBLIC_URL>/q/<token>`, valid until the end of `dValidUntil`; the token is only in the "
                    "e-mail; never the Host header of the request: without `ERP_PUBLIC_URL` such a send answers 503 "
                    "`mail_not_configured` and writes nothing). "
                    "A `sent` event keeps the recipients and the PDF's sha-256. `manual: true` marks it sent with no "
                    "e-mail (sent by other means).",
                    path_params=ID,
                    params=(IDEMPOTENCY_KEY, IF_MATCH),
                    body=obj(
                        {
                            "revision": "integer",
                            "recipients": "array [{contactUid} or {email, name?}], 20 at most.",
                            "templateCode": "string `quote_send` by default.",
                            "message": "string Added to the e-mail.",
                            "manual": "boolean",
                            "iVersion": "integer",
                        },
                        ("revision",),
                    ),
                    response={
                        **QUOTE_VIEW,
                        "event": {
                            "id": 41,
                            "cKind": "sent",
                            "recipients": ["achats@laurier.example"],
                            "cPdfSha256": "9f2c...",
                            "lLinks": True,
                        },
                    },
                    errors=(
                        *ACTION_ERRORS,
                        "409 approval_required/revision",
                        "409 approval_stale/revision",
                        "409 quote_expired/dValidUntil",
                        "422 required/lines",
                        "422 required/recipients",
                        "422 invalid_value/recipients",
                        "422 unknown_ref/recipients",
                        "422 out_of_range/recipients",
                        "422 invalid_choice/templateCode",
                        "503 mail_not_configured",
                    ),
                ),
                Op(
                    "POST /api/v1/quotes/<int:quote_id>/accept",
                    "Record an acceptance",
                    "The customer accepted by other means (signed copy, purchase order, phone): who and when, with "
                    "the evidence (a file of the quote, `POST .../attachments`, or a note). Checked now: another "
                    "revision accepted (409 `already_accepted`), not the current one (409 `revision_superseded`), "
                    "validity over (409 `quote_expired`). The accepted revision sent again answers the recorded "
                    "acceptance (`replayed: true`, no new event).",
                    path_params=ID,
                    params=(IDEMPOTENCY_KEY,),
                    body=obj(
                        {
                            "revision": "integer",
                            "acceptedBy": "string Required.",
                            "acceptedAt": "string ISO date-time (now by default).",
                            "evidenceAttachmentId": "integer",
                            "evidenceNote": "string",
                        },
                        ("revision", "acceptedBy"),
                    ),
                    response={**QUOTE_VIEW, "replayed": False},
                    errors=(
                        IK,
                        *IDEMPOTENCY_ERRORS,
                        "422 required/revision",
                        "422 unknown_ref/revision",
                        "422 required/acceptedBy",
                        "422 invalid_value/acceptedAt",
                        "422 out_of_range/acceptedAt",
                        "422 required/evidence",
                        "422 unknown_ref/evidenceAttachmentId",
                        "409 already_accepted/revision",
                        "409 revision_superseded/revision",
                        "409 quote_expired/revision",
                        "409 invalid_state/cStatus",
                    ),
                ),
                Op(
                    "POST /api/v1/quotes/<int:quote_id>/decline",
                    "Record a decline",
                    "The customer declined the sent revision, with the reason.",
                    path_params=ID,
                    params=(IDEMPOTENCY_KEY,),
                    body=obj({"revision": "integer", "reason": "string Required."}, ("revision", "reason")),
                    response={**QUOTE_VIEW, "replayed": False},
                    errors=(
                        IK,
                        *IDEMPOTENCY_ERRORS,
                        "422 required/reason",
                        "409 already_accepted/revision",
                        "409 revision_superseded/revision",
                        "409 quote_expired/revision",
                        "409 invalid_state/cStatus",
                    ),
                ),
                Op(
                    "POST /api/v1/quotes/<int:quote_id>/revise",
                    "Revise",
                    "Revision N+1 in draft (header, lines, taxes and totals copied as stored, prices kept, dated "
                    "today; never recomputed, so an archived product or an inactive customer does not block it: "
                    "reprice refreshes the prices); the old one is superseded, its links revoked, its PDF and "
                    "snapshot kept.",
                    path_params=ID,
                    params=(IDEMPOTENCY_KEY, IF_MATCH),
                    body=ACTION,
                    response=QUOTE_VIEW,
                    status=201,
                    errors=ACTION_ERRORS,
                ),
                Op(
                    "POST /api/v1/quotes/<int:quote_id>/reprice",
                    "Reprice the draft",
                    "The draft's lines priced again by the resolver: `confirm: false` shows before / after, nothing "
                    "saved; `confirm: true` (with the version) applies. Manual prices are kept unless their line "
                    "number (1-based, among the priced lines) is in `lines`. Plan: `sales.pricing_advanced`.",
                    path_params=ID,
                    params=(IF_MATCH,),
                    body=obj({"confirm": "boolean", "lines": "array Line numbers.", "iVersion": "integer"}),
                    response={"id": 3, "confirmed": False, "lines": [], "dTotalBefore": "1241.73"},
                    errors=(*VERSION_ERRORS, *LINE_ERRORS, "409 invalid_state/cStatus"),
                ),
                Op(
                    "POST /api/v1/quotes/<int:quote_id>/attachments",
                    "Add a file",
                    "A file of the quote (the evidence of a manual acceptance): multipart `file`, or JSON "
                    "`{filename, mime, contentBase64}`. 10 MB at most.",
                    path_params=ID,
                    body=obj({"filename": "string", "mime": "string", "contentBase64": "string"}),
                    response={"id": 5, "cFilename": "po-4410.pdf", "cMime": "application/pdf", "iSize": 48211},
                    status=201,
                    errors=(
                        "422 required/filename",
                        "422 required/file",
                        "422 out_of_range/file",
                        "422 invalid_value/contentBase64",
                    ),
                ),
                Op(
                    "GET /api/v1/quotes/<int:quote_id>/revisions",
                    "Revisions",
                    "Every revision with its status, total, dates and whether its PDF is stored.",
                    path_params=ID,
                    response={"items": [{"iRevision": 1, "cStatus": "superseded", "hasPdf": True}]},
                ),
                Op(
                    "GET /api/v1/quotes/<int:quote_id>/revisions/<int:number>/pdf",
                    "PDF of a revision",
                    "The PDF stored when the revision was sent (never rendered again). `?draft=1`: the revision "
                    "rendered now with a DRAFT watermark, not stored.",
                    path_params=REV,
                    params=(P("draft", "1: a draft rendered now.", type="integer"),),
                    media="application/pdf",
                ),
                Op(
                    "GET /api/v1/quotes/<int:quote_id>/events",
                    "Events",
                    "What happened to the quote, oldest first: approval_requested, approved, rejected, sent, viewed, "
                    "accepted, declined, expired, superseded, link_revoked (an append-only log).",
                    path_params=ID,
                    response={"items": [{"id": 41, "cKind": "sent", "iRevision": 1, "cActor": "admin"}]},
                ),
                Op(
                    "GET /api/v1/sales/settings",
                    "Sales settings",
                    "The discount approval (on / off, threshold %) and the default validity of a quote.",
                    response={
                        "lDiscountApproval": True,
                        "dDiscountApprovalPct": "15",
                        "iQuoteValidityDays": 30,
                        "lApprovalsFeature": True,
                        "lLinksFeature": True,
                    },
                ),
                Op(
                    "PUT /api/v1/sales/settings",
                    "Save the sales settings",
                    "Permission: *Quotes > approve*.",
                    body=obj(
                        {
                            "lDiscountApproval": "boolean",
                            "dDiscountApprovalPct": "decimal 0 to 100.",
                            "iQuoteValidityDays": "integer 1 to 365.",
                        }
                    ),
                    errors=(
                        "422 required/dDiscountApprovalPct",
                        "422 invalid_value/dDiscountApprovalPct",
                        "422 out_of_range/dDiscountApprovalPct",
                        "422 invalid_value/iQuoteValidityDays",
                        "422 out_of_range/iQuoteValidityDays",
                    ),
                ),
                Op(
                    "GET /api/v1/crm/leads/<int:no>/quotes",
                    "Quotes of an opportunity",
                    "The quotes made from the opportunity, in the caller's record scope.",
                    path_params={"no": "The lead / opportunity number (`iNo`)."},
                    response={"total": 1, "page": 1, "size": 200, "items": [{"id": 3, "cQuoteNo": "Q-00001"}]},
                ),
            ],
        )
    ]
