"""Purchasing integrity (docs/decisions/0047): versions, the currency of a purchase order, the remainder closed.

- purchase_orders, receptions, ap_invoices, suppliers (+): version, the API's iVersion: 1 for the existing rows and at
  creation, + 1 on every change of the document. A PUT that sends another version is refused (409 stale_version).
- purchase_orders (+): currency, NULL on the existing orders (not known: it is not guessed, nothing is compared with it).
- purchase_orders (+): closed, "the rest will not be received", and closed_reason: who closed it ('user', 'migration' here).
  The quantity on order no longer depends on the billing and counts as received only what was put in the stock. So the
  orders of which nothing was ever put in the stock (received before the receptions went into the stock) are closed when
  they are already invoiced, or received in full on paper, AND their latest document (order, reception, invoice) is more
  than 90 days old. The others stay open: a recent one may still be on its way. An order closed here opens again by
  itself when one of its receptions is entered, corrected, deleted or put in the stock, or with its button.
- receptions: index (company_id, po_no).

No amount, cost or stock is changed. Every company: the row-level security does not apply to the owner of the tables
(0050). Downgrade: the columns go, with the versions, the currency of the orders and what users closed or opened
again. An upgrade after a downgrade starts over: the versions at 1, the currencies unknown, the remainders users closed
are open, and the rule above closes the orders again as of that day (also the ones users had opened again).

Revision ID: 0069
Revises: 0068
Create Date: 2026-12-27
"""

import sqlalchemy as sa
from alembic import op

revision = "0069"
down_revision = "0068"
branch_labels = None
depends_on = None

VERSIONED = ("purchase_orders", "receptions", "ap_invoices", "suppliers")


CLOSE = """
UPDATE purchase_orders SET closed = true, closed_reason = 'migration'
WHERE has_detail AND closed IS NULL AND id IN (
  WITH rec AS (
    SELECT company_id, po_no, bool_or(stock_posted IS TRUE) AS posted, max(coalesce(reception_date, unb_reception_date)) AS last
    FROM receptions WHERE po_no IS NOT NULL GROUP BY 1, 2),
  got AS (
    SELECT r.company_id, r.po_no, upper(l.item_code) AS product, sum(l.qty_received) AS qty
    FROM reception_lines l JOIN receptions r ON r.id = l.parent_id GROUP BY 1, 2, 3),
  want AS (
    SELECT p.id, p.company_id, p.po_no, upper(l.product_code) AS product, sum(l.quantity) AS qty
    FROM purchase_order_lines l JOIN purchase_orders p ON p.id = l.parent_id
    WHERE l.product_code <> '' GROUP BY 1, 2, 3, 4),
  short AS (
    SELECT DISTINCT w.id FROM want w
    LEFT JOIN got g ON g.company_id = w.company_id AND g.po_no = w.po_no AND g.product = w.product
    WHERE w.qty > coalesce(g.qty, 0)),
  inv AS (
    SELECT company_id, po_no, max(day) AS last FROM (
      SELECT company_id, po_no, invoice_date AS day FROM ap_invoices WHERE po_no <> ''
      UNION ALL
      SELECT r.company_id, r.po_no, i.invoice_date FROM ap_invoice_lines l
      JOIN ap_invoices i ON i.id = l.parent_id
      JOIN receptions r ON r.company_id = i.company_id AND r.reception_no = l.reception_no) d
    GROUP BY 1, 2)
  SELECT p.id FROM purchase_orders p
  LEFT JOIN rec ON rec.company_id = p.company_id AND rec.po_no = p.po_no
  LEFT JOIN short ON short.id = p.id
  LEFT JOIN inv ON inv.company_id = p.company_id AND inv.po_no = p.po_no
  WHERE rec.posted IS NOT TRUE AND (NOT p.unbilled OR (rec.po_no IS NOT NULL AND short.id IS NULL))
    AND greatest(coalesce(p.order_date, p.creation_date), rec.last, inv.last) < current_date - 90)
"""


def upgrade():
    for table in VERSIONED:
        op.add_column(table, sa.Column("version", sa.Integer(), nullable=False, server_default="1"))
    op.add_column("purchase_orders", sa.Column("currency", sa.Text(), nullable=True))
    op.add_column("purchase_orders", sa.Column("closed", sa.Boolean(), nullable=True))
    op.add_column("purchase_orders", sa.Column("closed_reason", sa.Text(), nullable=True))
    op.create_index("ix_receptions_po", "receptions", ["company_id", "po_no"])
    op.execute(sa.text(CLOSE))


def downgrade():
    op.drop_index("ix_receptions_po", table_name="receptions")
    op.drop_column("purchase_orders", "closed_reason")
    op.drop_column("purchase_orders", "closed")
    op.drop_column("purchase_orders", "currency")
    for table in reversed(VERSIONED):
        op.drop_column(table, "version")
