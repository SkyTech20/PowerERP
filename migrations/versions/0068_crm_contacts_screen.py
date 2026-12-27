"""The screen CRM > Contacts (docs/decisions/0046 D3): its permission.

crm.contacts:view goes to every role that has sales.customers:view: the screen lists the contacts of the customers these
roles already open, in the same record scope, so nobody gains a customer. The administrators need no row.

Downgrade: the permission is taken back.

Revision ID: 0068
Revises: 0067
Create Date: 2026-12-27
"""

import sqlalchemy as sa
from alembic import op

revision = "0068"
down_revision = "0067"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        sa.text(
            "INSERT INTO role_permissions (role_id, permission) "
            "SELECT role_id, 'crm.contacts:view' FROM role_permissions WHERE permission = 'sales.customers:view' "
            "ON CONFLICT DO NOTHING"
        )
    )


def downgrade():
    op.execute(sa.text("DELETE FROM role_permissions WHERE permission = 'crm.contacts:view'"))
