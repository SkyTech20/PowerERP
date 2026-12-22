"""Onboarding answers on the company and the owner of a verified sign-up (docs/decisions/0040 §10, task T6; 0038 §4).

- companies (+): lang ('fr' | 'en', default 'fr': Bill 96), needs (JSONB list of the needs ticked in the onboarding,
  default []), first_session ('' | 'clean' | 'demo', default ''). The existing companies keep the defaults (their
  onboarding_step is 'done' since 0052).
- signup_requests (+): user_id (the owner the verification created, FK users ON DELETE SET NULL), so a repeated
  verification (refresh, retry) answers the same account, company and user (QA-25).

No new table: row-level security is unchanged (companies and signup_requests are account / platform tables, 0050).
Downgrade: the columns go.

Revision ID: 0058
Revises: 0056
Create Date: 2026-12-22
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0058"
down_revision = "0056"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("companies", sa.Column("lang", sa.String(5), nullable=False, server_default="fr"))
    op.add_column("companies", sa.Column("needs", JSONB(), nullable=False, server_default="[]"))
    op.add_column("companies", sa.Column("first_session", sa.String(5), nullable=False, server_default=""))
    op.create_check_constraint("ck_companies_lang", "companies", "lang IN ('en', 'fr')")
    op.create_check_constraint("ck_companies_first_session", "companies", "first_session IN ('', 'clean', 'demo')")
    op.add_column("signup_requests", sa.Column("user_id", sa.BigInteger(), nullable=True))
    op.create_foreign_key(
        "fk_signup_requests_user", "signup_requests", "users", ["user_id"], ["id"], ondelete="SET NULL"
    )


def downgrade():
    op.drop_constraint("fk_signup_requests_user", "signup_requests", type_="foreignkey")
    op.drop_column("signup_requests", "user_id")
    op.drop_constraint("ck_companies_first_session", "companies", type_="check")
    op.drop_constraint("ck_companies_lang", "companies", type_="check")
    op.drop_column("companies", "first_session")
    op.drop_column("companies", "needs")
    op.drop_column("companies", "lang")
