"""The variances of the stock value, the version of the products and warehouses (docs/decisions/0048).

- stock_value_variances: what a movement (or a change of the standard cost or cost method) is worth and the stock value
  did not take. Row-level security like every company table. No variance is made for the past: the movements posted
  before keep their gap.
- products and warehouses (+): version, the API's iVersion: 1 for the existing rows, + 1 on every change.
- products.avg_cost keeps 10 decimals from now on: the column is an unconstrained numeric already, nothing to change.

Downgrade: the versions go. The variances are accounting data: it stops, and changes nothing, while there are some.

Revision ID: 0070
Revises: 0068
Create Date: 2026-12-27
"""

import importlib.util
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision = "0070"
down_revision = "0068"
branch_labels = None
depends_on = None

TABLE = "stock_value_variances"


def _enable_rls(table: str) -> None:
    """enable_rls() of migration 0050 (the module name starts with a digit: loaded from its file)."""
    spec = importlib.util.spec_from_file_location("_rls_0050", Path(__file__).with_name("0050_row_level_security.py"))
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.enable_rls(table)


def upgrade():
    op.create_table(
        TABLE,
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("product", sa.Text(), nullable=False),
        sa.Column("cost_method", sa.Text(), nullable=False),
        sa.Column("movement_no", sa.BigInteger(), nullable=True),
        sa.Column("doc_type", sa.Text(), server_default="", nullable=False),
        sa.Column("doc_no", sa.Text(), server_default="", nullable=False),
        sa.Column("warehouse", sa.Text(), server_default="", nullable=False),
        sa.Column("qty", sa.Numeric(), nullable=False),
        sa.Column("unit_cost", sa.Numeric(), nullable=False),
        sa.Column("stock_unit_cost", sa.Numeric(), nullable=False),
        sa.Column("movement_value", sa.Numeric(), nullable=False),
        sa.Column("stock_change", sa.Numeric(), nullable=False),
        sa.Column("amount", sa.Numeric(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("product_ci", sa.Text(), sa.Computed("lower(product)", persisted=True), nullable=True),
        sa.CheckConstraint(
            "kind IN ('standard_price', 'negative_stock', 'standard_change', 'method_change')",
            name="ck_stock_value_variances_kind",
        ),
        sa.CheckConstraint("amount = stock_change - movement_value", name="ck_stock_value_variances_amount"),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_stock_value_variances_day", TABLE, ["company_id", "day"])
    op.create_index("ix_stock_value_variances_product", TABLE, ["company_id", "product_ci", "day"])
    _enable_rls(TABLE)
    for table in ("products", "warehouses"):
        op.add_column(table, sa.Column("version", sa.Integer(), nullable=False, server_default="1"))


def downgrade():
    found = op.get_bind().scalar(sa.text(f"SELECT count(*) FROM {TABLE}"))
    if found:
        raise RuntimeError(
            f"downgrade of migration 0070 stopped, nothing was changed: {found} variances of the stock value are "
            "recorded (Accounts Payable > Purchase price variance). They are accounting data."
        )
    for table in ("warehouses", "products"):
        op.drop_column(table, "version")
    op.drop_index("ix_stock_value_variances_product", table_name=TABLE)
    op.drop_index("ix_stock_value_variances_day", table_name=TABLE)
    op.drop_table(TABLE)
