# 0038 - Online SaaS: accounts, companies and branches in one database, plans that unlock modules, limits

- **Status:** Accepted (2026-12-21). Supersedes in part 0005 (`ERP_API_KEY` is single-tenant only), 0019 (time zone
  per company / branch) and 0034 (Agent Keys belong to an account). Amended 2026-12-22 (§2: the single-tenancy
  fallback and the resolution details of T3). Superseded in part by 0040 (sections 4, 5 and part of 7). Partly superseded by 0051 (§5: who closes an account and the delay of its purge). Superseded in part by 0044 (§6 `ERP_TENANCY=single` is no longer a product target; its code removal is a later wave).
- **Date:** 2026-12-21
- **Decided by:** user (client: Mohamed, "sign up online, pay the module, start using it"; branches; plans registered
  in the app; a limit on branches; Stripe later; answers of 2026-12-21: sub-users per company, no free module,
  configurable billing periods, no trial, read-only after the end, Canada / Quebec only; then: read-only and purge
  365 days each as platform settings, Turnstile captcha, versioned legal policies as AgriBridge 0007, platform sender
  configured by the operator, 2,000 mails a day per company), backend-architect (design)

## Context
PowerERP is sold today as one docker deployment and one database per client (`docker/README.md`). The client wants an
online service hosted in Canada for **Canada / Quebec only** (Quebec Law 25; Charter of the French language as
amended by Bill 96; hosting not live yet): a company signs up by itself, buys plans that unlock modules and starts
working. Plans, what they unlock and their prices are registered by the platform operator. Nothing is free: without
an active plan no module opens, master data included. A plan can limit counts, at least the number of branches.
Stripe comes later; for now the operator activates by hand.

What exists: `companies` (one row, `MAIN`), `company_id` on every TableSpec table, purchasing, sales, stock and
`doc_sequences`, unique keys per `(company_id, lower(code))`; but `store.company_id()` is hard-wired to `MAIN` and
cached; `users`, `roles`, `role_permissions`, `settings`, `audit_log`, `agent_keys` are global; `company_profile` is
one row (`CODE = "MAIN"`); the time zone is one env variable (0019); `guard()` checks login, CSRF and permissions
(`permissions.SCREENS`, each screen with its `module` = menu group).

## Decision

### 1. Tenancy: one shared database, scope columns
Hierarchy: **account** (the subscriber that pays) > **company** (legal entity: BN, GST / HST and QST numbers, NEQ) >
**branch** (établissement: another address of the same company, same BN).

| Scope column | Tables |
|---|---|
| `account_id` (new, NOT NULL) | `companies`, `users`, `roles`, `role_history`, `agent_keys`, `account_subscriptions`, `subscription_events`, `account_exports`, `policy_acceptances`, `mail_log`; `audit_log` (nullable: a refused login has no account) |
| `company_id` (kept, the **isolation boundary**) | every TableSpec table (master data stays **per company, never shared** between the companies of an account), `company_profile`, `company_mail_settings`, purchasing and sales documents, stock tables, `purchase_price_variances`, `doc_sequences`, `branches`, `user_companies` |
| `branch_id` (new, NOT NULL, FK `branches.id`) | `warehouses`, `purchase_orders`, `receptions`, `ap_invoices`, `sales_invoices` (credit notes included), `stock_counts`, `production_orders`, `stock_movements` (copied from the warehouse at write, for reports) |
| none (child tables) | `*_lines` and other children: reached only through their scoped parent's id |
| none (platform) | `accounts`, `plans`, `plan_modules`, `plan_limits`, `plan_prices`, `settings` (platform keys), `signup_requests`, `user_tokens`, `policy_versions` |

`stock_balances` keeps `(company_id, warehouse)`; its branch is the warehouse's. A transfer between two branches of
the same company is a movement between their warehouses (allowed). Company is the **hard scope** (isolation, RLS);
branch is a **soft scope** (who works where, default filters, the printed address, the number prefix).

**Several companies per account: IN the first delivery**, capped by the limit `max_companies`. Why: `company_id`
already scopes every table and the request context (§2) is needed for branches anyway; the extra cost is a Companies
screen, the switcher and one limit. A group with an operating company and a holding (common in Quebec) would
otherwise need two accounts. **Out:** inter-company transactions, consolidated statements, shared master data.

New tables and columns (migration 0044):
- `accounts`: id, name, status (`active`, `suspended`, `closing`, `closed`), lang (default `fr`), billing_email,
  `stripe_customer_id` (null), is_demo, created_at, closed_at, purge_after (date, §5).
- `companies` (+): account_id, legal_name, bn (9 digits), gst_number (BN + `RT` + 4 digits), qst_number (10 digits +
  `TQ` + 4 digits), neq (10 digits), province (default `QC`), currency (`CAD`), timezone (IANA, default
  `ERP_TIMEZONE`). `code` unique **per account** (was global): the unique `companies_code_key` is replaced by
  `uq_companies_account_code (account_id, lower(code))`; plus `UNIQUE (account_id, id)` (target of the composite FKs
  below). The tax registration numbers stay those of the active tax codes where 0013 already keeps them; the company
  columns are the legal identity.
- `branches`: id, company_id, code (unique per company, ignoring case), name, address fields as `company_profile`,
  doc_prefix (optional, `[A-Z0-9]{0,6}`, CHECK), timezone (null = the company's), is_main, active, created_at. One
  `is_main` per company (partial unique index). `UNIQUE (company_id, id)`: every `branch_id` of 0045 is a
  **composite FK** `(company_id, branch_id) REFERENCES branches (company_id, id)`, so the database refuses a document
  of company A on a branch of company B; and each of those tables gets an index leading with `branch_id` (the FK
  check of a branch delete and the branch filter).
- **Sub-users** (client answer 1): `users` (+) account_id, all_companies (boolean), default_branch_id,
  email_verified_at, platform_role (`''` or `operator`), marketing_consent_at, deleted_at. `user_companies` (user_id, company_id) and `user_branches`
  (user_id, branch_id). Rules: a user with `all_companies` (the account administrators always) works in every company
  and branch of the account; a **sub-user** works only in the companies listed in `user_companies` (at least one,
  else 400 `required/companies`), and inside one of them only in the branches listed in `user_branches` for that
  company, **none listed = every branch of that company**. A sub-user never sees, in the switcher, in `me` or in any
  answer, a company or branch outside its list. Every user counts in `max_users`.
  `uq_users_username_lower` becomes `(account_id, lower(username))` WHERE `deleted_at IS NULL` (the purge clears the
  user name of every anonymized user: without the predicate the second one would collide); new
  `uq_users_email_verified` on `lower(email)` WHERE `email_verified_at IS NOT NULL AND deleted_at IS NULL` (global:
  the e-mail is the SaaS login; existing users have NULL). `UNIQUE (account_id, id)`; `default_branch_id` FK
  `ON DELETE SET NULL`.
  Storage of the sub-user lists (the API of §7 does not change): `user_companies` (account_id, user_id, company_id,
  **all_branches** boolean) PK `(user_id, company_id)`, FKs `(account_id, user_id) -> users (account_id, id)` and
  `(account_id, company_id) -> companies (account_id, id)` (the database refuses a company of another account), index
  `(company_id)`; `branchIds: []` is stored as `all_branches = true`, **not** as "no row". `user_branches` (user_id,
  company_id, branch_id) PK `(user_id, branch_id)`, FKs `(user_id, company_id) -> user_companies ON DELETE CASCADE`
  and `(company_id, branch_id) -> branches (company_id, id) ON DELETE CASCADE`, index `(branch_id)`. Why the flag:
  with "none listed = every branch", deleting the only branch listed for a sub-user would silently give it every
  branch; with the flag it is left with none in that company and fails closed (`no_branch` / `context_forbidden`).
- `roles`: new surrogate `id` primary key, account_id, unique `(account_id, code)` and `(account_id, id)`;
  `role_permissions.role_id` (PK `(role_id, permission)`, `ON DELETE CASCADE`) and `users.role_id` replace the code
  FKs; `users (account_id, role_id) -> roles (account_id, id)` (a user never gets a role of another account), index
  `(role_id)`. The API keeps sending the role **code**. `ADMIN` / `USER` are created in each account at sign-up.
  Role = what a user may do; `user_companies` / `user_branches` = where. `role_history` (+ account_id): index
  `ix_role_history_role` becomes `(account_id, role_code, at)`.
- `agent_keys` (+) account_id, company_id, branch_id, scope: `uq_agent_keys_name_lower` becomes `(account_id,
  lower(name))` (two accounts may both name a key "SkyAI"); FKs `(account_id, company_id) -> companies (account_id,
  id)` and `(company_id, branch_id) -> branches (company_id, id)`; `key_hash` stays globally unique (the lookup).
- `audit_log` (+) account_id, company_id (both nullable, no FK: rows outlive what they describe):
  `ix_audit_log_user_at (username, at)` becomes `(account_id, username, at)` (a user name is unique only per account)
  and new `ix_audit_log_account_at (account_id, at)` (the account's audit screen); `ix_audit_log_at` stays (throttle
  by ip, platform reads).

### 2. Per-request context and how it is enforced
- `powererp/core/tenant.py`: `Tenant(account_id, company_id, branch_id, branch_ids, timezone)` in a `ContextVar`
  (requests, `unit_of_work()`, threads). With `ERP_TENANCY=saas`, `tenant.current()` raises `NoTenant` when unset:
  **never a default company**. With `ERP_TENANCY=single` (the default, §6: one client per deployment) the same
  case, outside a request and outside `use()` (start-up seed, scripts, scheduler threads) and a request with no
  caller (`ERP_API_KEY`, the open paths; the `X-Company` / `X-Branch` headers are then ignored), falls back to the
  first company (active first, then by id) and its main branch: `tenant.single_default()`, cached per engine
  (`database.init()` opens a new engine, so two databases opened in one process never share it).
  `tenant.use(...)` (context manager) for jobs, sign-up, seed and tests.
- **Resolution details (T3, amended 2026-12-22):**
  1. Lazy and once per request: `tenant.resolve_request()` stores the tenant in `flask.g`; the first
     `tenant.current()` of a request resolves it when nobody did. **The guard (T5) must call
     `tenant.resolve_request()` once, right after authentication**, so a 403 comes from the guard and not from the
     middle of a service; the account routes that answer without a branch call it with `require_branch=False`
     (None instead of 403 `no_branch`).
  2. An inactive branch: asked in a header -> 403 `context_forbidden` (as any branch outside the allowed list);
     asked by `POST /api/auth/context` (`tenant.switch()`) -> 409 `inactive` / `branchId` (the user picked it in the
     switcher: a field error, not an access error). A header that is not a positive integer -> 403
     `context_forbidden`.
  3. `Tenant.branch_ids = None` means **every branch** of the company (the caller has `all_companies` or the
     company's `all_branches`): `tenant.branch_scope()` then adds no filter. A tuple lists the branches a sub-user
     may use (never empty: nothing active -> `no_branch`).
  4. Default branch when no header is sent: the user's `default_branch_id` while still allowed and active; an
     Agent Key's own branch, else its company's main branch; else, company by company in id order, the main branch
     if allowed and active, else the first allowed active branch; nothing -> 403 `no_branch`.
  5. `tenant.use()` wins over the request's tenant only inside the same request; a `use()` opened outside a request
     never leaks into a request run inside it (a test client call). `tenant.peek()` never raises (the business
     clock falls back to `ERP_TIMEZONE`).
  6. `tenant.forget()` drops the single-tenancy cache: **T4 must call it** after a change of a company's or
     branch's time zone, active flag or main branch (the Companies / Branches services).
- `store.company_id()` and its cache are removed; every caller uses `tenant.company_id()` (same no-argument call: a
  mechanical change in `store.py`, `stock.py`, `modules/*/repository.py`). Helpers `tenant.scope(table)` ->
  `[table.c.company_id == cid]` and `tenant.branch_scope(table)` -> `table.c.branch_id.in_(branch_ids)`. `Store` adds
  both on every read, update and delete and sets them on insert.
- Resolution, in `guard()` after authentication (one place):
  1. **Agent Key** (0034): the key's `account_id`, `company_id`, `branch_id` (new columns); it may switch to any
     company / branch of its account with the headers.
  2. **`ERP_API_KEY`**: single-tenant mode only (§6): the first company and its main branch. In SaaS mode it is
     refused (401) and a start-up warning is logged when set. SkyAI in SaaS uses an Agent Key with
     `scope = 'services'` (new column, default `'admin'`): the rules of 0005 for that key (no ADMIN_ENDPOINTS).
  3. **Session**: `users.account_id`; company / branch from the headers `X-Company` / `X-Branch` (ids) sent by
     `api()` from the tab's `sessionStorage`, so two tabs can work in two branches; without them
     `users.default_branch_id` if still allowed, else the first allowed active branch.
  **Every** header value is checked against the user's allowed companies / branches (§1): outside them 403
  `context_forbidden`, for a session and a key alike. A user left with no allowed active branch: 403 `no_branch`
  (the login works, only the account routes answer).
  Also checked there: account `suspended` / `closing` -> writes 403 `account_suspended` (reads and the account
  routes still answer, §5); `closed` -> login refused (401 `bad_login`, as 0014).
- **Enforcement, three layers:**
  1. The helpers above (the only way repositories get the ids); a unit test fails on a `"MAIN"` literal or a
     `company_id(` call with an argument under `powererp/`.
  2. **Statement auditor in the tests**: a SQLAlchemy `before_execute` listener (tests only) fails a test when a
     SELECT / UPDATE / DELETE touches a `company_id` table without `company_id` in its WHERE / JOIN (allowlist for
     platform jobs). Plus the two-tenant sweep of §8.
  3. **PostgreSQL Row-Level Security: yes**, on every **business-data** table with a NOT NULL `company_id`: every
     TableSpec table, `company_profile`, `company_mail_settings`, the purchasing and sales documents,
     `stock_balances`, `purchase_price_variances`, `doc_sequences` and the later CRM / quotes tables. Policy
     `FOR ALL USING (...) WITH CHECK (...)` on `company_id = NULLIF(current_setting('app.company_id', true),
     '')::bigint`. `SELECT set_config('app.company_id', :cid, true)` runs **at the start of every transaction**
     while a tenant is set (a SQLAlchemy `begin` listener on the app engine, and at once in `tenant.use()` when a
     transaction is already open, e.g. sign-up verify after the company insert), not once per request: the audit
     events and settings written with `own_transaction=True` open a second transaction, which would otherwise run
     with no company. Transaction-local, so safe with the pool and a transaction pooler. Unset = no rows: a
     forgotten context fails closed. The app connects as `powererp_app` (not the owner, no BYPASSRLS; DML grants on
     the tables, USAGE on the sequences, `ALTER DEFAULT PRIVILEGES` for the tables of later migrations; **no**
     UPDATE / DELETE on `audit_log` and `policy_acceptances`: evidence, only the owner's purge touches them);
     migrations (the start-up `upgrade()` included), start-up loads, backups, the purge and platform jobs use
     `ERP_OWNER_DATABASE_URL`.
     **Not under RLS**, covered by layers 1 and 2 with an `account_id` filter: child tables (an EXISTS policy per row
     costs too much); account tables (the login reads the user before any tenant); and the tables that carry a
     `company_id` but are read **across the companies of an account or before the tenant is known**: `branches`
     and `user_companies` / `user_branches` (the context resolution and the switcher of `me`), `agent_keys` (found
     by hash before the tenant), `audit_log` and `mail_log` (written with a null company: refused logins, account
     mails), `account_exports` (listed for the whole account). Routes on another company of the account
     (`/api/companies/<id>`, `/<id>/mail`) run their reads and writes inside `tenant.use(<id>)` after checking the
     id belongs to the account.
     **Index cost (measured, PostgreSQL 16, T1):** under RLS a user condition that is not leakproof is evaluated only
     after the policy, so it cannot be an index condition. `lower()` is not leakproof (nor `LIKE`, `ILIKE`,
     `numeric_eq`), and every business key is `(company_id, lower(code))`: as `powererp_app` a key lookup
     `company_id = 5 AND lower(code) = 'p5'` became `Index Cond: company_id = 5` + `Filter: lower(code)` over the
     whole company (10,000 rows removed for one lookup; on 200,000 rows 0.1 ms -> 17 ms), while `=` on a plain text,
     bigint, int, date or timestamptz column stays an index condition. So 0048 adds, on each RLS table, a generated
     column `<col>_ci text GENERATED ALWAYS AS (lower(<col>)) STORED` for each lowered key / lookup column (the
     `uq_<table>_key` columns, `stock_balances`, `ix_stock_movements_product` / `_lot`,
     `ix_ap_invoices_supplier_number`, `ix_ppv_supplier`), moves those indexes onto them, and `Store` / `stock.py`
     filter and join with `<col>_ci = lower(:value)`. `ORDER BY lower(code)` still uses the index (ordering is not
     a filter). Marking `lower()` LEAKPROOF is rejected: superuser only (not available on a managed PostgreSQL) and
     a change to the catalog. A test runs `EXPLAIN` as `powererp_app` on a key lookup and fails unless both columns
     are in the `Index Cond`.
     Why yes: a missed filter in a shared database is a Law 25 incident. Single-tenant deployments that connect as
     the owner bypass it (no change for them).
- **Background jobs**: the backup scheduler is platform-wide (whole database, owner role). The subscription-expiry
  and purge jobs (§5) are platform jobs. A job on business data loops `for c in companies: with tenant.use(c): ...`.
- **Business time zone** (supersedes 0019 in part): `values.today()` / `now()` read `tenant.timezone` (branch, else
  company, else `ERP_TIMEZONE`; Canada spans six zones); outside a tenant, `ERP_TIMEZONE`.

### 3. Users, roles, settings, logs, keys, numbers, profile, e-mail, language
- **One user = one account**. The account administrator creates sub-users (§1); there is no login across accounts.
  Login: the verified e-mail or, in single-tenant mode, the user name. New users are **invited** (`user_tokens`
  purpose `invite`): they set their own password, which verifies the e-mail. Password reset by e-mail (`reset`).
  Tokens: 32 random bytes, SHA-256 kept, single use, 24 h (invite 7 days).
- **Platform operator**: `users.platform_role = 'operator'`, users of the platform's own account. Only they reach
  `PLATFORM_ENDPOINTS` (`/api/platform/*`): session only (keys: 403), never set by an account admin nor a key, set by
  the CLI `flask platform-operator <email>`. **No impersonation**: the operator never reads a client's business data.
- **Account administrator** = role `ADMIN` of the account (always `all_companies`): users and their companies /
  branches, roles, companies, branches, keys, mail settings of **its** account; the last-admin rule of 0034 counts
  per account.
- Per account: users, roles, `role_history`, `agent_keys` (+ activity through the key), `audit_log` rows
  (`account_id`, `company_id`), exports, policy acceptances, mail log.
- **Platform settings** (global `settings` table, edited by the operator in Platform > Settings, `GET|PUT
  /api/platform/settings`; env only for secrets): `readonly_days` (default **365**), `purge_days` (default **365**),
  `billing_grace_days` (7), `policy_notice_days` (30, §4b), `turnstile_site_key` (empty = no captcha; the secret is
  `ERP_TURNSTILE_SECRET`), the platform mail sender and `mail_daily_cap` (2,000) below. Also kept there, not on the
  screen: session secret, backups, demo dataset.
- **Document numbers** (Canada / Quebec practice: one sequential, unique series per legal entity; no legal series
  per establishment): `doc_sequences` keeps its key `(company_id, doc_type)`. A branch may have a `doc_prefix`, put in
  front of the company's number (`MTL-` + `PO000123`); the sequence stays the company's, so numbers stay unique and
  without gaps per company, and the uniqueness indexes stay `(company_id, number)`.
- `company_profile`: one row per company (key = company code; `CODE = "MAIN"` goes away). A branch's address prints
  on its documents; the legal identity (name, BN, GST / QST, NEQ) is the company's.
- **E-mail** (client answer 14): `powererp/core/mail.py` with two senders. There is no PowerERP domain yet, so
  nothing is fixed in code or env.
  - **Platform sender** (default for every company that does not set its own): configured by the operator in
    Platform > Settings: provider `ses` (region, default `ca-central-1`; access key id; secret access key) or `smtp`
    (host, port, security, user name, password), from address, from name. Secrets encrypted with `ERP_SECRETS_KEY`
    (Fernet) in `settings`, never returned (`hasSecret`), never logged. It always sends the account mails
    (sign-up, invitation, reset, plan, policy, read-only and purge notices). For business mails of a company
    without its own server it sends "Company name via PowerERP" with `Reply-To` = the company's address.
  - **Daily cap**: business mails of one company through the platform sender are capped at `mail_daily_cap` (2,000)
    a day (UTC day, counted in `mail_log`); above it 429 `mail_cap_reached` (detail = the cap). Account mails do
    not count. A company with its own server has no cap from us.
  - `mail_log` (id, account_id, company_id, at, kind, sender `platform` / `company`, recipients count, status
    `sent` / `failed`, error code): no address, no body (Law 25); kept 90 days. Indexes: `(company_id, at) WHERE
    sender = 'platform'` (the cap count) and `(at)` (the 90-day purge).
  - **Nothing configured**: a mail asked by a user (test, invoice) answers 503 `mail_not_configured`; the sign-up and
    the password reset answer 503 `mail_not_configured` before writing anything; a notice sent by a job logs the
    code and goes on. Nothing else breaks. Tests and development use the provider `file` (`ERP_MAIL_FILE_DIR`,
    one `.eml` per mail; refused when `ERP_TENANCY=saas`).
  - **Company server**: `company_mail_settings` (company_id PK, use_own, smtp_host, smtp_port, smtp_security
    `starttls` / `ssl`, smtp_username, smtp_password_enc, from_address, from_name, imap_host, imap_port,
    imap_security, imap_username, imap_password_enc, updated_at, updated_by). Passwords encrypted at rest (Fernet,
    key `ERP_SECRETS_KEY`, not in the database), never returned (`hasSmtpPassword`), never logged. IMAP is stored for
    later use (CRM mail capture); nothing reads a mailbox in this delivery.
  Sent after the commit; a failure is logged, the user can send again.
- **French** (Charter of the French language, Bill 96): every screen, the sign-up and verification pages, every
  e-mail, the terms of service and the privacy policy (§4b) exist in French, and French is the default language of an
  account and of the public pages (`accounts.lang = 'fr'`); English is a choice. Texts through `t()` as today;
  e-mail templates per language in `powererp/templates/mail/{fr,en}/`.

### 4. Sign-up and onboarding
- `POST /api/signup` (open path) writes a `signup_requests` row (email, payload, password hash, token hash, ip,
  user agent, the policy versions and locale accepted, marketing consent, expires 24 h) and e-mails a link;
  **nothing else is created before the e-mail is verified** (no junk accounts). Accepting the current terms of
  service and privacy policy is **mandatory** (§4b); while either has no published version the sign-up answers 503
  `policies_not_published`.
  Same answer 202 whether the e-mail is known or not (a known e-mail receives "you already have an account").
- `POST /api/signup/verify` creates, in one transaction: account, company, main branch (code `MAIN`), roles `ADMIN` /
  `USER`, the admin user (verified, `all_companies`), `company_profile`, and the Canadian starter data (units of
  measure, categories, tax codes GST / HST / QST), the two `policy_acceptances` rows (source `signup`, the ip, user
  agent and time of the request) and `users.marketing_consent_at` when the box was checked; then logs in.
  **No subscription and no trial**: the user lands on
  My plan, picks plans and a price (`requested` events, e-mail to the operator); the operator activates (Stripe
  Checkout later replaces this step).
- Abuse: per address, the throttle of 0014 (`ERP_SIGNUP_IP_ATTEMPTS`, default 5 per `ERP_LOGIN_IP_MINUTES`, events
  `signup_requested` in `audit_log`) -> 429 `too_many_attempts`; per e-mail 3 links per hour; password policy of 0014;
  `ERP_SIGNUP=0` closes it (403 `signup_closed`). Requests older than 7 days are purged at start.
  Indexes (T1): `signup_requests` unique `token_hash`, `(lower(email), created_at)` (3 links per hour), `(expires_at)`;
  `user_tokens` (id, user_id FK, purpose CHECK `invite` / `reset`, token_hash unique, expires_at, used_at,
  created_at) index `(user_id, purpose)`.
- **Captcha**: Cloudflare Turnstile on the sign-up, its resend and the password-reset request. The page shows the
  widget when `turnstile_site_key` is set (given by `GET /api/public/config`); the server checks the token with
  `ERP_TURNSTILE_SECRET` (Cloudflare `siteverify`, 5 s timeout) -> 400 `captcha_failed`. **Skipped when either is
  not configured** (development, tests). If Cloudflare does not answer: 503 `captcha_unavailable` (fail closed).

### 4b. Terms of service and privacy policy (as AgriBridge decision 0007)
- `policy_versions`: id, policy (`terms`, `privacy`), version (integer, per policy), locale (`fr`, `en`), content
  (HTML), status (`draft`, `published`), effective_at, created_by, created_at, published_by, published_at. Unique
  `(policy, version, locale)`; partial unique `(policy, locale) WHERE status = 'draft'` (the "one draft per policy"
  of §7, held by the database). A version is the pair FR + EN; **both are required to publish**, FR first (Bill 96:
  the editor opens on FR, the public pages and the fallback are FR). A draft may be edited; **a published version is
  never edited** (409 `published`): a change is a new version.
- "Current" = the highest published version whose `effective_at` has passed. A new version of a policy already
  published takes effect `policy_notice_days` (30) days after publishing by default (written notice: Consumer
  Protection Act); an earlier date is 400 `notice_too_short` (detail = days). The first version may take effect at
  once. On publish of a later version, account administrators get a notice e-mail (FR / EN, platform sender).
- `policy_acceptances`: id, user_id (FK **ON DELETE RESTRICT**), account_id, policy, version, locale, accepted_at, ip,
  user_agent, source (`signup`, `app`, `invite`); FK `(policy, version, locale) -> policy_versions ON DELETE
  RESTRICT` (an accepted text can never be removed); index `(user_id, policy, version)` (the gate reads it on every
  request). The app never updates or deletes them (no grant, §2): legal evidence. So users
  are never hard-deleted: the purge (§5) anonymizes them (`deleted_at`, name and user name cleared) and keeps the
  e-mail on the row only to tie the evidence to a person; the global e-mail index adds `deleted_at IS NULL`, so the
  address can sign up again.
- **Gate**: in SaaS mode every user (administrators and sub-users) must have accepted the current version of `terms`
  and `privacy` (`legal.REQUIRED` in code). When one is newer, every route but `auth.*`, `/api/legal/*` and `me`
  answers 403 `{"error": "policy_acceptance_required", "detail": [{"policy": "terms", "version": 3}]}`; the screen
  shows a blocking page (texts + Accept). Agent Keys have no person: not gated. An invited user accepts on the
  invite page (source `invite`).
- **Sanitized** with an allowlist on publish and again when served, one function `powererp/core/legal_html.py`
  (`nh3`: p, h1-h4, ul, ol, li, strong, em, a[href http/https/mailto], table, tr, td, th, br, hr; never raises:
  on error it serves escaped text). `[EFFECTIVE DATE]` is replaced at preview and publish by the effective date in
  the text's language. Any other bracketed text (`[LEGAL NAME]`, `[ADDRESS]`, `[PRIVACY OFFICER]`) is a placeholder:
  publish answers 409 `placeholders_left` (detail = the list) unless `confirmPlaceholders: true`.
- **Operator screen** Platform > Legal policies: per policy the current, the scheduled and the draft versions and the
  history; the form has FR | EN tabs, a tall editor, a preview through the server sanitizer in a sandboxed iframe,
  the placeholder warning and a panel that fills one placeholder in FR and EN at once.
- **Draft texts**: `powererp/seed/legal/terms.fr.html`, `terms.en.html`, `privacy.fr.html`, `privacy.en.html`,
  written in T7 for a Quebec SaaS ERP with bracket placeholders, and loaded at start as **version 1, status
  `draft`** of each policy when the policy has no version (never over an existing row). Terms: parties
  ([LEGAL NAME], NEQ), service, account and sub-users, plans, prices and periods, taxes (GST / QST), payment,
  suspension and read-only access, end, export and purge delays, client data ownership, availability, liability,
  changes with 30 days' notice, governing law (Quebec, district [DISTRICT]), language clause (French version
  prevails). Privacy (Law 25): person in charge of personal information ([PRIVACY OFFICER], contact), data collected,
  purposes, hosting in Canada ([REGION]), sub-processors (hosting, e-mail, Cloudflare, later Stripe), retention
  (365 + 365 days, billing records 6 years), rights (access, correction, portability, withdrawal of consent,
  de-indexing), incidents, cookies (session only), CASL. The lawyer reviews them; nothing is published by the code.
- **CASL**: marketing consent is a separate, **unchecked** box at sign-up and in the user's profile
  (`users.marketing_consent_at`, null = no consent); never a condition of the sign-up.
- **Demo data**: reset / clear (`system` lifecycle) act on the current company only (through `Store`) and, in SaaS
  mode, only on accounts with `is_demo`. The demo server is a SaaS install with one demo account.

### 5. Plans, modules, prices, limits, read-only and purge
- **Module catalog** in code (`powererp/core/modules.py`), the list the operator picks from. **No module is free**
  and nothing is "base": `master` (suppliers, customers, items, warehouses and locations, categories, units, taxes,
  GL accounts, cost centres, projects, companies, branches, company profile, mail settings, system settings), `gl`,
  `ap`, `pur`, `ar`, `sales` (invoices, credit notes, price lists), `quotes` (quotes and sales orders), `inv`,
  `prod`, `qa`, `hr`, `fa`, `proj`, `crm`, `rep`. `Screen` gets `plan: str` (its module key; default = `module`,
  set explicitly where the menu group differs, e.g. `gl.accounts`, `ap.suppliers` -> `master`). `MODULE_REQUIRES`
  (every module -> `master`; `ap -> pur`, `pur -> inv`, `sales -> inv`, `prod -> inv`, `qa -> inv`; the developer
  checks it against the posting code) is checked on the **combined** modules of an account at activation.
- **Account area** (open without a plan, the rest is not): login / logout / me / password / language, My plan and its
  requests, the account data export, and for the account administrator users (and their companies / branches),
  roles, Agent Keys, audit log, personal data (Law 25). `ACCOUNT_ENDPOINTS` in `permissions.py`.
- **Tables** (migration 0046):
  - `plans`: id, code (unique, `[A-Z0-9_-]{1,30}`), name_en, name_fr, desc_en, desc_fr, public (shown in My plan),
    active, sort, stripe_product_id, created_at, updated_at.
  - `plan_modules` (plan_id, module) PK both; `plan_limits` (plan_id, key, value INTEGER, `-1` = unlimited).
    Checked against the catalogs in the service (no DB CHECK: the catalogs grow).
  - `plan_prices` (client answer 6): id, plan_id, interval_unit (`day`, `week`, `month`, `year`), interval_count
    (1..365), amount NUMERIC(12,2) >= 0, currency (`CAD`), label_en, label_fr ("Yearly, 2 months free"), active, sort,
    stripe_price_id. A plan needs one active price to be offered. Same shape as a Stripe recurring Price
    (`recurring.interval`, `interval_count`, `unit_amount`): each row maps to one Stripe Price; a Stripe Price
    cannot change its amount, so a price that changed is a **new row** (the old one `active = false`), which is
    also what keeps old subscriptions at their price.
  - `account_subscriptions`: id, account_id, plan_id, plan_price_id, **snapshot**: plan_code, plan_name_en/fr,
    modules (JSONB array), limits (JSONB object), interval_unit, interval_count, amount, currency; status
    (`active`, `past_due`, `suspended`, `cancelled`, `expired`), source (`manual` / `stripe`),
    current_period_start, current_period_end (null = open-ended), cancel_at_period_end, ended_at (when it stopped
    giving write access), stripe_subscription_id, stripe_subscription_item_id (one Stripe subscription can carry
    several plans as items), notes, created_by, created_at, updated_at. Partial unique `(account_id, plan_id)` WHERE
    status IN (`active`, `past_due`, `suspended`). **No trial** anywhere: the app never creates a trial; Stripe
    statuses map as `active`, `past_due`, `unpaid` -> `past_due`, `canceled` -> `cancelled`,
    `incomplete_expired` -> `expired`; `suspended` is the operator's stop.
  - `subscription_events`: id, subscription_id (null for a request), account_id, at, event (`requested`,
    `activated`, `renewed`, `suspended`, `resumed`, `cancelled`, `expired`, `stripe`), from_status, to_status, by
    (user name, `stripe`, `system`), details JSONB, stripe_event_id (unique, null: webhook idempotency later).
  - Keys and indexes (T1): DB CHECKs on the fixed lists (statuses, `source`, `interval_unit`, `interval_count
    BETWEEN 1 AND 365`, `amount >= 0`, `currency = 'CAD'` for now, plan `code`, `plan_limits.value >= -1`); FKs
    `account_subscriptions.plan_id` / `plan_price_id` and `subscription_events.subscription_id` `ON DELETE RESTRICT`
    (409 `in_use`); `ix_account_subscriptions_account (account_id)` (the entitlement query reads every status, the
    partial unique covers only three); `ix_account_subscriptions_period (current_period_end) WHERE status IN
    ('active', 'past_due')` (the expiry job); `ix_subscription_events_account_at (account_id, at)` and
    `(subscription_id, at)`; every `stripe_*_id` unique WHERE NOT NULL. `plan_prices (plan_id)` index.
  A later edit of a plan or of its prices never changes existing subscriptions (the snapshot is what was bought).
- **Entitlement** of an account, computed once per request (one indexed query, `flask.g`):
  - **write** modules: those of subscriptions `active`, or `past_due` within `billing_grace_days` (platform setting,
    default 7) after `current_period_end`, and not past `current_period_end` otherwise. A daily job turns ended ones
    into `expired` (event) and sets `ended_at`.
  - **read-only** modules (client answer 7, Law 25: the client keeps access to its own data): modules of
    subscriptions `suspended`, `cancelled` or `expired` (also when the whole account is `suspended`), not in the
    write set, until `ended_at + readonly_days` (platform setting, **default 365**). After that the module
    is locked (403 `module_locked`); its data stays and stays in the account export.
- **Gate in `guard()`**, after the permission check: the action an endpoint needs (`permissions.required()`) is
  `view` -> open when the module is in the write or read-only set; any other action (create, edit, delete, post,
  credit, approve...) -> only in the write set, else 403 `{"error": "module_read_only", "field": "<module>"}`; not in
  either set -> 403 `{"error": "module_locked", "field": "<module>"}`. A "view" endpoint sent as POST (calc / check)
  stays a view. Applies to sessions and keys alike; `/cgi-bin/` services are classified `ap` (SkyAI invoices;
  `apCreatePO.p` is a write). Single-tenant mode: every module in write, no limit.
- **Limits**: catalog `LIMITS = {max_branches: 1, max_companies: 1, max_users: -1, max_agent_keys: 2,
  max_storage_mb: -1}` (the default when no write subscription sets the key; storage unlimited for now, client answer
  13, the key exists so it can be capped later without a migration). Combined **by sum** across write subscriptions
  (any `-1` = unlimited): a "+5 branches" add-on plan with no module then works; with max it would be useless.
  Enforced in the service that creates or **reactivates** a row, after `SELECT ... FROM accounts WHERE id = :a FOR
  UPDATE` (two creations at once cannot both pass), counting active branches, companies, users, active keys. Over
  the limit: 409 `limit_reached`, `field` = the key, `detail = {"limit": 3, "used": 3}`. After a downgrade over a
  limit: existing branches, users, companies stay active and usable; only creating and reactivating are refused.
- **Account with no write subscription for `purge_days`** (platform setting, **default 365** after the last
  `ended_at`): notice e-mails 60, 30 and 7 days before (French first), the account export stays available; then the
  purge job (owner role) sets `closing`, deletes the account's business rows by `company_id` (FK order), its keys,
  tokens, mail settings and audit rows, anonymizes its users (§4b) and sets `closed`. Kept after the purge: the
  `accounts` row with its name, the subscriptions and their events (billing records: Quebec tax law keeps them 6
  years), the policy acceptances (legal evidence), no other personal data. An account the client asks to close follows the same path at once after a
  confirmation (Law 25 right to deletion).
- **Data export** (Law 25 portability, open even with no plan): `account_exports` (id, account_id, company_id,
  requested_by, status `queued` / `ready` / `failed`, file path, size, created_at, expires_at 7 days; partial unique
  `(account_id) WHERE status = 'queued'`: "one running export per account" held by the database, two clicks cannot
  both pass; index `(account_id, created_at)`). One `.xlsx`
  per table of the company (cells through `core.spreadsheet`, 0014) plus a JSON of the same, zipped; built by a
  worker thread under `tenant.use()`; audited (`account_exported`, kind `security`).
- **Menu**: `/api/auth/me` gives `modules` (write), `readOnly` and `locked` (module -> public plans that unlock it).
  `routes.js`: `usable()` = in write or read-only and permitted; `canOn(R, action)` is false for every action but
  `view` on a read-only module (forms open read-only, no New / Save / Delete); a read-only item shows a badge "Read
  only: plan ended"; a locked item shows the lock with "Available in plan X" and opens `#/account/plan?module=crm`
  (distinct from today's placeholders, plain strings). `router.js` sends a locked route there too. With no plan at
  all the menu shows only the account area.
- **Screens**: account: Administration > Companies (`admin.companies`, replaces the placeholder), Branches
  (`admin.branches`), Mail (`admin.mail`), My plan (`account.plan`: subscriptions, limits used, read-only and purge
  dates, request a plan and a price, export). Operator: Platform > Plans (with their prices), Accounts (list,
  detail, activate / suspend / resume / cancel / renew, suspend account), Legal policies (§4b), Settings (read-only
  and purge days, grace days, policy notice days, Turnstile site key, platform mail sender with a "send a test"
  button, daily mail cap).

### 6. Existing data and single-client deployments
- `ERP_TENANCY = single | saas`, default **`single`**: existing docker deployments upgrade with no visible change
  (sign-up and platform screens off, every module in write, no limits, no purge, `ERP_API_KEY` works, login by user
  name; companies, branches and sub-users may still be added). `saas`: the online server.
- Migrations backfill: account 1 = the `MAIN` company's name; `MAIN` gets `account_id = 1`; one branch `MAIN`
  (`is_main`) per existing company; `branch_id` of every document, warehouse, count, order and movement = that
  branch; users (`all_companies = true`), roles, keys, audit rows = account 1; roles get ids and the FKs move
  (`downgrade()` restores the code FKs while there is one account). No plan is seeded: the operator creates them.

### 7. API contract (errors in the format of 0033: `{"error", "field"?, "detail"?}`)
Common: 401 `unauthorized`, 403 `csrf` / `forbidden` / `module_locked` / `module_read_only` / `account_suspended` /
`context_forbidden` / `no_branch` / `policy_acceptance_required`, 404 `not_found`, 409 `conflict`, 429
`mail_cap_reached`, 503 `mail_not_configured` (any route that sends a business mail). Money as strings (`"49.00"`), instants ISO 8601
UTC.

**Sign-up (open)**
- `GET /api/public/config` -> `{"signup": true, "turnstileSiteKey": "0x4AAA...", "langs": ["fr", "en"]}`
  (`turnstileSiteKey: ""` = no captcha).
- `GET /api/legal/<policy>?locale=fr&version=` -> `{"policy": "terms", "version": 2, "locale": "fr",
  "effectiveAt": "2027-02-01T05:00:00Z", "content": "<h1>Conditions d'utilisation</h1>..."}` (the current one when no
  `version`; content sanitized; locale falls back to `fr`). 404 `not_found` (nothing published).
- `POST /api/signup` `{companyName, province, name, email, password, lang, accepted: [{"policy": "terms",
  "version": 2}, {"policy": "privacy", "version": 1}], locale, marketingConsent, captcha?}`
  -> **202** `{"status": "verification_sent"}`. 400 `required/<field>`, `invalid_value/email`,
  `invalid_choice/province`, `password_short` (detail 10), `password_weak`, `policy_acceptance_required/accepted`
  (detail = the missing or outdated `[{policy, version}]`), `captcha_failed`; 403 `signup_closed`; 429
  `too_many_attempts`; 503 `policies_not_published`, `mail_not_configured`, `captcha_unavailable`.
- `POST /api/signup/resend` `{email, captcha?}` -> 202 same body (400 `captcha_failed`, 429, 503).
- `POST /api/signup/verify` `{token}` -> **201**, logged in:
  `{"account": {"id": 12, "name": "Érablière Nord"}, "company": {"id": 31, "code": "MAIN", "name": "Érablière Nord inc."}, "branch": {"id": 44, "code": "MAIN", "name": "Siège social"}, "user": {"username": "marie", "email": "marie@example.com"}}`.
  400 `invalid_token` (unknown, used or expired: one answer); 409 `duplicate/email`.
- `POST /api/auth/password-reset` `{email, captcha?}` -> 202 (400 `captcha_failed`, 503 `mail_not_configured`);
  `POST /api/auth/password-reset/confirm` `{token, password}` -> 204; `POST /api/auth/invite/accept` `{token,
  password, accepted, locale, marketingConsent}` -> 204 and logged in. 400 `invalid_token`, `password_short`,
  `password_weak`, `policy_acceptance_required/accepted`. `POST /api/auth/login`: `username` also accepts the
  verified e-mail.

**Legal (logged-in user)**
- `GET /api/legal/pending` -> `[{"policy": "terms", "version": 3, "effectiveAt": "2027-03-01T05:00:00Z"}]` (`[]` =
  nothing to accept). `POST /api/legal/accept` `{policy, version, locale}` -> 204 (row with source `app`); 409
  `not_current` (detail = the current version); 400 `invalid_choice/policy|locale`.
- `PUT /api/auth/marketing-consent` `{consent: true|false}` -> 204.

**Me and context**
- `GET /api/auth/me` adds:
```json
{"account": {"id": 12, "name": "Érablière Nord", "status": "active"},
 "company": {"id": 31, "code": "MAIN", "name": "Érablière Nord inc."},
 "branch": {"id": 44, "code": "MTL", "name": "Montréal"},
 "companies": [{"id": 31, "code": "MAIN", "name": "Érablière Nord inc.",
                "branches": [{"id": 44, "code": "MTL", "name": "Montréal"}, {"id": 45, "code": "QC", "name": "Québec"}]}],
 "modules": ["master", "inv", "pur", "ap", "crm"],
 "readOnly": {"prod": {"until": "2027-12-01"}},
 "locked": {"quotes": [{"code": "VENTES", "name": "Ventes"}]},
 "limits": {"max_branches": {"limit": 3, "used": 2}, "max_companies": {"limit": 1, "used": 1},
            "max_users": {"limit": null, "used": 4}, "max_agent_keys": {"limit": 2, "used": 0},
            "max_storage_mb": {"limit": null, "used": 120}},
 "allCompanies": true, "platform": false, "tenancy": "saas"}
```
  (`limit: null` = unlimited; `companies` lists only what the user may use.)
- `POST /api/auth/context` `{companyId, branchId, remember: true}` -> the `me` body; `remember` saves
  `default_branch_id`. 403 `context_forbidden`; 409 `inactive/branchId`. Every other call carries `X-Company` /
  `X-Branch`, checked the same way.

**Users (account administrator; sub-users)** - the existing `/api/users` routes gain:
`{"allCompanies": false, "companies": [{"companyId": 31, "branchIds": [45]}, {"companyId": 32, "branchIds": []}]}`
(`branchIds: []` = every branch of that company). In SaaS, `POST /api/users` sends an invitation (no `password`
field: 400 `invalid_value/password`). 400 `required/companies` (sub-user with none), `unknown_ref/companies` (a company
or branch of another account, or a branch of another company); 409 `limit_reached/max_users`.
`POST /api/users/<id>/invite` -> 202 `{"status": "invitation_sent"}`: the invitation sent again to an active user
whose e-mail is not verified (the open invite links are spent, a new 7-day link is mailed after the commit). 400
`required/email`; 404 `not_found` (another account's user); 409 `inactive`, `already_verified/email`, `password_set`
(single mode: the user already has a password); 503 `mail_not_configured`.

**Companies, branches, mail** (module `master`)
- `GET /api/companies` / `GET|PUT /api/companies/<id>` / `POST /api/companies`
  `{code, name, legalName, bn, gstNumber, qstNumber, neq, province, currency, timezone, active}`. 409
  `limit_reached/max_companies`, `duplicate/code`; 400 `invalid_value/bn|gstNumber|qstNumber|neq`,
  `invalid_choice/timezone`.
- `GET /api/branches?companyId=&active=&q=&page=&size=` -> `{total, page, size, items: [branch]}`.
- `POST /api/branches` -> **201**:
```json
{"id": 45, "companyId": 31, "code": "QC", "name": "Québec", "address1": "12 rue Saint-Jean", "city": "Québec",
 "province": "QC", "postalCode": "G1R 1N8", "docPrefix": "QC", "timezone": null, "isMain": false, "active": true}
```
  400 `required/code`, `invalid_value/code`, `invalid_value/docPrefix`; 409 `duplicate/code`,
  **409 `{"error": "limit_reached", "field": "max_branches", "detail": {"limit": 1, "used": 1}}`**.
- `PUT /api/branches/<id>` -> item; reactivating over the limit 409 `limit_reached/max_branches`; deactivating
  `isMain` 409 `main_branch`. `DELETE /api/branches/<id>` -> 204; 409 `in_use` (documents, warehouses: `references`).
- `GET|PUT /api/companies/<id>/mail` `{useOwn, smtpHost, smtpPort, smtpSecurity, smtpUsername, smtpPassword?,
  fromAddress, fromName, imapHost, imapPort, imapSecurity, imapUsername, imapPassword?}` -> same without passwords,
  plus `hasSmtpPassword`, `hasImapPassword` (a password not sent is kept; `""` clears it). 400 `required/smtpHost`
  (when `useOwn`), `invalid_value/smtpPort`, `invalid_choice/smtpSecurity`, `invalid_value/fromAddress`.
  `POST /api/companies/<id>/mail/test` `{to}` -> 200 `{"ok": true}` or 400 `mail_failed` (detail: the server's
  answer, no password).

**My plan and export** (account area; reads to every user, writes to the account administrator)
- `GET /api/account/plan` ->
```json
{"subscriptions": [{"id": 5, "planCode": "CRM", "planName": "GRC", "status": "active", "interval": {"unit": "year",
   "count": 1}, "amount": "490.00", "currency": "CAD", "modules": ["master", "crm"], "limits": {"max_users": 5},
   "source": "manual", "currentPeriodStart": "2026-12-01T05:00:00Z", "currentPeriodEnd": "2027-12-01T05:00:00Z",
   "cancelAtPeriodEnd": false, "readOnlyUntil": null}],
 "modules": ["master", "crm"], "readOnly": {}, "limits": {"max_branches": {"limit": 1, "used": 1}},
 "purgeAfter": null,
 "available": [{"code": "PROD", "name": "Production", "modules": ["master", "inv", "prod"],
   "prices": [{"id": 7, "label": "Mensuel", "interval": {"unit": "month", "count": 1}, "amount": "99.00", "currency": "CAD"},
              {"id": 8, "label": "Annuel, 2 mois gratuits", "interval": {"unit": "year", "count": 1}, "amount": "990.00", "currency": "CAD"}]}]}
```
- `POST /api/account/plan/request` `{planCode, priceId}` -> 202 (event `requested`, e-mail to the operator).
  404 `not_found`; 409 `already_subscribed`; 400 `unknown_ref/priceId` (not an active price of that plan).
- `POST /api/account/exports` `{companyId}` -> 202 `{"id": 3, "status": "queued"}`; `GET /api/account/exports` ->
  list; `GET /api/account/exports/<id>/file` -> the zip (404 until `ready`, 410 `expired`). 429
  `too_many_attempts` (one running export per account).
- `POST /api/account/close` `{confirm: "<account name>"}` -> 202 (purge scheduled, notice e-mail); 400
  `invalid_value/confirm`.

**Platform operator** (`PLATFORM_ENDPOINTS`, session of a `platform_role = 'operator'` user only)
- `GET /api/platform/modules` -> `[{"key": "crm", "nameEn": "CRM", "nameFr": "GRC", "requires": ["master"]}]`;
  `GET /api/platform/limits` -> `[{"key": "max_branches", "default": 1}]`.
- `GET /api/platform/plans`, `POST /api/platform/plans` -> 201, `GET|PUT /api/platform/plans/<id>`,
  `DELETE /api/platform/plans/<id>` -> 204 (409 `in_use` once subscribed: set `active: false`). Plan:
```json
{"id": 3, "code": "CRM", "nameEn": "CRM", "nameFr": "GRC", "descEn": "", "descFr": "", "public": true,
 "active": true, "sort": 20, "modules": ["master", "crm"], "limits": {"max_users": 5},
 "prices": [{"id": 7, "labelEn": "Monthly", "labelFr": "Mensuel", "interval": {"unit": "month", "count": 1},
             "amount": "49.00", "currency": "CAD", "active": true, "sort": 1, "stripePriceId": ""},
            {"id": 8, "labelEn": "Yearly, 2 months free", "labelFr": "Annuel, 2 mois gratuits",
             "interval": {"unit": "year", "count": 1}, "amount": "490.00", "currency": "CAD", "active": true,
             "sort": 2, "stripePriceId": ""}]}
```
  A price sent without `id` is new; a changed `amount` or `interval` of an existing price creates a new row and
  deactivates the old one; a price absent from the list is deactivated (never deleted). 400 `required/code`,
  `invalid_value/code`, `required/modules`, `unknown_module/modules` (detail = key), `unknown_limit/limits`,
  `invalid_value/limits`, `invalid_choice/interval.unit`, `invalid_value/interval.count`, `negative/amount`,
  `invalid_choice/currency`, `required/prices` (an active, public plan with no active price); 409 `duplicate/code`.
- `GET /api/platform/accounts?q=&status=&page=&size=` -> `{total, page, size, items: [{id, name, status, createdAt,
  modules, readOnly, branches: {limit, used}, users, subscriptions, purgeAfter}]}`; `GET /api/platform/accounts/<id>`
  -> the account, its companies (names only), subscriptions, events and pending requests.
- `POST /api/platform/accounts/<id>/subscriptions` `{planCode, priceId, periodStart?, periodEnd?, notes?}` -> **201**
  subscription `active` (snapshot taken now). 404; 409 `already_subscribed`, `inactive/planCode`,
  `module_requires` (detail `{"module": "ap", "requires": "pur"}`); 400 `unknown_ref/priceId`,
  `invalid_date/periodEnd`.
- `POST /api/platform/subscriptions/<id>/suspend|resume|renew|cancel` (`{reason?}`; renew `{periodEnd}`; cancel
  `{atPeriodEnd}`) -> subscription; 409 `invalid_status` (detail = current status).
- `POST /api/platform/accounts/<id>/suspend|resume` -> account; 409 `invalid_status`.
- `GET|PUT /api/platform/settings` ->
```json
{"readonlyDays": 365, "purgeDays": 365, "billingGraceDays": 7, "policyNoticeDays": 30,
 "turnstileSiteKey": "", "turnstileSecretSet": false, "mailDailyCap": 2000,
 "mail": {"provider": "ses", "region": "ca-central-1", "accessKeyId": "AKIA...", "hasSecret": true,
          "host": "", "port": null, "security": "", "username": "", "fromAddress": "", "fromName": "PowerERP"}}
```
  A secret (`mail.secretAccessKey`, `mail.password`) not sent is kept, `""` clears it; it is never returned.
  400 `invalid_value/<field>` (days 1..3650, cap >= 0), `invalid_choice/mail.provider` (`ses`, `smtp`),
  `required/mail.<field>`, `invalid_value/mail.fromAddress`. Changes are audit events (`platform_settings`, no
  secret in the details). `POST /api/platform/settings/mail-test` `{to}` -> 200 `{"ok": true}`; 400 `mail_failed`
  (detail: the server's answer); 503 `mail_not_configured`.
- `GET /api/platform/policies` -> `[{"policy": "terms", "current": {"version": 2, "effectiveAt": "..."},
  "scheduled": null, "draft": {"version": 3}, "history": [{"version": 1, "publishedAt": "...", "publishedBy": "..."}]}]`.
- `POST /api/platform/policies/<policy>/versions` `{contentFr, contentEn}` -> 201 `{policy, version, status:
  "draft", contentFr, contentEn}` (one draft per policy: 409 `draft_exists`); `GET|PUT
  /api/platform/policies/<policy>/versions/<version>` (PUT on a published one: 409 `published`); `DELETE` a draft ->
  204.
- `POST /api/platform/policies/<policy>/versions/<version>/preview` `{locale, effectiveAt?}` -> `{"html": "..."}`
  (sanitized, `[EFFECTIVE DATE]` replaced, `placeholders: ["[LEGAL NAME]"]`).
- `POST /api/platform/policies/<policy>/versions/<version>/publish` `{effectiveAt?, confirmPlaceholders?}` -> the
  version, `status: "published"`. 400 `required/contentFr|contentEn`, `notice_too_short` (detail = days),
  `invalid_date/effectiveAt`; 409 `published`, `placeholders_left` (detail = list).
- Later, Stripe: `POST /api/billing/webhook` (signature checked, idempotent on `stripe_event_id`), `POST
  /api/account/plan/checkout {priceId}` -> Checkout URL. No table change needed.

### 8. Risks and isolation tests
Risks: a query without the company filter (another client's data: Law 25 incident); a sub-user reaching a company
outside its list; the lines tables not under RLS; the role FK migration on client databases; the global e-mail
index; the gate missing an endpoint or calling a write "view"; a purge deleting the wrong account (owner role, no
RLS: it runs per `company_id`, logs counts, and is tested); SMTP passwords leaking; noisy neighbours (indexes lead
with `company_id`; per-account rate limits later).
Tests (`api-tester`):
1. `tests/test_tenancy.py`: two accounts A and B seeded with the same codes and B-only marker names. For **every**
   rule of `url_map` (GET with A's keys and with B's keys; writes with B's keys) as A: no B marker in any body, B's
   keys -> 404, B's rows unchanged. Same with an Agent Key of A. A test fails when a new route is not covered.
2. Sub-users: in account A with companies A1, A2, a sub-user of A1 / branch X: `me` lists only A1 / X; `X-Company`
   A2 or `X-Branch` Y -> 403 `context_forbidden`; the sweep of test 1 run as that user finds no A2 or Y data.
3. Statement auditor (§2) on in every API test.
4. RLS: as `powererp_app` with no `app.company_id`, every RLS table reads 0 rows; with A, only A's; a second
   transaction in the same request (`own_transaction=True`) still sees A; a catalog test fails when a table with a NOT
   NULL `company_id` has `relrowsecurity = false` and is not in the exclusion list of §2; the `EXPLAIN` key-lookup
   check of §2.
5. Entitlement units: sum, `-1`, defaults, grace of `past_due`, read-only window and its end, snapshot unchanged after
   a plan or price edit, new price row on an amount change.
6. Gate: every classified endpoint has a module; for each module, locked -> 403 `module_locked`; read-only -> every
   view endpoint 200 and every other action 403 `module_read_only` (session and key); no plan -> only the account
   area answers.
7. Limits: two concurrent branch creations at `limit - 1`: one 201, one 409; over the limit after a downgrade:
   create 409, edit OK; sub-users count in `max_users`.
8. Purge: only the target account's rows go, billing records and policy acceptances stay, users are anonymized;
   export contains only the company asked.
9. Legal: a published version cannot be edited; publish needs FR and EN; a later version before the notice is 400;
   a user with an outdated acceptance gets 403 `policy_acceptance_required` everywhere but the allowed routes, and
   gets through after accepting; acceptance rows cannot be deleted (FK restrict); the sanitizer strips `<script>`,
   `on*` attributes and `javascript:` links on publish and on serve; sign-up without the current versions is 400.
10. Mail and captcha: no sender -> 503 `mail_not_configured`, nothing written; the 2,001st platform mail of a
    company in a day -> 429, account mails still go; secrets never in any answer or log; Turnstile skipped without
    keys, 400 with a bad token (Cloudflare mocked).
11. Node: menu lock and read-only states, `canOn` false for writes on a read-only module, `X-Company` / `X-Branch` on
   every `api()` call.

### 9. Task breakdown
Migrations reserved: **0044** accounts / companies / branches / users and sub-user tables / roles / keys / audit /
mail settings, **0045** branch columns, **0046** plans, prices and subscriptions, **0047** sign-up requests, user
tokens, account exports, policy versions and acceptances, mail log, **0048** RLS policies, **0049** merge if needed. CRM (decision 0039) and quotes / sales
orders, built in parallel, depend on **0045** (`down_revision`) and use: `company_id` NOT NULL on every table;
`branch_id` NOT NULL on documents (quotes, orders), CRM opportunities / activities `branch_id` nullable, contacts /
stages company-wide; their screens `plan="crm"` / `plan="quotes"` (two separate module keys; the operator decides in
which plans they go); their numbers from `doc_sequences` per company with the branch prefix. Suggested numbers: CRM
from 0050, quotes / orders from 0053.

| # | Agent | Task | Files | Depends |
|---|---|---|---|---|
| T1 | database-optimizer | Review the tables and indexes of 0044-0047 and the RLS plan before code | this file (comments only) | - |
| T2 | powererp-developer | Models + migrations 0044, 0046, 0047 with backfill and downgrade | `powererp/models/core.py`, new `models/billing.py`, **`models/__init__.py` (owner)**, `migrations/versions/0044_*`, `0046_*`, `0047_*` | T1 |
| T3 | powererp-developer | Tenant context: `core/tenant.py`, remove `store.company_id()`, Store scoping, `values.today()` per tenant, `X-Company`/`X-Branch` resolution with the sub-user check, `ERP_TENANCY` | `powererp/core/tenant.py`, `store.py`, `stock.py`, `core/values.py`, `modules/*/repository.py`, `config.py` | T2 |
| T4 | powererp-developer | Branch columns 0045 + branch on documents, warehouses, movements, branch number prefix; Companies, Branches and Mail settings services + API + limits | `migrations/versions/0045_*`, `models/master.py`, `purchasing.py`, `sales.py`, `stock.py`, `production.py`, `modules/purchasing`, `sales`, `inventory`, `production`, new `modules/companies/` | T3 |
| T5 | powererp-developer | Users per account and sub-users (companies / branches), roles per account, login by e-mail, invites, password reset, Agent Keys per account + `scope`, operator CLI, `core/mail.py` (platform sender SES / SMTP from the platform settings, company SMTP, encryption, daily cap, `mail_log`, `file` provider for tests), FR / EN mail templates, marketing consent | **`modules/auth/__init__.py` (owner)**, `modules/admin`, `modules/agent_keys`, `core/security.py`, new `core/mail.py`, `templates/mail/`, `modules/privacy` | T3 |
| T6 | powererp-developer | Plans and prices, subscriptions, entitlements (write / read-only), limits, gate (`module_locked` / `module_read_only`), operator and My plan APIs, platform settings API (all keys of §3), expiry job | new `modules/billing/`, `core/modules.py`, `core/entitlements.py`, **`core/permissions.py` (owner: `plan=` of every screen and every new endpoint of T4-T7)** | T3 |
| T7 | powererp-developer | Sign-up, verify, resend, Canadian starter data, throttling, Turnstile (`core/captcha.py`); account export; account close and purge job with notices; demo / lifecycle scoped; backups platform-only | new `modules/signup/`, `modules/account/` (export, close, purge), `core/captcha.py`, `modules/system`, `seed/`, `modules/admin/backup.py`, `factory.py` | T5, T6 |
| T12 | powererp-developer | Legal policies §4b: service, sanitizer (`nh3`, added to the requirements), gate in `guard()` (one call, T5 adds it), public / user / operator routes, notice mail, the four draft texts FR / EN and their start-up load as version 1 draft | new `modules/legal/`, `core/legal_html.py`, `powererp/seed/legal/*.html`, `requirements*.txt` | T5 (mail, gate hook) |
| T8 | database-optimizer | RLS migration 0048, `powererp_app` role, owner URL for migrations / backups / purge, compose + README | `migrations/versions/0048_*`, `database.py`, `docker/docker-compose.yml`, `docker/initdb*.sql`, `docker/README.md` | T4 |
| T9 | frontend-developer | `api()` context headers, me state, company / branch switcher (allowed list only), lock / read-only states and `canOn`, My plan (prices, request, export, close), Companies, Branches, Mail, users form (companies / branches of a sub-user), all MENU entries (platform too) | **`static/js/routes.js`, `static/index.html`, `static/i18n.js` (owner)**, `core.js`, `state.js`, `menu.js`, `router.js`, `screens/plan.js`, `resources/admin.js`, `i18n-admin.js`, `i18n-access.js`, help pages FR / EN | contract §7 |
| T10 | frontend-developer | Operator screens (plans with prices, accounts, settings with mail test, Legal policies with FR \| EN tabs, preview in a sandboxed iframe, placeholder warning and fill panel), the public sign-up / verify / invite / reset pages with Turnstile and the policy checkboxes + unchecked CASL box, public `/legal/terms` and `/legal/privacy` pages, the blocking "accept the new version" page in the app (a `core.js` callback on 403 `policy_acceptance_required`, as `setUnauthorizedHandler`), French first | `screens/platform*.js`, `static/signup.html` + `js/signup.js`, new `static/i18n-platform.js` (T9 adds its `<script>` tag) | contract §7, T9 menu |
| T11 | api-tester | Isolation suite §8 (1, 2, 3) from T3 on, then 4-9 and API tests of every new route | `tests/test_tenancy.py`, `tests/conftest.py` (fixtures two tenants, sub-user), `tests/test_branches.py`, `test_plans.py`, `test_signup.py`, `test_account.py`, `test_legal.py`, `test_mail.py`, `tests/js/access.test.mjs` | T3 (then T4-T8, T12) |

Waves (each agent in its own worktree, 0037 allows parallel test runs): **1** T1, T9 (against the contract);
**2** T2; **3** T3; **4** T4, T5, T6, T10, T11 in parallel; **5** T7, T8, T12; **6** T11 complete run, code-reviewer,
reality-checker. A change another task needs in an owned file goes through that file's owner (listed in its report).

**Database review (T1), 2026-12-21** (database-optimizer, against `powererp/models/` and migrations up to 0043; the
client's decisions are unchanged, the API of §7 is unchanged):
- **RLS table list made explicit (§2)**: the plan put RLS on "every table with `company_id`", which would have broken
  the Agent Key lookup (by hash, before the tenant), the context resolution and the switcher (`branches`,
  `user_companies` / `user_branches` read across the account), refused logins and account mails (`audit_log`,
  `mail_log` written with a null company) and the export list. Those stay under layers 1 and 2.
- **`set_config` on every transaction begin (§2)**, not once per request: `own_transaction=True` writes (audit,
  settings) run in a second transaction that would have had no company.
- **Expression indexes under RLS (§2)**: measured on PostgreSQL 16 that `lower(code) = ...` is no longer an index
  condition for a non-owner role (`lower` is not leakproof): every key lookup filtered the whole company. Fix in 0048:
  generated `<col>_ci` columns, indexes moved onto them, `Store` / `stock.py` filter on them; `EXPLAIN` test.
  **Owned elsewhere:** `store.py` / `stock.py` are T3's files; T8 makes that change after T3 lands (or T3 builds the
  key filter through one helper so T8 only switches the column).
- **Cross-scope integrity in the database (§1)**: composite FKs `(account_id, x) -> (account_id, id)` for user /
  company / role / key links and `(company_id, branch_id) -> branches (company_id, id)` for every `branch_id` (0045,
  T4), so a document, key or sub-user can never point to another company's branch or another account's company.
- **Sub-user "every branch" stored as `user_companies.all_branches`** (§1): with "no rows = every branch", deleting a
  sub-user's only listed branch would have widened its access; now it fails closed.
- **Unique indexes fixed (§1)**: `companies.code` per account (was global), `agent_keys` name per account (was
  global), user name unique only `WHERE deleted_at IS NULL` (anonymized users clear it and would collide).
- **Missing indexes added**: FK and filter indexes on `branch_id`, `users.role_id`, `user_companies`, `user_branches`;
  `audit_log (account_id, at)` and `(account_id, username, at)`; subscriptions by account and by period end; events;
  policy acceptances by user (the gate on every request); `mail_log` cap count and purge; sign-up and token lookups.
- **Invariants moved into the database**: one queued export per account, one draft per policy and locale, acceptances
  FK-bound to the policy version, CHECKs on statuses / intervals / amounts, no UPDATE / DELETE grant to the app role
  on `audit_log` and `policy_acceptances`.
- Not changed (fine as planned): `doc_sequences (company_id, doc_type)` with `FOR UPDATE`; the partial unique on
  active subscriptions; `stock_balances` keyed by `(company_id, warehouse)`; `account_id` only on account tables.
  Noted, pre-existing, out of scope: every TableSpec / document table also has a single-column `company_id` index
  that the `uq_<table>_key (company_id, ...)` index already covers (write cost only; drop later in its own
  migration).
- For 0045 (T4) on existing databases: add `branch_id` nullable, backfill from the main branch, then `SET NOT NULL`
  and the FK; the migration runs with the app stopped (start-up `upgrade()`), so the full-table update and scan are
  acceptable; on a large `stock_movements` backfill in batches by id.

**Implementation notes (wave 1-2)**, where the code departs from or adds to the text above:
- **Schema (wave 1):** `mail_log.account_id` is nullable (a mail sent before an account exists, e.g. sign-up).
  `User.role` is a read-only `column_property` (the role code read through `role_id`); write `role_id`. The 0047
  tables (tokens, exports, legal, mail) live in `powererp/models/core.py`.
- **Branches (T4):** a company created from the Companies screen gets its main branch with the company's code; the
  main branch is not counted against `max_branches`. The branch prefix `<doc_prefix>-` goes in front of text numbers
  only (PO, sales invoice, credit note); integer numbers (AP invoice, production order, stock count, nonconformance)
  get none, and every series stays per company. A stock movement takes its warehouse's branch; every other document
  takes the request's branch. Reads are limited to the caller's branches (so a credit note whose invoice is in a
  branch the caller cannot use reports it not found); uniqueness checks, delete references and replenishment totals
  stay company-wide. A branch delete is refused when any table with a `branch_id` FK names it (`user_branches` rows
  are deleted with it). The last active company of an account cannot be turned off (409 `in_use`/`active`, detail
  `last_company`).
- **Users and mail (T5):** links in mails come only from `ERP_PUBLIC_URL` (never the Host header); missing = 503
  `mail_not_configured`, detail `ERP_PUBLIC_URL`. In SaaS the login is by verified e-mail only and users are invited
  (an admin cannot set their password); single mode keeps the user name. A user who accepted a policy is soft-deleted
  (`deleted_at`) and the name is free again. Agent Key scope `services` has the rules of `ERP_API_KEY` (refused in
  SaaS). An inactive user's tokens are refused and accepting an invite never activates the user; switching a user
  off or changing their e-mail spends their links; in SaaS an e-mail change is re-verified (409 if taken, 503 before
  any write without a sender). Mail of a request goes out after the commit, only for an answer below 400; the daily
  cap counts business mails through the platform sender per company per UTC day; `mail_log` keeps no address and is
  purged after 90 days. An error `detail` may be an object or a list (`limit_reached`, `policy_acceptance_required`).
  Re-sending an invitation: `POST /api/users/<id>/invite` (`auth.user_invite`), for an active user whose e-mail is not
  verified (old links spent, new 7-day link; 409 `already_verified`, 409 `password_set` in single mode, 404 other
  account, 503 without a sender). The
  plan-request notice goes to the users with `platform_role='operator'`, each in their language. One Fernet helper,
  `core/secretbox.py`, encrypts every secret (company and platform mail).
- **Audit and privacy (fix round):** audit rows take account and company from the caller, else from the tenant; reads
  are per account (single mode also shows rows with no account); privacy queries are scoped per account. The events of
  a known user recorded before its session exists (`login_ok`, `login_failed`, `locked`, `login_locked`, password
  reset, `invite_accepted`) carry the user's `account_id`, given by the auth module (SaaS too), so the person's file,
  export and anonymization include them; a refused login of an unknown name stays without an account (the
  platform's). The privacy policy (officer, hosting, `iRetentionMonths`) is per account in SaaS: settings key
  `privacy.policy.<account_id>` (no schema change, no migration 0049), a new account starts from the defaults;
  single mode keeps `privacy.policy`. **For T7:** the account export should include it and the purge delete the key.
  Open: under RLS (T8) anonymization updates `audit_log`, so it needs the owner connection.
- **Missing `ERP_SECRETS_KEY` (wave 2 leftovers):** one code, 503 `secrets_unavailable` with `field` = the secret
  (`mail.password`, `mail.secretAccessKey`, `smtpPassword`, `imapPassword`), for the platform settings and the company
  mail settings alike (`core/mail.encrypt_secret` raises it); `mail_not_configured` only means "no sender". The
  platform settings are checked and written by one path, billing `PlatformSettingsService` (it gained the region and
  host checks); the duplicate helpers of `core/mail.py` (`platform_from_payload`, `save_platform`, `platform_view`,
  `changed_fields`, `PlatformMail.view`) and `core/platform_settings.mail_sender()` are gone; `core/mail.py` only
  reads the sender to send.
- **Resend invitation, single mode:** only for a user without a usable password (e.g. made by an Agent Key): 409
  `password_set` otherwise (the screen hides the button: `isSaas() || hasPassword === false`). Every resend is kept
  as the security event `invite_sent` (`details.by` = the administrator; the route is not also a change row).
- **Plans (T6):** platform settings are `settings` rows `platform.<name>`, the sender as JSON in `platform.mail` with
  `*_enc` fields; secrets are encrypted with Fernet (`ERP_SECRETS_KEY`, package `cryptography`). A plan must give
  modules or limits; its code cannot be changed by PUT; without `periodEnd` an activation ends at start + the
  price's interval; storage use is reported as 0 for now. Account-area routes that show figures of other modules
  (the dashboard) filter them with `entitlements.caller_readable()`.
- **Integration:** one source for limits, `entitlements.limit_or_none(account, key)` (None = unlimited, always in
  single mode), registered as the container's `"limits"` and used by companies / branches (T4's private helper was
  removed). The plan part of `GET /api/auth/me` is the `me_parts` entry billing registers. The module gate
  (`entitlements.gate()`) runs once, at the end of the auth guard's `_context()`, after the tenant, the account
  status and the legal gate, for sessions and Agent Keys alike.
- **Row-level security (T8, migration 0050; the text above says 0048, the numbers moved):** `down_revision` 0047 in
  its worktree; chained last at integration, after 0048 (`idempotency_keys`) and 0049 (`outbox_events`): their tables
  go under RLS with one line each in `RLS_TABLES` of 0050 (a table created after 0050 repeats `enable_rls()` in its
  own migration). The migration creates `powererp_app` NOLOGIN when missing (a server without CREATEROLE gets a
  notice and no grants: create the role, migrate again); the deployment gives it LOGIN and a password
  (`docker/initdb-app-role.sql`, `docker/README.md`). Policy `tenant_company` FOR ALL on PUBLIC, ENABLE not FORCE (the
  owner is not limited). `tests/test_rls.py` fails on a NOT NULL `company_id` table neither under RLS nor in the
  exclusion list.
  - **Context:** a SQLAlchemy `after_begin` listener on the session factory runs `set_config('app.company_id')` and
    `('app.account_id')` (transaction-local) from `tenant.known()` (the `use()` of the context, else the request's
    resolved tenant, else in single mode the cached first company; never a query); `database.apply_context()` sets it
    at once in the open transaction when the tenant changes (`resolve_request`, `switch`, `use()` in and out, the
    single default when first found). Nothing known: nothing set, no row.
  - **Single mode (decision):** the context is set too, with the same rules (the single company when nobody chose
    one). A single-client deployment connects as the owner by default, which the policies do not limit: no change of
    behaviour; it may connect as `powererp_app` and works the same (tested). Cost: one `SELECT set_config` per
    transaction.
  - **Owner:** `database.owner_engine` (`ERP_OWNER_DATABASE_URL`; the same engine when unset; must name the same
    server and database, else ValueError at start) runs `upgrade()`, the start-up lock, the start-up loads
    (`database.as_owner()` around `_build`), the backups (`pg_dump` and its lock). `database.owner_session()` is the
    owner's work inside a request: the **whole privacy service** (search, file, export, anonymize, due, retention),
    since it reads every company of the account and the anonymization updates `audit_log` (decision: owner
    connection, not a grant). With a separate owner it is its own transaction, committed at the end of the call (an
    anonymization is not undone by a later error of the same request); without one it is the request's, as before.
    **The purge (T7) must run in `database.owner_session()`** (or a unit of work on `owner_engine`) and filter by
    account itself. With `ERP_TENANCY=saas` and an application connection that bypasses RLS, a start-up warning.
  - **Generated columns:** `<col>_ci` on every text key of a TableSpec (`master.ci_column()`, `uq_<table>_key` on
    them), `stock_balances` (5 columns, the upsert's conflict target), `stock_movements.product_ci` / `lot_ci`,
    `ap_invoices.supplier_code_ci` / `invoice_number_ci`, `purchase_price_variances.supplier_code_ci`; same index
    names. `store.ci(col)` gives the `_ci` column when the table has one, else `lower(col)`: `Store` keys,
    `_branches_of`, and the lookups of inventory (ledger, masters), production, purchasing and sales repositories
    use it. A new case-insensitive filter on a business table uses `ci()`. `tests/conftest.py` `DemoSnapshot` copies
    every column but the generated ones.
  - **EXPLAIN test:** on the small demo tables the planner may pick the single-column `ix_<table>_company_id` and
    filter `code_ci` (a cost tie, not the leakproof issue); the test fills a company with 5,000 products and checks
    `uq_products_key` with both columns in the `Index Cond` (and `stock_balances` on `product_ci`). Dropping the
    redundant `company_id` indexes (noted by T1) remains for a later migration.
  - **Reads of another company of the account:** a branch delete checks its uses inside `tenant.use(<the branch's
    company>)`; `core.mail.company_mail(<id>)` reads the company's mail settings inside `tenant.use(<id>)`.

## Rejected alternatives
- **A database (or schema) per account**: strongest isolation, but N migrations per release, a pool per tenant,
  sign-up must create a database, cross-account platform reports impossible; the code already has `company_id`.
- **`account_id` on every business table**: redundant with `company_id` (a company belongs to one account).
- **Master data shared between the companies of an account**: refused by the client; each company keeps its own.
- **One user in several accounts**: the client wants sub-users inside one account, not logins across accounts.
- **Number series per branch**: not a legal requirement in Canada / Quebec; one series per company with an optional
  branch prefix keeps the numbers unique and without gaps per legal entity.
- **The context in the server session only**: two tabs would silently share one branch.
- **A free base plan / free master data**: refused by the client; every access is configured in a plan.
- **Price columns on the plan (monthly, yearly)**: cannot express "every 3 months" nor several offers, and do not map
  one-to-one to Stripe Prices.
- **Locking a module at the end of a plan**: the client must keep reading and exporting its own data (Law 25).
- **Limits combined by max**: add-on packs ("+5 branches") would be useless.
- **Reading the live plan instead of a snapshot**: an operator's edit would change what clients already bought.
- **Operator impersonation**: refused (Law 25); support works from what the client shows.
- **Policies as one text per language in `settings`** (AgriBridge's old way): no history, nothing to tie an
  acceptance to. **Optional acceptance at sign-up** (AgriBridge kept it optional for apps already in production):
  PowerERP has no old clients to break, so it is mandatory.
- **A mail domain or SES account fixed in env**: there is no domain yet; the operator configures the sender in the
  screen and can change provider without a release.
- **Captcha always on**: tests and development would need Cloudflare; it is skipped when not configured.
- **RLS only, no app filter**: a missing `set_config` would show nothing instead of failing loudly in tests, and
  single-tenant deployments connect as the owner.

## Consequences
- New code never uses a company code or a fixed id: `tenant.company_id()` / `tenant.scope()`; a new business table
  has `company_id` (and `branch_id` if it is a document or stock), an index leading with `company_id`, `<col>_ci`
  columns for its case-insensitive keys (§2), and an RLS
  policy in its migration.
- A new screen sets `plan=` in `SCREENS`; the gate refuses unclassified endpoints as today, and every write action
  must be classified as such (not `view`) or the read-only mode would let it through.
- Every new text, e-mail and public page in French and English, French by default.
- New env (secrets and switches only; the rest is in Platform > Settings): `ERP_TENANCY`, `ERP_SIGNUP`,
  `ERP_SECRETS_KEY` (losing it makes the stored mail passwords unreadable: re-enter them), `ERP_TURNSTILE_SECRET`,
  `ERP_SIGNUP_IP_ATTEMPTS`, `ERP_OWNER_DATABASE_URL`, `ERP_MAIL_FILE_DIR` (development only).
- Policy texts are edited only in Platform > Legal policies, never in `settings` or in the seed files after the
  first start. Before the first client: the lawyer reviews the drafts, the operator fills the placeholders and
  publishes version 1 of both; until then the sign-up answers 503 `policies_not_published`.
- A user is never hard-deleted (policy acceptances restrict it): deletion and the purge anonymize.

## Open questions (client)
None: all answered on 2026-12-21.
