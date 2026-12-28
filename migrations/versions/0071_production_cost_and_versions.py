"""Production orders and recipes: the version, the number of each report and the variances (docs/decisions/0049).

- recipes, production_orders (+): version, the API's iVersion: 1 for the existing rows and at creation, + 1 on every
  change. A PUT that sends another version is refused (409 stale_version).
- production_orders (+): est_variance (actual - estimated cost, kept at closing). The orders closed before keep their
  figures: variance holds what is now est_variance, and est_variance stays NULL (the API shows both as they are meant).
- production_orders_outputs (+): report (the number of the report), qty_reported (the quantity typed);
  production_orders_issues (+): report (the report that backflushed the material). 0 / NULL for the rows already there:
  a report made before this migration cannot be reversed. No amount, cost or stock is written.

Downgrade: the columns go.

Revision ID: 0071
Revises: 0068
Create Date: 2026-12-27
"""

import sqlalchemy as sa
from alembic import op

revision = "0071"
down_revision = "0068"
branch_labels = None
depends_on = None


def upgrade():
    for table in ("recipes", "production_orders"):
        op.add_column(table, sa.Column("version", sa.Integer(), nullable=False, server_default="1"))
    op.add_column("production_orders", sa.Column("est_variance", sa.Numeric(), nullable=True))
    for table in ("production_orders_outputs", "production_orders_issues"):
        op.add_column(table, sa.Column("report", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("production_orders_outputs", sa.Column("qty_reported", sa.Numeric(), nullable=True))


def downgrade():
    op.drop_column("production_orders_outputs", "qty_reported")
    for table in ("production_orders_issues", "production_orders_outputs"):
        op.drop_column(table, "report")
    op.drop_column("production_orders", "est_variance")
    for table in ("production_orders", "recipes"):
        op.drop_column(table, "version")
