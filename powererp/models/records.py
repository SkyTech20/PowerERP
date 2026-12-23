"""Generic records of any module: the chatter (messages and field changes) and the activities (docs/decisions/0039
§2.1, §2.2; 0041 §2.5; migration 0054).

A record is (res_model, res_id) = (its table name, the id of its row): never its business code, so renaming a code
never orphans its history. Plain Core tables, snake case; the services are in powererp/modules/records/.

- record_messages: a note, a comment, a tracking message (field changes), an activity done, a system message, a
  mail in or out (the mail task). record_message_changes: one row per field changed by a tracking message.
- activity_types (TableSpec, key cCode): call, meeting, to-do... with a default delay and a chained next type.
- activities: a follow-up of a record, assigned to a user, with a due date (deadline), a reminder (remind_at,
  reminded_at: the reminder job sends it once) and its completion (status done / cancelled, done_at, done_by,
  feedback). Overdue / today / planned are computed against the business day, never stored.
- record_attachments (0039 §2.1; added by the quotes wave W3, migration 0065): a file of a record (the stored PDF of a
  sent quote revision, the evidence of a manual acceptance): name, type, size, sha-256 and the bytes (BYTEA until an
  object store in Canada is chosen); portal_visible false by default (0041 §10.2: the buyer sees only what is marked).
Not built yet (0039 §2.1, §2.2): record_followers, activities_attendees, the ICS feed.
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
    LargeBinary,
    String,
    Table,
    Text,
    text,
)

from .. import schemas as S
from ..database import Base
from .master import TableSpec, register_specs

register_specs(TableSpec("activity_types", S.ACTIVITY_TYPE, order=("cCode",)))

TS = DateTime(timezone=True)
MESSAGE_KINDS = ("note", "comment", "email_out", "email_in", "tracking", "activity_done", "system")
ACTIVITY_STATUSES = ("open", "done", "cancelled")


def _txt(name: str) -> Column:
    return Column(name, Text, nullable=False, server_default="")


record_messages = Table(
    "record_messages",
    Base.metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("company_id", BigInteger, ForeignKey("companies.id"), nullable=False),
    Column("res_model", String(40), nullable=False),
    Column("res_id", BigInteger, nullable=False),
    Column("kind", String(20), nullable=False, server_default="note"),
    _txt("subject"),
    _txt("body_html"),
    _txt("author_user"),
    _txt("author_email"),
    _txt("author_name"),
    Column("message_id", String(250), nullable=False, server_default=""),  # RFC Message-ID of a mail
    Column("in_reply_to", String(250), nullable=False, server_default=""),
    Column("created_at", TS, nullable=False, server_default=text("now()")),
    CheckConstraint("kind IN (" + ", ".join(f"'{k}'" for k in MESSAGE_KINDS) + ")", name="ck_record_messages_kind"),
    Index("ix_record_messages_record", "company_id", "res_model", "res_id", "created_at"),
    Index(
        "uq_record_messages_message_id",
        "company_id",
        "message_id",
        unique=True,
        postgresql_where=text("message_id <> ''"),
    ),
)

record_message_changes = Table(
    "record_message_changes",
    Base.metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("message_id", BigInteger, ForeignKey("record_messages.id", ondelete="CASCADE"), nullable=False, index=True),
    Column("field", String(60), nullable=False),  # the API name (cStage)
    _txt("label_key"),  # the i18n key of its label on the screens
    _txt("old_value"),
    _txt("new_value"),
)

activities = Table(
    "activities",
    Base.metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("company_id", BigInteger, ForeignKey("companies.id"), nullable=False),
    Column("branch_id", BigInteger, nullable=True),  # the record's (nullable: a lead may have none, 0039 §1)
    Column("res_model", String(40), nullable=False),
    Column("res_id", BigInteger, nullable=False),
    _txt("type_code"),
    _txt("summary"),
    _txt("note_html"),
    _txt("assigned_user"),
    Column("deadline", Date, nullable=False),  # the due date
    Column("remind_at", TS, nullable=True),  # when the assignee is reminded (0041 §2.5)
    Column("reminded_at", TS, nullable=True),  # sent; reset when the deadline, the reminder or the assignee changes
    Column("starts_at", TS, nullable=True),  # a meeting (the calendar)
    Column("ends_at", TS, nullable=True),
    Column("all_day", Boolean, nullable=False, server_default="false"),
    _txt("location"),
    Column("status", String(12), nullable=False, server_default="open"),
    Column("done_at", TS, nullable=True),
    _txt("done_by"),
    _txt("feedback"),
    _txt("created_by"),
    Column("created_at", TS, nullable=False, server_default=text("now()")),
    CheckConstraint("status IN (" + ", ".join(f"'{s}'" for s in ACTIVITY_STATUSES) + ")", name="ck_activities_status"),
    ForeignKeyConstraint(
        ["company_id", "branch_id"], ["branches.company_id", "branches.id"], name="fk_activities_branch"
    ),
    # my activities, the overdue count
    Index(
        "ix_activities_assigned", "company_id", "assigned_user", "deadline", postgresql_where=text("status = 'open'")
    ),
    Index("ix_activities_record", "company_id", "res_model", "res_id"),
    # the reminder job
    Index(
        "ix_activities_remind",
        "company_id",
        "remind_at",
        postgresql_where=text("status = 'open' AND remind_at IS NOT NULL AND reminded_at IS NULL"),
    ),
    Index("ix_activities_calendar", "company_id", "starts_at", postgresql_where=text("starts_at IS NOT NULL")),
    Index("ix_activities_done", "company_id", "done_at", postgresql_where=text("status = 'done'")),
)

record_attachments = Table(
    "record_attachments",
    Base.metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("company_id", BigInteger, ForeignKey("companies.id"), nullable=False),
    Column("res_model", String(40), nullable=False),
    Column("res_id", BigInteger, nullable=False),
    Column("message_id", BigInteger, ForeignKey("record_messages.id", ondelete="SET NULL"), nullable=True),
    _txt("filename"),
    Column("mime", String(100), nullable=False, server_default="application/octet-stream"),
    Column("size_bytes", Integer, nullable=False, server_default="0"),
    Column("sha256", String(64), nullable=False, server_default=""),
    Column("content", LargeBinary, nullable=False),
    Column("portal_visible", Boolean, nullable=False, server_default="false"),
    _txt("created_by"),
    Column("created_at", TS, nullable=False, server_default=text("now()")),
    Index("ix_record_attachments_record", "company_id", "res_model", "res_id"),
)
