"""company_profile.match_tolerance_pct (dMatchTolerancePct): the price tolerance of the 3-way match of the supplier
invoices, in percent (docs/decisions/0024). The existing profile gets the default, 2 %.

Revision ID: 0040
Revises: 0039
Create Date: 2026-11-30
"""

import sqlalchemy as sa
from alembic import op

revision = "0040"
down_revision = "0039"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("company_profile", sa.Column("match_tolerance_pct", sa.Numeric(), nullable=True))
    op.execute(sa.text("UPDATE company_profile SET match_tolerance_pct = 2 WHERE match_tolerance_pct IS NULL"))


def downgrade():
    op.drop_column("company_profile", "match_tolerance_pct")
