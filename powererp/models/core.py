"""Core tables: accounts, companies and branches, users and their access, settings, document numbering, the account
tables of the online service (docs/decisions/0038) and the transition table.

Scope (0038 section 1): an account (the subscriber) has companies (legal entities, the isolation boundary: every
business table has a company_id) and a company has branches. Users, roles, keys and the audit trail belong to an
account. Links that cross a scope are composite foreign keys, (account_id, x) -> (account_id, id) and
(company_id, branch_id) -> branches (company_id, id), so the database refuses a link to another account's company or
another company's branch.
"""

from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    PrimaryKeyConstraint,
    String,
    Text,
    UniqueConstraint,
    func,
    select,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, column_property, mapped_column

from ..database import Base

ADMIN_ROLE = "ADMIN"  # built-in: every permission, cannot be changed
USER_ROLE = "USER"  # built-in at the migration: what a plain user could do before roles existed
# The record scope of a role (docs/decisions/0039 section 5, 0041 section 12.2): own = the records whose salesperson is
# the user (or nobody), team = also those of the user's teams, all = every record. A new role is own; the roles that
# existed before migration 0056 are all; an administrator role is always all.
RECORD_SCOPES = ("own", "team", "all")
LANGS = ("en", "fr")
ACCOUNT_STATUSES = ("active", "suspended", "closing", "closed")
# SaaS v2 (docs/decisions/0040 §3)
MEMBERSHIP_KINDS = ("internal", "external")  # external: portal buyers, never a seat
SEAT_STATES = ("active", "suspended")
ONBOARDING_STEPS = ("company", "needs", "plan", "first_session", "maestro", "done")
FIRST_SESSIONS = ("", "clean", "demo")  # the first session chosen in the onboarding ("" = not chosen yet)


def _in(column: str, values: tuple[str, ...]) -> str:
    """The text of a CHECK "column IN (...)" on a fixed list."""
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class Account(Base):
    """The subscriber that pays (docs/decisions/0038): its companies, users, roles, keys and subscriptions. Never
    deleted: the purge clears its business data and keeps this row (billing records, policy acceptances)."""

    __tablename__ = "accounts"
    __table_args__ = (
        CheckConstraint(_in("status", ACCOUNT_STATUSES), name="ck_accounts_status"),
        CheckConstraint(_in("lang", LANGS), name="ck_accounts_lang"),
        CheckConstraint("max_companies = -1 OR max_companies >= 1", name="ck_accounts_max_companies"),
        Index(
            "uq_accounts_stripe_customer",
            "stripe_customer_id",
            unique=True,
            postgresql_where=text("stripe_customer_id IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(10), default="active", server_default="active")
    lang: Mapped[str] = mapped_column(String(5), default="fr", server_default="fr")  # Bill 96: French by default
    billing_email: Mapped[str] = mapped_column(String(200), default="", server_default="")
    stripe_customer_id: Mapped[str | None] = mapped_column(String(255))
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    purge_after: Mapped[date | None] = mapped_column(Date)
    # the status before "closing", given back when the closing is cancelled (0051; "" = not closing, or not known)
    closing_from: Mapped[str] = mapped_column(String(10), default="", server_default="")
    # 0040 §4: companies the account may have (1 for the self-service plans; the operator raises it, -1 = unlimited)
    max_companies: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    # 0040 §16 (wave 6): the owner of the account (the user who signed up, then whoever the owner hands it to). No
    # foreign key on purpose: users already reference accounts, and a cycle would break the table order every copy,
    # export and purge follows (Base.metadata.sorted_tables). Read through a join on users (TrialRepository.owner_id):
    # null or a user that is gone -> the oldest active administrator answers.
    owner_user_id: Mapped[int | None] = mapped_column(BigInteger)


class Company(Base):
    """A company (legal entity: BN, GST / QST numbers, NEQ) of an account: the isolation boundary of the business
    data (company_id on every business table). Its code is unique inside its account, ignoring case."""

    __tablename__ = "companies"
    __table_args__ = (
        Index("uq_companies_account_code", "account_id", text("lower(code)"), unique=True),
        UniqueConstraint("account_id", "id", name="uq_companies_account_id"),  # target of the composite FKs
        Index(
            "uq_companies_stripe_customer",
            "stripe_customer_id",
            unique=True,
            postgresql_where=text("stripe_customer_id IS NOT NULL"),
        ),
        CheckConstraint("country = 'CA'", name="ck_companies_country"),  # market: Canada only (0040)
        CheckConstraint(_in("onboarding_step", ONBOARDING_STEPS), name="ck_companies_onboarding_step"),
        CheckConstraint(_in("lang", LANGS), name="ck_companies_lang"),
        CheckConstraint(_in("first_session", FIRST_SESSIONS), name="ck_companies_first_session"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("accounts.id", name="fk_companies_account"))
    code: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(200))
    legal_name: Mapped[str] = mapped_column(String(200), default="", server_default="")
    bn: Mapped[str] = mapped_column(String(9), default="", server_default="")  # business number, 9 digits
    gst_number: Mapped[str] = mapped_column(String(15), default="", server_default="")  # BN + RT + 4 digits
    qst_number: Mapped[str] = mapped_column(String(16), default="", server_default="")  # 10 digits + TQ + 4 digits
    neq: Mapped[str] = mapped_column(String(10), default="", server_default="")  # Quebec enterprise number
    province: Mapped[str] = mapped_column(String(2), default="QC", server_default="QC")
    currency: Mapped[str] = mapped_column(String(3), default="CAD", server_default="CAD")
    timezone: Mapped[str | None] = mapped_column(String(64))  # IANA; null = ERP_TIMEZONE
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # onboarding and billing (0040 §3, §9, §10); onboarding_step: where the setup resumes (done for the companies made
    # before 0052 and by the operator: sign-up sets the first step itself)
    country: Mapped[str] = mapped_column(String(2), default="CA", server_default="CA")
    industry: Mapped[str] = mapped_column(String(40), default="", server_default="")
    staff_range: Mapped[str] = mapped_column(String(20), default="", server_default="")
    first_objective: Mapped[str] = mapped_column(String(40), default="", server_default="")
    onboarding_step: Mapped[str] = mapped_column(String(20), default="done", server_default="done")
    stripe_customer_id: Mapped[str | None] = mapped_column(String(255))
    billing_email: Mapped[str] = mapped_column(String(200), default="", server_default="")
    # the onboarding (0040 §10, migration 0058): the language of the company's documents, the needs ticked (the plan
    # recommendation reads them) and the first session chosen (clean workspace or demo data)
    lang: Mapped[str] = mapped_column(String(5), default="fr", server_default="fr")
    needs: Mapped[list] = mapped_column(JSONB, default=list, server_default="[]")
    first_session: Mapped[str] = mapped_column(String(5), default="", server_default="")
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")  # iVersion: the stale check (0051)


class Branch(Base):
    """A branch (établissement) of a company: another address of the same legal entity. One is the main branch.
    doc_prefix goes in front of the company's document numbers (the series stays the company's)."""

    __tablename__ = "branches"
    __table_args__ = (
        Index("uq_branches_company_code", "company_id", text("lower(code)"), unique=True),
        Index("uq_branches_main", "company_id", unique=True, postgresql_where=text("is_main")),
        UniqueConstraint("company_id", "id", name="uq_branches_company_id"),  # target of the composite FKs
        CheckConstraint("doc_prefix ~ '^[A-Z0-9]{0,6}$'", name="ck_branches_doc_prefix"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    company_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("companies.id", name="fk_branches_company"))
    code: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(200))
    address1: Mapped[str] = mapped_column(String(200), default="", server_default="")
    address2: Mapped[str] = mapped_column(String(200), default="", server_default="")
    city: Mapped[str] = mapped_column(String(100), default="", server_default="")
    province: Mapped[str] = mapped_column(String(2), default="", server_default="")
    postal_code: Mapped[str] = mapped_column(String(10), default="", server_default="")
    country: Mapped[str] = mapped_column(String(2), default="CA", server_default="CA")
    phone: Mapped[str] = mapped_column(String(40), default="", server_default="")
    email: Mapped[str] = mapped_column(String(200), default="", server_default="")
    doc_prefix: Mapped[str] = mapped_column(String(6), default="", server_default="")
    timezone: Mapped[str | None] = mapped_column(String(64))  # IANA; null = the company's
    is_main: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")  # iVersion: the stale check (0051)


class Role(Base):
    """A role (profile) of an account: what its users may open and do. A user has one role. The API names a role by
    its code (unique per account); the tables link it by id."""

    __tablename__ = "roles"
    __table_args__ = (
        UniqueConstraint("account_id", "code", name="uq_roles_account_code"),
        UniqueConstraint("account_id", "id", name="uq_roles_account_id"),  # target of users (account_id, role_id)
        CheckConstraint("record_scope IN ('own', 'team', 'all')", name="ck_roles_record_scope"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("accounts.id", name="fk_roles_account"))
    code: Mapped[str] = mapped_column(String(30))
    desc_fr: Mapped[str] = mapped_column(Text, default="", server_default="")
    desc_en: Mapped[str] = mapped_column(Text, default="", server_default="")
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    record_scope: Mapped[str] = mapped_column(String(10), default="own", server_default="own")


class RolePermission(Base):
    """One permission of a role: "<screen>:<action>" (powererp/core/permissions.py)."""

    __tablename__ = "role_permissions"

    role_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("roles.id", name="fk_role_permissions_role", ondelete="CASCADE"), primary_key=True
    )
    permission: Mapped[str] = mapped_column(String(80), primary_key=True)


class RoleHistory(Base):
    """Who changed a role and when (kept after the role is deleted, so it names the role by its code)."""

    __tablename__ = "role_history"
    __table_args__ = (Index("ix_role_history_role", "account_id", "role_code", "at"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("accounts.id", name="fk_role_history_account"))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    role_code: Mapped[str] = mapped_column(String(30))
    username: Mapped[str] = mapped_column(String(80), default="", server_default="")
    change: Mapped[str] = mapped_column(String(20))  # created, updated, permissions, deleted
    details: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")


class User(Base):
    """A user of an account. all_companies (the administrators always): every company and branch of the account;
    else a sub-user, limited to the companies of user_companies (and their branches, user_branches). Never
    hard-deleted (policy acceptances): the purge anonymizes (deleted_at)."""

    __tablename__ = "users"
    __table_args__ = (
        Index(
            "uq_users_username_lower",
            "account_id",
            text("lower(username)"),
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        # the e-mail is the login of the online service: unique across accounts once verified
        Index(
            "uq_users_email_verified",
            text("lower(email)"),
            unique=True,
            postgresql_where=text("email_verified_at IS NOT NULL AND deleted_at IS NULL"),
        ),
        Index("ix_users_role", "role_id"),
        Index("ix_users_default_branch", "default_branch_id"),
        UniqueConstraint("account_id", "id", name="uq_users_account_id"),  # target of the composite FKs
        ForeignKeyConstraint(
            ["account_id", "role_id"], ["roles.account_id", "roles.id"], name="fk_users_role"
        ),  # never a role of another account
        CheckConstraint("lang IN ('en', 'fr')", name="ck_users_lang"),
        CheckConstraint("platform_role IN ('', 'operator')", name="ck_users_platform_role"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("accounts.id", name="fk_users_account"))
    username: Mapped[str] = mapped_column(String(80))
    name: Mapped[str] = mapped_column(String(200), default="", server_default="")
    email: Mapped[str] = mapped_column(String(200), default="", server_default="")
    role_id: Mapped[int] = mapped_column(BigInteger)
    # the code of the role (read only: a change of role is written to role_id)
    role: Mapped[str] = column_property(
        select(Role.code).where(Role.id == role_id).correlate_except(Role).scalar_subquery()
    )
    lang: Mapped[str] = mapped_column(String(5), default="en", server_default="en")
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    password_hash: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_login: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # lockout: failed logins in a row, and the account refused until locked_until (Administration > Users unlocks)
    failed_logins: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # sessions: the login cookie keeps this number; a password change, a logout or a deactivation adds 1, which ends
    # every session of the user (docs/decisions/0014)
    session_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    all_companies: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    default_branch_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("branches.id", name="fk_users_default_branch", ondelete="SET NULL")
    )
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    platform_role: Mapped[str] = mapped_column(String(10), default="", server_default="")  # "" or operator
    marketing_consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # CASL; null = no
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class UserCompany(Base):
    """A company a sub-user works in. all_branches: every branch of that company (the API's branchIds: []); else only
    the branches of user_branches (none left = none: it fails closed).

    Also the membership that counts a seat (0040 §3-§4): kind internal (a seat) or external (portal buyer, never
    counted); seat_state suspended (over the plan's seats after a trial or a downgrade: cannot sign in, keeps its
    data). The all_companies users have a row per company too (migration 0052), so a seat counts once per company."""

    __tablename__ = "user_companies"
    __table_args__ = (
        PrimaryKeyConstraint("user_id", "company_id", name="user_companies_pkey"),
        ForeignKeyConstraint(
            ["account_id", "user_id"],
            ["users.account_id", "users.id"],
            name="fk_user_companies_user",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["account_id", "company_id"],
            ["companies.account_id", "companies.id"],
            name="fk_user_companies_company",
            ondelete="CASCADE",
        ),
        Index("ix_user_companies_company", "company_id"),
        CheckConstraint(_in("kind", MEMBERSHIP_KINDS), name="ck_user_companies_kind"),
        CheckConstraint(_in("seat_state", SEAT_STATES), name="ck_user_companies_seat_state"),
        CheckConstraint("seat_state = 'suspended' OR suspended_reason = ''", name="ck_user_companies_suspended"),
    )

    account_id: Mapped[int] = mapped_column(BigInteger)
    user_id: Mapped[int] = mapped_column(BigInteger)
    company_id: Mapped[int] = mapped_column(BigInteger)
    all_branches: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    kind: Mapped[str] = mapped_column(String(8), default="internal", server_default="internal")
    seat_state: Mapped[str] = mapped_column(String(10), default="active", server_default="active")
    suspended_reason: Mapped[str] = mapped_column(String(40), default="", server_default="")


class UserBranch(Base):
    """A branch a sub-user works in, inside one of its companies."""

    __tablename__ = "user_branches"
    __table_args__ = (
        PrimaryKeyConstraint("user_id", "branch_id", name="user_branches_pkey"),
        ForeignKeyConstraint(
            ["user_id", "company_id"],
            ["user_companies.user_id", "user_companies.company_id"],
            name="fk_user_branches_user_company",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["company_id", "branch_id"],
            ["branches.company_id", "branches.id"],
            name="fk_user_branches_branch",
            ondelete="CASCADE",
        ),
        Index("ix_user_branches_branch", "branch_id"),
    )

    user_id: Mapped[int] = mapped_column(BigInteger)
    company_id: Mapped[int] = mapped_column(BigInteger)
    branch_id: Mapped[int] = mapped_column(BigInteger)


class AuditEvent(Base):
    """The audit trail: security events (logins, lockouts, passwords, refusals) and every change made through the
    API (who, when, which screen, which record, what was sent). Written in its own transaction; never changed.
    account_id / company_id: null when there is none (a refused login); no foreign key (rows outlive what they
    describe)."""

    __tablename__ = "audit_log"
    __table_args__ = (
        Index("ix_audit_log_at", "at"),
        Index("ix_audit_log_user_at", "account_id", "username", "at"),
        Index("ix_audit_log_account_at", "account_id", "at"),
        Index("ix_audit_log_correlation", "correlation_id", postgresql_where=text("correlation_id <> ''")),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    account_id: Mapped[int | None] = mapped_column(BigInteger)
    company_id: Mapped[int | None] = mapped_column(BigInteger)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    username: Mapped[str] = mapped_column(String(80), default="", server_default="")
    kind: Mapped[str] = mapped_column(String(10))  # security, change
    event: Mapped[str] = mapped_column(String(40))  # login_ok, login_failed, locked, ... / create, edit, post, ...
    screen: Mapped[str] = mapped_column(String(60), default="", server_default="")
    method: Mapped[str] = mapped_column(String(10), default="", server_default="")
    path: Mapped[str] = mapped_column(Text, default="", server_default="")
    record: Mapped[str] = mapped_column(Text, default="", server_default="")
    status: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    ip: Mapped[str] = mapped_column(String(64), default="", server_default="")
    details: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    # the X-Request-Id of the request (or the job's id): ties the row to the other rows and events of the same work
    correlation_id: Mapped[str] = mapped_column(String(128), default="", server_default="")
    # the record before and after a change, when the writer gives them (masked like details); null: not given
    before: Mapped[dict | None] = mapped_column(JSONB)
    after: Mapped[dict | None] = mapped_column(JSONB)


class AgentKey(Base):
    """An Agent Key (docs/decisions/0034): a named API key of an account, sent as "Authorization: Bearer perp_ak_...".
    Only the SHA-256 of the key is kept (globally unique: the lookup); prefix (the first 8 characters after
    "perp_ak_") is what the screens show. company_id / branch_id: where it works by default (branch null = the
    company's main branch); scope: admin (acts as an administrator) or services (the PowerWARE services only, the
    rules of 0005). rate_window / rate_count: the fixed one-minute window of its rate limit."""

    __tablename__ = "agent_keys"
    __table_args__ = (
        Index("uq_agent_keys_name_lower", "account_id", text("lower(name)"), unique=True),
        Index("ix_agent_keys_prefix", "prefix"),
        Index("ix_agent_keys_branch", "branch_id"),
        ForeignKeyConstraint(
            ["account_id", "company_id"], ["companies.account_id", "companies.id"], name="fk_agent_keys_company"
        ),
        ForeignKeyConstraint(
            ["company_id", "branch_id"], ["branches.company_id", "branches.id"], name="fk_agent_keys_branch"
        ),
        CheckConstraint("scope IN ('admin', 'services')", name="ck_agent_keys_scope"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("accounts.id", name="fk_agent_keys_account"))
    company_id: Mapped[int] = mapped_column(BigInteger)
    branch_id: Mapped[int | None] = mapped_column(BigInteger)
    scope: Mapped[str] = mapped_column(String(10), default="admin", server_default="admin")
    name: Mapped[str] = mapped_column(String(60))
    prefix: Mapped[str] = mapped_column(String(8))
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_by: Mapped[str] = mapped_column(String(80), default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_by: Mapped[str | None] = mapped_column(String(80))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_used_ip: Mapped[str | None] = mapped_column(String(64))
    rate_window: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rate_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class AgentKeyActivity(Base):
    """Every request made with an Agent Key, reads included (never a body; secret-looking query values redacted).
    Kept ERP_AGENT_LOG_DAYS days (default 365), then purged (it holds IP addresses: Quebec Law 25)."""

    __tablename__ = "agent_key_activity"
    __table_args__ = (Index("ix_agent_key_activity_key_at", "key_id", "at"), Index("ix_agent_key_activity_at", "at"))

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    key_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("agent_keys.id", ondelete="CASCADE"))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    method: Mapped[str] = mapped_column(String(10), default="", server_default="")
    path: Mapped[str] = mapped_column(Text, default="", server_default="")
    query: Mapped[str] = mapped_column(Text, default="", server_default="")
    status: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    ip: Mapped[str] = mapped_column(String(64), default="", server_default="")
    duration_ms: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    record: Mapped[str] = mapped_column(Text, default="", server_default="")


class CompanyMailSettings(Base):
    """A company's own mail server (docs/decisions/0038 section 3). Passwords encrypted with ERP_SECRETS_KEY
    (Fernet), never returned nor logged. IMAP is kept for later (CRM mail capture)."""

    __tablename__ = "company_mail_settings"
    __table_args__ = (
        CheckConstraint("smtp_security IN ('starttls', 'ssl')", name="ck_company_mail_settings_smtp_security"),
        CheckConstraint("imap_security IN ('starttls', 'ssl')", name="ck_company_mail_settings_imap_security"),
    )

    company_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("companies.id", name="fk_company_mail_settings_company", ondelete="CASCADE"),
        primary_key=True,
    )
    use_own: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    smtp_host: Mapped[str] = mapped_column(String(255), default="", server_default="")
    smtp_port: Mapped[int | None] = mapped_column(Integer)
    smtp_security: Mapped[str] = mapped_column(String(10), default="starttls", server_default="starttls")
    smtp_username: Mapped[str] = mapped_column(String(255), default="", server_default="")
    smtp_password_enc: Mapped[str] = mapped_column(Text, default="", server_default="")
    from_address: Mapped[str] = mapped_column(String(200), default="", server_default="")
    from_name: Mapped[str] = mapped_column(String(200), default="", server_default="")
    imap_host: Mapped[str] = mapped_column(String(255), default="", server_default="")
    imap_port: Mapped[int | None] = mapped_column(Integer)
    imap_security: Mapped[str] = mapped_column(String(10), default="ssl", server_default="ssl")
    imap_username: Mapped[str] = mapped_column(String(255), default="", server_default="")
    imap_password_enc: Mapped[str] = mapped_column(Text, default="", server_default="")
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")  # iVersion: the stale check (0051)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_by: Mapped[str] = mapped_column(String(80), default="", server_default="")


class Setting(Base):
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[str] = mapped_column(Text)


class DocSequence(Base):
    """Next number of each document type, per company (taken with SELECT ... FOR UPDATE)."""

    __tablename__ = "doc_sequences"

    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), primary_key=True)
    doc_type: Mapped[str] = mapped_column(String(20), primary_key=True)
    prefix: Mapped[str] = mapped_column(String(20), default="", server_default="")
    next_value: Mapped[int] = mapped_column(BigInteger, default=1, server_default="1")


# ---------------------------------------------------------------- sign-up, tokens, exports, legal, mail (0047)


class SignupRequest(Base):
    """A sign-up waiting for its e-mail to be verified: nothing else exists before (docs/decisions/0038 section 4).
    payload: the company / person fields; policies: the versions accepted ([{policy, version}]). Expires in 24 h;
    purged after 7 days."""

    __tablename__ = "signup_requests"
    __table_args__ = (
        Index("uq_signup_requests_token", "token_hash", unique=True),
        Index("ix_signup_requests_email_created", text("lower(email)"), "created_at"),
        Index("ix_signup_requests_expires", "expires_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(200))
    payload: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    password_hash: Mapped[str] = mapped_column(Text)
    token_hash: Mapped[str] = mapped_column(String(64))  # SHA-256 hex of the token
    ip: Mapped[str] = mapped_column(String(64), default="", server_default="")
    user_agent: Mapped[str] = mapped_column(Text, default="", server_default="")
    policies: Mapped[list] = mapped_column(JSONB, default=list, server_default="[]")
    locale: Mapped[str] = mapped_column(String(5), default="fr", server_default="fr")
    marketing_consent: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # the owner the verification created (migration 0058): a repeated verification answers the same rows (QA-25)
    user_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", name="fk_signup_requests_user", ondelete="SET NULL")
    )


class UserToken(Base):
    """A single-use token sent by e-mail: invite (7 days) or password reset (24 h). Only its SHA-256 is kept."""

    __tablename__ = "user_tokens"
    __table_args__ = (
        Index("ix_user_tokens_user_purpose", "user_id", "purpose"),
        CheckConstraint("purpose IN ('invite', 'reset')", name="ck_user_tokens_purpose"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", name="fk_user_tokens_user", ondelete="CASCADE")
    )
    purpose: Mapped[str] = mapped_column(String(10))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AccountExport(Base):
    """An export of one company's data (Law 25 portability): a zip of .xlsx + JSON, kept 7 days. One queued export
    per account at a time (held by the database)."""

    __tablename__ = "account_exports"
    __table_args__ = (
        Index("uq_account_exports_queued", "account_id", unique=True, postgresql_where=text("status = 'queued'")),
        Index("ix_account_exports_account_created", "account_id", "created_at"),
        ForeignKeyConstraint(
            ["account_id", "company_id"],
            ["companies.account_id", "companies.id"],
            name="fk_account_exports_company",
            ondelete="CASCADE",
        ),
        CheckConstraint("status IN ('queued', 'ready', 'failed')", name="ck_account_exports_status"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("accounts.id", name="fk_account_exports_account"))
    company_id: Mapped[int] = mapped_column(BigInteger)
    requested_by: Mapped[str] = mapped_column(String(80), default="", server_default="")
    status: Mapped[str] = mapped_column(String(10), default="queued", server_default="queued")
    file_path: Mapped[str] = mapped_column(Text, default="", server_default="")
    size: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PolicyVersion(Base):
    """A version of a legal policy (terms, privacy) in one language (docs/decisions/0038 section 4b). A version is
    the pair FR + EN. A draft may be edited; a published one never is (a change is a new version)."""

    __tablename__ = "policy_versions"
    __table_args__ = (
        UniqueConstraint("policy", "version", "locale", name="uq_policy_versions_key"),
        Index("uq_policy_versions_draft", "policy", "locale", unique=True, postgresql_where=text("status = 'draft'")),
        CheckConstraint("policy IN ('terms', 'privacy')", name="ck_policy_versions_policy"),
        CheckConstraint("locale IN ('fr', 'en')", name="ck_policy_versions_locale"),
        CheckConstraint("status IN ('draft', 'published')", name="ck_policy_versions_status"),
        CheckConstraint("version >= 1", name="ck_policy_versions_version"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    policy: Mapped[str] = mapped_column(String(10))
    version: Mapped[int] = mapped_column(Integer)
    locale: Mapped[str] = mapped_column(String(2))
    content: Mapped[str] = mapped_column(Text, default="", server_default="")  # HTML
    status: Mapped[str] = mapped_column(String(10), default="draft", server_default="draft")
    effective_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str] = mapped_column(String(80), default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    published_by: Mapped[str] = mapped_column(String(80), default="", server_default="")
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PolicyAcceptance(Base):
    """A user's acceptance of a policy version: legal evidence, never changed nor deleted (the app role has no
    UPDATE / DELETE on it; the user and the policy version are RESTRICT)."""

    __tablename__ = "policy_acceptances"
    __table_args__ = (
        ForeignKeyConstraint(
            ["policy", "version", "locale"],
            ["policy_versions.policy", "policy_versions.version", "policy_versions.locale"],
            name="fk_policy_acceptances_version",
            ondelete="RESTRICT",
        ),
        Index("ix_policy_acceptances_user", "user_id", "policy", "version"),
        CheckConstraint("source IN ('signup', 'app', 'invite')", name="ck_policy_acceptances_source"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", name="fk_policy_acceptances_user", ondelete="RESTRICT")
    )
    account_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("accounts.id", name="fk_policy_acceptances_account"))
    policy: Mapped[str] = mapped_column(String(10))
    version: Mapped[int] = mapped_column(Integer)
    locale: Mapped[str] = mapped_column(String(2))
    accepted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    ip: Mapped[str] = mapped_column(String(64), default="", server_default="")
    user_agent: Mapped[str] = mapped_column(Text, default="", server_default="")
    source: Mapped[str] = mapped_column(String(10))


class MailLog(Base):
    """One mail sent (or failed): who for, how, never an address nor a body (Law 25); kept 90 days. The business
    mails of a company through the platform sender count against the daily cap. account_id is null for a mail sent
    before there is an account (the sign-up link, the operator's test); no foreign key (log rows)."""

    __tablename__ = "mail_log"
    __table_args__ = (
        Index("ix_mail_log_cap", "company_id", "at", postgresql_where=text("sender = 'platform'")),
        Index("ix_mail_log_at", "at"),
        CheckConstraint("sender IN ('platform', 'company')", name="ck_mail_log_sender"),
        CheckConstraint("status IN ('sent', 'failed')", name="ck_mail_log_status"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    account_id: Mapped[int | None] = mapped_column(BigInteger)
    company_id: Mapped[int | None] = mapped_column(BigInteger)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    kind: Mapped[str] = mapped_column(String(30))
    sender: Mapped[str] = mapped_column(String(10))
    recipients: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    status: Mapped[str] = mapped_column(String(10))
    error: Mapped[str] = mapped_column(String(60), default="", server_default="")


class LegacyDataset(Base):
    """Transition only: the ERP tables not yet moved to relational tables, one JSON document each.

    Same role as the old SQLite "datasets" table; emptied area by area during R1 to R3 and dropped in R4.
    """

    __tablename__ = "legacy_datasets"

    name: Mapped[str] = mapped_column(String(100), primary_key=True)
    data: Mapped[list | dict] = mapped_column(JSONB)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class IdempotencyKey(Base):
    """An `Idempotency-Key` of a POST action (docs/decisions/0042, core/idempotency.py): the first call claims it
    (in_progress, in a transaction of its own), its success answer is kept with the business change (done) and the
    same key with the same request answers it again. request_hash: SHA-256 of the method, path, query and body.
    Purged 48 hours after created_at."""

    __tablename__ = "idempotency_keys"
    __table_args__ = (
        UniqueConstraint("company_id", "key", name="uq_idempotency_keys_company_key"),
        Index("ix_idempotency_keys_created", "created_at"),
        CheckConstraint("status IN ('in_progress', 'done')", name="ck_idempotency_keys_status"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    company_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("companies.id", name="fk_idempotency_keys_company", ondelete="CASCADE")
    )
    key: Mapped[str] = mapped_column(String(255))
    request_hash: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(12), default="in_progress", server_default="in_progress")
    response_status: Mapped[int | None] = mapped_column(Integer)
    response: Mapped[dict | list | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class OutboxEvent(Base):
    """An event of the outbox (docs/decisions/0042, core/outbox.py): written in the transaction of the business change
    it announces, sent afterwards by the dispatcher job to the handler of its type (at least once). pending: waiting
    (next_attempt_at: not before); published: handled; failed: max attempts reached (the failed list; retry() puts it
    back). correlation_id: the X-Request-Id of the request that wrote it."""

    __tablename__ = "outbox_events"
    __table_args__ = (
        Index("ix_outbox_events_company", "company_id", "status", "id"),
        Index("ix_outbox_events_due", "next_attempt_at", "id", postgresql_where=text("status = 'pending'")),
        Index("ix_outbox_events_published", "published_at", postgresql_where=text("status = 'published'")),
        CheckConstraint("status IN ('pending', 'published', 'failed')", name="ck_outbox_events_status"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    company_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("companies.id", name="fk_outbox_events_company", ondelete="CASCADE")
    )
    type: Mapped[str] = mapped_column(String(80))
    payload: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    correlation_id: Mapped[str] = mapped_column(String(128), default="", server_default="")
    status: Mapped[str] = mapped_column(String(10), default="pending", server_default="pending")
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    last_error: Mapped[str] = mapped_column(Text, default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
