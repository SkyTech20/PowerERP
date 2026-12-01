"""Supplier invoice posting adjusts the stock cost (docs/decisions/0025).

- purchase_price_variances: one row per piece of a posted supplier invoice line on a reception line put in the
  stock (what the stock absorbed in its average cost, and the purchase price variance of the goods already gone).
- stock_movements.type accepts VAL: a change of the stock value without a quantity (ck_stock_movements_type dropped
  and added again; NOT VALID + VALIDATE are only two steps of the same transaction here, no lock is saved).
- The roles that see the supplier invoices (ap.invoices:view) get the view of the new report
  Accounts Payable > Purchase price variance (ap.ppv:view).

Downgrade: the old CHECK cannot hold a VAL movement and the ledger is never changed, so it stops (and changes
nothing) while VAL movements exist; and the price variances recorded (rows with a difference) are accounting data,
so it stops too while there are some. Both list what they found (first 20).

Revision ID: 0041
Revises: 0040
Create Date: 2026-11-30
"""

import sqlalchemy as sa
from alembic import op

revision = "0041"
down_revision = "0040"
branch_labels = None
depends_on = None

OLD_TYPES = "'IN', 'OUT', 'TRF', 'ADJ', 'CNT', 'RSV'"
NEW_TYPES = OLD_TYPES + ", 'VAL'"


def _set_type_check(types: str) -> None:
    op.drop_constraint("ck_stock_movements_type", "stock_movements", type_="check")
    op.execute(
        sa.text(f"ALTER TABLE stock_movements ADD CONSTRAINT ck_stock_movements_type CHECK (type IN ({types})) NOT VALID")
    )
    op.execute(sa.text("ALTER TABLE stock_movements VALIDATE CONSTRAINT ck_stock_movements_type"))


def upgrade():
    op.create_table(
        "purchase_price_variances",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("invoice_id", sa.BigInteger(), nullable=False),
        sa.Column("invoice_no", sa.Integer(), nullable=False),
        sa.Column("invoice_number", sa.Text(), nullable=True),
        sa.Column("invoice_line", sa.Integer(), nullable=False),
        sa.Column("reception_no", sa.Text(), nullable=False),
        sa.Column("reception_line", sa.Integer(), nullable=False),
        sa.Column("product", sa.Text(), nullable=False),
        sa.Column("supplier_code", sa.Text(), nullable=True),
        sa.Column("cost_method", sa.Text(), nullable=False),
        sa.Column("qty", sa.Numeric(), nullable=False),
        sa.Column("invoice_price", sa.Numeric(), nullable=False),
        sa.Column("currency", sa.Text(), nullable=True),
        sa.Column("exchange_rate", sa.Numeric(), nullable=False),
        sa.Column("invoice_unit_cost", sa.Numeric(), nullable=False),
        sa.Column("booked_unit_cost", sa.Numeric(), nullable=False),
        sa.Column("unit_diff", sa.Numeric(), nullable=False),
        sa.Column("total_diff", sa.Numeric(), nullable=False),
        sa.Column("stock_qty", sa.Numeric(), nullable=False),
        sa.Column("stock_amount", sa.Numeric(), nullable=False),
        sa.Column("amount", sa.Numeric(), nullable=False),
        sa.Column("gl_account", sa.Text(), nullable=True),
        sa.Column("cc1", sa.Text(), nullable=True),
        sa.Column("cc2", sa.Text(), nullable=True),
        sa.Column("avg_before", sa.Numeric(), nullable=True),
        sa.Column("avg_after", sa.Numeric(), nullable=True),
        sa.Column("movement_no", sa.BigInteger(), nullable=True),
        sa.Column("invoice_date", sa.Date(), nullable=False),
        sa.Column("posted_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("user", sa.Text(), nullable=False),
        sa.CheckConstraint("cost_method IN ('avg', 'std')", name="ck_ppv_cost_method"),
        sa.CheckConstraint("qty > 0", name="ck_ppv_qty"),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"]),
        sa.ForeignKeyConstraint(["invoice_id"], ["ap_invoices.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_ppv_piece",
        "purchase_price_variances",
        ["invoice_id", "invoice_line", "reception_no", "reception_line"],
        unique=True,
    )
    op.create_index(
        "ix_ppv_reception", "purchase_price_variances", ["company_id", "reception_no", "reception_line"], unique=False
    )
    op.create_index("ix_ppv_period", "purchase_price_variances", ["company_id", "invoice_date"], unique=False)
    op.create_index(
        "ix_ppv_supplier",
        "purchase_price_variances",
        ["company_id", sa.text("lower(supplier_code)"), "invoice_date"],
        unique=False,
    )
    _set_type_check(NEW_TYPES)
    op.execute(
        sa.text(
            "INSERT INTO role_permissions (role_code, permission) "
            "SELECT role_code, 'ap.ppv:view' FROM role_permissions WHERE permission = 'ap.invoices:view' "
            "ON CONFLICT DO NOTHING"
        )
    )


def _stop_on(sql, what, why):
    rows = op.get_bind().execute(sa.text(sql)).all()
    if rows:
        found = "; ".join(" / ".join(str(v) for v in r) for r in rows[:20])
        more = f" (first 20 of {len(rows)})" if len(rows) > 20 else ""
        raise RuntimeError(
            f"downgrade of migration 0041 stopped, nothing was changed: {len(rows)} {what}{more}: {found}. {why}"
        )


def downgrade():
    _stop_on(
        "SELECT company_id, no, product, doc_no FROM stock_movements WHERE type = 'VAL' ORDER BY 1, 2",
        "stock movements of type VAL (value adjustments of posted supplier invoices) (company_id / no / product / "
        "invoice)",
        "The stock ledger is never changed: these movements stay, so the database cannot go back before 0041.",
    )
    _stop_on(
        "SELECT company_id, invoice_no, reception_no, reception_line, total_diff FROM purchase_price_variances "
        "WHERE total_diff <> 0 ORDER BY 1, 2, 3, 4",
        "purchase price variances (company_id / invoice / reception / line / difference)",
        "They are accounting data (Accounts Payable > Purchase price variance): the table is not dropped while it "
        "holds them, so the database cannot go back before 0041.",
    )
    op.execute(sa.text("DELETE FROM role_permissions WHERE permission = 'ap.ppv:view'"))
    _set_type_check(OLD_TYPES)
    op.drop_index("ix_ppv_supplier", table_name="purchase_price_variances")
    op.drop_index("ix_ppv_period", table_name="purchase_price_variances")
    op.drop_index("ix_ppv_reception", table_name="purchase_price_variances")
    op.drop_index("uq_ppv_piece", table_name="purchase_price_variances")
    op.drop_table("purchase_price_variances")
