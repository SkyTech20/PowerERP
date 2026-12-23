"""Saved views of the list screens (docs/decisions/0041 §2.3; migration 0060): a named set of filters, a sort and the
columns shown, kept per user or shared.

- user_id: the user it belongs to; NULL = shared (with the whole company, or with one sales team: `team`), written by
  a user with the screen's action `edit_shared_views`.
- screen: the menu key of the screen (crm.pipeline...); filters / columns: JSON, validated against the screen's
  allow-list (powererp/modules/views); sort: one sort key of the screen.
- is_default: the view the screen opens with (one per user and screen; one per scope among the shared ones).
- Unique (company_id, coalesce(user_id, 0), team, screen, name_ci): name_ci is the generated lower(name) of the tables
  under row-level security (0038 §2).
"""

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Index,
    String,
    Table,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB

from ..database import Base
from .master import ci_column

saved_views = Table(
    "saved_views",
    Base.metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("company_id", BigInteger, ForeignKey("companies.id"), nullable=False),
    Column("user_id", BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=True),
    Column("team", Text, nullable=False, server_default=""),  # shared with one team ('' = the whole company)
    Column("screen", String(60), nullable=False),
    Column("name", Text, nullable=False),
    Column("filters", JSONB, nullable=False, server_default="{}"),
    Column("sort", Text, nullable=False, server_default=""),
    Column("columns", JSONB, nullable=False, server_default="[]"),
    Column("is_default", Boolean, nullable=False, server_default="false"),
    Column("created_by", Text, nullable=False, server_default=""),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=text("now()")),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=text("now()")),
    ci_column("name"),
    Index(
        "uq_saved_views_name",
        "company_id",
        func.coalesce(text("user_id"), 0),
        "team",
        "screen",
        "name_ci",
        unique=True,
    ),
    Index("ix_saved_views_screen", "company_id", "screen"),
)
