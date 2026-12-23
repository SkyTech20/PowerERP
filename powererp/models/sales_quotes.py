"""Quotes (09A) of decision 0041 §4.1 (wave W3, task A; migration 0065): plain Core tables, snake case.

- sales_settings: one row per company: the discount approval (on / off, threshold %, 0041 §4.4) and the validity of a
  new quote in days. Company-wide (no branch).
- sales_quotes: the quote root: its number (doc_sequences SALES_QUOTE, given at the first save, which is when the Free
  plan's quota is consumed), customer, contact, opportunity, salesperson / team (record scope), currency and language
  (copied at creation), the current revision and its status (for the lists), the UTM campaign of the opportunity and
  the version (stale check, 0041 §11.2). branch_id NOT NULL (0041 §14).
- sales_quote_revisions: one per revision (1, 2, ...): header, totals, approval, sending, outcome, the PDF stored at
  send (record_attachments) with its sha-256, and the snapshot frozen at send (decision 0017). At most one accepted
  revision per quote (partial unique index).
- sales_quote_lines / sales_quote_line_taxes: the lines of a revision and the taxes of each line, rounded per line
  (0041 §7.2).
- sales_quote_events: the evidence (append only: the application role may not UPDATE it): sent, viewed, accepted,
  declined, approval requested / approved / rejected, expired, superseded, link revoked.
- sales_quote_links: one per recipient of a sent revision (Team and up, feature sales.quote_links): only the sha-256
  of the token is kept (the token is in the e-mail), its expiry (the end of dValidUntil, company time) and its revocation.
Every table has a NOT NULL company_id under row-level security (enable_rls of migration 0050).
"""

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    Table,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB

from ..database import Base

TS = DateTime(timezone=True)
QUOTE_STATUSES = ("draft", "pending", "approved", "sent", "accepted", "declined", "expired", "superseded")
APPROVAL_STATUSES = ("not_required", "pending", "approved", "rejected")
ACCEPT_METHODS = ("", "portal", "link", "manual")
LINE_TYPES = ("product", "service", "section", "note")
EVENT_KINDS = (
    "sent",
    "viewed",
    "accepted",
    "declined",
    "approval_requested",
    "approved",
    "rejected",
    "expired",
    "superseded",
    "link_revoked",
)
ACTOR_KINDS = ("user", "buyer", "link", "system")


def _txt(name: str) -> Column:
    return Column(name, Text, nullable=False, server_default="")


def _money(name: str) -> Column:
    return Column(name, Numeric(18, 4), nullable=False, server_default="0")


def _in(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in values)


sales_settings = Table(
    "sales_settings",
    Base.metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("company_id", BigInteger, ForeignKey("companies.id"), nullable=False),
    Column("discount_approval", Boolean, nullable=False, server_default="true"),
    Column("discount_approval_pct", Numeric(7, 4), nullable=False, server_default="15"),
    Column("quote_validity_days", Integer, nullable=False, server_default="30"),
    Column("updated_at", TS, nullable=True),
    _txt("updated_by"),
    Index("uq_sales_settings_company", "company_id", unique=True),
)

sales_quotes = Table(
    "sales_quotes",
    Base.metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("company_id", BigInteger, ForeignKey("companies.id"), nullable=False),
    Column("branch_id", BigInteger, nullable=False),
    Column("quote_no", String(40), nullable=False, server_default=""),
    _txt("customer"),
    _txt("customer_name"),
    _txt("contact_uid"),
    Column("opportunity", BigInteger, nullable=False, server_default="0"),  # crm_leads.no (iNo), 0 = none
    _txt("salesperson"),
    _txt("team"),
    Column("currency", String(3), nullable=False, server_default=""),
    Column("lang", String(2), nullable=False, server_default="fr"),
    Column("current_revision", Integer, nullable=False, server_default="1"),
    Column("status", String(20), nullable=False, server_default="draft"),
    _txt("utm_campaign"),
    Column("version", Integer, nullable=False, server_default="1"),
    Column("created_at", TS, nullable=False, server_default=text("now()")),
    _txt("created_by"),
    CheckConstraint(f"status IN ({_in(QUOTE_STATUSES)})", name="ck_sales_quotes_status"),
    ForeignKeyConstraint(
        ["company_id", "branch_id"], ["branches.company_id", "branches.id"], name="fk_sales_quotes_branch"
    ),
    Index("uq_sales_quotes_number", "company_id", "quote_no", unique=True, postgresql_where=text("quote_no <> ''")),
    Index("ix_sales_quotes_status", "company_id", "status", "created_at"),
    Index("ix_sales_quotes_customer", "company_id", "customer"),
    Index("ix_sales_quotes_salesperson", "company_id", "salesperson", "status"),
    Index("ix_sales_quotes_branch", "company_id", "branch_id", "status"),
    Index("ix_sales_quotes_opportunity", "company_id", "opportunity", postgresql_where=text("opportunity <> 0")),
)

sales_quote_revisions = Table(
    "sales_quote_revisions",
    Base.metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("company_id", BigInteger, ForeignKey("companies.id"), nullable=False),
    Column("quote_id", BigInteger, ForeignKey("sales_quotes.id", ondelete="CASCADE"), nullable=False),
    Column("revision", Integer, nullable=False),
    Column("status", String(20), nullable=False, server_default="draft"),
    # header
    _txt("reference"),
    Column("date", Date, nullable=False),
    Column("valid_until", Date, nullable=False),
    _txt("bill_to"),
    _txt("ship_to"),
    Column("bill_to_address", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    Column("ship_to_address", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    _txt("delivery_terms"),
    _txt("term_code"),
    _txt("term_desc"),
    _txt("price_list"),
    _txt("tax_group"),
    _txt("notes"),  # internal, never printed nor shown to the buyer
    _txt("customer_notes"),
    _txt("terms_text"),
    # totals (in the quote's currency; the taxes per code in `taxes`)
    _money("sub_total"),
    _money("discount_total"),
    _money("tax_total"),
    _money("total"),
    Column("taxes", JSONB, nullable=False, server_default=text("'[]'::jsonb")),
    Column("max_discount_pct", Numeric(9, 4), nullable=False, server_default="0"),
    # approval (0041 §4.4)
    Column("approval_status", String(20), nullable=False, server_default="not_required"),
    _txt("approved_by"),
    Column("approved_at", TS, nullable=True),
    _txt("approval_hash"),
    _txt("reject_reason"),
    # sending and outcome (0041 §4.5)
    Column("sent_at", TS, nullable=True),
    _txt("sent_by"),
    Column("accepted_at", TS, nullable=True),
    _txt("accepted_name"),  # the buyer's name (typed on the link, or given by staff): not a user
    Column("accept_method", String(10), nullable=False, server_default=""),
    _txt("decline_reason"),
    Column("declined_at", TS, nullable=True),
    Column("expired_at", TS, nullable=True),
    Column("superseded_at", TS, nullable=True),
    Column("pdf_attachment_id", BigInteger, ForeignKey("record_attachments.id"), nullable=True),
    Column("pdf_sha256", String(64), nullable=False, server_default=""),
    Column("snapshot", JSONB, nullable=True),  # frozen at send (decision 0017)
    Column("version", Integer, nullable=False, server_default="1"),
    Column("created_at", TS, nullable=False, server_default=text("now()")),
    _txt("created_by"),  # the author (0041 §4.4: may not approve it, unless the owner)
    CheckConstraint(f"status IN ({_in(QUOTE_STATUSES)})", name="ck_sales_quote_revisions_status"),
    CheckConstraint(f"approval_status IN ({_in(APPROVAL_STATUSES)})", name="ck_sales_quote_revisions_approval_status"),
    CheckConstraint(f"accept_method IN ({_in(ACCEPT_METHODS)})", name="ck_sales_quote_revisions_accept_method"),
    Index("uq_sales_quote_revisions_revision", "company_id", "quote_id", "revision", unique=True),
    # one accepted revision per quote (0041 §4.1), whatever the channel
    Index(
        "uq_sales_quote_revisions_accepted",
        "company_id",
        "quote_id",
        unique=True,
        postgresql_where=text("status = 'accepted'"),
    ),
    # the nightly expiry job
    Index("ix_sales_quote_revisions_expiry", "company_id", "valid_until", postgresql_where=text("status = 'sent'")),
)

sales_quote_lines = Table(
    "sales_quote_lines",
    Base.metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("company_id", BigInteger, ForeignKey("companies.id"), nullable=False),
    Column("revision_id", BigInteger, ForeignKey("sales_quote_revisions.id", ondelete="CASCADE"), nullable=False),
    Column("seq", Integer, nullable=False),
    Column("line_type", String(10), nullable=False, server_default="product"),
    _txt("product"),
    _txt("description"),
    Column("qty", Numeric(18, 6), nullable=False, server_default="0"),
    _txt("uom"),
    Column("price", Numeric(18, 6), nullable=False, server_default="0"),
    Column("discount_pct", Numeric(9, 4), nullable=False, server_default="0"),
    Column("net_price", Numeric(18, 6), nullable=False, server_default="0"),
    _money("amount"),
    _txt("tax_group"),
    _txt("price_source"),
    _txt("price_rule"),
    Column("cost_snapshot", Numeric(18, 6), nullable=True),
    _txt("gl"),
    _txt("cc1"),
    _txt("cc2"),
    _txt("project"),
    CheckConstraint(f"line_type IN ({_in(LINE_TYPES)})", name="ck_sales_quote_lines_type"),
    Index("ix_sales_quote_lines_revision", "company_id", "revision_id", "seq"),
    Index("ix_sales_quote_lines_product", "company_id", "product", postgresql_where=text("product <> ''")),
)

sales_quote_line_taxes = Table(
    "sales_quote_line_taxes",
    Base.metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("company_id", BigInteger, ForeignKey("companies.id"), nullable=False),
    Column("line_id", BigInteger, ForeignKey("sales_quote_lines.id", ondelete="CASCADE"), nullable=False),
    Column("tax_code", String(20), nullable=False),
    Column("rate", Numeric(9, 4), nullable=False, server_default="0"),
    _money("base"),
    _money("tax"),
    Index("ix_sales_quote_line_taxes_line", "company_id", "line_id"),
)

sales_quote_events = Table(
    "sales_quote_events",
    Base.metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("company_id", BigInteger, ForeignKey("companies.id"), nullable=False),
    Column("quote_id", BigInteger, ForeignKey("sales_quotes.id", ondelete="CASCADE"), nullable=False),
    Column("revision_id", BigInteger, ForeignKey("sales_quote_revisions.id", ondelete="CASCADE"), nullable=True),
    Column("kind", String(30), nullable=False),
    Column("actor_kind", String(10), nullable=False, server_default="user"),
    _txt("actor"),  # user name / portal user / recipient e-mail
    Column("recipients", JSONB, nullable=False, server_default=text("'[]'::jsonb")),
    Column("detail", JSONB, nullable=False, server_default=text("'{}'::jsonb")),  # reason, typed name, PDF hash...
    Column("terms_hash", String(64), nullable=False, server_default=""),  # sha-256 of the snapshot shown
    Column("attachment_id", BigInteger, ForeignKey("record_attachments.id"), nullable=True),  # evidence file
    Column("ip_hash", String(64), nullable=False, server_default=""),
    _txt("user_agent"),
    Column("correlation_id", String(80), nullable=False, server_default=""),
    Column("created_at", TS, nullable=False, server_default=text("now()")),
    CheckConstraint(f"kind IN ({_in(EVENT_KINDS)})", name="ck_sales_quote_events_kind"),
    CheckConstraint(f"actor_kind IN ({_in(ACTOR_KINDS)})", name="ck_sales_quote_events_actor_kind"),
    Index("ix_sales_quote_events_quote", "company_id", "quote_id", "created_at"),
)

sales_quote_links = Table(
    "sales_quote_links",
    Base.metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("company_id", BigInteger, ForeignKey("companies.id"), nullable=False),
    Column("revision_id", BigInteger, ForeignKey("sales_quote_revisions.id", ondelete="CASCADE"), nullable=False),
    _txt("recipient_email"),
    _txt("contact_uid"),
    Column("token_hash", String(64), nullable=False),
    Column("expires_at", TS, nullable=False),
    Column("revoked_at", TS, nullable=True),
    Column("viewed_at", TS, nullable=True),  # the first view (one `viewed` event per link)
    Column("created_at", TS, nullable=False, server_default=text("now()")),
    Index("uq_sales_quote_links_token", "token_hash", unique=True),
    Index("ix_sales_quote_links_revision", "company_id", "revision_id"),
)
