"""The version of a lead (docs/decisions/0045 C1) and the normalized phones without their extension.

- crm_leads (+): version, the API's iVersion: 1 for the existing rows and at creation, + 1 on every change of the lead.
  A PUT that sends another version is refused (409 stale_version).
- customers and crm_leads: phone_norm (the duplicate detection) computed again without the extension for the phones that
  end with one ("514 555-0101 ext. 204"), the rule of powererp/modules/sales/normalize.py, frozen here in SQL. The other
  rows are not written. Every company: the row-level security does not apply to the owner of the tables (0050).

Downgrade: the column goes (a save is no longer checked, as before); the same phones get their extension back in
phone_norm.

Revision ID: 0067
Revises: 0066
Create Date: 2026-12-27
"""

import sqlalchemy as sa
from alembic import op

revision = "0067"
down_revision = "0066"
branch_labels = None
depends_on = None

EXTENSION = r"(extension|ext|poste|post|x|#)[\s.:]*\d{1,6}\s*$"
PHONES = {"customers": "phone", "crm_leads": "CASE WHEN phone <> '' THEN phone ELSE mobile END"}


def _digits(value: str) -> str:
    return rf"regexp_replace({value}, '\D', '', 'g')"


def _renormalize(norm: str) -> None:
    """phone_norm = the last 10 digits of `norm` (SQL on p.phone) for the phones that end with an extension."""
    for table, phone in PHONES.items():
        op.get_bind().exec_driver_sql(
            f"UPDATE {table} t SET phone_norm = right({norm}, 10) "
            f"FROM (SELECT id, {phone} AS phone FROM {table}) p "
            f"WHERE p.id = t.id AND p.phone ~* '{EXTENSION}' AND t.phone_norm <> right({norm}, 10)"
        )


def upgrade():
    op.add_column("crm_leads", sa.Column("version", sa.Integer(), nullable=False, server_default="1"))
    number = _digits(f"regexp_replace(p.phone, '{EXTENSION}', '', 'i')")
    _renormalize(f"CASE WHEN length({number}) >= 7 THEN {number} ELSE {_digits('p.phone')} END")


def downgrade():
    _renormalize(_digits("p.phone"))
    op.drop_column("crm_leads", "version")
