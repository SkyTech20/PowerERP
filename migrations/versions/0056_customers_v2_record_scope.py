"""Customers v2, contacts with a stable uid and roles, the record scope of the roles, the customer code format
(docs/decisions/0041 section 2.2 and 12.2, 0039 sections 1, 2.6 and 5).

- customers (+): status (prospect / active / on_hold / archived; the inactive ones become archived), currency (the
  company's: company_profile.currency, else companies.currency), external_id (+ generated external_id_ci, unique per
  company when not empty), salesperson, team, customer_type, credit_limit, credit_hold, credit_hold_reason,
  email_norm / name_norm (duplicate detection: computed here for the existing rows, with the same rule as
  powererp.modules.sales.customers.normalize_name, frozen below), merged_into, version. Indexes: (company_id,
  email_norm) WHERE email_norm <> '', GIN trigram on name_norm (CREATE EXTENSION IF NOT EXISTS pg_trgm; the
  extension stays on downgrade: other migrations may use it).
- customers_contacts: invoices renamed billing (the API keeps lInvoices as an alias for one release), uid (a UUID
  generated for every existing contact, unique), mobile, purchasing, is_primary.
- company_profile: customer_prefix ('C-'), customer_digits (5) of the automatic customer codes (doc_sequences type
  CUSTOMER).
- roles: record_scope ('own' for a new role; every role that exists now gets 'all', so nobody loses access).

No new table: row-level security is unchanged (customers already under it; the child tables are not, 0050).
Downgrade: the columns and indexes go, billing is renamed invoices again.

Revision ID: 0056
Revises: 0055
Create Date: 2026-12-22
"""

import re
import unicodedata

import sqlalchemy as sa
from alembic import op

revision = "0056"
down_revision = "0055"
branch_labels = None
depends_on = None

STATUSES = ("active", "prospect", "on_hold", "archived")
LEGAL_SUFFIXES = frozenset({"inc", "ltee", "ltd", "llc"})


def _normalize_name(value: str | None) -> str:
    """Frozen copy of powererp.modules.sales.customers.normalize_name (2026-12-22)."""
    plain = "".join(ch for ch in unicodedata.normalize("NFKD", value or "") if not unicodedata.combining(ch))
    words = re.sub(r"[\W_]+", " ", plain.lower()).split()
    return " ".join(w for w in words if w not in LEGAL_SUFFIXES)


def _text(name: str) -> sa.Column:
    return sa.Column(name, sa.Text(), server_default="", nullable=False)


def _bool(name: str) -> sa.Column:
    return sa.Column(name, sa.Boolean(), server_default="false", nullable=False)


def upgrade():
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")

    # ---- customers
    allowed = ", ".join(f"'{s}'" for s in STATUSES)
    op.add_column("customers", sa.Column("status", sa.String(length=30), server_default="active", nullable=False))
    op.create_check_constraint("ck_customers_status", "customers", f"status IN ({allowed})")
    for name in ("currency", "external_id", "salesperson", "team", "customer_type"):
        op.add_column("customers", _text(name))
    op.add_column("customers", sa.Column("credit_limit", sa.Numeric(), nullable=True))
    op.add_column("customers", _bool("credit_hold"))
    for name in ("credit_hold_reason", "email_norm", "name_norm", "merged_into"):
        op.add_column("customers", _text(name))
    op.add_column("customers", sa.Column("version", sa.Integer(), server_default="0", nullable=False))
    op.execute("ALTER TABLE customers ADD COLUMN external_id_ci text GENERATED ALWAYS AS (lower(external_id)) STORED")

    op.execute("UPDATE customers SET status = 'archived' WHERE NOT active")
    op.execute(
        "UPDATE customers c SET currency = COALESCE("
        "(SELECT NULLIF(upper(trim(p.currency)), '') FROM company_profile p WHERE p.company_id = c.company_id "
        "ORDER BY p.id LIMIT 1), "
        "(SELECT co.currency FROM companies co WHERE co.id = c.company_id), 'CAD')"
    )
    op.execute("UPDATE customers SET email_norm = lower(trim(email))")
    con = op.get_bind()
    rows = con.execute(sa.text("SELECT id, name FROM customers")).all()
    for rid, name in rows:
        con.execute(sa.text("UPDATE customers SET name_norm = :n WHERE id = :id"), {"n": _normalize_name(name), "id": rid})

    op.create_index(
        "uq_customers_external_id",
        "customers",
        ["company_id", "external_id_ci"],
        unique=True,
        postgresql_where=sa.text("external_id <> ''"),
    )
    op.create_index(
        "ix_customers_email_norm",
        "customers",
        ["company_id", "email_norm"],
        unique=False,
        postgresql_where=sa.text("email_norm <> ''"),
    )
    op.create_index(
        "ix_customers_name_trgm",
        "customers",
        ["name_norm"],
        unique=False,
        postgresql_using="gin",
        postgresql_ops={"name_norm": "gin_trgm_ops"},
    )

    # ---- contacts
    op.alter_column("customers_contacts", "invoices", new_column_name="billing")
    op.add_column("customers_contacts", _text("uid"))
    op.add_column("customers_contacts", _text("mobile"))
    op.add_column("customers_contacts", _bool("purchasing"))
    op.add_column("customers_contacts", _bool("is_primary"))
    op.execute("UPDATE customers_contacts SET uid = gen_random_uuid()::text WHERE uid = ''")
    op.create_index(
        "uq_customers_contacts_uid",
        "customers_contacts",
        ["uid"],
        unique=True,
        postgresql_where=sa.text("uid <> ''"),
    )

    # ---- company profile: the automatic customer codes
    op.add_column("company_profile", _text("customer_prefix"))
    op.add_column("company_profile", sa.Column("customer_digits", sa.Integer(), server_default="0", nullable=False))
    op.execute("UPDATE company_profile SET customer_prefix = 'C-', customer_digits = 5")

    # ---- roles: the record scope (own for a new role; the existing ones see every record, as before)
    op.add_column("roles", sa.Column("record_scope", sa.String(length=10), server_default="own", nullable=False))
    op.create_check_constraint("ck_roles_record_scope", "roles", "record_scope IN ('own', 'team', 'all')")
    op.execute("UPDATE roles SET record_scope = 'all'")


def downgrade():
    op.drop_constraint("ck_roles_record_scope", "roles", type_="check")
    op.drop_column("roles", "record_scope")

    op.drop_column("company_profile", "customer_digits")
    op.drop_column("company_profile", "customer_prefix")

    op.drop_index("uq_customers_contacts_uid", table_name="customers_contacts")
    for name in ("is_primary", "purchasing", "mobile", "uid"):
        op.drop_column("customers_contacts", name)
    op.alter_column("customers_contacts", "billing", new_column_name="invoices")

    op.drop_index("ix_customers_name_trgm", table_name="customers")
    op.drop_index("ix_customers_email_norm", table_name="customers")
    op.drop_index("uq_customers_external_id", table_name="customers")
    op.execute("UPDATE customers SET active = false WHERE status = 'archived'")
    op.drop_constraint("ck_customers_status", "customers", type_="check")
    for name in (
        "external_id_ci",
        "version",
        "merged_into",
        "name_norm",
        "email_norm",
        "credit_hold_reason",
        "credit_hold",
        "credit_limit",
        "customer_type",
        "team",
        "salesperson",
        "external_id",
        "currency",
        "status",
    ):
        op.drop_column("customers", name)
