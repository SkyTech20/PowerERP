"""The stored owner of an account (docs/decisions/0040 §16, wave 6 notes).

- accounts (+): owner_user_id (the user who signed up, then whoever the owner hands the account to). Backfilled with
  the oldest active user of the account with an active administrator role (the owner the code used to compute);
  null for an account without one (it is computed again from the users until one is stored).

No foreign key on purpose: users already reference accounts, and a cycle would break the table order that copies,
exports and purges follow (Base.metadata.sorted_tables). The service protects the owner (it cannot be deactivated,
demoted or deleted) and reads it through a join on users. accounts is an account table: row-level security is
unchanged (0050). Downgrade: the column goes (the owner is computed again, as before).

Revision ID: 0063
Revises: 0062
Create Date: 2026-12-22
"""

import sqlalchemy as sa
from alembic import op

revision = "0063"
down_revision = "0062"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("accounts", sa.Column("owner_user_id", sa.BigInteger(), nullable=True))
    op.execute(
        """
        UPDATE accounts a SET owner_user_id = (
            SELECT u.id FROM users u JOIN roles r ON r.id = u.role_id
            WHERE u.account_id = a.id AND u.active AND u.deleted_at IS NULL AND r.is_admin AND r.active
            ORDER BY u.id LIMIT 1
        )
        """
    )


def downgrade():
    op.drop_column("accounts", "owner_user_id")
