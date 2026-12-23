"""CRM import, duplicates and merge (docs/decisions/0041 §2.4, wave W2 task A).

- import_jobs: an import file (customers, contacts or leads), its columns and mapping, its status (ready until
  confirmed, then done) and its counts; import_rows: the cells of each row and its planned / done action (create,
  update, flag, error, skip), the record it created / updated, its error and the possible duplicate it was flagged
  with. Nothing is written to the records before the confirm.
- crm_duplicate_candidates: a pair of possible duplicates (customers or leads, ids a < b, unique per company and
  kind), its score and reasons, open / dismissed / merged. Flagged by an import or a scan, never merged by itself.
- customers (+): business_no (NEQ / business number), phone_norm and business_no_norm (the duplicate detection, with
  the rule of powererp.modules.sales.normalize: the phone of the existing rows is computed here, in SQL), their indexes.
- crm_leads (+): external_id (import key) and its generated external_id_ci, unique per company when not empty.
- Row-level security on the three new tables (enable_rls() of 0050).
- The USER role of each account gets the permissions of the two new screens (crm.import, crm.duplicates), as 0054 did.

Downgrade: the tables, the columns, the indexes and the permissions go.

Revision ID: 0059
Revises: 0058
Create Date: 2026-12-22
"""

import importlib.util
from pathlib import Path

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0059"
down_revision = "0058"
branch_labels = None
depends_on = None

RLS_TABLES = ("import_jobs", "import_rows", "crm_duplicate_candidates")
# the permissions of the screens at this revision (powererp/core/permissions.py), written out
PERMISSIONS = (
    "crm.import:view",
    "crm.import:create",
    "crm.duplicates:view",
    "crm.duplicates:edit",
    "crm.duplicates:merge",
)


def _enable_rls(table: str) -> None:
    """enable_rls() of migration 0050 (the module name starts with a digit: loaded from its file)."""
    spec = importlib.util.spec_from_file_location("_rls_0050", Path(__file__).with_name("0050_row_level_security.py"))
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.enable_rls(table)


def _txt(name: str) -> sa.Column:
    return sa.Column(name, sa.Text(), server_default="", nullable=False)


def _int(name: str) -> sa.Column:
    return sa.Column(name, sa.Integer(), server_default="0", nullable=False)


def upgrade():
    # ---- customers: the NEQ / business number and the normalized phone and number
    op.add_column("customers", _txt("business_no"))
    op.add_column("customers", _txt("phone_norm"))
    op.add_column("customers", _txt("business_no_norm"))
    # normalize_phone (the last 10 digits), in SQL; business_no is new: empty everywhere
    op.execute(r"UPDATE customers SET phone_norm = right(regexp_replace(phone, '\D', '', 'g'), 10) WHERE phone <> ''")
    op.create_index(
        "ix_customers_phone_norm",
        "customers",
        ["company_id", "phone_norm"],
        unique=False,
        postgresql_where=sa.text("phone_norm <> ''"),
    )
    op.create_index(
        "ix_customers_business_no_norm",
        "customers",
        ["company_id", "business_no_norm"],
        unique=False,
        postgresql_where=sa.text("business_no_norm <> ''"),
    )

    # ---- crm_leads: the import key
    op.add_column("crm_leads", _txt("external_id"))
    op.execute("ALTER TABLE crm_leads ADD COLUMN external_id_ci text GENERATED ALWAYS AS (lower(external_id)) STORED")
    op.create_index(
        "uq_crm_leads_external_id",
        "crm_leads",
        ["company_id", "external_id_ci"],
        unique=True,
        postgresql_where=sa.text("external_id <> ''"),
    )

    # ---- import_jobs, import_rows
    op.create_table(
        "import_jobs",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        _txt("filename"),
        sa.Column("status", sa.String(length=20), server_default="ready", nullable=False),
        sa.Column("dry_run", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("columns", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False),
        sa.Column("mapping", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False),
        _int("total_rows"),
        _int("created"),
        _int("updated"),
        _int("flagged"),
        _int("errors"),
        _txt("created_by"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("kind IN ('customers', 'contacts', 'leads')", name="ck_import_jobs_kind"),
        sa.CheckConstraint(
            "status IN ('validating', 'ready', 'running', 'done', 'failed')", name="ck_import_jobs_status"
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_import_jobs_company", "import_jobs", ["company_id", "created_at"], unique=False)
    op.create_table(
        "import_rows",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("job_id", sa.BigInteger(), nullable=False),
        sa.Column("row_no", sa.Integer(), nullable=False),
        sa.Column("data", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False),
        _txt("external_id"),
        sa.Column("action", sa.String(length=10), server_default="create", nullable=False),
        _txt("record_code"),
        _txt("error"),
        _txt("field"),
        _txt("candidate"),
        sa.CheckConstraint("action IN ('create', 'update', 'flag', 'error', 'skip')", name="ck_import_rows_action"),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"]),
        sa.ForeignKeyConstraint(["job_id"], ["import_jobs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("uq_import_rows_job_row", "import_rows", ["company_id", "job_id", "row_no"], unique=True)

    # ---- crm_duplicate_candidates
    op.create_table(
        "crm_duplicate_candidates",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("record_a", sa.BigInteger(), nullable=False),
        sa.Column("record_b", sa.BigInteger(), nullable=False),
        sa.Column("score", sa.Numeric(), server_default="0", nullable=False),
        sa.Column("reasons", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False),
        sa.Column("status", sa.String(length=10), server_default="open", nullable=False),
        _txt("source"),
        sa.Column("job_id", sa.BigInteger(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        _txt("decided_by"),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("kind IN ('customer', 'lead')", name="ck_crm_duplicate_candidates_kind"),
        sa.CheckConstraint("status IN ('open', 'dismissed', 'merged')", name="ck_crm_duplicate_candidates_status"),
        sa.CheckConstraint("record_a < record_b", name="ck_crm_duplicate_candidates_order"),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_crm_duplicate_candidates_pair",
        "crm_duplicate_candidates",
        ["company_id", "kind", "record_a", "record_b"],
        unique=True,
    )
    op.create_index(
        "ix_crm_duplicate_candidates_status",
        "crm_duplicate_candidates",
        ["company_id", "kind", "status"],
        unique=False,
    )

    for table in RLS_TABLES:
        _enable_rls(table)
    for permission in PERMISSIONS:
        op.execute(
            sa.text(
                "INSERT INTO role_permissions (role_id, permission) SELECT id, :p FROM roles WHERE code = 'USER' "
                "ON CONFLICT DO NOTHING"
            ).bindparams(p=permission)
        )


def downgrade():
    op.execute(
        sa.text(
            "DELETE FROM role_permissions WHERE permission LIKE 'crm.import:%' OR permission LIKE 'crm.duplicates:%'"
        )
    )
    op.drop_index("ix_crm_duplicate_candidates_status", table_name="crm_duplicate_candidates")
    op.drop_index("uq_crm_duplicate_candidates_pair", table_name="crm_duplicate_candidates")
    op.drop_table("crm_duplicate_candidates")
    op.drop_index("uq_import_rows_job_row", table_name="import_rows")
    op.drop_table("import_rows")
    op.drop_index("ix_import_jobs_company", table_name="import_jobs")
    op.drop_table("import_jobs")
    op.drop_index("uq_crm_leads_external_id", table_name="crm_leads", postgresql_where=sa.text("external_id <> ''"))
    op.drop_column("crm_leads", "external_id_ci")
    op.drop_column("crm_leads", "external_id")
    op.drop_index(
        "ix_customers_business_no_norm", table_name="customers", postgresql_where=sa.text("business_no_norm <> ''")
    )
    op.drop_index("ix_customers_phone_norm", table_name="customers", postgresql_where=sa.text("phone_norm <> ''"))
    op.drop_column("customers", "business_no_norm")
    op.drop_column("customers", "phone_norm")
    op.drop_column("customers", "business_no")
