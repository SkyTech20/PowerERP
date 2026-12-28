"""The general ledger, the suppliers, the purchasing documents (purchase orders, receptions, supplier invoices) and the
taxes."""

from __future__ import annotations

from ..model import IF_MATCH, VERSION_ERRORS, Area, Op, P, crud, load_examples, obj

LINES = {"type": "array", "items": {"type": "object"}}

PO_BODY = obj(
    {
        "cPO": "string The PO number (digits; given by the ERP when left empty).",
        "cSupplierCode": "string",
        "dCreationDate": "date",
        "dDueDate": "date",
        "cBuyerCode": "string",
        "cReference": "string",
        "cDevise": "string Currency of the prices (CAD...); empty: the company's on a new PO, else the one saved.",
        "lClosed": "boolean The rest will not be received: it is no longer on order. Sent alone (with `iVersion`), only "
        "this flag changes.",
        "cClosedReason": "string Read only: who closed the rest: `user`, or the ERP (`migration`, `import`: nothing was put "
        "in the stock; it opens again when a reception of the PO changes).",
        "iVersion": "integer The version read (see `If-Match`).",
        "dFreight": "decimal",
        "lBlanketOrder": "boolean",
        "lines": {
            "type": "array",
            "items": obj(
                {
                    "cUnique": "string Line number.",
                    "cProductcode": "string",
                    "cProductDesc": "string",
                    "dQuantity": "decimal",
                    "dUnitCost": "decimal",
                    "cGL": "string",
                    "cCC1": "string",
                    "cCC2": "string",
                    "cProject": "string",
                }
            ),
        },
    },
    ("cSupplierCode",),
)
REC_BODY = obj(
    {
        "NoReception": "string The reception number (digits; given by the ERP when left empty).",
        "NoBonCommande": "string The PO received.",
        "CodeFournisseur": "string The supplier of the PO.",
        "DateReception": "date",
        "Devise": "string Currency (CAD...); empty on a new reception: the PO's.",
        "iVersion": "integer The version read (see `If-Match`).",
        "dTauxChange": "decimal Exchange rate of a foreign currency.",
        "Entrepot": "string The warehouse that receives.",
        "Transport": "decimal",
        "Commentaires": "string",
        "lines": {
            "type": "array",
            "items": obj(
                {
                    "CodeArticle": "string",
                    "Description": "string",
                    "QuantiteCommandee": "decimal",
                    "QuantiteRecue": "decimal",
                    "PrixUnitaire": "decimal",
                    "cLocation": "string",
                    "cLot": "string",
                    "cSupplierLot": "string",
                    "cSerial": "string",
                    "dExpiry": "date",
                }
            ),
        },
    },
    ("NoBonCommande",),
)
INV_BODY = obj(
    {
        "cNoFourn": "string The supplier.",
        "cNoFacture": "string The supplier's invoice number.",
        "dDateFacture": "date",
        "cNoCommAch": "string The PO billed (empty: an invoice without PO, coded to GL accounts).",
        "cDevise": "string Currency: the one of its receptions (else of its PO) to be posted.",
        "iVersion": "integer The version read (see `If-Match`).",
        "dTransport": "decimal",
        "dTotalTPS": "decimal GST of the invoice (the calculated one is dTotalTPSCalc).",
        "dTotalTVP": "decimal PST / QST of the invoice.",
        "cStatut": ("Draft", "Approved", "Posted", "Paid"),
        "lines": {
            "type": "array",
            "items": obj(
                {
                    "cCodeProduit": "string",
                    "cDescription": "string",
                    "dQuantite": "decimal",
                    "dCoutUnitaire": "decimal",
                    "iNoReception": "string The reception billed (an invoice with PO).",
                    "cGL": "string",
                    "cCC1": "string",
                    "cCC2": "string",
                    "cProject": "string",
                }
            ),
        },
    },
    ("cNoFourn", "cNoFacture", "dDateFacture"),
)
ACCOUNTING_ERRORS = (
    "422 unknown_gl/lines",
    "422 unknown_cc/lines",
    "422 cc_required/lines",
    "422 no_department/lines",
    "422 unknown_project/lines",
)


def areas() -> list[Area]:
    ledger, purchasing, taxes = (load_examples(n) for n in ("ledger", "purchasing", "taxes"))
    gl = crud(
        "/api/gl-accounts",
        "/api/gl-accounts/<code>",
        "a GL account",
        "GL accounts",
        description="The chart of accounts (*General ledger > GL accounts*). `lRequiresCC`: a line coded to this "
        "account needs a cost center.",
        body=obj(
            {
                "cCode": "string",
                "cDesc": "string French description.",
                "cDescEN": "string",
                "cType": ("asset", "liability", "equity", "revenue", "expense"),
                "lRequiresCC": "boolean",
                "lActive": "boolean",
            },
            ("cCode", "cDesc"),
        ),
        create_errors=("422 required/cDesc", "409 duplicate/cCode"),
    )
    cc = crud(
        "/api/cost-centers",
        "/api/cost-centers/<cc1>/<cc2>",
        "a cost center",
        "cost centers",
        description="Cost centers in two levels (*General ledger > Cost centers*): a department `cCC1` and its "
        "sub-departments `cCC2`.",
        body=obj(
            {
                "cCC1": "string Department.",
                "cCC2": "string Sub-department (empty for the department).",
                "cDesc": "string",
                "cDescEN": "string",
                "lActive": "boolean",
            },
            ("cCC1", "cDesc"),
        ),
        create_errors=("422 no_department/cCC1",),
        delete_errors=("409 in_use", "409 has_sub_departments"),
    )
    dept = [
        Op(
            op.key.replace("/<cc1>/<cc2>", "/<cc1>"),
            op.summary.replace("a cost center", "a department"),
            op.description + " This path is a department (`cCC2` empty).",
            body=op.body,
            errors=op.errors,
        )
        for op in cc[2:]
    ]
    projects = crud(
        "/api/projects",
        "/api/projects/<code>",
        "a project",
        "projects",
        description="Projects the purchase and sales lines can be coded to (*General ledger > Projects*).",
        body=obj({"cCode": "string", "cDesc": "string", "cDescEN": "string", "lActive": "boolean"}, ("cCode", "cDesc")),
    )
    suppliers = crud(
        "/api/suppliers",
        "/api/suppliers/<code>",
        "a supplier",
        "suppliers",
        description="The suppliers (*Purchasing > Suppliers*): address, tax numbers, payment terms, buyer. The field "
        "names are the PowerWARE ones SkyAI reads.",
        body=obj(
            {
                "cCode": "string",
                "cName": "string",
                "cAddress1": "string",
                "cAddress2": "string",
                "cCity": "string",
                "cProvince": "string",
                "cCountry": "string",
                "cZipCode": "string",
                "cTermCode": "string Payment terms.",
                "cCodeAch": "string Buyer.",
                "cNoTPS": "string GST number.",
                "cNoTVQ": "string QST number.",
                "iStatutAch": "integer 1 active, 0 inactive.",
                "iVersion": "integer The version read (see `If-Match`).",
            },
            ("cCode", "cName"),
        ),
        update_errors=VERSION_ERRORS,
    )
    return [
        Area(
            "General ledger",
            "The chart of accounts, the cost centers and the projects the documents are coded to.",
            [*gl, *cc, *dept, *projects],
            examples=ledger,
        ),
        Area(
            "Suppliers",
            "The suppliers of the company.",
            suppliers,
            examples=purchasing,
        ),
        Area(
            "Purchase orders",
            "Purchase orders (*Purchasing > Purchase orders*). The taxes are calculated from the tax groups of the "
            "supplier and the products. A PO that has a reception or an invoice keeps its supplier and lines.",
            [
                Op(
                    "GET /api/purchase-orders",
                    "List purchase orders",
                    "The POs without their lines.",
                    paged="list",
                    search=("cPO", "cSupplierCode", "cSupplierName", "cBuyerName"),
                ),
                Op(
                    "POST /api/purchase-orders/calc",
                    "Calculate a purchase order",
                    "The totals and taxes of a PO being edited, without saving it.",
                    body=PO_BODY,
                    errors=("422 unknown_ref/cSupplierCode", "422 negative/lines"),
                ),
                Op(
                    "POST /api/purchase-orders",
                    "Create a purchase order",
                    "Creates a PO. Answers it with its totals and taxes.",
                    status=201,
                    body=PO_BODY,
                    errors=(
                        "422 required/cSupplierCode",
                        "422 unknown_ref/cSupplierCode",
                        "422 invalid_value/cPO",
                        "422 invalid_value/cDevise",
                        "422 negative/lines",
                        *ACCOUNTING_ERRORS,
                        "409 duplicate/cPO",
                    ),
                ),
                Op(
                    "GET /api/purchase-orders/<cpo>",
                    "Read a purchase order",
                    "One PO with its lines.",
                    path_params={"cpo": "The PO number."},
                ),
                Op(
                    "PUT /api/purchase-orders/<cpo>",
                    "Update a purchase order",
                    "Changes the PO. The lines sent replace its lines. With `If-Match` (or `iVersion` in the body) the change is refused when the document changed since it was read.",
                    path_params={"cpo": "The PO number."},
                    params=(IF_MATCH,),
                    body=PO_BODY,
                    errors=(
                        "422 unknown_ref/cSupplierCode",
                        "422 negative/lines",
                        *ACCOUNTING_ERRORS,
                        "422 invalid_value/cDevise",
                        "409 po_in_use/lines",
                        "409 po_in_use/cSupplierCode",
                        "409 po_in_use/cDevise",
                        *VERSION_ERRORS,
                    ),
                ),
                Op(
                    "DELETE /api/purchase-orders/<cpo>",
                    "Delete a purchase order",
                    "Deletes a PO that no reception or invoice uses.",
                    path_params={"cpo": "The PO number."},
                    errors=("409 in_use",),
                ),
            ],
            examples=purchasing,
        ),
        Area(
            "Receptions",
            "The goods received for a PO (*Purchasing > Receptions*). Saving a reception does not move the stock: "
            "posting it does (one stock movement per line, at the PO price).",
            [
                Op(
                    "GET /api/receptions",
                    "List receptions",
                    "The receptions without their lines.",
                    paged="list",
                    search=("NoReception", "NoBonCommande", "CodeFournisseur", "Fournisseur"),
                ),
                Op(
                    "POST /api/receptions/calc",
                    "Calculate a reception",
                    "The totals and taxes of a reception being edited, without saving it.",
                    body=REC_BODY,
                ),
                Op(
                    "POST /api/receptions",
                    "Create a reception",
                    "Creates a reception of a PO.",
                    status=201,
                    body=REC_BODY,
                    errors=(
                        "422 unknown_ref/NoBonCommande",
                        "422 supplier_mismatch/CodeFournisseur",
                        "422 numeric/NoReception",
                        "422 positive/dTauxChange",
                        "422 negative/lines",
                        "409 duplicate/NoReception",
                    ),
                ),
                Op(
                    "GET /api/receptions/<no>",
                    "Read a reception",
                    "One reception with its lines and, once posted, its stock entries.",
                    path_params={"no": "The reception number."},
                ),
                Op(
                    "PUT /api/receptions/<no>",
                    "Update a reception",
                    "Changes a reception that is not posted. With `If-Match` (or `iVersion` in the body) the change is refused when the document changed since it was read.",
                    path_params={"no": "The reception number."},
                    params=(IF_MATCH,),
                    body=REC_BODY,
                    errors=(
                        "422 unknown_ref/NoBonCommande",
                        "422 supplier_mismatch/CodeFournisseur",
                        "422 negative/lines",
                        "409 posted",
                        "409 in_use",
                        "409 conflict/NoBonCommande",
                        *VERSION_ERRORS,
                    ),
                ),
                Op(
                    "DELETE /api/receptions/<no>",
                    "Delete a reception",
                    "Deletes a reception that is neither posted nor invoiced.",
                    path_params={"no": "The reception number."},
                    errors=("409 posted", "409 in_use", "409 conflict/NoBonCommande"),
                ),
                Op(
                    "POST /api/receptions/<no>/check",
                    "Check before posting",
                    "What posting would do: the stock `entries` (product, location, lot, quantity, unit cost), the "
                    "`problems` that stop it and the `warnings`. Changes nothing.",
                    path_params={"no": "The reception number."},
                ),
                Op(
                    "POST /api/receptions/<no>/post",
                    "Post to stock",
                    "Puts the goods in stock (one movement per line). Answers the reception with its `entries`. "
                    "A posted reception cannot change.",
                    path_params={"no": "The reception number."},
                    errors=(
                        "422 lot_required/cLot",
                        "422 serial_required/cSerial",
                        "422 unknown_ref",
                        "422 blocked_location",
                        "409 posted",
                    ),
                ),
            ],
            examples=purchasing,
        ),
        Area(
            "Supplier invoices",
            "Supplier invoices (*Purchasing > Supplier invoices*), with or without PO. An invoice with PO is "
            "matched three ways (PO, reception, invoice) within the price tolerance of the company profile. Posting "
            "it (`cStatut` `Posted`) adjusts the cost of the stock received.",
            [
                Op(
                    "GET /api/invoices",
                    "List supplier invoices",
                    "The invoices without their lines, with their number of lines.",
                    paged="list",
                    search=("cNoFacture", "cNoFourn", "cNomFourn", "cNoCommAch"),
                ),
                Op(
                    "GET /api/invoices/billable",
                    "Lines to bill",
                    "The lines of a PO (or of one of its receptions) not invoiced yet, ready to put on an invoice. "
                    "`inv`: an invoice being edited (its own lines count as not billed).",
                    params=(
                        P("po", "The PO.", required=True),
                        P("reception", "Only this reception of the PO."),
                        P("inv", "The id of the invoice being edited.", type="integer"),
                    ),
                    errors=(
                        "422 required/cNoCommAch",
                        "422 unknown_ref/cNoCommAch",
                        "422 unknown_reception/iNoReception",
                        "422 reception_po/iNoReception",
                    ),
                ),
                Op(
                    "POST /api/invoices/calc",
                    "Calculate a supplier invoice",
                    "The totals, the calculated taxes (`dTotalTPSCalc`, `dTotalTVPCalc`) and the match of each line, "
                    "without saving.",
                    body=INV_BODY,
                ),
                Op(
                    "POST /api/invoices",
                    "Create a supplier invoice",
                    "Creates an invoice (status `Draft`, or `Posted` when sent so). It bills the quantities of its lines; "
                    "without a PO, an invoice whose lines name the receptions of one PO takes that PO.",
                    status=201,
                    body=INV_BODY,
                    errors=(
                        "422 required/cNoFourn",
                        "422 unknown_ref/cNoCommAch",
                        "422 supplier_mismatch/cNoFourn",
                        "422 unknown_reception/lines",
                        "422 reception_supplier/lines",
                        "422 reception_po/lines",
                        "422 invalid_choice/cStatut",
                        *ACCOUNTING_ERRORS,
                        "409 reception_invoiced/lines",
                        "409 match_failed/lines",
                        "409 currency_mismatch/cDevise",
                        "409 duplicate/cNoFacture",
                    ),
                ),
                Op(
                    "GET /api/invoices/<int:inv_id>",
                    "Read a supplier invoice",
                    "One invoice with its lines, their match and the cost adjustments.",
                ),
                Op(
                    "PUT /api/invoices/<int:inv_id>",
                    "Update or post a supplier invoice",
                    "Changes a draft invoice; `cStatut` `Posted` posts it (the cost of the stock received is "
                    "adjusted). A posted invoice cannot change. With `If-Match` (or `iVersion` in the body) the change is "
                    "refused when the document changed since it was read.",
                    params=(IF_MATCH,),
                    body=INV_BODY,
                    errors=(
                        "422 invalid_choice/cStatut",
                        *ACCOUNTING_ERRORS,
                        "409 invalid_transition/cStatut",
                        "409 match_failed/lines",
                        "409 currency_mismatch/cDevise",
                        "409 posted/cStatut",
                        "409 duplicate/cNoFacture",
                        *VERSION_ERRORS,
                    ),
                ),
                Op(
                    "DELETE /api/invoices/<int:inv_id>",
                    "Delete a supplier invoice",
                    "Deletes a draft invoice.",
                    errors=("409 posted/cStatut",),
                ),
                Op(
                    "GET /api/invoices/price-variances",
                    "Purchase price variances",
                    "The posted invoice lines whose price differs from the cost the stock was received at, with the "
                    "part absorbed by the stock and the part expensed.",
                    params=(
                        P("from", "First invoice day.", type="date"),
                        P("to", "Last invoice day.", type="date"),
                        P("supplier", "Only this supplier."),
                    ),
                ),
                Op(
                    "GET /api/invoices/price-variances/export",
                    "Export price variances",
                    "The same report as a CSV file (UTF-8 with BOM, for Excel).",
                    params=(
                        P("from", "First invoice day.", type="date"),
                        P("to", "Last invoice day.", type="date"),
                        P("supplier", "Only this supplier."),
                        P("lang", "Column titles.", enum=("en", "fr")),
                    ),
                    media="text/csv",
                    response_description="The CSV file.",
                ),
            ],
            examples=purchasing,
        ),
        Area(
            "Taxes",
            "Tax codes (GST, QST, HST...) with their rates over time, and the tax groups that say which taxes apply "
            "(*Administration > Taxes*).",
            [
                *crud(
                    "/api/tax-codes",
                    "/api/tax-codes/<path:key>",
                    "a tax code",
                    "tax codes",
                    description="A tax code and its rates (`lines`: a rate from a start date).",
                    create_errors=("422 required/lines", "422 invalid_dates/lines"),
                ),
                *crud(
                    "/api/tax-groups",
                    "/api/tax-groups/<path:key>",
                    "a tax group",
                    "tax groups",
                    description="A tax group: its tax codes, in order (`lines`), and its treatment (taxable, "
                    "zero-rated, exempt).",
                    create_errors=("422 unknown_ref/lines",),
                ),
                Op(
                    "GET /api/tax-groups/<code>/calc",
                    "Calculate the taxes",
                    "The taxes of a group on an amount, at the rates of a day (today by default).",
                    path_params={"code": "The tax group."},
                    params=(
                        P("amount", "The amount before taxes.", type="number", required=True),
                        P("date", "The day of the rates.", type="date"),
                    ),
                    errors=("422 no_tax_rate/lines",),
                ),
            ],
            examples=taxes,
        ),
    ]
