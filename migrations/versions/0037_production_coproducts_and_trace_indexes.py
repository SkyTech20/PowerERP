"""Production review: co-products and by-products of the orders, the indexes the traceability reads by lot, the
actions complete / close / reopen of the production orders, the strict issue setting of the recipes.

- production_orders_coproducts: the co-products and by-products of the recipe for the quantity of the order
  (docs/decisions/0010);
- production_orders_outputs.product / kind: the product of a lot made (the order's, or a co-product) and what it is
  (main, coproduct, byproduct); the rows already there get the product of their order and "main";
- recipes.strict_issue: refuse a report while a lot-controlled material is not issued (else a warning);
- production_orders.reported_cost: the cost the reports took so far, before its split between the outputs;
- indexes: production_orders_issues (lower(component), lower(lot)), production_orders_outputs (lower(product),
  lower(lot)), sales_invoices_allocations (movement); the one of stock_movements by lot comes with 0035;
- permissions: prod.orders:complete, prod.orders:close and prod.orders:reopen are new actions (they were under
  prod.orders:release): every role that could release orders gets them, so nobody loses an ability; each role
  changed gets a role_history row (user "system", note "migration 0037").

Downgrade: removes every role_permissions row of prod.orders:complete / close / reopen, including the grants added
by hand (Administration > Roles) after the upgrade, since those permissions do not exist before 0037; and the
role_history rows of the note "migration 0037".

Revision ID: 0037
Revises: 0034
Create Date: 2026-11-29
"""

import json

import sqlalchemy as sa
from alembic import op

revision = "0037"
down_revision = "0034"
branch_labels = None
depends_on = None

NEW_ACTIONS = ("prod.orders:complete", "prod.orders:close", "prod.orders:reopen")
HISTORY_NOTE = "migration 0037"  # details.note of the role_history rows written here (removed by the downgrade)


def upgrade():
    op.create_table(
        "production_orders_coproducts",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("parent_id", sa.BigInteger(), nullable=False),
        sa.Column("line_no", sa.Integer(), nullable=False),
        sa.Column("product", sa.Text(), server_default="", nullable=False),
        sa.Column("kind", sa.String(length=30), server_default="coproduct", nullable=False),
        sa.Column("desc_fr", sa.Text(), server_default="", nullable=False),
        sa.Column("desc_en", sa.Text(), server_default="", nullable=False),
        sa.Column("qty_planned", sa.Numeric(), nullable=True),
        sa.Column("uom", sa.Text(), server_default="", nullable=False),
        sa.Column("cost_pct", sa.Numeric(), nullable=True),
        sa.Column("qty_done", sa.Numeric(), nullable=True),
        sa.CheckConstraint("kind IN ('coproduct', 'byproduct')", name="ck_production_orders_coproducts_kind"),
        sa.ForeignKeyConstraint(["parent_id"], ["production_orders.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_production_orders_coproducts_parent_id"), "production_orders_coproducts", ["parent_id"], unique=False
    )
    op.add_column("production_orders_outputs", sa.Column("product", sa.Text(), server_default="", nullable=False))
    op.add_column(
        "production_orders_outputs", sa.Column("kind", sa.String(length=30), server_default="main", nullable=False)
    )
    op.create_check_constraint(
        "ck_production_orders_outputs_kind", "production_orders_outputs", "kind IN ('main', 'coproduct', 'byproduct')"
    )
    op.add_column("recipes", sa.Column("strict_issue", sa.Boolean(), server_default="false", nullable=False))
    op.add_column("production_orders", sa.Column("reported_cost", sa.Numeric(), nullable=True))
    bind = op.get_bind()
    bind.execute(
        sa.text(
            "UPDATE production_orders_outputs o SET product = p.product "
            "FROM production_orders p WHERE p.id = o.parent_id AND o.product = ''"
        )
    )
    op.create_index(
        "ix_production_orders_issues_lot",
        "production_orders_issues",
        [sa.text("lower(component)"), sa.text("lower(lot)")],
        unique=False,
    )
    op.create_index(
        "ix_production_orders_outputs_lot",
        "production_orders_outputs",
        [sa.text("lower(product)"), sa.text("lower(lot)")],
        unique=False,
    )
    op.create_index("ix_sales_invoices_allocations_movement", "sales_invoices_allocations", ["movement"], unique=False)
    added: dict[str, list[str]] = {}
    for perm in NEW_ACTIONS:
        rows = bind.execute(
            sa.text(
                "INSERT INTO role_permissions (role_code, permission) "
                "SELECT role_code, :p FROM role_permissions WHERE permission = 'prod.orders:release' "
                "ON CONFLICT DO NOTHING RETURNING role_code"
            ),
            {"p": perm},
        )
        for (code,) in rows:
            added.setdefault(code, []).append(perm)
    # the history of the roles (Administration > Roles) says who gave them: the migration
    for code, perms in sorted(added.items()):
        bind.execute(
            sa.text(
                "INSERT INTO role_history (role_code, username, change, details) "
                "VALUES (:code, 'system', 'permissions', CAST(:details AS JSONB))"
            ),
            {"code": code, "details": json.dumps({"added": perms, "removed": [], "note": HISTORY_NOTE})},
        )


def downgrade():
    bind = op.get_bind()
    for perm in NEW_ACTIONS:
        bind.execute(sa.text("DELETE FROM role_permissions WHERE permission = :p"), {"p": perm})
    bind.execute(
        sa.text("DELETE FROM role_history WHERE change = 'permissions' AND details ->> 'note' = :n"),
        {"n": HISTORY_NOTE},
    )
    op.drop_index("ix_sales_invoices_allocations_movement", table_name="sales_invoices_allocations")
    op.drop_index("ix_production_orders_outputs_lot", table_name="production_orders_outputs")
    op.drop_index("ix_production_orders_issues_lot", table_name="production_orders_issues")
    op.drop_column("recipes", "strict_issue")
    op.drop_column("production_orders", "reported_cost")
    op.drop_constraint("ck_production_orders_outputs_kind", "production_orders_outputs", type_="check")
    op.drop_column("production_orders_outputs", "kind")
    op.drop_column("production_orders_outputs", "product")
    op.drop_index(op.f("ix_production_orders_coproducts_parent_id"), table_name="production_orders_coproducts")
    op.drop_table("production_orders_coproducts")
