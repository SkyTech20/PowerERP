"""Purchasing tables (phase R2): purchase orders, receptions, supplier invoices, each with its lines.

PowerWARE (and so SkyAI) sees a purchase order as two records: its detail (getPODetails.p: ttPOheader +
ttPOdetail) and, while it is not fully invoiced, an "unbilled" record (getUnbilledPO.p). Here a purchase order
is one row with two flags, has_detail and unbilled, and the fields of both records; receptions likewise
(getReceivingDetails.p / getUnbilledReceiving.p). powererp.purchasing rebuilds the PowerWARE records from them.

Field maps: PowerWARE / API key -> (column, kind). Kinds: s = TEXT, d = NUMERIC (keeps the scale), date = DATE,
b = BOOLEAN, ts = TIMESTAMP. Every mapped column is nullable: NULL means the record did not have that key. Keys that are not
mapped are kept in the JSONB column `extra`, so nothing sent by SkyAI or found in older data is lost.
Each purchase order, reception and supplier invoice belongs to a branch of its company (branch_id, migration 0045,
docs/decisions/0038): the branch the document was made in.
`version` (the API's iVersion, docs/decisions/0047): 1 at creation, + 1 on each change of the document. The billing flags
(unbilled) are not a change of the document: they do not count.
"""

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    Table,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB

from ..database import Base
from .master import branch_columns, ci_column

_TYPES = {"s": Text, "d": Numeric, "date": Date, "b": Boolean, "ts": DateTime}

# ------------------------------------------------------------------ purchase orders
PO_DOC = {"COMPANY": ("pw_company", "s")}
PO_HEADER = {
    "cSupplierCode": ("supplier_code", "s"),
    "cSupplierName": ("supplier_name", "s"),
    "cBuyerCode": ("buyer_code", "s"),
    "cBuyerName": ("buyer_name", "s"),
    "cApplicantCode": ("applicant_code", "s"),
    "dOrderDate": ("order_date", "date"),
    "dDueDate": ("due_date", "date"),
    "cReference": ("reference", "s"),
    "cSource": ("source", "s"),
    "dSubTotal": ("sub_total", "d"),
    "dFreight": ("freight", "d"),
    "dGST": ("gst", "d"),
    "dPST": ("pst", "d"),
    "dTotalAmount": ("total_amount", "d"),
    # docs/decisions/0047; the PowerWARE feeds do not send them (_PO_HEADER_KEYS)
    "cDevise": ("currency", "s"),  # of the prices; NULL: a PO older than the column (currency not known)
    "lClosed": ("closed", "b"),  # the rest will not be received: no longer on order
    "cClosedReason": ("closed_reason", "s"),  # who closed it: CLOSED_BY_USER or AUTO_CLOSED (purchasing/services.py)
}
PO_UNBILLED = {
    "COMPANY": ("unb_pw_company", "s"),
    "dCreationDate": ("creation_date", "date"),
    "cSupplierCode": ("unb_supplier_code", "s"),
    "cSupplierName": ("unb_supplier_name", "s"),
    "lBlanketOrder": ("blanket_order", "b"),
}
PO_LINE = {
    "cUnique": ("line_ref", "s"),
    "cProductcode": ("product_code", "s"),
    "cProductDesc": ("product_desc", "s"),
    "dQuantity": ("quantity", "d"),
    "dUnitCost": ("unit_cost", "d"),
    "dSubTotal": ("sub_total", "d"),
    "dTotalAmount": ("total_amount", "d"),
    "dFreight": ("freight", "d"),
    "dGST": ("gst", "d"),
    "dPST": ("pst", "d"),
    # the accounting of the line (docs/decisions/0026); getPODetails.p does not send them (_PO_DETAIL_KEYS)
    "cGL": ("gl_account", "s"),
    "cCC1": ("cc1", "s"),
    "cCC2": ("cc2", "s"),
    "cProject": ("project", "s"),
}

# ------------------------------------------------------------------ receptions
REC_DOC = {
    "COMPANY": ("pw_company", "s"),
    "DateReception": ("reception_date", "date"),
    "Fournisseur": ("supplier_name", "s"),
    "CodeFournisseur": ("supplier_code", "s"),
    "NoBonCommande": ("po_no", "s"),
    "Statut": ("status", "s"),
    "Entrepot": ("warehouse", "s"),
    "MontantTotal": ("total_amount", "d"),
    "ResponsableReception": ("received_by", "s"),
    "Commentaires": ("comments", "s"),
    "SousTotal": ("sub_total", "d"),
    "Transport": ("freight", "d"),
    "TPS": ("gst", "d"),
    "TVQ": ("pst", "d"),
    # company currency for 1 unit of the reception's currency (Devise); needed to post a reception in another
    # currency into the stock (docs/decisions/0007)
    "dTauxChange": ("exchange_rate", "d"),
    # entry into the stock (powererp.modules.purchasing.receiving): the IN movements are documents REC <number>
    "lStockPosted": ("stock_posted", "b"),
    "dStockPosted": ("stock_posted_at", "ts"),
    "cStockPostedBy": ("stock_posted_by", "s"),
}
REC_UNBILLED = {
    "COMPANY": ("unb_pw_company", "s"),
    "DateReception": ("unb_reception_date", "date"),
    "NoBonCommande": ("unb_po_no", "s"),
    "Fournisseur": ("unb_supplier_name", "s"),
    "CodeFournisseur": ("unb_supplier_code", "s"),
    "MontantRecu": ("amount_received", "d"),
    "StatutFacturation": ("billing_status", "s"),
    "JoursEnAttente": ("days_waiting", "s"),
    "ResponsableFacturation": ("billing_owner", "s"),
    "PrioriteFacturation": ("billing_priority", "s"),
    "Devise": ("currency", "s"),
    "Entrepot": ("unb_warehouse", "s"),
    "TypeReception": ("reception_type", "s"),
}
REC_LINE = {
    "CodeArticle": ("item_code", "s"),
    "Description": ("description", "s"),
    "QuantiteCommandee": ("qty_ordered", "d"),
    "QuantiteRecue": ("qty_received", "d"),
    "PrixUnitaire": ("unit_price", "d"),
    "Devise": ("currency", "s"),
    "dTotalAmount": ("total_amount", "d"),
    "dUnitCost": ("unit_cost", "d"),
    "dSubTotal": ("sub_total", "d"),
    "dFreight": ("freight", "d"),
    "dGST": ("gst", "d"),
    "dPST": ("pst", "d"),
    "cGL": ("gl_account", "s"),
    "cCC1": ("cc1", "s"),
    "cCC2": ("cc2", "s"),
    "cProject": ("project", "s"),  # docs/decisions/0026; getReceivingDetails.p does not send it
    # where and how the line went into the stock: location, lot (ours), the supplier's lot, serial number, expiry
    "cLocation": ("location", "s"),
    "cLot": ("lot", "s"),
    "cSupplierLot": ("supplier_lot", "s"),
    "cSerial": ("serial", "s"),
    "dExpiry": ("expiry", "date"),
}

# ------------------------------------------------------------------ supplier invoices
INV_DOC = {
    "cNoFourn": ("supplier_code", "s"),
    "cNomFourn": ("supplier_name", "s"),
    "cNoFacture": ("invoice_number", "s"),
    "dDateFacture": ("invoice_date", "date"),
    "cNoCommAch": ("po_no", "s"),
    "cDevise": ("currency", "s"),
    "cStatut": ("status", "s"),
    "cSource": ("source", "s"),
    "dTransport": ("freight", "d"),
    "dTotalTPS": ("gst", "d"),
    "dTotalTVP": ("pst", "d"),
    "dSousTotal": ("sub_total", "d"),
    "dTotalFacture": ("total", "d"),
}
INV_LINE = {
    "cCodeProduit": ("product_code", "s"),
    "cDescription": ("description", "s"),
    "dQuantite": ("quantity", "d"),
    "dCoutUnitaire": ("unit_cost", "d"),
    "dMontant": ("amount", "d"),
    "cGL": ("gl_account", "s"),
    "cCC1": ("cc1", "s"),
    "cCC2": ("cc2", "s"),
    "cProject": ("project", "s"),  # docs/decisions/0026
    "iNoReception": ("reception_no", "s"),
}


def _cols(*maps):
    seen: set[str] = set()
    out: list[Column] = []
    for m in maps:
        for col, kind in m.values():
            if col not in seen:
                seen.add(col)
                out.append(Column(col, _TYPES[kind], nullable=True))
    return out


def _version():
    return Column("version", Integer, nullable=False, server_default="1")


def _doc_table(name, key_col, maps):
    return Table(
        name,
        Base.metadata,
        Column("id", BigInteger, primary_key=True, autoincrement=True),
        Column("company_id", BigInteger, ForeignKey("companies.id"), nullable=False, index=True),
        Column(key_col, Text, nullable=False),
        *maps,
        Column("extra", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
        Index(f"uq_{name}_key", "company_id", key_col, unique=True),
        *branch_columns(name),
    )


def _line_table(name, parent, maps):
    return Table(
        name,
        Base.metadata,
        Column("id", BigInteger, primary_key=True, autoincrement=True),
        Column("parent_id", BigInteger, ForeignKey(f"{parent}.id", ondelete="CASCADE"), nullable=False, index=True),
        Column("line_no", Integer, nullable=False),
        *maps,
        Column("extra", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    )


purchase_orders = _doc_table(
    "purchase_orders",
    "po_no",
    [
        Column("has_detail", Boolean, nullable=False, server_default="false"),
        Column("unbilled", Boolean, nullable=False, server_default="false"),
        # position in the unbilled list (getUnbilledPO.p / getUnbilledReceiving.p keep the order they were added in)
        Column("unbilled_order", BigInteger, nullable=True),
        _version(),
        *_cols(PO_DOC, PO_HEADER, PO_UNBILLED),
    ],
)
purchase_order_lines = _line_table("purchase_order_lines", "purchase_orders", _cols(PO_LINE))

receptions = _doc_table(
    "receptions",
    "reception_no",
    [
        Column("has_detail", Boolean, nullable=False, server_default="false"),
        Column("unbilled", Boolean, nullable=False, server_default="false"),
        # position in the unbilled list (getUnbilledPO.p / getUnbilledReceiving.p keep the order they were added in)
        Column("unbilled_order", BigInteger, nullable=True),
        _version(),
        *_cols(REC_DOC, REC_UNBILLED),
    ],
)
# the receptions of a PO: what is billed, received and on order
Index("ix_receptions_po", receptions.c.company_id, receptions.c.po_no)
reception_lines = _line_table("reception_lines", "receptions", _cols(REC_LINE))

# invoice_no is the number shown in the ERP (/api/invoices/<no>), from doc_sequences ("AP_INVOICE")
ap_invoices = Table(
    "ap_invoices",
    Base.metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("company_id", BigInteger, ForeignKey("companies.id"), nullable=False, index=True),
    Column("invoice_no", Integer, nullable=False),
    _version(),
    *_cols(INV_DOC),
    Column("extra", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    # generated lower() of the supplier and its number: the duplicate check under row-level security (0038 §2)
    ci_column("supplier_code"),
    ci_column("invoice_number"),
    *branch_columns("ap_invoices"),
    Index("uq_ap_invoices_no", "company_id", "invoice_no", unique=True),
    Index(  # unique since 0036: SkyAI retries never create the same supplier invoice twice
        "ix_ap_invoices_supplier_number",
        "company_id",
        "supplier_code_ci",
        "invoice_number_ci",
        unique=True,
        # an invoice without a supplier or a number (NULL / "") is not a duplicate of another one
        postgresql_where=text("supplier_code IS NOT NULL AND invoice_number IS NOT NULL AND invoice_number <> ''"),
    ),
)
ap_invoice_lines = _line_table("ap_invoice_lines", "ap_invoices", _cols(INV_LINE))

# The purchase price variance (decision 0025): one row per piece of a posted supplier invoice line on a reception line
# put in the stock (invoice line x reception line). What is still on hand absorbs the difference in the average cost
# (stock_amount); the rest, the goods already gone (or all of it for a standard-cost product), is the variance
# (amount); amount + stock_amount = total_diff. The rows are written once, when the invoice is posted (or when its
# reception is put in the stock after it), and never changed; qty also says how much of the reception line was
# adjusted already (a second invoice of the same line takes what is left).
purchase_price_variances = Table(
    "purchase_price_variances",
    Base.metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("company_id", BigInteger, ForeignKey("companies.id"), nullable=False),
    Column("invoice_id", BigInteger, ForeignKey("ap_invoices.id", ondelete="RESTRICT"), nullable=False),
    Column("invoice_no", Integer, nullable=False),  # the ERP number of the invoice (/api/invoices/<no>)
    Column("invoice_number", Text, nullable=True),  # the supplier's number (cNoFacture)
    Column("invoice_line", Integer, nullable=False),  # no FK: the lines are written again on Posted -> Paid
    Column("reception_no", Text, nullable=False),
    Column("reception_line", Integer, nullable=False),
    Column("product", Text, nullable=False),
    Column("supplier_code", Text, nullable=True),
    Column("cost_method", Text, nullable=False),
    Column("qty", Numeric, nullable=False),
    Column("invoice_price", Numeric, nullable=False),  # in the invoice's currency
    Column("currency", Text, nullable=True),
    Column("exchange_rate", Numeric, nullable=False),
    Column("invoice_unit_cost", Numeric, nullable=False),  # company currency: the new last cost
    Column("booked_unit_cost", Numeric, nullable=False),  # the cost the reception put in the stock
    Column("unit_diff", Numeric, nullable=False),
    Column("total_diff", Numeric, nullable=False),
    Column("stock_qty", Numeric, nullable=False),
    Column("stock_amount", Numeric, nullable=False),
    Column("amount", Numeric, nullable=False),
    Column("gl_account", Text, nullable=True),
    Column("cc1", Text, nullable=True),
    Column("cc2", Text, nullable=True),
    Column("avg_before", Numeric, nullable=True),
    Column("avg_after", Numeric, nullable=True),
    Column("movement_no", BigInteger, nullable=True),  # the VAL movement (none when nothing changed)
    Column("invoice_date", Date, nullable=False),
    Column("posted_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("user", Text, nullable=False),
    CheckConstraint("cost_method IN ('avg', 'std')", name="ck_ppv_cost_method"),
    CheckConstraint("qty > 0", name="ck_ppv_qty"),
    Index("uq_ppv_piece", "invoice_id", "invoice_line", "reception_no", "reception_line", unique=True),
    Index("ix_ppv_reception", "company_id", "reception_no", "reception_line"),
    Index("ix_ppv_period", "company_id", "invoice_date"),
    ci_column("supplier_code"),  # generated lower(supplier_code): row-level security, docs/decisions/0038 §2
    Index("ix_ppv_supplier", "company_id", "supplier_code_ci", "invoice_date"),
)
