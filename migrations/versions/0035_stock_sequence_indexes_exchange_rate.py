"""Stock movement numbers from a sequence, indexes of the ledger, exchange rate of a reception, company currency

- stock_movement_no_seq: the numbers of the stock movements (nextval takes no row lock: a request waiting for the
  lock of a product no longer holds the numbering of every other movement, as the doc_sequences row STOCK_MOVE did).
  It continues after the highest number given (max of the movements and of doc_sequences STOCK_MOVE).
- stock_movements: indexes to read the movements of one product, one document, one lot (no full ledger scans).
- receptions.exchange_rate (dTauxChange): company currency for 1 unit of the reception's currency
  (docs/decisions/0007).
- company_profile.currency (cCurrency): the company's currency, CAD for the existing profile.

Revision ID: 0035
Revises: 0034
Create Date: 2026-11-29 09:00:00
"""

from alembic import op
import sqlalchemy as sa


revision = "0035"
down_revision = "0034"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    op.execute("CREATE SEQUENCE IF NOT EXISTS stock_movement_no_seq START WITH 1")
    bind.execute(
        sa.text(
            "SELECT setval('stock_movement_no_seq', GREATEST("
            "(SELECT COALESCE(max(no), 0) FROM stock_movements), "
            "(SELECT COALESCE(max(next_value) - 1, 0) FROM doc_sequences WHERE doc_type = 'STOCK_MOVE')) + 1, false)"
        )
    )
    op.create_index("ix_stock_movements_product", "stock_movements", [sa.text("company_id"), sa.text("lower(product)")])
    op.create_index("ix_stock_movements_document", "stock_movements", ["company_id", "doc_type", "doc_no"])
    # not partial: a query WHERE lower(lot) = :lot (quality, traceability) uses it without repeating a condition
    op.create_index("ix_stock_movements_lot", "stock_movements", [sa.text("company_id"), sa.text("lower(lot)")])
    op.add_column("receptions", sa.Column("exchange_rate", sa.Numeric(), nullable=True))
    op.add_column("company_profile", sa.Column("currency", sa.Text(), server_default="", nullable=False))
    bind.execute(sa.text("UPDATE company_profile SET currency = 'CAD' WHERE currency = ''"))


def downgrade():
    op.drop_column("company_profile", "currency")
    op.drop_column("receptions", "exchange_rate")
    op.drop_index("ix_stock_movements_lot", table_name="stock_movements")
    op.drop_index("ix_stock_movements_document", table_name="stock_movements")
    op.drop_index("ix_stock_movements_product", table_name="stock_movements")
    # the numbering goes back to doc_sequences STOCK_MOVE: after the highest number given (movements, sequence)
    op.execute(
        """
        INSERT INTO doc_sequences (company_id, doc_type, prefix, next_value)
        SELECT c.id, 'STOCK_MOVE', '', GREATEST(
            (SELECT COALESCE(max(m.no), 0) FROM stock_movements m WHERE m.company_id = c.id) + 1,
            (SELECT CASE WHEN is_called THEN last_value + 1 ELSE last_value END FROM stock_movement_no_seq))
        FROM companies c
        ON CONFLICT (company_id, doc_type)
        DO UPDATE SET next_value = GREATEST(doc_sequences.next_value, EXCLUDED.next_value)
        """
    )
    op.execute("DROP SEQUENCE IF EXISTS stock_movement_no_seq")
