"""CRM tables (docs/decisions/0039 §2, 0041 §2; migration 0054).

- The masters are TableSpec tables (API names, unique code per company on <col>_ci): crm_teams (+ members),
  crm_stages (cTeam empty = a stage of every team), crm_tags, crm_lost_reasons, utm_sources, utm_mediums,
  utm_campaigns (generic: the marketing module reuses them).
- crm_leads, the lead and the opportunity in one table (cType; converting is an update of the same row), is a plain
  Core table: its branch_id is nullable (0039 §1: a lead arrives company-wide), which TableSpec (branch NOT NULL)
  does not do. Its API names are in powererp/schemas.py (LEAD, LEAD_EXTRA); the repository maps them
  (powererp/modules/crm/repository.py). crm_leads_tags: its tags (child rows).
- Import, duplicates and merge (0041 §2.4, wave W2, migration 0059; powererp/modules/crm_data): crm_leads.external_id
  (import key, unique per company on its generated external_id_ci when not empty); import_jobs / import_rows (an
  import file, its mapping and the planned / done action of each row: nothing is written to the records before the
  confirm); crm_duplicate_candidates (a pair of possible duplicates, ids a < b, flagged for review, never merged by
  itself).
- crm_leads.version (0045 C1, migration 0067): iVersion, + 1 on every change of the lead.
"""

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    Computed,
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

from .. import schemas as S
from ..database import Base
from .master import TableSpec, register_specs

register_specs(
    TableSpec("crm_teams", S.CRM_TEAM, order=("iSeq", "cCode"), children={"members": S.CRM_TEAM_MEMBER}),
    TableSpec("crm_stages", S.CRM_STAGE, order=("iSeq", "cCode")),
    TableSpec("crm_tags", S.CRM_TAG, order=("cCode",)),
    TableSpec("crm_lost_reasons", S.CRM_REASON, order=("cCode",)),
    TableSpec("utm_sources", S.CRM_REASON, order=("cCode",)),
    TableSpec("utm_mediums", S.CRM_REASON, order=("cCode",)),
    TableSpec("utm_campaigns", S.CRM_REASON, order=("cCode",)),
)

TS = DateTime(timezone=True)


def _txt(name: str) -> Column:
    return Column(name, Text, nullable=False, server_default="")


def _choice(name: str, choices: tuple[str, ...], default: str) -> tuple[Column, CheckConstraint]:
    allowed = ", ".join(f"'{c}'" for c in choices)
    return (
        Column(name, String(20), nullable=False, server_default=default),
        CheckConstraint(f"{name} IN ({allowed})", name=f"ck_crm_leads_{name}"),
    )


_type, _type_ck = _choice("type", S.LEAD_TYPES, "lead")
_status, _status_ck = _choice("status", S.LEAD_STATUSES, "open")
_priority, _priority_ck = _choice("priority", S.LEAD_PRIORITIES, "0")
_consent, _consent_ck = _choice("consent", S.LEAD_CONSENTS, "none")
_plan, _plan_ck = _choice("recurring_plan", S.RECURRING_PLANS, "")

crm_leads = Table(
    "crm_leads",
    Base.metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("company_id", BigInteger, ForeignKey("companies.id"), nullable=False),
    Column("branch_id", BigInteger, nullable=True),  # nullable: a lead of the whole company (0039 §1)
    Column("no", Integer, nullable=False),  # iNo, doc_sequences CRM_LEAD
    _type,
    _txt("name"),
    _status,
    Column("active", Boolean, nullable=False, server_default="true"),
    # pipeline
    _txt("team"),
    _txt("stage"),
    _txt("salesperson"),  # a user name, empty = unassigned
    _priority,
    Column("color", Integer, nullable=False, server_default="0"),
    # customer (a code of customers, empty for a prospect) and its contact (cUid of customers_contacts, 0041 §2.2)
    _txt("customer"),
    _txt("contact_uid"),
    # the prospect, while there is no customer
    *(
        _txt(c)
        for c in (
            "partner_name",
            "contact_name",
            "title",
            "email",
            "phone",
            "mobile",
            "website",
            "address1",
            "address2",
            "city",
            "province",
            "zip_code",
            "country",
            "lang",
            "function",
        )
    ),
    # consent (CASL)
    _consent,
    Column("consent_date", Date, nullable=True),
    Column("opt_out", Boolean, nullable=False, server_default="false"),
    # money and probability
    Column("expected_revenue", Numeric, nullable=True),
    _txt("currency"),
    Column("recurring_revenue", Numeric, nullable=True),
    _plan,
    Column("probability", Numeric, nullable=True),
    Column("auto_probability", Numeric, nullable=True),
    Column("probability_manual", Boolean, nullable=False, server_default="false"),
    # marketing
    _txt("source"),
    _txt("medium"),
    _txt("campaign"),
    _txt("referrer"),  # cReferredBy: who referred the lead, free text
    # dates (timestamps written from powererp.core.clock)
    Column("expected_close", Date, nullable=True),
    Column("created_at", TS, nullable=False, server_default=text("now()")),
    _txt("created_by"),
    Column("converted_at", TS, nullable=True),
    Column("assigned_at", TS, nullable=True),
    Column("stage_changed_at", TS, nullable=True),
    Column("last_activity_at", TS, nullable=True),
    Column("closed_at", TS, nullable=True),
    _txt("closed_by"),
    # closing
    _txt("lost_reason"),
    _txt("close_note"),
    # duplicates (filled by the service)
    _txt("email_norm"),
    _txt("phone_norm"),
    Column("merged_into", Integer, nullable=False, server_default="0"),
    Column("won_order", BigInteger, nullable=False, server_default="0"),  # iWonOrder: won once (0041 §2.5)
    Column("score", Integer, nullable=False, server_default="0"),  # 0-100, the scoring rules (crm_automation)
    _txt("notes"),
    _txt("external_id"),  # cExternalId: the import key (0041 §2.4, migration 0059)
    Column("external_id_ci", Text, Computed("lower(external_id)", persisted=True)),
    Column("version", Integer, nullable=False, server_default="1"),  # iVersion: the stale check (0045 C1)
    _type_ck,
    _status_ck,
    _priority_ck,
    _consent_ck,
    _plan_ck,
    ForeignKeyConstraint(
        ["company_id", "branch_id"], ["branches.company_id", "branches.id"], name="fk_crm_leads_branch"
    ),
    Index("uq_crm_leads_no", "company_id", "no", unique=True),
    # the kanban and the pipeline report
    Index("ix_crm_leads_board", "company_id", "team", "stage", postgresql_where=text("status = 'open' AND active")),
    # "my pipeline" and the "own records" scope
    Index("ix_crm_leads_salesperson", "company_id", "salesperson", "status"),
    Index("ix_crm_leads_branch", "company_id", "branch_id"),
    # the forecast; win / loss
    Index("ix_crm_leads_close", "company_id", "expected_close", postgresql_where=text("status = 'open' AND active")),
    Index("ix_crm_leads_closed", "company_id", "closed_at", postgresql_where=text("status <> 'open'")),
    Index("ix_crm_leads_customer", "company_id", "customer", postgresql_where=text("customer <> ''")),
    Index("ix_crm_leads_email", "company_id", "email_norm", postgresql_where=text("email_norm <> ''")),
    Index("ix_crm_leads_phone", "company_id", "phone_norm", postgresql_where=text("phone_norm <> ''")),
    Index(
        "uq_crm_leads_external_id",
        "company_id",
        "external_id_ci",
        unique=True,
        postgresql_where=text("external_id <> ''"),
    ),
)

crm_leads_tags = Table(
    "crm_leads_tags",
    Base.metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("parent_id", BigInteger, ForeignKey("crm_leads.id", ondelete="CASCADE"), nullable=False, index=True),
    Column("line_no", Integer, nullable=False),
    _txt("tag"),
)


# ---------------------------------------------------------------- import, duplicates (0041 §2.4, migration 0059)
IMPORT_KINDS = ("customers", "contacts", "leads")
IMPORT_STATUSES = ("validating", "ready", "running", "done", "failed")
IMPORT_ACTIONS = ("create", "update", "flag", "error", "skip")
DUPLICATE_KINDS = ("customer", "lead")
DUPLICATE_STATUSES = ("open", "dismissed", "merged")


def _in(name: str, values: tuple[str, ...], table: str) -> CheckConstraint:
    return CheckConstraint(f"{name} IN (" + ", ".join(f"'{v}'" for v in values) + ")", name=f"ck_{table}_{name}")


import_jobs = Table(
    "import_jobs",
    Base.metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("company_id", BigInteger, ForeignKey("companies.id"), nullable=False),
    Column("kind", String(20), nullable=False),
    _txt("filename"),
    Column("status", String(20), nullable=False, server_default="ready"),
    Column("dry_run", Boolean, nullable=False, server_default="true"),  # true until confirmed
    Column("columns", JSONB, nullable=False, server_default="[]"),  # the headers of the file, in order
    Column("mapping", JSONB, nullable=False, server_default="{}"),  # {column: field}
    Column("total_rows", Integer, nullable=False, server_default="0"),
    Column("created", Integer, nullable=False, server_default="0"),
    Column("updated", Integer, nullable=False, server_default="0"),
    Column("flagged", Integer, nullable=False, server_default="0"),
    Column("errors", Integer, nullable=False, server_default="0"),
    _txt("created_by"),
    Column("created_at", TS, nullable=False, server_default=text("now()")),
    Column("finished_at", TS, nullable=True),
    _in("kind", IMPORT_KINDS, "import_jobs"),
    _in("status", IMPORT_STATUSES, "import_jobs"),
    Index("ix_import_jobs_company", "company_id", "created_at"),
)

import_rows = Table(
    "import_rows",
    Base.metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("company_id", BigInteger, ForeignKey("companies.id"), nullable=False),
    Column("job_id", BigInteger, ForeignKey("import_jobs.id", ondelete="CASCADE"), nullable=False),
    Column("row_no", Integer, nullable=False),  # the line of the file (the header is line 1)
    Column("data", JSONB, nullable=False, server_default="{}"),  # the cells of the row: {column: text}
    _txt("external_id"),
    Column("action", String(10), nullable=False, server_default="create"),
    _txt("record_code"),  # the customer code / lead number it created or updated (or would)
    _txt("error"),  # the error code of a row in error
    _txt("field"),  # its field
    _txt("candidate"),  # the code / number of the possible duplicate it was flagged with
    _in("action", IMPORT_ACTIONS, "import_rows"),
    Index("uq_import_rows_job_row", "company_id", "job_id", "row_no", unique=True),
)

crm_duplicate_candidates = Table(
    "crm_duplicate_candidates",
    Base.metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("company_id", BigInteger, ForeignKey("companies.id"), nullable=False),
    Column("kind", String(10), nullable=False),
    Column("record_a", BigInteger, nullable=False),  # the ids of the two records (customers.id / crm_leads.id), a < b
    Column("record_b", BigInteger, nullable=False),
    Column("score", Numeric, nullable=False, server_default="0"),
    Column("reasons", JSONB, nullable=False, server_default="[]"),  # ["email", "name", "phone", "business_no"]
    Column("status", String(10), nullable=False, server_default="open"),
    _txt("source"),  # import / scan
    Column("job_id", BigInteger, nullable=True),  # the import that flagged it
    Column("created_at", TS, nullable=False, server_default=text("now()")),
    _txt("decided_by"),
    Column("decided_at", TS, nullable=True),
    _in("kind", DUPLICATE_KINDS, "crm_duplicate_candidates"),
    _in("status", DUPLICATE_STATUSES, "crm_duplicate_candidates"),
    CheckConstraint("record_a < record_b", name="ck_crm_duplicate_candidates_order"),
    Index("uq_crm_duplicate_candidates_pair", "company_id", "kind", "record_a", "record_b", unique=True),
    Index("ix_crm_duplicate_candidates_status", "company_id", "kind", "status"),
)
