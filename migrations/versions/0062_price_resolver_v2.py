"""Price resolver v2: kinds and currency of the price lists, dated lines, tier lists, the rule of a priced line
(docs/decisions/0041 section 3, task P2 of wave W2).

- price_lists (+): kind ('customer' | 'tier', default 'customer': every existing list is a customer's own list),
  currency (ISO 4217; backfilled with the company's currency: company_profile.currency, else companies.currency,
  else CAD; a list prices only the documents in its currency).
- price_lists_lines (+): start_date, end_date (nullable = open): the line is valid on those days (company time).
- customers (+): tier_list (the code of a list of kind 'tier'; '' = the company's default).
- company_profile (+): default_tier_list (the tier list of the customers without one; '' = none).
- sales_invoices_lines (+): price_rule (the rule that gave the price, shown on the line).

No new table: row-level security is unchanged (price_lists, customers, company_profile and sales_invoices are already
under it; the child tables are reached through their parent, 0050).
Downgrade: the columns go.

Revision ID: 0062
Revises: 0061
Create Date: 2026-12-22
"""

import sqlalchemy as sa
from alembic import op

revision = "0062"
down_revision = "0061"
branch_labels = None
depends_on = None


def _text(name: str) -> sa.Column:
    return sa.Column(name, sa.Text(), server_default="", nullable=False)


def upgrade():
    op.add_column("price_lists", sa.Column("kind", sa.String(length=30), server_default="customer", nullable=False))
    op.create_check_constraint("ck_price_lists_kind", "price_lists", "kind IN ('customer', 'tier')")
    op.add_column("price_lists", _text("currency"))
    op.execute(
        "UPDATE price_lists l SET currency = COALESCE("
        "(SELECT NULLIF(upper(trim(p.currency)), '') FROM company_profile p WHERE p.company_id = l.company_id "
        "ORDER BY p.id LIMIT 1), "
        "(SELECT co.currency FROM companies co WHERE co.id = l.company_id), 'CAD')"
    )
    op.add_column("price_lists_lines", sa.Column("start_date", sa.Date(), nullable=True))
    op.add_column("price_lists_lines", sa.Column("end_date", sa.Date(), nullable=True))
    op.add_column("customers", _text("tier_list"))
    op.add_column("company_profile", _text("default_tier_list"))
    op.add_column("sales_invoices_lines", _text("price_rule"))


def downgrade():
    op.drop_column("sales_invoices_lines", "price_rule")
    op.drop_column("company_profile", "default_tier_list")
    op.drop_column("customers", "tier_list")
    op.drop_column("price_lists_lines", "end_date")
    op.drop_column("price_lists_lines", "start_date")
    op.drop_column("price_lists", "currency")
    op.drop_constraint("ck_price_lists_kind", "price_lists", type_="check")
    op.drop_column("price_lists", "kind")
