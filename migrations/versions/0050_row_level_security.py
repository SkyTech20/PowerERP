"""Row-level security on the business data, the application role powererp_app, generated <col>_ci key columns
(docs/decisions/0038 §2 and the T1 database review of §9).

- Generated columns: under row-level security a condition that is not leakproof (lower() is not) is evaluated only
  after the policy, so `lower(code) = 'p5'` stopped being an index condition for a non-owner role (every key lookup
  read the whole company). Each lowered key / lookup column of a table under RLS gets
  `<col>_ci text GENERATED ALWAYS AS (lower(<col>)) STORED` and its lower() index is rebuilt on those columns, with
  the same name, uniqueness and predicate (CI_INDEXES). The code filters on them (powererp.store.ci()). Adding a
  stored column rewrites the table: the migration runs at start-up with the app stopped (as 0045).
- Role powererp_app (created NOLOGIN when missing; the deployment gives it LOGIN and a password, docker/README.md):
  no owner rights, no BYPASSRLS; SELECT / INSERT / UPDATE / DELETE on the tables (never TRUNCATE: it ignores RLS),
  USAGE / SELECT / UPDATE on the sequences, the same by default on the tables and sequences of later migrations
  (ALTER DEFAULT PRIVILEGES of the role running the migrations); nothing on alembic_version; no UPDATE / DELETE on
  audit_log and policy_acceptances (evidence: only the owner's work, the purge and the anonymization, changes them).
  A server where the role cannot be created (no CREATEROLE) gets a notice and no grants: create the role and run
  the migration again (downgrade to 0047, upgrade), or grant by hand as below.
- Row-level security on RLS_TABLES (the explicit list of 0038 §2): ENABLE (not FORCE: the owner, i.e. the
  migrations, the start-up, backups, the purge and a single-client deployment that connects as the owner, is not
  limited) and one policy `tenant_company` FOR ALL USING / WITH CHECK
  `company_id = NULLIF(current_setting('app.company_id', true), '')::bigint`: the application sets app.company_id at
  the start of every transaction (powererp.database). Unset = no row, and an insert of another company is refused.
  Not under RLS (layers 1 and 2 of 0038 §2, with an account filter): child tables, account and platform tables, and
  branches, user_companies, user_branches (context resolution, switcher), agent_keys (found by hash before the
  tenant), audit_log and mail_log (rows with a null company), account_exports (listed for the whole account);
  tests/test_rls.py fails on a new table with a NOT NULL company_id that is in neither list.

A later company-scoped table (idempotency_keys 0048, outbox_events 0049, CRM, quotes): when it exists before this
migration runs, one line in RLS_TABLES; when created after, its own migration enables RLS with the same SQL
(`enable_rls()` here) and its case-insensitive keys use <col>_ci columns.

Downgrade: the policies and grants go, the lower() indexes come back and the generated columns are dropped. The role
stays (it belongs to the server, other databases may use it).

Revision ID: 0050
Revises: 0047
Create Date: 2026-12-22
"""

import re

from alembic import op
from sqlalchemy import text

revision = "0050"
down_revision = "0048"
branch_labels = None
depends_on = None

APP_ROLE = "powererp_app"
POLICY = "tenant_company"
COMPANY_SETTING = "NULLIF(current_setting('app.company_id', true), '')::bigint"

# The business-data tables under row-level security (docs/decisions/0038 §2): every table with a NOT NULL company_id
# but the exclusions above. A new one is one line here.
RLS_TABLES = (
    # master data (TableSpec, models/master.py)
    "gl_accounts",
    "cost_centers",
    "projects",
    "suppliers",
    "tax_codes",
    "tax_groups",
    "uoms",
    "uom_conversions",
    "product_categories",
    "products",
    "warehouses",
    "locations",
    "stock_params",
    "stock_movements",
    "stock_counts",
    # production and quality (models/production.py, quality.py)
    "calendars",
    "calendar_exceptions",
    "capabilities",
    "work_centers",
    "resources",
    "operations",
    "setup_families",
    "setup_matrices",
    "downtime_reasons",
    "scrap_reasons",
    "product_mfg",
    "recipes",
    "production_orders",
    "lot_status",
    "nonconformances",
    # sales (models/sales.py)
    "customers",
    "price_lists",
    "company_profile",
    "sales_invoices",
    # purchasing (models/purchasing.py)
    "purchase_orders",
    "receptions",
    "ap_invoices",
    "purchase_price_variances",
    "doc_sequences",
    # stock (models/stock.py), company mail settings (models/core.py)
    "stock_balances",
    "company_mail_settings",
    # API foundations (0048, docs/decisions/0042): the platform jobs that read every company run as the owner
    "idempotency_keys",
    "outbox_events",
)

# The lower() indexes of the RLS tables, moved onto the generated <col>_ci columns: name -> (table, columns, unique,
# predicate). "lower(x)" becomes the column x_ci (the downgrade puts the expression back).
CI_INDEXES = {
    "uq_gl_accounts_key": ("gl_accounts", ("company_id", "lower(code)"), True, None),
    "uq_cost_centers_key": ("cost_centers", ("company_id", "lower(cc1)", "lower(cc2)"), True, None),
    "uq_projects_key": ("projects", ("company_id", "lower(code)"), True, None),
    "uq_suppliers_key": ("suppliers", ("company_id", "lower(code)"), True, None),
    "uq_tax_codes_key": ("tax_codes", ("company_id", "lower(code)"), True, None),
    "uq_tax_groups_key": ("tax_groups", ("company_id", "lower(code)"), True, None),
    "uq_uoms_key": ("uoms", ("company_id", "lower(code)"), True, None),
    "uq_uom_conversions_key": ("uom_conversions", ("company_id", "lower(from_uom)", "lower(to_uom)"), True, None),
    "uq_product_categories_key": ("product_categories", ("company_id", "lower(code)"), True, None),
    "uq_products_key": ("products", ("company_id", "lower(code)"), True, None),
    "uq_warehouses_key": ("warehouses", ("company_id", "lower(code)"), True, None),
    "uq_locations_key": ("locations", ("company_id", "lower(warehouse)", "lower(code)"), True, None),
    "uq_stock_params_key": ("stock_params", ("company_id", "lower(product)", "lower(warehouse)"), True, None),
    "uq_calendars_key": ("calendars", ("company_id", "lower(code)"), True, None),
    "uq_calendar_exceptions_key": ("calendar_exceptions", ("company_id", "lower(calendar)", "date"), True, None),
    "uq_capabilities_key": ("capabilities", ("company_id", "lower(code)"), True, None),
    "uq_work_centers_key": ("work_centers", ("company_id", "lower(code)"), True, None),
    "uq_resources_key": ("resources", ("company_id", "lower(code)"), True, None),
    "uq_operations_key": ("operations", ("company_id", "lower(code)"), True, None),
    "uq_setup_families_key": ("setup_families", ("company_id", "lower(code)"), True, None),
    "uq_setup_matrices_key": ("setup_matrices", ("company_id", "scope", "lower(scope_code)"), True, None),
    "uq_downtime_reasons_key": ("downtime_reasons", ("company_id", "lower(code)"), True, None),
    "uq_scrap_reasons_key": ("scrap_reasons", ("company_id", "lower(code)"), True, None),
    "uq_product_mfg_key": ("product_mfg", ("company_id", "lower(product)"), True, None),
    "uq_recipes_key": ("recipes", ("company_id", "lower(product)", "lower(revision)"), True, None),
    "uq_lot_status_key": ("lot_status", ("company_id", "lower(product)", "lower(lot)"), True, None),
    "uq_customers_key": ("customers", ("company_id", "lower(code)"), True, None),
    "uq_price_lists_key": ("price_lists", ("company_id", "lower(code)"), True, None),
    "uq_company_profile_key": ("company_profile", ("company_id", "lower(code)"), True, None),
    "uq_stock_balances_key": (
        "stock_balances",
        ("company_id", "lower(product)", "lower(warehouse)", "lower(location)", "lower(lot)", "lower(serial)"),
        True,
        None,
    ),
    "ix_stock_movements_product": ("stock_movements", ("company_id", "lower(product)"), False, None),
    "ix_stock_movements_lot": ("stock_movements", ("company_id", "lower(lot)"), False, None),
    "ix_ap_invoices_supplier_number": (
        "ap_invoices",
        ("company_id", "lower(supplier_code)", "lower(invoice_number)"),
        True,
        "supplier_code IS NOT NULL AND invoice_number IS NOT NULL AND invoice_number <> ''",
    ),
    "ix_ppv_supplier": ("purchase_price_variances", ("company_id", "lower(supplier_code)", "invoice_date"), False, None),
}

_LOWER = re.compile(r"^lower\((\w+)\)$")


def _lowered(col: str) -> str | None:
    m = _LOWER.match(col)
    return m.group(1) if m else None


def _ci_columns() -> dict[str, list[str]]:
    """table -> the columns that get a generated <col>_ci (in the order first named)."""
    out: dict[str, list[str]] = {}
    for table, cols, _unique, _where in CI_INDEXES.values():
        for c in cols:
            base = _lowered(c)
            if base and base not in out.setdefault(table, []):
                out[table].append(base)
    return out


def _create_index(name: str, table: str, cols: list[str], unique: bool, where: str | None) -> None:
    op.execute(
        f"CREATE {'UNIQUE ' if unique else ''}INDEX {name} ON {table} ({', '.join(cols)})"
        + (f" WHERE {where}" if where else "")
    )


def enable_rls(table: str) -> None:
    """Row-level security on a company table: what a later migration repeats for a new company-scoped table."""
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {POLICY} ON {table} FOR ALL "
        f"USING (company_id = {COMPANY_SETTING}) WITH CHECK (company_id = {COMPANY_SETTING})"
    )


def _role_exists() -> bool:
    return bool(op.get_bind().execute(text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": APP_ROLE}).first())


def upgrade():
    # 1. generated <col>_ci columns (one ALTER per table: one rewrite) and the indexes moved onto them
    for table, cols in _ci_columns().items():
        adds = ", ".join(f"ADD COLUMN {c}_ci text GENERATED ALWAYS AS (lower({c})) STORED" for c in cols)
        op.execute(f"ALTER TABLE {table} {adds}")
    for name, (table, cols, unique, where) in CI_INDEXES.items():
        op.execute(f"DROP INDEX IF EXISTS {name}")
        _create_index(name, table, [f"{b}_ci" if (b := _lowered(c)) else c for c in cols], unique, where)

    # 2. the application role (two databases of one server migrating at once may both try: either one creates it)
    op.execute(
        f"""
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{APP_ROLE}') THEN
        BEGIN
            CREATE ROLE {APP_ROLE} NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
        EXCEPTION
            WHEN duplicate_object OR unique_violation THEN NULL;
            WHEN insufficient_privilege THEN
                RAISE NOTICE 'PowerERP: cannot create the role {APP_ROLE} (no CREATEROLE): create it, then migrate again';
        END;
    END IF;
END
$$;
"""
    )
    if _role_exists():
        op.execute(f"GRANT USAGE ON SCHEMA public TO {APP_ROLE}")
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {APP_ROLE}")
        op.execute(f"GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA public TO {APP_ROLE}")
        op.execute(f"REVOKE ALL ON alembic_version FROM {APP_ROLE}")
        op.execute(f"REVOKE UPDATE, DELETE ON audit_log, policy_acceptances FROM {APP_ROLE}")
        op.execute(
            f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {APP_ROLE}"
        )
        op.execute(f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT, UPDATE ON SEQUENCES TO {APP_ROLE}")

    # 3. row-level security on the business data
    for table in RLS_TABLES:
        enable_rls(table)


def downgrade():
    for table in RLS_TABLES:
        op.execute(f"DROP POLICY IF EXISTS {POLICY} ON {table}")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    if _role_exists():
        op.execute(
            f"ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE SELECT, INSERT, UPDATE, DELETE ON TABLES FROM {APP_ROLE}"
        )
        op.execute(
            f"ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE USAGE, SELECT, UPDATE ON SEQUENCES FROM {APP_ROLE}"
        )
        op.execute(f"REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {APP_ROLE}")
        op.execute(f"REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM {APP_ROLE}")
        op.execute(f"REVOKE USAGE ON SCHEMA public FROM {APP_ROLE}")
    for name, (table, cols, unique, where) in CI_INDEXES.items():
        op.execute(f"DROP INDEX IF EXISTS {name}")
        _create_index(name, table, list(cols), unique, where)
    for table, cols in _ci_columns().items():
        op.execute(f"ALTER TABLE {table} " + ", ".join(f"DROP COLUMN {c}_ci" for c in cols))
