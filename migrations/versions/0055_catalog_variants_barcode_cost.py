"""Catalog v2 (docs/decisions/0041 §3, item P1): variants, unique barcodes, the cost permission.

- item_attributes (a company table: row-level security, the same SQL as enable_rls() of 0050) and their values
  (item_attributes_values, a child table: not under RLS, as every child table).
- products: is_template (a template is not sold, stocked or priced itself), template (the code of the template of a
  variant), combination_key (the sorted "attr=value" list of a variant) and products_variant_values (child).
  Unique (company_id, template, combination_key) WHERE template <> ''.
- Barcode: unique (company_id, upc) WHERE upc <> ''. A barcode held by several products of a company is kept on the
  first one (lowest id); the others keep it in their notes ("UPC <code> (duplicate, migration 0055)") and lose it,
  so no value is lost and the index can be made. The check digit is checked by the service when a barcode is typed,
  not here (an older code stays until it is changed).
- inv.items:cost (cost and margin visible): given to every role that has inv.items:view, so no role loses what it
  sees today (the role presets of 0041 §12.2 give it or not to new roles).

Downgrade: the attributes, the values of the variants and the new columns go (the variants stay as plain products);
the duplicate barcodes moved to the notes are not put back (two products cannot hold one barcode under the index of
an upgrade either); the permission is taken back.

Revision ID: 0055
Revises: 0054
Create Date: 2026-12-22
"""

import importlib.util
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision = "0055"
down_revision = "0054"
branch_labels = None
depends_on = None


def _rls():
    """The module of migration 0050 (its enable_rls(): the same SQL for a new company table)."""
    path = Path(__file__).with_name("0050_row_level_security.py")
    spec = importlib.util.spec_from_file_location("migration_0050", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def upgrade():
    rls = _rls()
    op.create_table(
        "item_attributes",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("code", sa.Text(), server_default="", nullable=False),
        sa.Column("desc_fr", sa.Text(), server_default="", nullable=False),
        sa.Column("desc_en", sa.Text(), server_default="", nullable=False),
        sa.Column("code_ci", sa.Text(), sa.Computed("lower(code)", persisted=True), nullable=True),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"]),
        sa.PrimaryKeyConstraint("id"),
        comment="business key: lower(code)",
    )
    op.create_index(op.f("ix_item_attributes_company_id"), "item_attributes", ["company_id"], unique=False)
    op.create_index("uq_item_attributes_key", "item_attributes", ["company_id", "code_ci"], unique=True)
    op.create_table(
        "item_attributes_values",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("parent_id", sa.BigInteger(), nullable=False),
        sa.Column("line_no", sa.Integer(), nullable=False),
        sa.Column("code", sa.Text(), server_default="", nullable=False),
        sa.Column("desc_fr", sa.Text(), server_default="", nullable=False),
        sa.Column("desc_en", sa.Text(), server_default="", nullable=False),
        sa.Column("seq", sa.Integer(), server_default="0", nullable=False),
        sa.ForeignKeyConstraint(["parent_id"], ["item_attributes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_item_attributes_values_parent_id"), "item_attributes_values", ["parent_id"], unique=False)
    rls.enable_rls("item_attributes")

    op.add_column("products", sa.Column("is_template", sa.Boolean(), server_default="false", nullable=False))
    op.add_column("products", sa.Column("template", sa.Text(), server_default="", nullable=False))
    op.add_column("products", sa.Column("combination_key", sa.Text(), server_default="", nullable=False))
    op.create_table(
        "products_variant_values",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("parent_id", sa.BigInteger(), nullable=False),
        sa.Column("line_no", sa.Integer(), nullable=False),
        sa.Column("attribute", sa.Text(), server_default="", nullable=False),
        sa.Column("value", sa.Text(), server_default="", nullable=False),
        sa.ForeignKeyConstraint(["parent_id"], ["products.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_products_variant_values_parent_id"), "products_variant_values", ["parent_id"], unique=False
    )
    op.create_index(
        "uq_products_variant",
        "products",
        ["company_id", "template", "combination_key"],
        unique=True,
        postgresql_where=sa.text("template <> ''"),
    )

    # a barcode held twice in a company: kept on the first product, moved to the notes of the others
    op.execute(
        sa.text(
            "UPDATE products p SET notes = CASE WHEN p.notes = '' THEN '' ELSE p.notes || E'\\n' END || 'UPC ' "
            "|| p.upc || ' (duplicate, migration 0055)', upc = '' FROM products f "
            "WHERE f.company_id = p.company_id AND f.upc = p.upc AND f.id < p.id AND p.upc <> ''"
        )
    )
    op.create_index(
        "uq_products_upc", "products", ["company_id", "upc"], unique=True, postgresql_where=sa.text("upc <> ''")
    )

    op.execute(
        sa.text(
            "INSERT INTO role_permissions (role_id, permission) "
            "SELECT role_id, 'inv.items:cost' FROM role_permissions WHERE permission = 'inv.items:view' "
            "ON CONFLICT DO NOTHING"
        )
    )


def downgrade():
    op.execute(sa.text("DELETE FROM role_permissions WHERE permission = 'inv.items:cost'"))
    op.drop_index("uq_products_upc", table_name="products", postgresql_where=sa.text("upc <> ''"))
    op.drop_index("uq_products_variant", table_name="products", postgresql_where=sa.text("template <> ''"))
    op.drop_index(op.f("ix_products_variant_values_parent_id"), table_name="products_variant_values")
    op.drop_table("products_variant_values")
    op.drop_column("products", "combination_key")
    op.drop_column("products", "template")
    op.drop_column("products", "is_template")
    op.execute(sa.text("DROP POLICY IF EXISTS tenant_company ON item_attributes"))
    op.drop_index(op.f("ix_item_attributes_values_parent_id"), table_name="item_attributes_values")
    op.drop_table("item_attributes_values")
    op.drop_index("uq_item_attributes_key", table_name="item_attributes")
    op.drop_index(op.f("ix_item_attributes_company_id"), table_name="item_attributes")
    op.drop_table("item_attributes")
