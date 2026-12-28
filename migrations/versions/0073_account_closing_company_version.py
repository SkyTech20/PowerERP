"""The closing of an account and the versions of the company forms (docs/decisions/0051).

- accounts.closing_from: the status an account had before it was closed, given back when the closing is cancelled. Empty
  for every account, those already closing included: their status before was not kept, and cancelling makes them active.
  Their purge date (accounts.purge_after) is not changed.
- company_profile.version: the stale check of the company profile (iVersion). 1 for the existing profiles.
- companies.version, branches.version, company_mail_settings.version: the same for the forms of Administration >
  Companies, Branches and Mail. 1 for the existing rows.

Downgrade: the columns are dropped.

Revision ID: 0073
Revises: 0068
Create Date: 2026-12-27
"""

import sqlalchemy as sa
from alembic import op

revision = "0073"
down_revision = "0068"
branch_labels = None
depends_on = None

VERSIONED = ("company_profile", "companies", "branches", "company_mail_settings")


def upgrade():
    op.add_column("accounts", sa.Column("closing_from", sa.String(length=10), server_default="", nullable=False))
    for table in VERSIONED:
        op.add_column(table, sa.Column("version", sa.Integer(), server_default="1", nullable=False))


def downgrade():
    for table in reversed(VERSIONED):
        op.drop_column(table, "version")
    op.drop_column("accounts", "closing_from")
