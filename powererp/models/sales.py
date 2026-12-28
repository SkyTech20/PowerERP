"""Sales tables, step by step (V1 to V6).

V1: the company profile (one row: the header of the invoices) and the customers, with their ship-to addresses and
contacts (child tables customers_addresses, customers_contacts).
V2: the price lists, with their prices by product and quantity (price_lists_lines) and their discounts by
product category (price_lists_discounts); a customer points to its price list.
V3: the sales invoices (drafts), with their lines and their taxes by tax code (sales_invoices_taxes).
V4: posting: what went out of the stock for each line (sales_invoices_allocations); the first invoice number
(company_profile.iInvoiceStart).
V6: the credit notes are sales invoices of type "credit" (cType, cOrigInvoice; lines: iOrigLine, lReturn).
A number is given once per type (uq_sales_invoices_number, migration 0036); a posted one keeps what it printed
(snapshot, docs/decisions/0017).
Sales v2 (decision 0041 §7, migration 0053): the currencies (iDecimals) and the payment terms masters; the invoices
get cCurrency, dDueDate and iVersion.
Customers v2 (docs/decisions/0041 section 2.2, migration 0056): status, currency, external id (unique per company
when not empty, on its generated external_id_ci), salesperson / team (record scope), credit fields, the normalized
e-mail and name of the duplicate detection (a trigram GIN index on name_norm, pg_trgm), iVersion; the contacts get a
stable uid (unique), billing / purchasing / primary flags.
"""

from sqlalchemy import DefaultClause, Index

from .. import schemas as S
from .master import SPECS, TableSpec, ci_column, register_specs

register_specs(
    TableSpec("company_profile", S.COMPANY_PROFILE, extra=S.COMPANY_PROFILE_EXTRA),
    TableSpec(
        "price_lists",
        S.PRICE_LIST,
        order=("cCode",),
        line_schema=S.PRICE_LIST_LINE,
        children={"discounts": S.PRICE_LIST_DISCOUNT},
    ),
    TableSpec(
        "sales_invoices",
        S.SALES_INVOICE,
        keys=("iNo",),
        order=("iNo",),
        extra=S.SALES_INVOICE_EXTRA,
        line_schema=S.SALES_INVOICE_LINE,
        children={"taxes": S.SALES_INVOICE_TAX, "allocations": S.SALES_INVOICE_ALLOC},
        sparse=("snapshot",),
        branch=True,
    ),
    TableSpec(
        "customers",
        S.CUSTOMER,
        order=("cCode",),
        extra=S.CUSTOMER_EXTRA,
        children={"addresses": S.CUSTOMER_ADDRESS, "contacts": S.CUSTOMER_CONTACT},
    ),
    TableSpec("currencies", S.CURRENCY, order=("cCode",)),
    TableSpec("payment_terms", S.PAYMENT_TERM, order=("cCode",)),
)

SPECS["company_profile"].table.c.version.server_default = DefaultClause("1")  # the first version (migration 0073)

_customers = SPECS["customers"].table
_customers.append_column(ci_column("external_id"))
Index(
    "uq_customers_external_id",
    _customers.c.company_id,
    _customers.c.external_id_ci,
    unique=True,
    postgresql_where=_customers.c.external_id != "",
)
Index(
    "ix_customers_email_norm",
    _customers.c.company_id,
    _customers.c.email_norm,
    postgresql_where=_customers.c.email_norm != "",
)
# the duplicate detection of the import (0041 §2.4, migration 0059): the same phone, the same NEQ / business number
Index(
    "ix_customers_phone_norm",
    _customers.c.company_id,
    _customers.c.phone_norm,
    postgresql_where=_customers.c.phone_norm != "",
)
Index(
    "ix_customers_business_no_norm",
    _customers.c.company_id,
    _customers.c.business_no_norm,
    postgresql_where=_customers.c.business_no_norm != "",
)
Index(
    "ix_customers_name_trgm",
    _customers.c.name_norm,
    postgresql_using="gin",
    postgresql_ops={"name_norm": "gin_trgm_ops"},
)
_contacts = SPECS["customers"].child_tables["contacts"]
# the uid is a UUID: unique over every company (the child tables have no company_id)
Index("uq_customers_contacts_uid", _contacts.c.uid, unique=True, postgresql_where=_contacts.c.uid != "")

_invoices = SPECS["sales_invoices"].table
# two posts of the same number (two requests, a sequence put back) are refused by the database
Index(
    "uq_sales_invoices_number",
    _invoices.c.company_id,
    _invoices.c.type,
    _invoices.c.invoice_no,
    unique=True,
    postgresql_where=_invoices.c.invoice_no != "",
)
