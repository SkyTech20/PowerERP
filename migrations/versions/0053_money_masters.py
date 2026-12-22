"""Sales v2 W0 / F5 (docs/decisions/0041 §7, §11): the money masters and the invoices' currency, due date and version.

- currencies (TableSpec, key cCode): iDecimals, the decimals of an amount in that currency. Seeded for each existing
  company with CAD, USD and EUR (2 decimals); a company created later uses the same standard rows from the code
  (powererp/modules/sales/money.py) until it saves its own.
- payment_terms (TableSpec, key cCode): iDays and cBasis (invoice_date / end_of_month). Seeded for each existing
  company with DUE, N15, N30, N45, N60 and EOM30.
- sales_invoices (+): currency (backfilled with the company's: company_profile.currency, else CAD), due_date (the
  posted invoices: their date plus the days of a term code "N<days>" / "net <days>", else their date), version (the
  stale check; 0 for the rows written before, a new document starts at 1).
- Both new tables have a NOT NULL company_id: row-level security in this migration (enable_rls() of 0050).

Downgrade: the columns and the tables are dropped (the seeded rows go with them).

Revision ID: 0053
Revises: 0052
Create Date: 2026-12-22
"""

import importlib.util
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision = "0053"
down_revision = "0052"
branch_labels = None
depends_on = None


def _rls():
    """The module of migration 0050 (its enable_rls(), the same SQL for every company table)."""
    path = Path(__file__).with_name("0050_row_level_security.py")
    spec = importlib.util.spec_from_file_location("migration_0050_row_level_security", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


CURRENCIES = (
    ("CAD", "Dollar canadien", "Canadian dollar", 2),
    ("USD", "Dollar américain", "US dollar", 2),
    ("EUR", "Euro", "Euro", 2),
)
TERMS = (
    ("DUE", "Payable sur réception", "Due on receipt", 0, "invoice_date"),
    ("N15", "Net 15 jours", "Net 15 days", 15, "invoice_date"),
    ("N30", "Net 30 jours", "Net 30 days", 30, "invoice_date"),
    ("N45", "Net 45 jours", "Net 45 days", 45, "invoice_date"),
    ("N60", "Net 60 jours", "Net 60 days", 60, "invoice_date"),
    ("EOM30", "Net 30 jours fin de mois", "Net 30 days end of month", 30, "end_of_month"),
)


def _master(name, *columns, checks=()):
    op.create_table(
        name,
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("code", sa.Text(), server_default="", nullable=False),
        sa.Column("desc_fr", sa.Text(), server_default="", nullable=False),
        sa.Column("desc_en", sa.Text(), server_default="", nullable=False),
        *columns,
        sa.Column("active", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("code_ci", sa.Text(), sa.Computed("lower(code)", persisted=True), nullable=True),
        *checks,
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"]),
        sa.PrimaryKeyConstraint("id"),
        comment="business key: lower(code)",
    )
    op.create_index(op.f(f"ix_{name}_company_id"), name, ["company_id"], unique=False)
    op.create_index(f"uq_{name}_key", name, ["company_id", "code_ci"], unique=True)


def upgrade():
    _master("currencies", sa.Column("decimals", sa.Integer(), server_default="0", nullable=False))
    _master(
        "payment_terms",
        sa.Column("days", sa.Integer(), server_default="0", nullable=False),
        sa.Column("basis", sa.String(length=30), server_default="invoice_date", nullable=False),
        checks=(sa.CheckConstraint("basis IN ('invoice_date', 'end_of_month')", name="ck_payment_terms_basis"),),
    )
    rls = _rls()
    rls.enable_rls("currencies")
    rls.enable_rls("payment_terms")

    bind = op.get_bind()
    for code, fr, en, decimals in CURRENCIES:
        bind.execute(
            sa.text(
                "INSERT INTO currencies (company_id, code, desc_fr, desc_en, decimals, active) "
                "SELECT id, :code, :fr, :en, :decimals, true FROM companies ON CONFLICT DO NOTHING"
            ),
            {"code": code, "fr": fr, "en": en, "decimals": decimals},
        )
    for code, fr, en, days, basis in TERMS:
        bind.execute(
            sa.text(
                "INSERT INTO payment_terms (company_id, code, desc_fr, desc_en, days, basis, active) "
                "SELECT id, :code, :fr, :en, :days, :basis, true FROM companies ON CONFLICT DO NOTHING"
            ),
            {"code": code, "fr": fr, "en": en, "days": days, "basis": basis},
        )

    op.add_column("sales_invoices", sa.Column("currency", sa.Text(), server_default="", nullable=False))
    op.add_column("sales_invoices", sa.Column("due_date", sa.Date(), nullable=True))
    op.add_column("sales_invoices", sa.Column("version", sa.Integer(), server_default="0", nullable=False))
    op.execute(
        """
UPDATE sales_invoices s
   SET currency = COALESCE(
           (SELECT NULLIF(upper(trim(p.currency)), '') FROM company_profile p
             WHERE p.company_id = s.company_id ORDER BY p.id LIMIT 1),
           'CAD')
"""
    )
    op.execute(
        r"""
UPDATE sales_invoices
   SET due_date = date + COALESCE(
           substring(regexp_replace(lower(term_code), '^net', 'n') FROM '^n\s*(\d{1,4})$')::int, 0)
 WHERE type = 'invoice' AND status = 'posted' AND date IS NOT NULL
"""
    )


def downgrade():
    op.drop_column("sales_invoices", "version")
    op.drop_column("sales_invoices", "due_date")
    op.drop_column("sales_invoices", "currency")
    for name in ("payment_terms", "currencies"):
        op.execute(f"DROP POLICY IF EXISTS tenant_company ON {name}")
        op.drop_index(f"uq_{name}_key", table_name=name)
        op.drop_index(op.f(f"ix_{name}_company_id"), table_name=name)
        op.drop_table(name)
