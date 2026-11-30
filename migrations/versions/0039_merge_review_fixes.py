"""Merge the four migrations of the review fixes, written in parallel from 0034.

- 0035: stock movement numbers from a sequence, indexes of the stock ledger, exchange rate of a reception;
- 0036: sales invoice numbers unique per type, printed snapshot, supplier invoices unique per supplier and number;
- 0037: co-products of the production orders, indexes the traceability reads by lot, new order actions;
- 0038: users.session_version.

They touch different tables / indexes (checked when merging): nothing to do here.

Revision ID: 0039
Revises: 0035, 0036, 0037, 0038
Create Date: 2026-11-29
"""

revision = "0039"
down_revision = ("0035", "0036", "0037", "0038")
branch_labels = None
depends_on = None


def upgrade():
    pass


def downgrade():
    pass
