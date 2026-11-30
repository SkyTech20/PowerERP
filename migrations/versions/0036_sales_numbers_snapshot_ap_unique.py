"""Sales invoices: one number per type (unique), the snapshot of what a posted invoice printed; supplier invoices:
one invoice per supplier and number (unique, ignoring case).

- uq_sales_invoices_number (company_id, type, invoice_no) WHERE invoice_no <> '': two posts can never give the
  same invoice or credit note number (decision 0003: the post locks the draft; this is the last guard).
- sales_invoices.snapshot (JSONB, empty for the invoices posted before): the customer, ship-to address, company
  header and tax labels / registration numbers printed when it was posted (decision 0017).
- ix_ap_invoices_supplier_number becomes unique: SkyAI retrying apInvoiceNoPO.p / apInvoiceWithPO.p can no longer
  create the same supplier invoice twice ("Facture existante"). Partial: an invoice without a supplier or without a
  number (NULL or '') is never a duplicate (like NULLs in a unique index; '' is not a number either).

Existing duplicates are never merged or renumbered (they are accounting documents): the migration stops and lists
them, to be fixed by hand (renumber or delete the extra copy), then the upgrade is run again.

Revision ID: 0036
Revises: 0034
Create Date: 2026-11-29
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0036"
down_revision = "0034"
branch_labels = None
depends_on = None


AP_NUMBERED = "supplier_code IS NOT NULL AND invoice_number IS NOT NULL AND invoice_number <> ''"


def _stop_on_duplicates(sql, what, fix):
    rows = op.get_bind().execute(sa.text(sql)).all()
    if rows:
        found = "; ".join(" / ".join(str(v) for v in r) for r in rows[:20])
        more = f" (first 20 of {len(rows)})" if len(rows) > 20 else ""
        raise RuntimeError(
            f"migration 0036 stopped, nothing was changed: {len(rows)} duplicate {what}{more}: {found}. "
            f"To fix: {fix} Then start the ERP again (or run alembic upgrade heads)."
        )


def upgrade():
    op.add_column("sales_invoices", sa.Column("snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=True))

    _stop_on_duplicates(
        "SELECT company_id, type, invoice_no, count(*) FROM sales_invoices WHERE invoice_no <> '' "
        "GROUP BY company_id, type, invoice_no HAVING count(*) > 1 ORDER BY 1, 2, 3",
        "sales invoice numbers (company_id / type / invoice_no / copies)",
        "in sales_invoices, give each extra copy another invoice_no (or delete the copy posted by mistake), so that "
        "(company_id, type, invoice_no) is unique for the non-empty numbers.",
    )
    op.create_index(
        "uq_sales_invoices_number",
        "sales_invoices",
        ["company_id", "type", "invoice_no"],
        unique=True,
        postgresql_where=sa.text("invoice_no <> ''"),
    )

    _stop_on_duplicates(
        "SELECT company_id, lower(supplier_code), lower(invoice_number), count(*) FROM ap_invoices "
        f"WHERE {AP_NUMBERED} GROUP BY 1, 2, 3 HAVING count(*) > 1 ORDER BY 1, 2, 3",
        "supplier invoices (company_id / supplier_code / invoice_number ignoring case / copies)",
        "in ap_invoices, change the invoice_number of each extra copy (e.g. add -2) or delete the duplicate copy, "
        "so that a supplier has each invoice number once (ignoring case).",
    )
    op.drop_index("ix_ap_invoices_supplier_number", table_name="ap_invoices")
    op.create_index(
        "ix_ap_invoices_supplier_number",
        "ap_invoices",
        ["company_id", sa.text("lower(supplier_code)"), sa.text("lower(invoice_number)")],
        unique=True,
        postgresql_where=sa.text(AP_NUMBERED),
    )


def downgrade():
    op.drop_index("ix_ap_invoices_supplier_number", table_name="ap_invoices")
    op.create_index(
        "ix_ap_invoices_supplier_number",
        "ap_invoices",
        ["company_id", sa.text("lower(supplier_code)"), sa.text("lower(invoice_number)")],
        unique=False,
    )
    op.drop_index("uq_sales_invoices_number", table_name="sales_invoices")
    op.drop_column("sales_invoices", "snapshot")
