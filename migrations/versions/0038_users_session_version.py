"""users.session_version: the number kept in the login cookie; a password change, a logout or a deactivation adds 1,
which ends every session of the user (docs/decisions/0014). Existing users start at 0, so the sessions open before
the upgrade (without a number, read as 0) stay valid until one of those events.

Revision ID: 0038
Revises: 0034
Create Date: 2026-11-29 22:00:00
"""

import sqlalchemy as sa
from alembic import op

revision = "0038"
down_revision = "0034"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("session_version", sa.Integer(), server_default="0", nullable=False))


def downgrade():
    op.drop_column("users", "session_version")
