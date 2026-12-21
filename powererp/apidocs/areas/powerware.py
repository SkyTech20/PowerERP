"""The PowerWARE-compatible services SkyAI calls (/cgi-bin/.../SkyAI/*.p), in a group of their own.

They keep the PowerWARE contract (decisions 0005, 0014): XML answers, French messages, and the invoice services answer
200 with a ttError when the invoice is refused. Their field names (cCode, ttPOheader, cNoCommAch...) are a contract:
never rename them.
"""

from __future__ import annotations

from ..builder import PW_GROUP
from ..model import JSON, XML, Area, Op, P, Resp, load_examples, obj

PW = "/cgi-bin/cgiip.exe/WService=wsbroker1/wm/custom/vol100/SkyAI"
COMPANY = P("COMPANY", "The company code (`MA2` in the demo data). Required.", required=True, example="MA2")
FRENCH = {"type": "object", "properties": {"error": {"type": "string", "description": "A message in French."}}}


def _french(status: int, description: str, message: str) -> Resp:
    return Resp(status, description, {"error": message}, schema=FRENCH)


COMPANY_MISSING = _french(400, "`COMPANY` (or another required parameter) is missing.", "Paramètre COMPANY requis")


def _tt_error(supplier: str, number: str, day: str, message: str) -> str:
    return (
        '<?xml version="1.0"?>\n<dsOutput xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">\n    <ttError>\n'
        f"        <cNoFourn>{supplier}</cNoFourn>\n        <cNoFacture>{number}</cNoFacture>\n"
        f"        <dDateFacture>{day}</dDateFacture>\n        <cErreur>{message}</cErreur>\n    </ttError>\n</dsOutput>"
    )


def _invoice(name: str, summary: str, description: str, refused: str) -> Op:
    return Op(
        f"POST {PW}/{name}",
        summary,
        description
        + "\n\nThe answer is always 200 (the PowerWARE contract): `dsOutput` with `ttInvoice` when the invoice is "
        "created, with `ttError` / `cErreur` when it is refused (a French message: duplicate invoice, unknown "
        "supplier or PO, invalid XML...). Nothing is saved when it is refused. A duplicate is the same supplier "
        "(`cNoFourn`) and invoice number (`cNoFacture`) as an invoice already saved (`Facture existante`); any other "
        "number, whatever its text, is checked and created normally.",
        body={"type": "string", "description": "XML `dsInput`: one `ttInputHD` and its `ttInputDT` lines."},
        body_media=XML,
        media=XML,
        response_schema={"type": "string", "description": "XML `dsOutput` (`ttInvoice` or `ttError`)."},
        more_examples={"refused (ttError)": refused},
    )


def areas() -> list[Area]:
    ex = load_examples("powerware")
    return [
        Area(
            "PowerWARE services",
            "The PowerWARE web services SkyAI reads and writes (purchase orders, receptions, GL accounts, supplier "
            "invoices), answered by PowerERP with the same contract: the same paths, parameters and field names, "
            "XML answers, French messages. Authenticated with `X-API-Key` (`ERP_API_KEY`) or an Agent Key; a "
            "session cookie does not open them. A missing parameter answers a JSON "
            '`{"error": "<French message>"}` (400), an unknown record 404 the same way, and an unexpected error '
            'inside a read service a JSON `{"error": "Erreur lors de ..."}` with 500 (the cause is in the server '
            "log). An error raised outside the service (rare) answers an XML `ttError` "
            "(`<dsOutput><ttError><cErreur>code</cErreur></ttError></dsOutput>`). The invoice services answer 200 "
            "with a `ttError` when they refuse an invoice.",
            [
                Op(
                    f"GET {PW}/getGLaccounts.p",
                    "GL accounts and cost centers",
                    "The GL accounts and cost centers, as XML `dsGLCC` (`ttGL`, `ttCC`); as JSON "
                    "(`gl_accounts`, `cost_centers`) with `format=json` or `Accept: application/json`.",
                    params=(
                        COMPANY,
                        P("CC1", "Only the cost centers of this department."),
                        P("format", "`json`: answer JSON.", enum=("json",)),
                    ),
                    media=XML,
                    response_schema={"type": "string"},
                    responses=(
                        COMPANY_MISSING,
                        _french(404, "No account at all.", "Aucun compte GL trouvé"),
                        _french(
                            500,
                            "Unexpected error inside the service (the cause is in the server log).",
                            "Erreur lors de la récupération des comptes GL",
                        ),
                    ),
                ),
                Op(
                    f"GET {PW}/getSupplierTerm.p",
                    "Suppliers and payment terms",
                    "The suppliers with their payment terms, as XML (`ttSupplier`).",
                    params=(
                        COMPANY,
                        P("SupplierCode", "Only this supplier.", example="TECBUR"),
                        P("TermCode", "Only the suppliers with these terms."),
                    ),
                    media=XML,
                    response_schema={"type": "string"},
                    responses=(
                        COMPANY_MISSING,
                        _french(404, "No supplier matches.", "Aucun fournisseur trouvé avec le code XYZ"),
                        _french(
                            500,
                            "Unexpected error inside the service (the cause is in the server log).",
                            "Erreur lors de la récupération des termes fournisseurs",
                        ),
                    ),
                ),
                Op(
                    f"GET {PW}/getUnbilledPO.p",
                    "Unbilled purchase orders",
                    "The purchase orders not fully invoiced, as XML `dsPO` (`ttPO`). An empty `dsPO` when there is "
                    "none.",
                    params=(COMPANY, P("Supplier", "Only the POs of this supplier.")),
                    media=XML,
                    response_schema={"type": "string"},
                    responses=(
                        COMPANY_MISSING,
                        _french(
                            500,
                            "Unexpected error inside the service (the cause is in the server log).",
                            "Erreur lors de la récupération des bons de commande non facturés",
                        ),
                    ),
                ),
                Op(
                    f"GET {PW}/getPODetails.p",
                    "Purchase order details",
                    "One purchase order as XML `dsPOdetail`: its schema, `ttPOheader` and the `ttPOdetail` lines.",
                    params=(COMPANY, P("PO", "The PO number.", required=True, example="500101")),
                    media=XML,
                    response_schema={"type": "string"},
                    responses=(
                        _french(400, "`COMPANY` or `PO` is missing.", "Paramètre PO requis"),
                        _french(
                            404,
                            "No such PO for this company.",
                            "Bon de commande 999999 non trouvé pour la compagnie MA2",
                        ),
                        _french(
                            500,
                            "Unexpected error inside the service (the cause is in the server log).",
                            "Erreur lors de la récupération des détails du bon de commande",
                        ),
                    ),
                ),
                Op(
                    f"GET {PW}/getUnbilledReceiving.p",
                    "Unbilled receptions",
                    "The receptions not invoiced, as XML `dsReceiving` (`ttReceiving`).",
                    params=(COMPANY,),
                    media=XML,
                    response_schema={"type": "string"},
                    responses=(
                        COMPANY_MISSING,
                        _french(
                            404, "No unbilled reception.", "Aucune réception non facturée trouvée pour la compagnie MA2"
                        ),
                        _french(
                            500,
                            "Unexpected error inside the service (the cause is in the server log).",
                            "Erreur lors de la récupération des réceptions non facturées",
                        ),
                    ),
                ),
                Op(
                    f"GET {PW}/getReceivingDetails.p",
                    "Reception details",
                    "One reception as XML `dsReceiving`, with its lines.",
                    params=(COMPANY, P("NoReception", "The reception number.", required=True, example="600001")),
                    media=XML,
                    response_schema={"type": "string"},
                    responses=(
                        _french(400, "`COMPANY` or `NoReception` is missing.", "Paramètre NoReception requis"),
                        _french(
                            404,
                            "No such reception for this company.",
                            "Réception 999999 non trouvée pour la compagnie MA2",
                        ),
                        _french(
                            500,
                            "Unexpected error inside the service (the cause is in the server log).",
                            "Erreur lors de la récupération des détails de réception",
                        ),
                    ),
                ),
                Op(
                    f"GET {PW}/getStats.p",
                    "SkyAI statistics",
                    "Counts for the SkyAI dashboard (unbilled POs and receptions, suppliers), as XML. `COMPANY` is "
                    "`MA2` when not sent.",
                    params=(P("COMPANY", "The company code (`MA2` by default).", example="MA2"),),
                    media=XML,
                    response_schema={"type": "string"},
                    responses=(
                        _french(
                            500,
                            "Unexpected error inside the service (the cause is in the server log).",
                            "Erreur lors du calcul des statistiques",
                        ),
                    ),
                ),
                _invoice(
                    "apInvoiceNoPO.p",
                    "Create an invoice without PO",
                    "Creates a supplier invoice coded to GL accounts: `ttInputHD` (supplier, number, date, totals) "
                    "and `ttInputDT` lines with `cGL`, `cCC1`, `cCC2` and the amount.",
                    _tt_error("BUREXP", "BE-77001", "2026-12-21", "Facture existante"),
                ),
                _invoice(
                    "apInvoiceWithPO.p",
                    "Create an invoice with PO",
                    "Creates a supplier invoice of a PO: `ttInputHD` with `cNoCommAch`, and `ttInputDT` lines with "
                    "the product, quantity, unit cost and the reception billed (`iNoReception`). The lines are "
                    "matched to the PO and the receptions.",
                    _tt_error("TECBUR", "TB-77002", "2026-12-21", "Facture existante"),
                ),
                Op(
                    f"POST {PW}/apCreatePO.p",
                    "Create a PO from a requisition",
                    "Creates a purchase order from a SkyAI requisition (JSON). Idempotent per `requisitionNumber` and "
                    "supplier: sent again, it answers the PO already made with 200 and `alreadyExisted: true`. A line "
                    "without `unitCost` takes the last price paid to the supplier.",
                    status=201,
                    body=obj(
                        {
                            "supplierCode": "string",
                            "requisitionNumber": "string",
                            "buyerCode": "string The supplier's buyer when empty.",
                            "requester": "string",
                            "requiredDate": "date",
                            "lines": {
                                "type": "array",
                                "items": obj(
                                    {
                                        "productCode": "string",
                                        "description": "string",
                                        "quantity": "number",
                                        "unitCost": "number",
                                    }
                                ),
                            },
                        },
                        ("supplierCode", "lines"),
                    ),
                    responses=(
                        Resp(
                            200,
                            "The requisition was already made into a PO: that PO.",
                            {
                                "alreadyExisted": True,
                                "cPO": "500902",
                                "dTotalAmount": "258.69",
                                "status": "ok",
                                "supplierCode": "TECBUR",
                            },
                            media=JSON,
                        ),
                        Resp(
                            400,
                            "Refused: no JSON body, unknown supplier, no lines.",
                            {"status": "error", "error": "unknown supplier XYZ"},
                            schema={
                                "type": "object",
                                "properties": {"status": {"const": "error"}, "error": {"type": "string"}},
                            },
                        ),
                    ),
                ),
            ],
            group=PW_GROUP,
            examples=ex,
        ),
    ]
