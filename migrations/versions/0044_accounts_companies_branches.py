"""Accounts, companies and branches; users per account and sub-users; roles per account; keys and audit per account;
company mail settings (docs/decisions/0038 section 1).

- accounts (new): the subscriber. Backfill: one account, named after the MAIN company (the first company when there
  is no MAIN), that owns every existing company, user, role, key and audit row.
- companies (+): account_id, legal identity (legal_name, bn, gst_number, qst_number, neq), province, currency,
  timezone. The code is unique per account (companies_code_key is replaced by uq_companies_account_code);
  UNIQUE (account_id, id) is the target of the composite FKs. legal_name and neq come from the company's
  company_profile row when there is one.
- branches (new): one main branch "MAIN" per existing company, with the address of its company_profile row.
- roles: a surrogate id primary key and account_id (code unique per account). role_permissions.role_id and
  users.role_id replace the code columns and their FKs; users (account_id, role_id) -> roles (account_id, id).
  role_history (+) account_id.
- users (+): account_id, all_companies (true for every existing user), default_branch_id, email_verified_at,
  platform_role, marketing_consent_at, deleted_at. The user name is unique per account among users not deleted;
  a verified e-mail is unique across accounts.
- user_companies, user_branches (new): the companies and branches of a sub-user.
- agent_keys (+): account_id, company_id, branch_id (the MAIN company and its main branch for the existing keys),
  scope (admin). The name is unique per account.
- audit_log (+): account_id (the account for the existing rows), company_id (null): no FK.
- company_mail_settings (new).

downgrade() puts the previous schema back, the role codes included, while there is only one account (else it stops:
the accounts cannot be merged back into one database without losing which data is whose). The branches, sub-user
lists, mail settings and the new columns are dropped.

Revision ID: 0044
Revises: 0043
Create Date: 2026-12-21
"""

import sqlalchemy as sa
from alembic import op

revision = "0044"
down_revision = "0043"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)


def _accounts():
    op.create_table(
        "accounts",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("status", sa.String(length=10), server_default="active", nullable=False),
        sa.Column("lang", sa.String(length=5), server_default="fr", nullable=False),
        sa.Column("billing_email", sa.String(length=200), server_default="", nullable=False),
        sa.Column("stripe_customer_id", sa.String(length=255), nullable=True),
        sa.Column("is_demo", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("created_at", TS, server_default=sa.text("now()"), nullable=False),
        sa.Column("closed_at", TS, nullable=True),
        sa.Column("purge_after", sa.Date(), nullable=True),
        sa.CheckConstraint("status IN ('active', 'suspended', 'closing', 'closed')", name="ck_accounts_status"),
        sa.CheckConstraint("lang IN ('en', 'fr')", name="ck_accounts_lang"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_accounts_stripe_customer",
        "accounts",
        ["stripe_customer_id"],
        unique=True,
        postgresql_where=sa.text("stripe_customer_id IS NOT NULL"),
    )
    # the account of the existing data: named after the MAIN company (migration 0001 always creates it)
    op.execute(
        "INSERT INTO accounts (name) SELECT COALESCE("
        "(SELECT name FROM companies ORDER BY (code <> 'MAIN'), id LIMIT 1), 'PowerERP')"
    )


def _companies():
    op.add_column("companies", sa.Column("account_id", sa.BigInteger(), nullable=True))
    for name, length, default in (
        ("legal_name", 200, ""),
        ("bn", 9, ""),
        ("gst_number", 15, ""),
        ("qst_number", 16, ""),
        ("neq", 10, ""),
        ("province", 2, "QC"),
        ("currency", 3, "CAD"),
    ):
        op.add_column("companies", sa.Column(name, sa.String(length=length), server_default=default, nullable=False))
    op.add_column("companies", sa.Column("timezone", sa.String(length=64), nullable=True))
    op.execute("UPDATE companies SET account_id = (SELECT min(id) FROM accounts)")
    # the legal identity already typed in the company profile (Administration > Company)
    op.execute(
        "UPDATE companies c SET legal_name = left(p.legal_name, 200), "
        "neq = CASE WHEN p.neq ~ '^[0-9]{10}$' THEN p.neq ELSE '' END, "
        "currency = CASE WHEN upper(p.currency) ~ '^[A-Z]{3}$' THEN upper(p.currency) ELSE 'CAD' END "
        "FROM company_profile p WHERE p.company_id = c.id AND upper(p.code) = upper(c.code)"
    )
    op.alter_column("companies", "account_id", nullable=False)
    op.create_foreign_key("fk_companies_account", "companies", "accounts", ["account_id"], ["id"])
    op.drop_constraint("companies_code_key", "companies", type_="unique")
    op.create_index("uq_companies_account_code", "companies", ["account_id", sa.text("lower(code)")], unique=True)
    op.create_unique_constraint("uq_companies_account_id", "companies", ["account_id", "id"])


def _branches():
    op.create_table(
        "branches",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("code", sa.String(length=20), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("address1", sa.String(length=200), server_default="", nullable=False),
        sa.Column("address2", sa.String(length=200), server_default="", nullable=False),
        sa.Column("city", sa.String(length=100), server_default="", nullable=False),
        sa.Column("province", sa.String(length=2), server_default="", nullable=False),
        sa.Column("postal_code", sa.String(length=10), server_default="", nullable=False),
        sa.Column("country", sa.String(length=2), server_default="CA", nullable=False),
        sa.Column("phone", sa.String(length=40), server_default="", nullable=False),
        sa.Column("email", sa.String(length=200), server_default="", nullable=False),
        sa.Column("doc_prefix", sa.String(length=6), server_default="", nullable=False),
        sa.Column("timezone", sa.String(length=64), nullable=True),
        sa.Column("is_main", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("active", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("created_at", TS, server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("doc_prefix ~ '^[A-Z0-9]{0,6}$'", name="ck_branches_doc_prefix"),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], name="fk_branches_company"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("company_id", "id", name="uq_branches_company_id"),
    )
    op.create_index("uq_branches_company_code", "branches", ["company_id", sa.text("lower(code)")], unique=True)
    op.create_index("uq_branches_main", "branches", ["company_id"], unique=True, postgresql_where=sa.text("is_main"))
    # one main branch per company, at the address of its company profile (the profile's own columns are free text)
    op.execute(
        "INSERT INTO branches (company_id, code, name, address1, address2, city, province, postal_code, phone, email, "
        "is_main) "
        "SELECT c.id, 'MAIN', c.name, left(coalesce(p.address1, ''), 200), left(coalesce(p.address2, ''), 200), "
        "left(coalesce(p.city, ''), 100), "
        "CASE WHEN upper(p.province) ~ '^[A-Z]{2}$' THEN upper(p.province) ELSE '' END, "
        "left(coalesce(p.zip_code, ''), 10), left(coalesce(p.phone, ''), 40), left(coalesce(p.email, ''), 200), true "
        "FROM companies c LEFT JOIN company_profile p ON p.company_id = c.id AND upper(p.code) = upper(c.code) "
        "ORDER BY c.id"
    )


def _roles():
    op.add_column("roles", sa.Column("account_id", sa.BigInteger(), nullable=True))
    op.execute("UPDATE roles SET account_id = (SELECT min(id) FROM accounts)")
    op.alter_column("roles", "account_id", nullable=False)
    op.create_foreign_key("fk_roles_account", "roles", "accounts", ["account_id"], ["id"])
    # the surrogate key (filled for the existing rows by the sequence), then the links move from the code to it
    op.execute("ALTER TABLE roles ADD COLUMN id BIGSERIAL NOT NULL")
    op.add_column("role_permissions", sa.Column("role_id", sa.BigInteger(), nullable=True))
    op.execute("UPDATE role_permissions rp SET role_id = r.id FROM roles r WHERE r.code = rp.role_code")
    op.add_column("users", sa.Column("role_id", sa.BigInteger(), nullable=True))
    op.execute("UPDATE users u SET role_id = r.id FROM roles r WHERE r.code = u.role")
    op.drop_constraint("role_permissions_role_code_fkey", "role_permissions", type_="foreignkey")
    op.drop_constraint("fk_users_role", "users", type_="foreignkey")
    op.drop_constraint("role_permissions_pkey", "role_permissions", type_="primary")
    op.drop_constraint("roles_pkey", "roles", type_="primary")
    op.create_primary_key("roles_pkey", "roles", ["id"])
    op.create_unique_constraint("uq_roles_account_code", "roles", ["account_id", "code"])
    op.create_unique_constraint("uq_roles_account_id", "roles", ["account_id", "id"])

    op.drop_column("role_permissions", "role_code")
    op.alter_column("role_permissions", "role_id", nullable=False)
    op.create_primary_key("role_permissions_pkey", "role_permissions", ["role_id", "permission"])
    op.create_foreign_key(
        "fk_role_permissions_role", "role_permissions", "roles", ["role_id"], ["id"], ondelete="CASCADE"
    )

    op.add_column("role_history", sa.Column("account_id", sa.BigInteger(), nullable=True))
    op.execute("UPDATE role_history SET account_id = (SELECT min(id) FROM accounts)")
    op.alter_column("role_history", "account_id", nullable=False)
    op.create_foreign_key("fk_role_history_account", "role_history", "accounts", ["account_id"], ["id"])
    op.drop_index("ix_role_history_role", table_name="role_history")
    op.create_index("ix_role_history_role", "role_history", ["account_id", "role_code", "at"], unique=False)


def _users():
    op.add_column("users", sa.Column("account_id", sa.BigInteger(), nullable=True))
    op.add_column("users", sa.Column("all_companies", sa.Boolean(), server_default="false", nullable=False))
    op.add_column("users", sa.Column("default_branch_id", sa.BigInteger(), nullable=True))
    op.add_column("users", sa.Column("email_verified_at", TS, nullable=True))
    op.add_column("users", sa.Column("platform_role", sa.String(length=10), server_default="", nullable=False))
    op.add_column("users", sa.Column("marketing_consent_at", TS, nullable=True))
    op.add_column("users", sa.Column("deleted_at", TS, nullable=True))
    # every existing user keeps working everywhere it did: the account's only company, all its branches
    op.execute("UPDATE users SET account_id = (SELECT min(id) FROM accounts), all_companies = true")
    op.alter_column("users", "account_id", nullable=False)
    op.alter_column("users", "role_id", nullable=False)
    op.drop_column("users", "role")
    op.create_foreign_key("fk_users_account", "users", "accounts", ["account_id"], ["id"])
    op.create_unique_constraint("uq_users_account_id", "users", ["account_id", "id"])
    op.create_foreign_key("fk_users_role", "users", "roles", ["account_id", "role_id"], ["account_id", "id"])
    op.create_foreign_key(
        "fk_users_default_branch", "users", "branches", ["default_branch_id"], ["id"], ondelete="SET NULL"
    )
    op.create_check_constraint("ck_users_platform_role", "users", "platform_role IN ('', 'operator')")
    op.drop_index("uq_users_username_lower", table_name="users")
    op.create_index(
        "uq_users_username_lower",
        "users",
        ["account_id", sa.text("lower(username)")],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "uq_users_email_verified",
        "users",
        [sa.text("lower(email)")],
        unique=True,
        postgresql_where=sa.text("email_verified_at IS NOT NULL AND deleted_at IS NULL"),
    )
    op.create_index("ix_users_role", "users", ["role_id"], unique=False)
    op.create_index("ix_users_default_branch", "users", ["default_branch_id"], unique=False)

    op.create_table(
        "user_companies",
        sa.Column("account_id", sa.BigInteger(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("all_branches", sa.Boolean(), server_default="false", nullable=False),
        sa.ForeignKeyConstraint(
            ["account_id", "user_id"],
            ["users.account_id", "users.id"],
            name="fk_user_companies_user",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["account_id", "company_id"],
            ["companies.account_id", "companies.id"],
            name="fk_user_companies_company",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", "company_id", name="user_companies_pkey"),
    )
    op.create_index("ix_user_companies_company", "user_companies", ["company_id"], unique=False)
    op.create_table(
        "user_branches",
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("branch_id", sa.BigInteger(), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id", "company_id"],
            ["user_companies.user_id", "user_companies.company_id"],
            name="fk_user_branches_user_company",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["company_id", "branch_id"],
            ["branches.company_id", "branches.id"],
            name="fk_user_branches_branch",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", "branch_id", name="user_branches_pkey"),
    )
    op.create_index("ix_user_branches_branch", "user_branches", ["branch_id"], unique=False)


def _agent_keys():
    op.add_column("agent_keys", sa.Column("account_id", sa.BigInteger(), nullable=True))
    op.add_column("agent_keys", sa.Column("company_id", sa.BigInteger(), nullable=True))
    op.add_column("agent_keys", sa.Column("branch_id", sa.BigInteger(), nullable=True))
    op.add_column("agent_keys", sa.Column("scope", sa.String(length=10), server_default="admin", nullable=False))
    # the existing keys work where they did: the MAIN company (the first one without it) and its main branch
    op.execute(
        "UPDATE agent_keys SET account_id = c.account_id, company_id = c.id, "
        "branch_id = (SELECT b.id FROM branches b WHERE b.company_id = c.id AND b.is_main) "
        "FROM (SELECT id, account_id FROM companies ORDER BY (code <> 'MAIN'), id LIMIT 1) c"
    )
    op.alter_column("agent_keys", "account_id", nullable=False)
    op.alter_column("agent_keys", "company_id", nullable=False)
    op.create_foreign_key("fk_agent_keys_account", "agent_keys", "accounts", ["account_id"], ["id"])
    op.create_foreign_key(
        "fk_agent_keys_company", "agent_keys", "companies", ["account_id", "company_id"], ["account_id", "id"]
    )
    op.create_foreign_key(
        "fk_agent_keys_branch", "agent_keys", "branches", ["company_id", "branch_id"], ["company_id", "id"]
    )
    op.create_check_constraint("ck_agent_keys_scope", "agent_keys", "scope IN ('admin', 'services')")
    op.drop_index("uq_agent_keys_name_lower", table_name="agent_keys")
    op.create_index("uq_agent_keys_name_lower", "agent_keys", ["account_id", sa.text("lower(name)")], unique=True)
    op.create_index("ix_agent_keys_branch", "agent_keys", ["branch_id"], unique=False)


def _audit_log():
    op.add_column("audit_log", sa.Column("account_id", sa.BigInteger(), nullable=True))
    op.add_column("audit_log", sa.Column("company_id", sa.BigInteger(), nullable=True))
    op.execute("UPDATE audit_log SET account_id = (SELECT min(id) FROM accounts)")
    op.drop_index("ix_audit_log_user_at", table_name="audit_log")
    op.create_index("ix_audit_log_user_at", "audit_log", ["account_id", "username", "at"], unique=False)
    op.create_index("ix_audit_log_account_at", "audit_log", ["account_id", "at"], unique=False)


def _mail_settings():
    op.create_table(
        "company_mail_settings",
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("use_own", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("smtp_host", sa.String(length=255), server_default="", nullable=False),
        sa.Column("smtp_port", sa.Integer(), nullable=True),
        sa.Column("smtp_security", sa.String(length=10), server_default="starttls", nullable=False),
        sa.Column("smtp_username", sa.String(length=255), server_default="", nullable=False),
        sa.Column("smtp_password_enc", sa.Text(), server_default="", nullable=False),
        sa.Column("from_address", sa.String(length=200), server_default="", nullable=False),
        sa.Column("from_name", sa.String(length=200), server_default="", nullable=False),
        sa.Column("imap_host", sa.String(length=255), server_default="", nullable=False),
        sa.Column("imap_port", sa.Integer(), nullable=True),
        sa.Column("imap_security", sa.String(length=10), server_default="ssl", nullable=False),
        sa.Column("imap_username", sa.String(length=255), server_default="", nullable=False),
        sa.Column("imap_password_enc", sa.Text(), server_default="", nullable=False),
        sa.Column("updated_at", TS, server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_by", sa.String(length=80), server_default="", nullable=False),
        sa.CheckConstraint("smtp_security IN ('starttls', 'ssl')", name="ck_company_mail_settings_smtp_security"),
        sa.CheckConstraint("imap_security IN ('starttls', 'ssl')", name="ck_company_mail_settings_imap_security"),
        sa.ForeignKeyConstraint(
            ["company_id"], ["companies.id"], name="fk_company_mail_settings_company", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("company_id"),
    )


def upgrade():
    _accounts()
    _companies()
    _branches()
    _roles()
    _users()
    _agent_keys()
    _audit_log()
    _mail_settings()


def downgrade():
    bind = op.get_bind()
    accounts = bind.execute(sa.text("SELECT count(*) FROM accounts")).scalar()
    if accounts and accounts > 1:
        raise RuntimeError(
            f"migration 0044 downgrade: {accounts} accounts. The schema before 0044 has one set of users, roles and "
            "keys for the whole database: export the other accounts and delete them first."
        )
    op.drop_table("company_mail_settings")

    op.drop_index("ix_audit_log_account_at", table_name="audit_log")
    op.drop_index("ix_audit_log_user_at", table_name="audit_log")
    op.create_index("ix_audit_log_user_at", "audit_log", ["username", "at"], unique=False)
    op.drop_column("audit_log", "company_id")
    op.drop_column("audit_log", "account_id")

    op.drop_index("ix_agent_keys_branch", table_name="agent_keys")
    op.drop_index("uq_agent_keys_name_lower", table_name="agent_keys")
    op.create_index("uq_agent_keys_name_lower", "agent_keys", [sa.text("lower(name)")], unique=True)
    op.drop_constraint("ck_agent_keys_scope", "agent_keys", type_="check")
    op.drop_constraint("fk_agent_keys_branch", "agent_keys", type_="foreignkey")
    op.drop_constraint("fk_agent_keys_company", "agent_keys", type_="foreignkey")
    op.drop_constraint("fk_agent_keys_account", "agent_keys", type_="foreignkey")
    for column in ("scope", "branch_id", "company_id", "account_id"):
        op.drop_column("agent_keys", column)

    op.drop_index("ix_user_branches_branch", table_name="user_branches")
    op.drop_table("user_branches")
    op.drop_index("ix_user_companies_company", table_name="user_companies")
    op.drop_table("user_companies")

    # users and role_permissions get the role code back, then roles its code primary key
    op.add_column("users", sa.Column("role", sa.String(length=30), server_default="USER", nullable=True))
    op.execute("UPDATE users u SET role = r.code FROM roles r WHERE r.id = u.role_id")
    op.alter_column("users", "role", nullable=False)
    op.add_column("role_permissions", sa.Column("role_code", sa.String(length=30), nullable=True))
    op.execute("UPDATE role_permissions rp SET role_code = r.code FROM roles r WHERE r.id = rp.role_id")
    op.alter_column("role_permissions", "role_code", nullable=False)

    op.drop_index("ix_users_default_branch", table_name="users")
    op.drop_index("ix_users_role", table_name="users")
    op.drop_index("uq_users_email_verified", table_name="users")
    op.drop_index("uq_users_username_lower", table_name="users")
    op.create_index("uq_users_username_lower", "users", [sa.text("lower(username)")], unique=True)
    op.drop_constraint("ck_users_platform_role", "users", type_="check")
    op.drop_constraint("fk_users_default_branch", "users", type_="foreignkey")
    op.drop_constraint("fk_users_role", "users", type_="foreignkey")
    op.drop_constraint("uq_users_account_id", "users", type_="unique")
    op.drop_constraint("fk_users_account", "users", type_="foreignkey")
    for column in (
        "role_id",
        "deleted_at",
        "marketing_consent_at",
        "platform_role",
        "email_verified_at",
        "default_branch_id",
        "all_companies",
        "account_id",
    ):
        op.drop_column("users", column)

    op.drop_index("ix_role_history_role", table_name="role_history")
    op.create_index("ix_role_history_role", "role_history", ["role_code", "at"], unique=False)
    op.drop_constraint("fk_role_history_account", "role_history", type_="foreignkey")
    op.drop_column("role_history", "account_id")

    op.drop_constraint("fk_role_permissions_role", "role_permissions", type_="foreignkey")
    op.drop_constraint("role_permissions_pkey", "role_permissions", type_="primary")
    op.drop_column("role_permissions", "role_id")
    op.create_primary_key("role_permissions_pkey", "role_permissions", ["role_code", "permission"])

    op.drop_constraint("uq_roles_account_id", "roles", type_="unique")
    op.drop_constraint("uq_roles_account_code", "roles", type_="unique")
    op.drop_constraint("roles_pkey", "roles", type_="primary")
    op.drop_column("roles", "id")
    op.create_primary_key("roles_pkey", "roles", ["code"])
    op.drop_constraint("fk_roles_account", "roles", type_="foreignkey")
    op.drop_column("roles", "account_id")
    op.create_foreign_key(
        "role_permissions_role_code_fkey",
        "role_permissions",
        "roles",
        ["role_code"],
        ["code"],
        onupdate="CASCADE",
        ondelete="CASCADE",
    )
    op.create_foreign_key("fk_users_role", "users", "roles", ["role"], ["code"], onupdate="CASCADE")

    op.drop_index("uq_branches_main", table_name="branches")
    op.drop_index("uq_branches_company_code", table_name="branches")
    op.drop_table("branches")

    op.drop_constraint("uq_companies_account_id", "companies", type_="unique")
    op.drop_index("uq_companies_account_code", table_name="companies")
    op.create_unique_constraint("companies_code_key", "companies", ["code"])
    op.drop_constraint("fk_companies_account", "companies", type_="foreignkey")
    for column in (
        "timezone",
        "currency",
        "province",
        "neq",
        "qst_number",
        "gst_number",
        "bn",
        "legal_name",
        "account_id",
    ):
        op.drop_column("companies", column)

    op.drop_index("uq_accounts_stripe_customer", table_name="accounts")
    op.drop_table("accounts")

