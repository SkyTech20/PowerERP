"""Branch columns (docs/decisions/0038 section 1): branch_id on the documents, the warehouses and the stock.

Every warehouse, purchase order, reception, supplier invoice, sales invoice (credit notes included), stock count,
production order and stock movement belongs to a branch of its company:
- branch_id is added nullable, filled with the main branch of the row's company (0044 made one per company), then
  set NOT NULL;
- (company_id, branch_id) -> branches (company_id, id): the database refuses a branch of another company;
- an index leading with branch_id on each table (the branch filter, and the foreign key check of a branch delete).
stock_movements can be big: it is filled in batches of ids. The start-up runs the migrations with the application
stopped, so the full-table updates are acceptable (database review T1 of the decision).

downgrade() drops the columns (their indexes and foreign keys go with them).

Revision ID: 0045
Revises: 0044
Create Date: 2026-12-22
"""

import sqlalchemy as sa
from alembic import op

revision = "0045"
down_revision = "0044"
branch_labels = None
depends_on = None

TABLES = (
    "warehouses",
    "purchase_orders",
    "receptions",
    "ap_invoices",
    "sales_invoices",
    "stock_counts",
    "production_orders",
    "stock_movements",
)
BATCH = 50_000  # rows of stock_movements filled per statement

FILL = (
    "UPDATE {t} SET branch_id = b.id FROM branches b "
    "WHERE b.company_id = {t}.company_id AND b.is_main AND {t}.branch_id IS NULL"
)


def _fill(table: str) -> None:
    con = op.get_bind()
    if table != "stock_movements":
        con.execute(sa.text(FILL.format(t=table)))
        return
    low, high = con.execute(sa.text("SELECT min(id), max(id) FROM stock_movements")).one()
    if low is None:
        return
    start = int(low)
    while start <= int(high):
        con.execute(
            sa.text(FILL.format(t=table) + " AND stock_movements.id >= :a AND stock_movements.id < :b"),
            {"a": start, "b": start + BATCH},
        )
        start += BATCH


def upgrade():
    for table in TABLES:
        op.add_column(table, sa.Column("branch_id", sa.BigInteger(), nullable=True))
        _fill(table)
        op.alter_column(table, "branch_id", existing_type=sa.BigInteger(), nullable=False)
        op.create_foreign_key(
            f"fk_{table}_branch", table, "branches", ["company_id", "branch_id"], ["company_id", "id"]
        )
        op.create_index(f"ix_{table}_branch", table, ["branch_id"], unique=False)


def downgrade():
    for table in reversed(TABLES):
        op.drop_index(f"ix_{table}_branch", table_name=table)
        op.drop_constraint(f"fk_{table}_branch", table, type_="foreignkey")
        op.drop_column(table, "branch_id")
