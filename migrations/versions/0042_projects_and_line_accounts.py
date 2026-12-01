"""Projects master; GL account, cost center and project on the document lines (docs/decisions/0026).

- projects: the projects of the accounting system (code, French and English descriptions, active), one list per
  company. Filled with one project per distinct non-empty project of the products (description = the code), so no
  product loses its value now that cProject must name an existing project; the products and the purchase lines
  then name it as the project writes it (one code per project, ignoring case and spaces).
- purchase_order_lines: gl_account, cc1, cc2, project (cGL, cCC1, cCC2, cProject); reception_lines and
  ap_invoice_lines: project (cProject). A PO / reception / invoice line that already held one of these keys in its
  JSONB extra (SkyAI data, older records) gets it moved into the column. getPODetails.p and getReceivingDetails.p
  serialize fixed key lists: they do not send the new fields.
- sales_invoices_lines: gl, cc1, cc2, project.
- The roles get gl.projects:<action> for every gl.accounts:<action> they have (the new screen General Ledger >
  Projects has its own permission).

Downgrade: the projects stay as text on the products and the lines; the purchase lines get their new columns back
into their JSONB extra (nothing lost). It stops, and changes nothing, while a project was entered by hand (a
description other than its code, an English description, inactive: dropping it would lose that), or while a sales
invoice line holds an account, a cost center or a project (accounting data, and those lines have no extra to keep
them in); it lists what it found (first 20). Once the sales lines have accounts, the database cannot go back.

Revision ID: 0042
Revises: 0041
Create Date: 2026-12-01
"""

import sqlalchemy as sa
from alembic import op

revision = "0042"
down_revision = "0041"
branch_labels = None
depends_on = None

PO_LINE = {"cGL": "gl_account", "cCC1": "cc1", "cCC2": "cc2", "cProject": "project"}
PROJECT_ONLY = {"cProject": "project"}
PURCHASE_LINES = (("purchase_order_lines", PO_LINE), ("reception_lines", PROJECT_ONLY), ("ap_invoice_lines", PROJECT_ONLY))
SALES_LINE_COLUMNS = ("gl", "cc1", "cc2", "project")
ACTIONS = ("view", "create", "edit", "delete")


def upgrade():
    op.create_table(
        "projects",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("code", sa.Text(), server_default="", nullable=False),
        sa.Column("description", sa.Text(), server_default="", nullable=False),
        sa.Column("desc_en", sa.Text(), server_default="", nullable=False),
        sa.Column("active", sa.Boolean(), server_default="false", nullable=False),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"]),
        sa.PrimaryKeyConstraint("id"),
        comment="business key: lower(code)",
    )
    op.create_index(op.f("ix_projects_company_id"), "projects", ["company_id"], unique=False)
    op.create_index("uq_projects_key", "projects", [sa.text("company_id"), sa.text("lower(code)")], unique=True)

    for table, fields in PURCHASE_LINES:
        for key, col in fields.items():
            op.add_column(table, sa.Column(col, sa.Text(), nullable=True))
            # a value kept in extra so far (SkyAI data, older records) goes into its column
            op.execute(
                sa.text(f"UPDATE {table} SET {col} = extra ->> '{key}', extra = extra - '{key}' WHERE extra ? '{key}'")
            )
    for col in SALES_LINE_COLUMNS:
        op.add_column("sales_invoices_lines", sa.Column(col, sa.Text(), server_default="", nullable=False))

    # one project per distinct project of the products (and of the purchase lines moved above), ignoring case (the
    # code of the first in byte order, COLLATE "C", the same on every server: "CHANTIER-1" for "Chantier-1" and
    # "CHANTIER-1"), its description the code
    sources = " UNION ALL ".join(
        [
            "SELECT company_id, btrim(project) AS code FROM products",
            *(
                f"SELECT p.company_id, btrim(l.project) FROM {table} l JOIN {parent} p ON p.id = l.parent_id"
                for table, parent in (
                    ("purchase_order_lines", "purchase_orders"),
                    ("reception_lines", "receptions"),
                    ("ap_invoice_lines", "ap_invoices"),
                )
            ),
        ]
    )
    op.execute(
        sa.text(
            "INSERT INTO projects (company_id, code, description, desc_en, active) "
            "SELECT DISTINCT ON (company_id, lower(code)) company_id, code, code, '', true "
            f"FROM ({sources}) s WHERE code IS NOT NULL AND code <> '' "
            'ORDER BY company_id, lower(code), code COLLATE "C"'
        )
    )
    # the products and the lines then name their project as it writes it ("Chantier-1" -> "CHANTIER-1", no spaces)
    op.execute(
        sa.text(
            "UPDATE products t SET project = p.code FROM projects p "
            "WHERE p.company_id = t.company_id AND lower(btrim(t.project)) = lower(p.code) AND t.project <> p.code"
        )
    )
    for table, parent in (
        ("purchase_order_lines", "purchase_orders"),
        ("reception_lines", "receptions"),
        ("ap_invoice_lines", "ap_invoices"),
    ):
        op.execute(
            sa.text(
                f"UPDATE {table} l SET project = p.code FROM {parent} d, projects p "
                "WHERE d.id = l.parent_id AND p.company_id = d.company_id "
                "AND lower(btrim(l.project)) = lower(p.code) AND l.project <> p.code"
            )
        )
    for action in ACTIONS:
        op.execute(
            sa.text(
                "INSERT INTO role_permissions (role_code, permission) "
                f"SELECT role_code, 'gl.projects:{action}' FROM role_permissions "
                f"WHERE permission = 'gl.accounts:{action}' ON CONFLICT DO NOTHING"
            )
        )


def _stop_on_projects():
    """The downgrade drops the projects: the codes stay as text on the products and the lines, and an upgrade makes
    them again (description = code, active). A project with more than that (a description, an English one, made
    inactive) was entered by hand: the downgrade stops, changes nothing, and lists them (first 20)."""
    rows = (
        op.get_bind()
        .execute(
            sa.text(
                "SELECT company_id, code, description, desc_en, active FROM projects "
                "WHERE description <> code OR desc_en <> '' OR NOT active ORDER BY 1, 2"
            )
        )
        .all()
    )
    if rows:
        found = "; ".join(" / ".join(str(v) for v in r) for r in rows[:20])
        more = f" (first 20 of {len(rows)})" if len(rows) > 20 else ""
        raise RuntimeError(
            f"downgrade of migration 0042 stopped, nothing was changed: {len(rows)} projects entered by hand{more} "
            f"(company_id / code / description / English / active): {found}. Dropping the table would lose them."
        )


def downgrade():
    filled = " OR ".join(f"{c} <> ''" for c in SALES_LINE_COLUMNS)
    rows = (
        op.get_bind()
        .execute(
            sa.text(
                "SELECT i.company_id, i.invoice_no, i.no, l.line_no, l.gl, l.cc1, l.cc2, l.project "
                "FROM sales_invoices_lines l JOIN sales_invoices i ON i.id = l.parent_id "
                f"WHERE {filled} ORDER BY 1, 3, 4"
            )
        )
        .all()
    )
    _stop_on_projects()
    if rows:
        found = "; ".join(" / ".join(str(v) for v in r) for r in rows[:20])
        more = f" (first 20 of {len(rows)})" if len(rows) > 20 else ""
        raise RuntimeError(
            f"downgrade of migration 0042 stopped, nothing was changed: {len(rows)} sales invoice lines with a GL "
            f"account, a cost center or a project{more} (company_id / invoice / draft / line / GL / CC1 / CC2 / "
            f"project): {found}. They are accounting data and the lines have no other place to keep them, so the "
            "database cannot go back before 0042."
        )
    op.execute(sa.text("DELETE FROM role_permissions WHERE permission LIKE 'gl.projects:%'"))
    for col in reversed(SALES_LINE_COLUMNS):
        op.drop_column("sales_invoices_lines", col)
    for table, fields in reversed(PURCHASE_LINES):
        for key, col in reversed(list(fields.items())):
            # back into the JSONB extra, where the records of before 0042 keep the keys without a column
            op.execute(
                sa.text(
                    f"UPDATE {table} SET extra = extra || jsonb_build_object('{key}', {col}) WHERE {col} IS NOT NULL"
                )
            )
            op.drop_column(table, col)
    op.drop_index("uq_projects_key", table_name="projects")
    op.drop_index(op.f("ix_projects_company_id"), table_name="projects")
    op.drop_table("projects")
