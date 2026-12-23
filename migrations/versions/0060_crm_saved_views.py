"""Saved views of the list screens and the CRM owner report (docs/decisions/0041 §2.3 and §2.5, wave W2 task B).

- saved_views: id, company_id, user_id (NULL = shared: with the company, or with one sales team), team, screen, name
  (+ name_ci, the generated lower(name) of the tables under row-level security), filters (JSONB), sort, columns
  (JSONB), is_default, created_by, created_at, updated_at. Unique (company_id, coalesce(user_id, 0), team, screen,
  name_ci). Row-level security as enable_rls() of 0050.
- Permissions (written out: a migration does not follow the code): crm.pipeline:edit_shared_views (save a view shared
  with the company or a team) and crm.report:view (the owner report) go to the USER role of each account, as 0054
  gave it the CRM screens; nobody loses anything, the administrators need no rows.

Downgrade: the table (its policy goes with it) and those permissions.

Revision ID: 0060
Revises: 0059
Create Date: 2026-12-22
"""

import importlib.util
from pathlib import Path

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0060"
down_revision = "0059"
branch_labels = None
depends_on = None

PERMISSIONS = ("crm.pipeline:edit_shared_views", "crm.report:view")


def _enable_rls(table: str) -> None:
    """enable_rls() of migration 0050 (the module name starts with a digit: loaded from its file)."""
    spec = importlib.util.spec_from_file_location("_rls_0050", Path(__file__).with_name("0050_row_level_security.py"))
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.enable_rls(table)


def upgrade():
    op.create_table(
        "saved_views",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=True),
        sa.Column("team", sa.Text(), server_default="", nullable=False),
        sa.Column("screen", sa.String(length=60), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("filters", JSONB(), server_default="{}", nullable=False),
        sa.Column("sort", sa.Text(), server_default="", nullable=False),
        sa.Column("columns", JSONB(), server_default="[]", nullable=False),
        sa.Column("is_default", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("created_by", sa.Text(), server_default="", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("name_ci", sa.Text(), sa.Computed("lower(name)", persisted=True), nullable=True),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_saved_views_name ON saved_views "
        "(company_id, coalesce(user_id, 0), team, screen, name_ci)"
    )
    op.create_index("ix_saved_views_screen", "saved_views", ["company_id", "screen"], unique=False)
    _enable_rls("saved_views")
    for permission in PERMISSIONS:
        op.execute(
            sa.text(
                "INSERT INTO role_permissions (role_id, permission) SELECT id, :p FROM roles WHERE code = 'USER' "
                "ON CONFLICT DO NOTHING"
            ).bindparams(p=permission)
        )


def downgrade():
    for permission in PERMISSIONS:
        op.execute(sa.text("DELETE FROM role_permissions WHERE permission = :p").bindparams(p=permission))
    op.drop_index("ix_saved_views_screen", table_name="saved_views")
    op.execute("DROP INDEX IF EXISTS uq_saved_views_name")
    op.drop_table("saved_views")
