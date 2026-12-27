"""The CRM import (customers, contacts, leads from CSV / Excel), the review of the possible duplicates and the merge of
customers (decision 0041 §2.4, wave W2). Every route is under /api/v1; plan feature `crm.advanced`."""

from __future__ import annotations

from ..model import IDEMPOTENCY_ERRORS, IDEMPOTENCY_KEY, Area, Op, P, obj

JOB = {"job_id": "The import id (`id` of the upload's answer)."}
CAND = {"cand_id": "The id of the pair (`id` in the review list)."}
JOB_EXAMPLE = {
    "id": 31,
    "cKind": "customers",
    "cFileName": "clients.csv",
    "cStatus": "ready",
    "lDryRun": True,
    "columns": ["ID externe", "Nom", "Courriel", "Téléphone"],
    "mapping": {"ID externe": "cExternalId", "Nom": "cName", "Courriel": "cEmail", "Téléphone": "cPhone"},
    "mappingError": None,
    "fields": [{"cField": "cExternalId", "lRequired": False}, {"cField": "cName", "lRequired": True}],
    "counts": {"total": 3, "create": 1, "update": 1, "flag": 1, "error": 0, "skip": 0},
    "cCreatedBy": "mbenali",
    "dCreated": "2026-12-20T15:02:11-05:00",
    "dFinished": "",
    "rows": {
        "total": 3,
        "page": 1,
        "size": 50,
        "items": [
            {
                "iRow": 2,
                "cAction": "update",
                "cExternalId": "C01",
                "cRecord": "C0012",
                "cError": "",
                "cField": "",
                "cCandidate": "",
                "data": {"ID externe": "C01", "Nom": "Boulangerie Sainte-Thérèse inc."},
            },
            {
                "iRow": 3,
                "cAction": "flag",
                "cExternalId": "C99",
                "cRecord": "",
                "cError": "",
                "cField": "",
                "cCandidate": "C0012",
                "data": {"ID externe": "C99", "Nom": "Boulangerie Ste-Therese Ltée"},
            },
        ],
    },
}
UPLOAD_ERRORS = (
    "422 required/file",
    "422 invalid_choice/kind",
    "422 invalid_file/file",
    "422 required/mapping",
    "422 duplicate/mapping",
    "422 invalid_choice/mapping",
    "422 invalid_value/mapping",
)
SIDE = {"cCode": "C0012", "cName": "Boulangerie Sainte-Thérèse inc.", "cEmail": "ap@bst.example", "cStatus": "active"}
PAIR_EXAMPLE = {
    "id": 77,
    "cKind": "customer",
    "a": SIDE,
    "b": {**SIDE, "cCode": "C0098", "cName": "Boulangerie Ste-Therese Ltée", "cEmail": ""},
    "dScore": "0.82",
    "reasons": ["name"],
    "cStatus": "open",
    "cSource": "import",
    "iJob": 31,
    "dCreated": "2026-12-20T15:02:11-05:00",
    "cDecidedBy": "",
    "dDecided": "",
}
MERGE_CODES = (
    "422 required/master",
    "422 required/others",
    "422 same_customer/others",
    "422 out_of_range/others",
    "404 not_found",
    "409 invalid_status/cMergedInto",
)
PREVIEW_EXAMPLE = {
    "master": {"cCode": "C0012", "cName": "Boulangerie Sainte-Thérèse inc.", "iVersion": 3},
    "others": [{"cCode": "C0098", "cName": "Boulangerie Ste-Therese Ltée", "iVersion": 0}],
    "fields": [
        {
            "cField": "cEmail",
            "master": "",
            "values": {"C0098": "compta@bst.example"},
            "cSource": "C0098",
            "kept": "compta@bst.example",
            "lDiffers": True,
        }
    ],
    "moves": {
        "contacts": 2,
        "addresses": 1,
        "leads": 1,
        "activities": 3,
        "messages": 4,
        "openQuotes": 1,
        "draftInvoices": 1,
    },
    "stays": {"issuedInvoices": 5},
    "versions": {"C0012": 3, "C0098": 0},
}


def areas() -> list[Area]:
    return [
        Area(
            "CRM import and duplicates",
            "Import customers, contacts and leads from a CSV or Excel file in two steps (the preview writes nothing, "
            "the confirm writes), the review of the possible duplicates (flagged, never merged by themselves) and "
            "the merge of customers (*CRM import*, *Duplicates*; plan feature `crm.advanced`). The same external "
            "ID updates the same record; a record that only looks like another one (name, e-mail, phone, NEQ) is "
            "created and flagged for review.",
            [
                Op(
                    "GET /api/v1/imports",
                    "List the imports",
                    "The last 20 imports of the company, newest first (without their rows). A user whose record scope is "
                    "not `all` sees, changes and confirms only its own imports: 404 for the others.",
                    response={"items": [{k: v for k, v in JOB_EXAMPLE.items() if k != "rows"}]},
                ),
                Op(
                    "POST /api/v1/imports",
                    "Upload a file to import",
                    "multipart/form-data (`kind`, `file`) or JSON (`kind`, `cFileName`, `cContent`: the file in "
                    "base64 or a data URL). CSV (`;`, `,` or tab; UTF-8 or Windows-1252) or Excel (.xlsx, the first "
                    "sheet), the first row naming the columns; 5 MB and 10,000 rows at most. The columns are mapped "
                    "from their names (English and French) and every row is planned: create, update (same external "
                    "ID, or the same customer code), flag (looks like an existing record) or error; a record outside the "
                    "caller's record scope is an error `not_found`, or a flag without its code. Nothing is "
                    "written to the records before the confirm.",
                    params=(IDEMPOTENCY_KEY,),
                    body=obj(
                        {
                            "kind": ("customers", "contacts", "leads"),
                            "cFileName": "string The name of the file (its extension gives its type).",
                            "cContent": "string The file in base64.",
                        },
                        ("kind", "cContent"),
                    ),
                    status=201,
                    response=JOB_EXAMPLE,
                    errors=(*UPLOAD_ERRORS, *IDEMPOTENCY_ERRORS),
                ),
                Op(
                    "GET /api/v1/imports/<int:job_id>",
                    "Read an import",
                    "The import, its counts and a page of its rows (the error rows with their code and field).",
                    path_params=JOB,
                    params=(
                        P(
                            "action",
                            "Only the rows of this action.",
                            enum=("create", "update", "flag", "error", "skip"),
                        ),
                        P("page", "Page (1 by default).", type="integer"),
                        P("size", "Rows per page (50 by default, 200 at most).", type="integer"),
                    ),
                    response=JOB_EXAMPLE,
                    errors=("404 not_found", "422 invalid_choice/action", "422 invalid_value/page"),
                ),
                Op(
                    "POST /api/v1/imports/<int:job_id>/preview",
                    "Change the mapping of an import",
                    "`mapping`: `{column: field}` (an empty field: the column is not imported). The rows are planned "
                    "again; still nothing is written. A done import cannot change (409).",
                    path_params=JOB,
                    body=obj({"mapping": {"type": "object", "additionalProperties": {"type": "string"}}}, ("mapping",)),
                    response=JOB_EXAMPLE,
                    errors=(
                        "404 not_found",
                        "409 invalid_status/cStatus",
                        "422 required/mapping",
                        "422 duplicate/mapping",
                        "422 invalid_choice/mapping",
                        "422 invalid_value/mapping",
                    ),
                ),
                Op(
                    "POST /api/v1/imports/<int:job_id>/confirm",
                    "Confirm an import",
                    "Writes the rows planned (each row on its own: a row refused becomes an error row, the others "
                    "are kept), flags the new possible duplicates for review and marks the import done. A done "
                    "import answers as it is (nothing written twice). An import that would pass the plan's limit "
                    "of active contacts writes nothing: 409 `limit_reached/contacts`, `detail` with `limit`, "
                    "`used`, `adding` and `fit` (how many fit).",
                    path_params=JOB,
                    params=(IDEMPOTENCY_KEY,),
                    response={**JOB_EXAMPLE, "cStatus": "done", "lDryRun": False},
                    errors=(
                        "404 not_found",
                        "409 invalid_status/cStatus",
                        "409 limit_reached/contacts",
                        *IDEMPOTENCY_ERRORS,
                    ),
                ),
                Op(
                    "GET /api/v1/crm/duplicates",
                    "List the possible duplicates",
                    "The pairs flagged by the imports and the scans, in the caller's record scope (both sides).",
                    params=(
                        P("kind", "customer (default) or lead.", enum=("customer", "lead")),
                        P(
                            "status",
                            "open (default), dismissed, merged or all.",
                            enum=("open", "dismissed", "merged", "all"),
                        ),  # fmt: skip
                        P("page", "Page (1 by default).", type="integer"),
                        P("size", "Rows per page (25 by default, 200 at most).", type="integer"),
                    ),
                    response={"total": 1, "page": 1, "size": 25, "items": [PAIR_EXAMPLE]},
                    errors=("422 invalid_choice/kind", "422 invalid_choice/status", "422 invalid_value/page"),
                ),
                Op(
                    "GET /api/v1/crm/leads/<int:no>/duplicates",
                    "List the possible duplicates of a lead",
                    "The open pairs of the lead, as the other lead of each (best first), for the lead form. Only the "
                    "leads of the caller's branches and record scope. Permission crm.pipeline:view, feature crm.advanced.",
                    path_params={"no": "The lead number."},
                    response={
                        "items": [
                            {
                                "iNo": 31,
                                "cName": "Plant bis",
                                "cEmail": "a@b.ca",
                                "dScore": "1.00",
                                "reasons": ["email"],
                            }
                        ]
                    },
                    errors=("404 not_found",),
                ),
                Op(
                    "POST /api/v1/crm/duplicates/scan",
                    "Look for duplicates among the customers",
                    "Compares the active customers (normalized name, e-mail, phone, NEQ / business number) and flags "
                    "the new pairs; a dismissed pair is not flagged again. Nothing is merged. The answer counts only the "
                    "pairs whose two customers are in the caller's record scope.",
                    params=(IDEMPOTENCY_KEY,),
                    response={"found": 4, "flagged": 2},
                    errors=IDEMPOTENCY_ERRORS,
                ),
                Op(
                    "POST /api/v1/crm/duplicates/<int:cand_id>/dismiss",
                    "Dismiss a pair",
                    "Not the same: the pair leaves the review list and is not flagged again.",
                    path_params=CAND,
                    params=(IDEMPOTENCY_KEY,),
                    response={**PAIR_EXAMPLE, "cStatus": "dismissed", "cDecidedBy": "mbenali"},
                    errors=("404 not_found", "409 invalid_status/cStatus", *IDEMPOTENCY_ERRORS),
                ),
                Op(
                    "GET /api/v1/customers/<code>/merge-preview",
                    "Preview a merge of customers",
                    "Field by field, the value of each customer and the one kept by default (the master's, else the "
                    "first one filled), what moves to the master (contacts, ship-to addresses, leads, activities, "
                    "messages, open quotes (draft, pending, approved: they keep their prices and place of delivery, their "
                    "taxes are calculated again for the master, and an approved one whose amounts change is a draft "
                    "again), draft invoices) and what stays (issued invoices, quotes already sent), "
                    "and the versions to send back.",
                    path_params={"code": "The customer kept (the master)."},
                    params=(P("others", "The customers merged into it, comma-separated (10 at most).", required=True),),
                    response=PREVIEW_EXAMPLE,
                    errors=MERGE_CODES,
                ),
                Op(
                    "POST /api/v1/customers/merge",
                    "Merge customers",
                    "In one transaction: the master keeps its code and id and takes the values chosen (`fields`: "
                    "`{field: code of the customer whose value is kept}`; not sent: the preview's choice), the "
                    "children move to it, the others are archived with `cMergedInto` = the master (their issued "
                    "documents stay with them); audited and written on both records. `versions` (from the preview) "
                    "is required: a customer changed since, 409 `stale_version` (`detail` = code:version). The same "
                    "merge again answers the master (`lReplayed` true).",
                    params=(IDEMPOTENCY_KEY,),
                    body=obj(
                        {
                            "master": "string The customer kept.",
                            "others": {"type": "array", "items": {"type": "string"}},
                            "fields": {"type": "object", "additionalProperties": {"type": "string"}},
                            "versions": {"type": "object", "additionalProperties": {"type": "integer"}},
                        },
                        ("master", "others", "versions"),
                    ),
                    response={"master": {"cCode": "C0012", "iVersion": 4}, "merged": ["C0098"], "lReplayed": False},
                    errors=(
                        *MERGE_CODES,
                        "422 required/versions",
                        "422 invalid_value/versions",
                        "409 stale_version/versions",
                        "422 invalid_choice/fields",
                        "422 invalid_value/fields",
                        *IDEMPOTENCY_ERRORS,
                    ),
                ),
            ],
        )
    ]
