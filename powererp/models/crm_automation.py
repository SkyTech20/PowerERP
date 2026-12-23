"""CRM automation tables (docs/decisions/0039 §2.4, §2.7, §2.8 and 0041 §2 / W2, task C; migration 0061).

- crm_settings: one row per company: the assignment rules and the scoring rules (JSONB, validated by the services of
  powererp/modules/crm/assign.py and scoring.py) and the web-to-lead form (its public token, team, consent texts,
  rate per hour). The token is a public identifier (it is in the HTML of the client's site, like a publishable key):
  kept as is so the setup screen can show the snippet again; rotating it is the way to revoke it.
- crm_assign_cursors: the round robin of each team (the last member who got a lead); its row is locked while a lead
  is assigned, so two leads created at the same time never go to the same member out of turn.
- crm_web_submissions: what the public form received (the idempotency key, the hashed address of the sender, what
  became of it: created, refused because the plan's contacts are full, spam, rejected by the captcha or the field
  checks); the rate limits count these rows and a retry with the same key returns the first answer. The address is
  an HMAC with the server's secret key (decision 0043). Kept 30 days.
Every table has a NOT NULL company_id under row-level security (enable_rls of migration 0050).
"""

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Table,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB

from ..database import Base

TS = DateTime(timezone=True)
WEB_OUTCOMES = ("created", "refused", "spam")

crm_settings = Table(
    "crm_settings",
    Base.metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("company_id", BigInteger, ForeignKey("companies.id"), nullable=False),
    Column("assignment", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    Column("scoring", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    Column("web_enabled", Boolean, nullable=False, server_default="false"),
    Column("web_token", String(80), nullable=False, server_default=""),
    Column("web_team", Text, nullable=False, server_default=""),
    Column("web_consent_fr", Text, nullable=False, server_default=""),
    Column("web_consent_en", Text, nullable=False, server_default=""),
    Column("web_rate_per_hour", Integer, nullable=False, server_default="30"),
    Column("web_refused_notified_at", TS, nullable=True),  # the owner was told the form refused a lead (once a day)
    Column("updated_at", TS, nullable=True),
    Column("updated_by", Text, nullable=False, server_default=""),
    Index("uq_crm_settings_company", "company_id", unique=True),
    Index("uq_crm_settings_web_token", "web_token", unique=True, postgresql_where=text("web_token <> ''")),
)

crm_assign_cursors = Table(
    "crm_assign_cursors",
    Base.metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("company_id", BigInteger, ForeignKey("companies.id"), nullable=False),
    Column("team_ci", String(40), nullable=False),  # lower(team code)
    Column("last_user", Text, nullable=False, server_default=""),
    Column("updated_at", TS, nullable=True),
    Index("uq_crm_assign_cursors_team", "company_id", "team_ci", unique=True),
)

crm_web_submissions = Table(
    "crm_web_submissions",
    Base.metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("company_id", BigInteger, ForeignKey("companies.id"), nullable=False),
    Column("idem_key", String(100), nullable=False),
    Column("ip_hash", String(64), nullable=False, server_default=""),
    Column("outcome", String(20), nullable=False),
    Column("lead_id", BigInteger, ForeignKey("crm_leads.id", ondelete="SET NULL"), nullable=True),
    Column("created_at", TS, nullable=False, server_default=text("now()")),
    CheckConstraint("outcome IN ('created', 'refused', 'spam', 'rejected')", name="ck_crm_web_submissions_outcome"),
    # a retry of a created lead (same key) finds it; refused and spam rows only count for the rate limits
    Index(
        "uq_crm_web_submissions_key",
        "company_id",
        "idem_key",
        unique=True,
        postgresql_where=text("outcome = 'created'"),
    ),
    Index("ix_crm_web_submissions_recent", "company_id", "created_at"),
)
