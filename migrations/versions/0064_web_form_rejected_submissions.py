"""The web form counts the posts it refuses (docs/decisions/0043).

- crm_web_submissions.outcome (+ 'rejected'): a post refused by the captcha or the checks of its fields, recorded so it
  counts for the per-address and per-company limits (a robot cannot make unlimited Turnstile calls).
- crm_web_submissions.ip_hash: the rows written before were a plain sha256 of "company:ip" (an IPv4 can be found back
  by trying them all); from now on it is an HMAC with the server's secret key. The old values are cleared: they only
  served the limits of the last hour.

Row-level security is unchanged (0061). Downgrade: the 'rejected' rows go and the constraint is the one of 0061 (the
cleared hashes stay cleared).

Revision ID: 0064
Revises: 0063
Create Date: 2026-12-22
"""

from alembic import op

revision = "0064"
down_revision = "0063"
branch_labels = None
depends_on = None

TABLE = "crm_web_submissions"
CHECK = "ck_crm_web_submissions_outcome"


def upgrade():
    op.drop_constraint(CHECK, TABLE, type_="check")
    op.create_check_constraint(CHECK, TABLE, "outcome IN ('created', 'refused', 'spam', 'rejected')")
    op.execute(f"UPDATE {TABLE} SET ip_hash = '' WHERE ip_hash <> ''")


def downgrade():
    op.execute(f"DELETE FROM {TABLE} WHERE outcome = 'rejected'")
    op.drop_constraint(CHECK, TABLE, type_="check")
    op.create_check_constraint(CHECK, TABLE, "outcome IN ('created', 'refused', 'spam')")
