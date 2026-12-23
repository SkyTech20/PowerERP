# 0040 - SaaS v2: Free plan, Business trial, one subscription per company, 42-module registry, usage meters, Stripe now

- **Status:** Accepted (2026-12-22). Supersedes in part 0038 (§4 "no subscription at sign-up"; §5 plans, modules, limits, no free
  module, no trial, account-scoped subscriptions, user counting, downgrade rule; the "Stripe later" parts of §5 and §7).
  Supersedes in part 0033 (field validation errors answer **422**, not 400). Superseded in part by 0044 (the `ERP_TENANCY=single` behaviour is no longer a product target).
- **Date:** 2026-12-22
- **Decided by:** user (client: Mohamed, spec "Power ERP - Sales, QA and SaaS implementation v2", section 03 SAAS and
  acceptance cases QA-25..QA-40; answers of 2026-12-22: (1) the v2 commercial model is accepted, Stripe now and
  configurable like AgriBridge; (2) the Sales changes to 0039 are accepted; (3) validation errors become 422, sales
  documents are multi-currency, tax rounding per line half up after discount; (4) Sky AI Maestro is Mohamed's own
  external AI, PowerERP only integrates it, and that integration is done last; market Canada / Quebec only),
  backend-architect (design, from `docs/PowerERP-v2-technical-assessment.md` §5 and A.10 / A.11)

## Context
Decision 0038 built the SaaS foundation (waves 1-2: tenancy and RLS, accounts -> companies -> branches, sub-users,
the module gate write / read-only / locked, plans with operator prices and a snapshot per subscription, limits that
add up, operator screens, the expiry job). It chose a commercial model the client has now replaced: a-la-carte plans
per **account**, nothing free, no trial, manual activation by the operator, Stripe later.

The v2 spec asks for:
- one tier subscription per **company** (Free, Team, Business, Industry; Enterprise by written quote);
- a permanent **Free** plan with limits, and a **30-day Business trial** without a card that falls back to Free;
- **6 customer categories** over the **42 stable module IDs**, with features (09A quotes, 09B sales orders);
- paid **extra seats and warehouses**, monthly **usage quotas** (quotes, invoices, AI runs), run packs, onboarding fees;
- one **capability service** for UI, API, exports, jobs and agents;
- **Stripe now** (test mode first), with dunning, proration, idempotent webhooks and daily reconciliation.

What stays from 0038: tenancy and RLS (§1-§2), users / roles / settings / keys / mail (§3), legal policies (§4b),
the sign-up request and verification mechanics of §4 (captcha, throttling, mail), the account export, the read-only
window `readonly_days`, the `ERP_TENANCY=single` behaviour (§6: everything in write, no limits, no billing), the
error envelope `{"error", "field"?, "detail"?}` of 0033 (only the status of validation errors changes).

Nothing is live yet (demo only, hosting not chosen): there is no paying client to migrate, so the old account-scoped
subscriptions are migrated as **legacy** rows and every company starts on Free.

## Decision

### 1. Plans and their numbers (CAD, before tax)
Annual = 10 x monthly for the base plan **and** for committed extras (seats, warehouses). Run allowances reset
**monthly**, also on annual plans. French names: Gratuit, Équipe, Opérations, Industrie, Entreprise.

| | Free (Gratuit) | Team (Équipe) | Business (Opérations) | Industry (Industrie) | Enterprise |
|---|---|---|---|---|---|
| Base price month / year | 0 / 0 | 79 / 790 | 249 / 2,490 | 599 / 5,990 | written quote, no checkout |
| Internal seats included | 1 | 5 | 10 | 20 | negotiated |
| Extra seat month / year | not sold | 15 / 150 | 20 / 200 | 25 / 250 | negotiated |
| Warehouses included | set per plan (`limit.warehouses`, seed 1) | set per plan (`limit.warehouses`, seed 1) | 2 | 5 | negotiated |
| Extra warehouse month / year | not sold | not sold | 39 / 390 | 39 / 390 | negotiated |
| Branches (internal limit, not sold) | 1 | unlimited | unlimited | unlimited | unlimited |
| Companies per account | 1 | 1 | 1 | 1 | negotiated (`max_companies`) |
| Categories | 1 (Sales Essentials) | 3 | 5 | 6 | Industry baseline |
| Maestro agents | A1 | A1-A3 | A1-A6 | A1-A9 | negotiated |
| AI runs (pooled per company) | 3 / calendar month | 100 / billing month | 500 / billing month | 1,500 / billing month | negotiated |
| Active contacts | 100 (count limit) | unlimited | unlimited | unlimited | unlimited |
| New quotes / month | 10 | unlimited | unlimited | unlimited | unlimited |
| Issued sales invoices / month | 5 | unlimited | unlimited | unlimited | unlimited |
| Run pack (100 runs, CAD 29, one-time) | not sold (Team offered) | yes | yes | yes | negotiated |
| Optional onboarding (one-time) | - | 490 | 1,990 | from 5,000 (assisted, required to start) | negotiated |
| Support | standard | standard | priority | priority | negotiated |

Checks the seed and the quote endpoint must reproduce (tests): Business + 12 seats + 3 warehouses =
249 + 2 x 20 + 1 x 39 = **328 / month, 3,280 / year** (QA-30); Team + 1 seat yearly = 790 + 150 = **940**; Industry
+ 1 seat yearly = 5,990 + 250 = **6,240** (QA-36); Team with 80 runs used, upgraded to Business = 500 - 80 = **420**
left, + 100 from a pack = 520 (QA-48).

### 2. Registry: categories -> modules -> features, in the database
"Nothing commercial is hard-coded": the registry is data the operator edits in the console, read by the capability
service. The 15 technical module keys of `core/modules.py` (`master`, `gl`, `ap`, `pur`, `ar`, `sales`, `quotes`,
`inv`, `prod`, `qa`, `hr`, `fa`, `proj`, `crm`, `rep`) **stay** as the technical layer of `SCREENS` and the gate;
each feature maps onto one or more of them. `Screen.plan` becomes a feature key; `MODULE_REQUIRES` becomes the
`depends_on` of the registry.

**Categories (6, customer-facing):** `sales` Sales, `finance` Finance, `people` People and projects,
`supply` Supply chain, `commerce` Commerce, `manufacturing` Manufacturing. Free shows Sales as "Sales Essentials"
(the Free features of 07-10); Team adds full Sales, Finance Essentials (19, 21) and People and projects (31-34);
Business adds the rest of Finance, 35-36, Supply chain and Commerce; Industry adds Manufacturing.
Outside the category count: 01-05 account utilities (every plan), 39 reports and 42 Maestro (Free, within granted
data), 40 approvals (Team), 41 external API (Business). **06 is internal and never granted by a plan.**

**Modules (42 stable IDs, lowest eligible tier; higher tiers inherit):**

| ID | Module | Category | Lowest tier | Technical keys (indicative, checked against `SCREENS` by T3) |
|---|---|---|---|---|
| 01 | Company settings | shared | Free | account area |
| 02 | Users and roles | shared | Free | account area |
| 03 | Master data and migration | shared | Free | `master` |
| 04 | Documents and history | shared | Free | account area |
| 05 | Subscription and usage | shared | Free | account area |
| 06 | SkyTNT SaaS console | internal | never | platform |
| 07 | Contacts and CRM | sales | Free | `crm`, `master` (customers) |
| 08 | Catalog and prices | sales | Free (feature `sales.pricing_advanced`: Team) | `master`, `sales` (price lists) |
| 09 | Quotes and sales orders | sales | 09A Free, 09B Team | `quotes` |
| 10 | Invoices and collections | sales | Free (feature `sales.recurring_invoices`: Team) | `sales`, `ar` (payments) |
| 11 | Customer portal and acceptance | sales | Team | portal (new) |
| 12 | Marketing and campaigns | sales | Team | `crm` (campaigns) |
| 13 | Purchasing and suppliers | supply | Business | `pur` |
| 14 | Inventory and traceability | supply | Business | `inv` |
| 15 | Mobile warehouse and pallets | supply | Business | `inv` |
| 16 | Replenishment | supply | Business | `inv`, `pur` |
| 17 | Shipping and transport | supply | Business | `inv` |
| 18 | Returns and warranties | supply | Business | `inv`, `sales` |
| 19 | Accounts receivable | finance | Team | `ar` |
| 20 | Accounts payable and OCR | finance | Business | `ap` |
| 21 | Expenses and reimbursements | finance | Team | (unreleased) |
| 22 | General ledger and taxes | finance | Business | `gl`, `fa` |
| 23 | Banking and cash forecasts | finance | Business | `gl` |
| 24 | Budgets and profitability | finance | Business | `gl`, `rep` |
| 25 | Bills of materials and engineering | manufacturing | Industry | `prod` |
| 26 | Routings and estimates | manufacturing | Industry | `prod` |
| 27 | Material requirements planning | manufacturing | Industry | `prod` |
| 28 | Scheduling and capacity | manufacturing | Industry | `prod` |
| 29 | Production execution | manufacturing | Industry | `prod` |
| 30 | Quality and maintenance | manufacturing | Industry | `qa` |
| 31 | Projects and tasks | people | Team | `proj` |
| 32 | Time and scheduling | people | Team | `proj` |
| 33 | HR and leave | people | Team | `hr` |
| 34 | Recruitment and onboarding | people | Team | `hr` |
| 35 | Payroll connector | people | Business | (unreleased; a connector, not a payroll engine) |
| 36 | Support and field service | people | Business | (unreleased) |
| 37 | Website and online store | commerce | Business | (unreleased) |
| 38 | Point of sale | commerce | Business | (unreleased) |
| 39 | Reports and dashboards | shared | Free | `rep` |
| 40 | Automations and approvals | shared | Team | approvals (existing workflow) |
| 41 | External API and integrations | shared | Business | Agent Keys, `/cgi-bin/` feeds |
| 42 | Sky AI Maestro | shared | Free (A1) | integration (section 12) |

A module whose business logic does not exist is seeded `release_status = 'unreleased'`: it shows in the comparison
marked "coming", can never be bought as available and never appears usable in the menu (QA-29, QA-39).

**Features** (the unit of a plan): kind `access` (open or not), `limit` (a count held at any time), `quota` (a
metered amount per period). Seeded keys, among others: `sales.contacts`, `sales.catalog`, `sales.pricing_advanced`,
`sales.quotes` (09A), `sales.orders` (09B: conversion, deliveries, backorders), `sales.invoices`,
`sales.recurring_invoices`, `sales.portal`, `sales.campaigns`, `finance.receivables`, ..., one `module.NN` access
feature per module without sub-features, `agent.A1` .. `agent.A9`, and the numbers: `limit.seats`,
`limit.warehouses`, `limit.branches`, `limit.companies`, `limit.contacts`, `limit.agent_keys`, `limit.ai_agents`,
`quota.quotes_month`, `quota.invoices_month`, `quota.ai_runs_month`, `trial.ai_runs_total`. Value `-1` = unlimited;
a missing access feature = not included.

### 3. Data model (mapped onto the tables of 0046)

| Spec entity | Existing | Change |
|---|---|---|
| Category | none | **new** `catalog_categories` (code PK `[a-z_]{1,20}`, name_en, name_fr, sort, version, updated_at) |
| Module | `core/modules.py` | **new** `catalog_modules` (id CHAR(2) `01`..`42` PK, key, category_code FK null = shared, name_en/fr, desc_en/fr, release_status CHECK `released`/`beta`/`unreleased`, internal bool, depends_on JSONB, sort, version, updated_at) |
| Feature | `Screen.plan` | **new** `catalog_features` (key PK, module_id FK, code e.g. `09A`, name_en/fr, kind CHECK `access`/`limit`/`quota`, meter null, period CHECK `none`/`month`/`trial`, technical_keys JSONB, release_status, version, updated_at) |
| Registry history | none | **new** `catalog_history` (id, entity, entity_key, version, before JSONB, after JSONB, by, at): every console edit bumps `version` and writes the old row (the spec's "versioned Category / Module / Feature") |
| Plan | `plans` | **+** kind CHECK `tier`/`addon`/`pack`/`onboarding`/`enterprise`, tier_rank (0 Free .. 3 Industry, 4 Enterprise), self_service bool, assisted_onboarding bool, trial_days int (30 on Business, else 0), trial_eligible bool |
| Plan version | none | **new** `plan_versions` (id, plan_id FK, version, status CHECK `draft`/`published`/`retired`, effective_from, effective_to, published_by, published_at; UNIQUE (plan_id, version); partial UNIQUE (plan_id) WHERE status = 'published') |
| PlanFeature | `plan_modules`, `plan_limits` | **new** `plan_features` (plan_version_id FK, feature_key FK, value INT null, PK both). The old two tables are copied into version 1 and dropped in the contract step (T2) |
| Price | `plan_prices` | **+** plan_version_id FK, purpose CHECK `base`/`seat`/`warehouse`/`run_pack`/`onboarding`, billing CHECK `recurring`/`one_time` (interval columns null when one-time), effective_from, effective_to, account_id null (negotiated Enterprise price, never touched by the seed), tax_behavior (`exclusive`), stripe_lookup_key UNIQUE WHERE NOT NULL. `currency = 'CAD'` CHECK stays |
| Subscription | `account_subscriptions` | **+** company_id FK (NOT NULL for kinds `tier`/`trial`), kind CHECK `tier`/`trial`/`legacy`, plan_version_id, features JSONB (snapshot of the plan features + items; `modules`/`limits` kept for legacy rows), billing_anchor, pending_change JSONB (scheduled downgrade / interval change / quantities), provider_synced_at, payment_failed_at; status CHECK adds `trialing`, `unpaid`; source CHECK adds `free`, `trial`. Partial UNIQUE `(company_id) WHERE kind IN ('tier','trial') AND status IN ('trialing','active','past_due','unpaid')`: **one live tier per company** |
| Subscription items | add-on plans | **new** `subscription_items` (id, subscription_id FK, plan_price_id FK, purpose `seat`/`warehouse`, quantity >= 0, pending_quantity null, stripe_subscription_item_id UNIQUE WHERE NOT NULL, created_at, updated_at; UNIQUE (subscription_id, purpose)) |
| Checkout | none | **new** `checkout_sessions` (id UUID = Stripe idempotency key, company_id, requested_by, kind `subscription`/`change`/`run_pack`/`onboarding`, request JSONB, quote JSONB, stripe_session_id UNIQUE, status CHECK `open`/`completed`/`expired`/`cancelled`, created_at, expires_at) |
| CompanyMembership | `user_companies` | **+** kind CHECK `internal`/`external` (portal buyers = external, never counted), seat_state CHECK `active`/`suspended`, suspended_reason. `all_companies` users get explicit rows (backfill), so a seat is counted **once per company** |
| TrialHistory | none | **new** `trial_history` (company_id UNIQUE, account_id, plan_version_id, started_by, started_at, ends_at, ended_at, outcome CHECK `converted`/`expired`/`cancelled` null, notices JSONB `{"d7": ts, "d23": ts, "d28": ts}`) |
| UsageBucket | none | **new** `usage_buckets` (id, company_id, meter CHECK `quotes`/`invoices`/`ai_runs`, source CHECK `free`/`paid`/`trial`/`pack`, period_start, period_end, allowance, used, reserved, purchase_id null; CHECK `used >= 0 AND reserved >= 0 AND used + reserved <= allowance`; UNIQUE (company_id, meter, source, period_start, purchase_id) NULLS NOT DISTINCT; index (company_id, meter, period_end)) |
| UsageEvent | none | **new** `usage_events` (id, company_id, meter, request_id, bucket_id FK, quantity, state CHECK `reserved`/`consumed`/`released`, ref_type, ref_id, result_ref, by, reserved_at, finalized_at; UNIQUE (company_id, meter, request_id)) |
| Purchases | none | **new** `purchases` (id, company_id, plan_price_id, purpose `run_pack`/`onboarding`, quantity, amount, currency, status CHECK `pending`/`paid`/`failed`/`refunded`, confirmed_by (the owner), checkout_session_id FK, stripe_payment_intent_id UNIQUE WHERE NOT NULL, created_at, paid_at) |
| BillingEvent | `subscription_events` | `subscription_events` gains company_id and the events `free_started`, `trial_started`, `trial_notice`, `trial_expired`, `checkout_started`, `upgraded`, `downgrade_scheduled`, `items_changed`, `payment_failed`, `dunning_notice`, `read_only`, `restored`, `reconciled`, `replaced`. **New** `billing_events` webhook inbox (id, provider, event_id UNIQUE, type, mode `test`/`live`, provider_created_at, received_at, processed_at, status CHECK `received`/`applied`/`stale`/`ignored`/`failed`, company_id, object_id, error) |
| AuditEvent | `audit_log` | no change (console edits, settings, trial start, purchases are audited) |
| Onboarding | `companies` | **+** country CHAR(2) default `CA` CHECK = `CA`, industry, staff_range, first_objective, onboarding_step, stripe_customer_id UNIQUE WHERE NOT NULL, billing_email (province, time zone, currency, language exist) |
| Account | `accounts` | **+** max_companies int default 1 (raised by the operator for Enterprise or an explicit purchase) |

Seed (T3): idempotent, keyed by codes and lookup keys, **never replaces** a price with `account_id` (negotiated) nor
a published plan version that has subscriptions; a change of numbers is a new version.

### 4. Subscriptions per company (how it fits accounts -> companies -> branches)
- The **account** stays the owner of users, roles, keys and legal acceptances (0038 §3). The **company** carries the
  subscription, the seats, the warehouses, the usage and the Stripe customer.
- An account with several companies has **one subscription per company**. Self-service plans have
  `max_companies = 1`; a second company exists only through Enterprise or an explicit purchase recorded by the
  operator (`accounts.max_companies`). Each extra company starts on **Free** and buys its own tier.
- **Sign-up verification** creates account, company, main branch, owner (as 0038 §4) **and the Free subscription** in
  the same transaction, idempotent per company (repeat verification, refresh, retry -> same rows; QA-25). An
  invitation adds a membership to an existing company and never creates a company or a subscription.
- **Seats** = internal memberships with `seat_state = 'active'` of the company. Adding or re-activating a member over
  `limit.seats` (plan + seat items) -> 409 `limit_reached/seats`. The owner seat is never suspended.
- **Warehouses** = active warehouses of the company, over `limit.warehouses` -> 409 `limit_reached/warehouses`.
  `limit.branches` is internal (1 on Free, unlimited on paid), not sold.
- Limits add up **within one subscription** (plan + items); a company never combines two tiers.
- `ERP_TENANCY=single`: unchanged (no subscription read, everything in write, no limit, no meter, no Stripe).

### 5. Business trial
- Started only by an explicit action of the **owner of a Free company** (`POST /api/account/trial`); once per company
  (`trial_history.company_id` UNIQUE: a second start -> 409 `trial_used`); no card; 30 days; run by the app (not by
  Stripe). Not available on a paid tier or with an open checkout.
- Effect: a subscription `kind = 'trial'`, status `trialing`, plan Business (current published version), amount 0,
  10 seats, 2 warehouses, agents A1-A6, and a separate bucket `source = 'trial'` of **30 runs in total** replacing the
  normal allowance; no packs, no extra seats or warehouses during the trial. The Free row ends with event `replaced`.
  The Free usage buckets of the current calendar month are **kept** (they are not consumed during the trial).
- Notices (mail + in-app, French first): contextual help on day 7, reminders on days 23 and 28, each once
  (`trial_history.notices`); the end instant is shown everywhere (owner dashboard, banner).
- Expiry (daily job, controlled clock in tests): without a paid start the trial row becomes `expired`, a new Free row
  is created (`free_started`), the Free bucket of the month is used again (QA-45: one Free run left before the trial
  -> one left after). Over-limit seats are suspended, never deleted: the owner always stays active and chooses which
  members keep the other seats up to the limit (until the owner chooses, the most recently active ones stay); a
  suspended member cannot sign in, keeps their data and history, and is reactivated when the company pays again; paid jobs stop; non-Free features become **read / export** (no premium
  writes), open orders stay readable and exportable (QA-28).
- A paid checkout during the trial converts it (`outcome = 'converted'`): the paid subscription replaces the trial
  row when Stripe confirms; a paid bucket opens.

### 6. Usage: buckets and events
- **Document meters** (`quotes`, `invoices`) only where the plan sets a quota (Free). Consumed **in the same
  transaction as the business write** with one conditional statement:
  `UPDATE usage_buckets SET used = used + 1 WHERE id = :b AND used + reserved < allowance RETURNING used`; no row ->
  409 `quota_exhausted`. A quote counts once per **quote root at first save** (revisions never); an invoice counts
  **at issue** (posting), not at draft. Deleting a document never gives the unit back. Two concurrent last invoices:
  one issues, the other stays a draft with 409 (QA-27).
- **Contacts** (Free 100 active): a count limit, checked after `SELECT ... FROM companies WHERE id = :c FOR UPDATE`;
  deactivating a contact frees a place. Over -> 409 `limit_reached/contacts`. Revisions, exports and reads stay open
  at the limit (QA-26).
- **AI runs** (two steps, for Maestro): `reserve(company, 'ai_runs', request_id)` increments `reserved` atomically
  and inserts the `usage_events` row (UNIQUE request id: a retry of a consumed request returns the stored result and
  charges nothing; QA-31, QA-43); `finalize` moves 1 from `reserved` to `used` after a usable result is stored;
  `release` on error, refusal or timeout; a job releases reservations older than 15 minutes (stale) and logs them.
  Order of buckets: included (`free` / `paid` / `trial`) first, then `pack` (oldest first). The balance can never
  go negative (CHECK). At 80% of the allowance the company sees a warning with the exact remainder; at zero only
  agents pause.
- **Periods:** Free = calendar month in the company time zone; paid = monthly anniversary of `billing_anchor`, also
  on annual plans (computed by the app); trial = the 30 days. Buckets are created lazily on first use of a period.
  **Upgrade** mid-period: the new paid bucket starts with `used` carried over (Team 80 used -> Business 420 left).
  **Downgrade** applies at renewal. Seats never add runs.
- **Run packs:** paid plans only (Free is offered Team), owner confirmation each time, never automatic, 100 runs
  valid until the current reset date (a `pack` bucket with that `period_end`), not in trial (QA-31, QA-48).

### 7. One capability service
`core/capabilities.py` (grown out of `entitlements.py`) is the **only** decision function, called by the request
guard, the services (meters, limits), exports, background jobs (again **at execution**, QA-38) and the Maestro
integration API. Inputs: identity, company, resource, action, feature. Order of checks and answers:

| Step | Failure | HTTP / code |
|---|---|---|
| identity | not logged in / bad key | 401 `unauthorized` |
| company scope, resource scope | not a member, other company | 403 `context_forbidden` / 404 `not_found` |
| role | permission missing | 403 `forbidden` ("role denied") |
| feature released | unreleased, internal (06) | 403 `feature_unavailable` ("unavailable") |
| account | suspended by the operator | 403 `account_suspended` |
| subscription | feature not in the plan | 403 `upgrade_required`, `detail.plans` = cheapest tiers that include it ("upgrade needed"; replaces `module_locked`, kept as an alias for one release) |
| subscription | read / export mode (trial expired, payment failed day 8, downgraded, ended) | 403 `module_read_only`, `detail.reason` = `trial_expired` / `payment_failed` / `downgraded` / `plan_ended` |
| quota | meter exhausted | 409 `quota_exhausted`, `detail = {meter, limit, used, resetsAt}` |
| limit | seats, warehouses, contacts, companies, branches | 409 `limit_reached`, `field` = the limit, `detail = {limit, used}` |

Read and export stay allowed in read / export mode within 0038's `readonly_days`. The UI never decides: it reads
`GET /api/account/capabilities` and hides or badges; recommendations never bypass it.

### 8. Lifecycle: trial expiry, cancellation, downgrade, payment failure
- **Trial expiry -> Free** (section 5).
- **Cancellation** (owner, confirmation): `cancel_at_period_end`; no lockout before term end, no renewal charge; at
  term end the tier row ends and a Free row starts; non-Free data is read / export; resubscribing restores eligible
  history (the data was never deleted) (QA-35).
- **Upgrade:** immediate after a proration preview, applied **only when the proration invoice is paid** (QA-33).
- **Downgrade / interval change:** scheduled at term end (`pending_change`); the owner selects the seats and the
  warehouses to keep before confirming; at renewal the others are suspended / closed for new documents, paid jobs of
  lost features stop, existing records stay exportable (QA-34).
- **Payment failure (dunning):** `invoice.payment_failed` -> status `past_due`, owner notified; Stripe retries on
  days 3 and 7 (retry schedule set in the Stripe account; the app sends a notice at each failure); from **day 8**
  (`billing_grace_days = 7` after the failed renewal) status `unpaid` -> read / export mode; `invoice.paid` restores
  `active` at once (QA-32).
- **Purge (Law 25):** with a permanent Free plan a company never lacks a subscription, so data is deleted only (a) on
  the owner's closure request (0038 flow) or (b) after `inactive_purge_days` (platform setting, default 365) without
  any member login. Before (b) the owner gets a mail 30 and 7 days ahead (`inactive_purge_notice_days`, platform
  setting, default `[30, 7]`); any login stops the clock. Answered by the client 2026-12-22.

### 9. Stripe (now, configurable like AgriBridge)
- **Configuration in Platform > Settings > Stripe**, one JSON document `platform.stripe` in the global `settings`
  table (as `platform.mail`): `enabled`, `mode` (`test` / `live`), `publishable_key`, `secret_key_enc`,
  `webhook_secret_enc`, `currency` (`CAD`); secrets encrypted with `core/secretbox.py` (`ERP_SECRETS_KEY`), never
  returned (only `hasSecretKey`, `hasWebhookSecret`), never logged. The server checks that the key prefixes match
  the mode (`pk_test_` / `sk_test_` in test). A "test connection" button retrieves the Stripe account. No new env.
  **Seller identity** in `platform.seller`: legal name, address, **GST number and QST number** of SkyTNT (printed on
  receipts and sent to Stripe as invoice custom fields).
- `enabled = false`: the plan picker shows prices but Subscribe answers 503 `billing_not_configured`; the operator can
  still activate by hand (Enterprise, or a test).
- **Prices:** each `plan_prices` row with a `stripe_lookup_key` (e.g. `business_base_month_v1`) is the
  **allowlist**. "Sync prices" in the console creates / finds the Stripe Product and Price by lookup key (same keys in
  test and live) and stores `stripe_price_id`; a changed amount is a new row and a new lookup key. The browser never
  sends a Stripe id.
- **Customer:** one Stripe customer per company (`companies.stripe_customer_id`), with the billing address (province
  drives GST / QST / HST). Switching test -> live is a go-live operation in the console that clears the test ids
  (audited).
- **Checkout:** `mode = subscription`, built on the server: base price + seat item (quantity = extras) + warehouse
  item, `client_reference_id` = company id, metadata `{company_id, checkout_id}`, idempotency key =
  `checkout_sessions.id`, tax id collection on. Before redirecting, the picker shows the quote: amount today, taxes,
  renewal amount and date. **No paid rights until the webhook** confirms subscription `active` and first invoice
  `paid` (re-read from Stripe). Cancel returns to the picker and changes nothing (QA-30).
- **Webhook** `POST /api/billing/stripe/webhook` (open path, no CSRF): verify the signature with the webhook secret
  (300 s tolerance) -> `INSERT INTO billing_events ... ON CONFLICT (event_id) DO NOTHING` (a replay is a no-op) ->
  re-read the object from Stripe -> apply only if newer than `provider_synced_at` (else `stale`) -> set `applied`.
  Handled: `checkout.session.completed`, `customer.subscription.created|updated|deleted`, `invoice.paid`,
  `invoice.payment_failed`, `payment_intent.succeeded|payment_failed` (packs, onboarding). 2xx for every verified
  event (also ignored ones); 400 `invalid_signature`; 500 only when the database fails (Stripe retries) (QA-32, QA-37).
- **Proration:** preview with Stripe's invoice preview; apply with `proration_behavior = always_invoice` and
  `payment_behavior = pending_if_incomplete` so nothing changes until paid (QA-33). Downgrades and cancellations at
  term end (`cancel_at_period_end`, subscription schedule for a plan change).
- **One-time purchases:** run packs and onboarding fees through Checkout `mode = payment`, shown apart from the
  subscription; a pack bucket opens on `payment_intent.succeeded` / `checkout.session.completed`.
- **Customer portal:** Stripe's billing portal for payment methods and invoice history (plan changes stay in
  PowerERP, so the portal's plan switching is off).
- **Daily reconciliation** job: compares every local Stripe-backed subscription (and Stripe subscriptions updated in
  the last 2 days) with Stripe (status, price, items, period); corrects the local row and writes `reconciled` with
  before / after (QA-37). Failed `billing_events` are listed in the console with a retry button.
- **Enterprise:** no checkout; the operator records the signed entitlements (a plan version with
  `account_id`-scoped prices, `max_companies`) and sends invoices; never "everything" from the label alone (QA-39).
- **Tax:** open decision (open question 1). Proposed default: **Stripe Tax** off; the app sets Stripe Tax Rates for
  GST 5% and QST 9.975% (HST provinces as needed) by the company's province, rounding per line half up (0004). The
  alternative is Stripe Tax (automatic, extra fee, needs the registrations entered in Stripe).

### 10. Onboarding
Sign-up -> e-mail verification (Turnstile, 0038 §4) -> company setup (name, country fixed `CA`, province, time zone,
currency, language, industry, staff range, first objective; resumes at `onboarding_step`) -> needs step (sector,
staff, objective -> recommended plan and categories, a suggestion only, never a purchase) -> plan picker (Continue
Free / Start trial / Subscribe / Contact sales; Industry starts with assisted onboarding) -> first session (clean
workspace or isolated demo `accounts.is_demo`; three steps: create a customer, add an item, generate a quote) ->
Maestro introduction panel (agents of the plan, data each reads, runs left, next reset). Owner dashboard: plan,
billing history and payment method (Stripe portal), seats, warehouses, runs left, trial countdown, next charge,
cancel, export, company closure (distinct flow). Microsoft / Google sign-in stays optional, not in this decision.

### 11. SkyTNT console (module 06)
Extends Platform > Plans / Accounts / Settings: plan kind, tier rank, versions (draft -> publish), plan features,
prices with purpose, yearly add-on prices, lookup keys and "sync prices"; registry editors (categories, modules with
release status and dependencies, features); trial days and eligibility per plan; packs and onboarding prices;
companies with their subscription, items, trial, Stripe state, usage buckets (manual adjustment with a reason,
audited); Stripe settings and seller identity; billing events (failed / stale, retry); reconciliation run; usage
statistics per company and meter; monthly infrastructure and AI costs entered by the operator for a margin report.

### 12. Sky AI Maestro hooks (integration done **last**)
Maestro is Mohamed's external AI; PowerERP does not build agents. PowerERP provides: entitlements (features
`agent.A1..A9`, `limit.ai_agents`, `quota.ai_runs_month`, `trial.ai_runs_total`), the run meter of section 6
(reserve / finalize / release by request id), a scoped API, proposals / approvals (human approval rechecks
permissions), audit, the embedded UI, and the cost per run reported by Maestro stored apart from the customer
counter. This decision only fixes the meter and the capability checks; the agent registry, the run endpoints and
`agent_runs` are designed in the Maestro decision of that phase.

### 13. Related answers that apply to this work
- **422 for validation** across `/api/*` (supersedes the status in 0033): `required`, `invalid_value`,
  `invalid_choice`, `negative`, `unknown_ref`, `invalid_date`, `password_short`, `password_weak`, `captcha_failed`,
  `invalid_token`, `policy_acceptance_required/accepted` answer 422 with the same body. 400 stays only for a body
  that is not JSON (`bad_request`). `/cgi-bin/` (PowerWARE XML) does not change.
- Subscriptions are billed in **CAD**; sales documents are multi-currency (customer currency, no revaluation) under
  0039 as amended; tax per line, half up to cents, discount before tax (12 x 100 less 10% = 1,080.00; 5% = 54.00;
  9.975% = 107.73; total 1,241.73).

### 14. API contract
Common to all: errors `{"error", "field"?, "detail"?}`; money as strings (`"249.00"`), instants ISO 8601 UTC;
validation 422; 401 `unauthorized`; 403 `csrf` / `forbidden` / `feature_unavailable` / `upgrade_required` /
`module_read_only` / `account_suspended` / `context_forbidden`; 404 `not_found`; 409 `conflict` / `quota_exhausted` /
`limit_reached`; 503 `billing_not_configured` (Stripe disabled), `billing_unavailable` (Stripe timeout, 10 s).
Account routes act on the **current company** of the context (0038 §2) and the billing actions need the owner role
(`billing.manage`; others 403 `forbidden`).

**Plan catalog**
- `GET /api/public/plans?lang=fr` (open; also used logged in) -> 200
```json
{"currency": "CAD", "annualMonths": 10,
 "plans": [
  {"code": "FREE", "name": "Gratuit", "kind": "tier", "rank": 0, "selfService": true, "trialDays": 0,
   "prices": {"month": {"base": "0.00"}, "year": {"base": "0.00"}},
   "included": {"seats": 1, "warehouses": 1, "aiAgents": 1, "aiRunsMonth": 3, "contacts": 100,
                "quotesMonth": 10, "invoicesMonth": 5},
   "addons": {}, "categories": ["sales"], "agents": ["A1"]},
  {"code": "BUSINESS", "name": "Opérations", "kind": "tier", "rank": 2, "selfService": true, "trialDays": 30,
   "prices": {"month": {"base": "249.00", "seat": "20.00", "warehouse": "39.00"},
              "year": {"base": "2490.00", "seat": "200.00", "warehouse": "390.00"}},
   "included": {"seats": 10, "warehouses": 2, "aiAgents": 6, "aiRunsMonth": 500, "contacts": null,
                "quotesMonth": null, "invoicesMonth": null},
   "addons": {"runPack": {"runs": 100, "price": "29.00"}, "onboarding": "1990.00"},
   "categories": ["sales", "finance", "people", "supply", "commerce"], "agents": ["A1","A2","A3","A4","A5","A6"]},
  {"code": "ENTERPRISE", "name": "Entreprise", "kind": "enterprise", "rank": 4, "selfService": false,
   "contactSales": true}],
 "categories": [{"code": "sales", "name": "Ventes", "modules": ["07","08","09","10","11","12"]}],
 "modules": [{"id": "09", "name": "Soumissions et commandes clients", "category": "sales",
              "features": [{"key": "sales.quotes", "code": "09A", "minPlan": "FREE", "status": "released"},
                           {"key": "sales.orders", "code": "09B", "minPlan": "TEAM", "status": "released"}]},
             {"id": "37", "name": "Site web et boutique en ligne", "category": "commerce", "minPlan": "BUSINESS",
              "status": "unreleased"}]}
```
  (`null` = unlimited; module 06 never listed.)

**Capabilities and usage**
- `GET /api/account/capabilities` -> 200
```json
{"company": {"id": 31, "name": "Érablière Nord inc."},
 "subscription": {"plan": "FREE", "kind": "tier", "status": "active", "interval": null,
                  "periodEnd": null, "trialEndsAt": null, "trialAvailable": true, "readOnlyReason": null,
                  "pendingChange": null},
 "features": {"sales.quotes": "write", "sales.orders": "upgrade", "module.37": "unavailable",
              "module.13": "upgrade", "agent.A1": "write", "agent.A2": "upgrade"},
 "upgrade": {"sales.orders": ["TEAM"]},
 "limits": {"seats": {"limit": 1, "used": 1}, "warehouses": {"limit": 1, "used": 1},
            "contacts": {"limit": 100, "used": 97}},
 "usage": {"quotes": {"allowance": 10, "used": 4, "reserved": 0, "remaining": 6, "resetsAt": "2027-01-01T05:00:00Z", "warning": false},
           "invoices": {"allowance": 5, "used": 5, "reserved": 0, "remaining": 0, "resetsAt": "2027-01-01T05:00:00Z", "warning": true},
           "ai_runs": {"allowance": 3, "used": 1, "reserved": 0, "remaining": 2, "resetsAt": "2027-01-01T05:00:00Z", "warning": false,
                       "packs": []}}}
```
  (feature values: `write`, `read` (read / export mode), `upgrade`, `unavailable`, `forbidden` (role).)
- `GET /api/account/usage?meter=ai_runs` -> 200 `{"buckets": [{"meter": "ai_runs", "source": "paid",
  "periodStart": "2026-12-15T05:00:00Z", "periodEnd": "2027-01-15T05:00:00Z", "allowance": 500, "used": 80,
  "reserved": 1}], "events": [{"requestId": "...", "state": "consumed", "at": "..."}]}` (events paged, 0038
  pagination). 422 `invalid_choice/meter`.

**Plan picker, quote and checkout**
- `POST /api/account/plan/quote` `{"plan": "BUSINESS", "interval": "year", "seats": 12, "warehouses": 3}` -> 200
```json
{"plan": "BUSINESS", "interval": "year", "seats": {"included": 10, "extra": 2}, "warehouses": {"included": 2, "extra": 1},
 "lines": [{"purpose": "base", "quantity": 1, "unit": "2490.00", "amount": "2490.00"},
           {"purpose": "seat", "quantity": 2, "unit": "200.00", "amount": "400.00"},
           {"purpose": "warehouse", "quantity": 1, "unit": "390.00", "amount": "390.00"}],
 "subtotal": "3280.00", "taxes": [{"code": "GST", "rate": "5.000", "amount": "164.00"},
                                  {"code": "QST", "rate": "9.975", "amount": "327.18"}],
 "total": "3771.18", "dueToday": "3771.18", "renewal": {"amount": "3771.18", "at": "2027-12-22T05:00:00Z"},
 "quoteId": "q_7f3c..."}
```
  422 `invalid_choice/plan` (Free, Enterprise, unknown, not self-service), `invalid_choice/interval`,
  `invalid_value/seats` (below included or negative), `invalid_value/warehouses`, `not_sold/seats` (Free),
  `not_sold/warehouses` (Free, Team). The quote is valid 30 minutes.
- `POST /api/account/plan/checkout` `{"quoteId": "q_7f3c..."}` -> 201 `{"checkoutId": "5b1e...",
  "url": "https://checkout.stripe.com/c/pay/cs_test_..."}`. 409 `subscription_exists` (already on a paid tier: use
  change), `checkout_open` (detail = the open checkout); 422 `invalid_value/quoteId` (unknown or expired); 503
  `billing_not_configured`, `billing_unavailable`. Return pages `#/account/plan?checkout=success|cancel`;
  `GET /api/account/plan/checkout/<id>` -> `{"status": "open|completed|expired|cancelled", "applied": false}` (the
  page polls until the webhook applied it).
- `POST /api/account/plan/change/preview` `{"plan": "BUSINESS", "interval": "month", "seats": 10, "warehouses": 2}` ->
  200 `{"kind": "upgrade", "effective": "now", "prorationToday": "113.42", "taxes": [...], "totalToday": "130.40",
  "nextRenewal": {"amount": "286.29", "at": "2027-01-15T05:00:00Z"}, "previewId": "p_91a..."}`; for a downgrade
  `{"kind": "downgrade", "effective": "2027-01-15T05:00:00Z", "excess": {"seats": {"keep": 5, "members": [{"userId": 8,
  "name": "Luc"}]}, "warehouses": {"keep": 1, "items": [{"id": 3, "code": "W2"}]}}, "previewId": "p_..."}`.
- `POST /api/account/plan/change` `{"previewId": "p_91a...", "keepUserIds": [1, 4], "keepWarehouseIds": [1]}` -> 202
  `{"status": "pending_payment"}` (upgrade, applied by the webhook) or 200 `{"status": "scheduled",
  "effective": "..."}` (downgrade). 422 `invalid_value/previewId`, `required/keepUserIds` (downgrade over the limit),
  `invalid_value/keepUserIds` (count or owner missing); 409 `change_pending`.
- `DELETE /api/account/plan/pending-change` -> 204. `POST /api/account/plan/cancel` `{"confirm": true}` -> 200
  `{"cancelAt": "2027-01-15T05:00:00Z"}`; `POST /api/account/plan/resume` -> 200 (before term end). 409
  `not_cancellable` (Free, trial, Enterprise).
- `POST /api/account/packs` `{"confirm": true}` -> 201 `{"url": "https://checkout.stripe.com/..."}`; 422
  `required/confirm`; 409 `not_sold/run_pack` (Free: `detail.plans = ["TEAM"]`, trial). Same shape for
  `POST /api/account/onboarding-purchase`.
- `POST /api/account/billing-portal` -> 200 `{"url": "https://billing.stripe.com/p/session/..."}`; 409
  `no_customer`.
- `POST /api/account/enterprise-inquiry` `{"message", "seats", "warehouses", "companies", "phone"?}` -> 202 (mail to
  the operator, no billing; QA-39). 422 `required/message`.

**Trial**
- `POST /api/account/trial` `{}` -> 201 `{"plan": "BUSINESS", "status": "trialing", "startedAt": "2026-12-22T15:04:00Z",
  "endsAt": "2027-01-21T15:04:00Z", "aiRuns": {"allowance": 30, "used": 0}}`. 409 `trial_used`, `not_free` (paid tier
  or open checkout); 403 `forbidden` (not the owner).

**Webhook**
- `POST /api/billing/stripe/webhook` (raw body, header `Stripe-Signature`) -> 200 `{"received": true}` (also replays
  and stale events); 400 `invalid_signature`; 503 `billing_not_configured`.

**Console (platform operator, module 06)**
- `GET|PUT /api/platform/settings/stripe` -> `{"enabled": true, "mode": "test", "publishableKey": "pk_test_...",
  "hasSecretKey": true, "hasWebhookSecret": true, "currency": "CAD", "webhookUrl": "https://.../api/billing/stripe/webhook"}`;
  PUT `{enabled, mode, publishableKey, secretKey?, webhookSecret?, currency}` (omitted secret = keep). 422
  `invalid_value/secretKey` (prefix does not match mode), `invalid_choice/mode|currency`; 503 `secrets_unavailable`
  (`ERP_SECRETS_KEY` missing). `POST /api/platform/settings/stripe/test` -> 200 `{"ok": true, "account": "acct_..."}`
  or 502 `stripe_error` (detail = Stripe's message).
- `GET|PUT /api/platform/settings/seller` `{legalName, address, gstNumber, qstNumber}`; 422 `invalid_value/gstNumber`
  (`^\d{9}RT\d{4}$`), `invalid_value/qstNumber` (`^\d{10}TQ\d{4}$`).
- `GET|POST /api/platform/catalog/categories`, `PUT /api/platform/catalog/categories/<code>`; same for `modules/<id>`
  (no POST: the 42 ids are fixed; PUT release status, names, dependencies, category) and `features/<key>`. 409
  `version_conflict` (body carries `version`), 422 `invalid_choice/releaseStatus`, `invalid_value/dependsOn` (cycle),
  `internal_module` (06 in a plan).
- `GET|POST /api/platform/plans/<id>/versions`, `PUT /api/platform/plans/<id>/versions/<v>` (draft only: features and
  prices), `POST .../versions/<v>/publish` -> 200; 409 `not_draft`, `missing_price` (self-service tier without a base
  price for each interval).
- `POST /api/platform/stripe/sync-prices` -> 200 `{"created": 4, "found": 18, "errors": []}`.
- `GET /api/platform/companies?plan=&status=` and `GET /api/platform/companies/<id>/billing` (subscription, items,
  trial, buckets, Stripe ids, events). `POST /api/platform/companies/<id>/usage-adjust` `{meter, delta, reason}` ->
  200 (audited); 422 `required/reason`. `POST /api/platform/companies/<id>/enterprise` (signed entitlements: plan
  version, prices, `maxCompanies`) -> 201.
- `GET /api/platform/billing-events?status=failed|stale`, `POST /api/platform/billing-events/<id>/retry` -> 200;
  `POST /api/platform/billing/reconcile` -> 202 (runs the daily job now).
- `GET /api/platform/usage?period=2027-01` (per company and meter), `GET|PUT /api/platform/costs/<YYYY-MM>`
  `{hosting, mail, stripeFees, ai}` (strings).

### 15. Migration path (expand -> backfill -> contract)
1. **Expand** (M1, M2): new tables and nullable columns; CHECKs on the new lists; RLS policies on every new table
   with `company_id` (`usage_*`, `trial_history`, `subscription_items` through the subscription, `purchases`,
   `checkout_sessions`); global tables (`catalog_*`, `plan_versions`, `plan_features`, `billing_events`) readable by
   all, written by the platform owner.
2. **Backfill** (M3, in the migration, idempotent): `plan_modules` / `plan_limits` -> version 1 of each plan in
   `plan_features`; existing `account_subscriptions` -> `kind = 'legacy'`, `company_id` = the account's main company;
   every company gets a Free subscription; `user_companies` rows for `all_companies` users with `kind = 'internal'`;
   `companies.country = 'CA'`. Then `company_id` NOT NULL for `tier` / `trial` (CHECK).
3. **Contract** (M4, after T4 ships and the old reads are gone): drop `plan_modules`, `plan_limits`, the `max_*`
   catalog of `core/modules.py` and `module_locked`.
Migration numbers M1-M4 are handed out by the orchestrator in the wave plan (next free after `0047` and the Sales
migrations of 0039).

### 16. Task breakdown
| Task | Content | Agent | Migration | QA closed |
|---|---|---|---|---|
| T0 | 422 for validation across `/api/*` (`core/errors.py`, tests, API docs, front-end error handling) | powererp-developer | - | contract for all |
| T1 | Registry + plan versions + plan features + price columns; design review of indexes / CHECKs | database-optimizer (review), powererp-developer | M1 | - |
| T2 | Subscriptions per company, items, memberships, trial, usage, purchases, checkout, billing events, onboarding columns; backfill; later the contract step | powererp-developer | M2, M3, M4 | - |
| T3 | Idempotent seed: 6 categories, 42 modules, features, 5 tiers, add-on / pack / onboarding prices, lookup keys; never replaces negotiated prices | powererp-developer | - | QA-29, QA-39 (data) |
| T4 | Capability service, gate moved onto features, `GET /api/account/capabilities`, exports, job recheck at execution, menu from capabilities | backend-architect (review), powererp-developer | - | QA-29, QA-38, QA-41 (order conversion denied) |
| T5 | Meters: buckets, atomic consume in quotes / invoices, contacts limit, periods and reset, upgrade carry-over, run reserve / finalize / release, packs bucket, stale job, 80% warning | powererp-developer | - | QA-26, QA-27, QA-31 (meter), QA-42 (counting), QA-48 (buckets) |
| T6 | Sign-up T7 of 0038 finished with Free at verify, invitation without company, onboarding steps and resume, needs / recommendation, first session, account export and closure | powererp-developer | - | QA-25 |
| T7 | Trial start / notices / expiry, Free fallback, seat suspension, read / export mode, purge clock change | powererp-developer | - | QA-28, QA-45 (subscription side) |
| T8 | Stripe settings (platform + seller), client wrapper with timeouts, sync prices, quote, checkout, webhook inbox, reconciliation job | backend-architect (review), powererp-developer | - | QA-30, QA-37 |
| T9 | Upgrade with proration, downgrade with selection, cancel / resume, dunning days 3 / 7 / 8, packs and onboarding purchases, billing portal, Enterprise inquiry | powererp-developer | - | QA-32, QA-33, QA-34, QA-35, QA-36, QA-48 |
| T10 | Screens: plan picker and comparison, checkout return, owner dashboard, trial banner and countdown, usage warnings, onboarding wizard, read-only badges (EN / FR) | frontend-developer | - | UI part of QA-25..QA-36 |
| T11 | Console: registry editors, plan versions, prices / lookup keys / sync, Stripe and seller settings, company billing, usage adjust, billing events, reconcile, costs | powererp-developer | - | QA-39 (operator side) |
| T12 | Automated suite QA-25..QA-39 with a mocked Stripe client (+ Stripe test clocks in a manual staging run), controlled clock, mail sink; QA-40 end to end once the Sales work of 0039 is in | api-tester | - | QA-25..QA-40 |
| T13 | **Last:** Maestro integration (agent registry, plan agents, run endpoints on the T5 meter, `agent_runs` with reported cost, approvals) in its own decision | backend-architect, powererp-developer | later | QA-31, QA-41..QA-48 |

Order: T0 and T1 + T2 first (T0 is independent); then T3, T4, T5, T6 in parallel (owners of shared files:
`core/permissions.py` and `static/js/routes.js` belong to T4); then T7, T8; then T9, T10, T11 in parallel; T12 runs
with each wave and in full at the end; T13 after everything else, as the client asked.

#### Implementation notes (wave 4: T1 + T2, migrations 0051 and 0052)
Departures from section 3 and choices made while building; later tasks follow them.
- **The 0038 code reads only legacy rows.** `billing/repository.py` and `core/entitlements.py` read
  `account_subscriptions` with `kind = 'legacy'` only, and events with `company_id IS NULL`; `plans()` hides the ranked
  v2 tiers (`kind = 'tier'` with a `tier_rank`) and loads only `billing = 'recurring'` prices, so a one-time price
  (NULL interval) never reaches the 0038 screens. T4 drops these filters when the 0038 reads go (contract step M4).
- **User-id foreign keys instead of name columns:** `requested_by_id`, `started_by_id`, `confirmed_by_id`,
  `published_by_id`, `catalog_history.changed_by_id`, `usage_events.user_id` (ON DELETE SET NULL), so they stay out
  of the privacy `USER_COLUMNS`.
- **`subscription_items` has its own `company_id`** (NOT NULL, under RLS) with a composite FK to
  `account_subscriptions (company_id, id)`; its unique key is `(company_id, subscription_id, purpose)`.
- **Legacy plan contents** become features `legacy.module.<key>` / `legacy.limit.<key>` on a published version 1 of
  every plan; they are not mapped onto the v2 keys.
- **Free rows from the backfill are unpinned:** `plan_version_id` NULL means "follow the published FREE version"; T3
  attaches them when it fills FREE. Closed accounts get no Free row.
- **`companies.onboarding_step` defaults to `'done'`**: sign-up (T6) sets it and creates the Free row itself.
- **One-time prices:** `plan_prices.interval_unit` / `interval_count` are NULL exactly when `billing = one_time`; the
  seed must pass NULL explicitly (the server default of `interval_count` is 1, which breaks the CHECK).
- **Seats:** users with `all_companies` created or edited after 0052 get no `user_companies` row (auth `set_access`
  deletes them); seat counting must add these rows or count those users, and join on `users.active`.
- **Tests:** `account_subscriptions`, `subscription_events` and `billing_events` are in `UNSCOPED_TABLES` of
  `tests/conftest.py` (account or platform tables with a nullable `company_id`, not under RLS).
- **Migration chain of wave 4:** 0050 -> 0051 -> 0052 -> 0053 -> 0054 -> 0055 -> 0056 (linear, one head).

#### Implementation notes (wave 5: T3, T4, T5, T6, T7 and the CRM screens; migration 0058)
Departures from the sections above and choices made while building; later tasks follow them.

**T3 seed (`powererp/seed/registry.py`, run at app start by `modules/capabilities`)**
- Idempotent; never touches a negotiated price (`account_id` set) nor a published version; operator edits survive a
  re-run. Every price has a lookup key (`business_base_month_v1`); add-ons: `run_pack` 29, onboarding 490 / 1990 /
  5000. Migration 0051's downgrade deletes the seed's one-time prices first (lookup key set, no account).
- The features snapshot of `plan_versions` / `account_subscriptions.features` is `{feature_key: value}`: `-1` =
  unlimited, `null` = an access feature (present = included); a key absent is not included.
- Free rows are pinned to the published FREE version: the 0052 backfill rows by the seed at start-up, the rows of
  sign-up (T6) and of a trial's expiry (T7) on insert. NULL is kept only when no FREE version is published.
- **Agent Keys per plan (client answer, wave 5 fixes):** the limit is `limit.agent_keys` of the plan version, a
  value the operator sets like the other limits (-1 = unlimited); the seed's 2 / 2 / 5 / 10 are only defaults. When
  the company's tier sets it, `capabilities.legacy_limit` answers the tier's number (no longer the larger of it and
  the 0038 default `max_agent_keys` 2, which would hide a lower value); a live 0038 plan still raises it
  (`Capabilities.limit`). The 409 keeps its field `max_agent_keys` (API contract). There is no operator API to edit
  a tier's plan version yet: that is T11 (registry editors, plan versions), which must expose the limit and quota
  values, `limit.agent_keys` included. Module 42 and its quota / limit features are unreleased until T13.
- **Naming settled (wave 5 fixes):** the key is `sales.pricing_advanced` everywhere (0041 §12.1, the seed,
  `SCREEN_FEATURES`); section 2 said `sales.advanced_pricing` and was corrected. It is API contract (error `field`,
  capabilities body, `?feature=` links).

**T4 capability service (`powererp/core/capabilities.py`, `GET /api/account/capabilities`)**
- One decision function (`Capabilities.decide`); the request gate (`entitlements.gate` -> `capabilities.enforce`)
  allows a call when the company's tier opens the feature OR a legacy 0038 subscription opens its module; an
  unreleased or internal (06) feature never. `ERP_TENANCY=single`: no gate, no meter.
- `POWERWARE_FEATURE` is `module.41` (External API and integrations, Business), as section 2 says (wave 5 fixes; it
  was `module.20`, same tier). A legacy plan opens the feeds through the `ap` module as before. The Agent Key routes
  stay in the account area (no plan gate); their number is `limit.agent_keys`.
- The quote conversion route must add `ENDPOINT_FEATURES["sales.quote_convert"] = "sales.orders"` when it lands
  (QA-41 is tested today with a stand-in route).
- **Legacy 0038 plans on the service checks (wave 5 fixes):** `Capabilities.legacy` holds the account's 0038
  subscriptions (`entitlements.of_account`). `check()` / `allows()` open an access feature when a live legacy plan
  opens one of its modules (`permissions.legacy_modules_of`: the modules of its screens and routes; `master` only
  when no other module answers, so the suppliers screen does not make a master-only plan open Purchasing).
  `limit()` / `check_limit()` take the larger of the tier's number and the 0038 one (`seats` <- `max_users`,
  `branches` / `companies` / `agent_keys` <- `max_*`); a limit 0038 never had (warehouses, contacts) is unlimited
  under a live legacy plan, `ai_agents` stays the tier's. `allowance()`: no quota on quotes / invoices when the
  legacy plan opens `quotes` / `sales`. A legacy plan in its read window lifts no number. The request gate
  (`enforce`, `screen_access`) and the `features` of the capabilities body stay tier-only (`legacy=False`): the gate
  knows the exact module of the call and the menu's `screens` already add the legacy plans.
- The tests' `plan_tier` fixture no longer adds a 0038 "gate" plan (it would now lift every number); its versions
  carry the seeded tier's features under those asked. `give_seats(company, n)` (tests/conftest.py) gives a company
  seats for the tests of users and invitations.
- `of_company()` reloads the registry per request (about 7-9 queries); a process cache invalidated on publish is a
  later optimisation. `check_limit` locks the company row; account-wide limits (companies, agent keys) should lock
  the account row.

**T5 meters (`powererp/modules/usage`, container `"usage"`)**
- Usage is its own module, registered right after the shared foundations (before sales and CRM, which count).
- Integration: the usage service is the capability service's `QuotaMeter` (`state` reads the period without
  creating buckets; `ensure_available` is the pre-check) and its `"contacts"` counter
  (`capabilities.register_meter` / `register_counter`, in `modules/usage/__init__.py`). The plan numbers it uses
  (allowances, `limit.contacts`) are read through `capabilities.of_company()`; it keeps its own periods and the
  atomic conditional UPDATE.
- The 80% flag is computed on read; the outbox event `usage.warning` is written once, when a unit crosses 80% (the
  handler only logs until T10 replaces it).
- Both 409 answers (`quota_exhausted`, `limit_reached`) of the meters add `detail.plans` (the cheapest tier that lifts
  the limit). Upgrade carry-over: same anchor -> the bucket's allowance is raised; new anchor -> the units used of
  the free / paid buckets of the moment are carried; a trial's never.
- **Contacts (client answer, wave 5 fixes):** `limit.contacts` counts each non-archived customer's contacts, and 1
  for a customer without contact (the customer itself counts), plus the open active leads with no customer (0041
  §2.2). `CustomerStore.active_contacts` counts `greatest(1, contacts)` per active customer; a customer save checks
  the difference (`max(1, contacts)` when active, a new customer against nothing), under the company lock of
  `usage.check_limit`. `/api/account/usage` and the capabilities body show the same count.

**T6 sign-up and onboarding (`modules/signup`, `modules/account`; migration 0058)**
- Mailed links stay `<ERP_PUBLIC_URL>/signup.html#verify=<token>` (like `#invite=` / `#reset=`); `/signup*`,
  `/verify`, `/invite`, `/reset-password`, `/legal/*` and `/signup.html` serve `static/signup.html`.
- Verify creates the Free subscription (pinned, see T3) and the event `free_started`; a repeated token answers the
  same body (QA-25) through `signup_requests.user_id` (0058).
- The new company's code is made from its name (letters and digits, upper case, max 10, `CO` when empty); its main
  branch has the same code; never `MAIN`.
- The plan recommendation is code (`modules/account/recommend.py`), a suggestion only, never a purchase.
- Onboarding columns are on `companies` (0058: `lang`, `needs`, `first_session`); the step only moves forward; the
  demo first session is chosen once (409 `already_chosen`).
- Exports: `ERP_EXPORT_DIR` (default `instance/exports`), kept 7 days; one xlsx per table + `data.json` +
  `account.json`.
- **Purge (section 8):** `account.purge` (daily) is the only job that mails the inactivity notices and purges.
  Exempt: operator accounts and accounts with a paid live tier (manual or stripe; a trial is not paid). Notices are
  de-duplicated through audit events `purge_notice`; a purge never happens without the last notice sent at least
  that many days before. The trial module's `account.inactivity` job only keeps `accounts.purge_after` (shown in
  My plan) and sends nothing (integration of wave 5: two jobs sent two notices).

**T7 trial and seats (`modules/trial`)**
- The trial plan is the lowest-ranked active tier with `trial_eligible` and `trial_days > 0` and a published
  version; none: 409 `trial_unavailable`. The trial row's `features` copy the version's with the trial terms (10
  seats, 2 warehouses, agents A1-A6, `trial.ai_runs_total` 30, no `quota.ai_runs_month`).
- At expiry the trial row is `expired`, the capability service answers its features `read` with reason
  `trial_expired` for `readonly_days` (QA-28 now runs against it); a new Free row (event `free_started`); seats
  over the Free limit suspended (reason `trial_expired`); the owner always keeps a seat, the others by most recent
  sign-in. A paid tier already live sets the outcome `converted` but leaves the trial row as is: T8 must end it.
- Owner = the oldest active administrator of the account. **Starting the trial and choosing the seats (PUT) are the
  owner's only (wave 5 fixes):** another administrator gets 403 `forbidden` / field `owner`
  (`trial.service.owner_only`). There is no `billing.manage` permission in the catalog yet; when it is added it opens
  these two too. Reading the seats stays open to the administrators.
- The seat limit is asked to the capability service first (`SeatService.capability_limit`), the trial module's own
  reading only when the live tier does not set `limit.seats`.
- Suspension reasons: `trial_expired` (shows "choiceNeeded") and `seat_limit` (owner's choice). The ended Free row
  is `cancelled` (event `replaced`). The trial job runs hourly (section 5 says daily: more precise, same effect).
- **Seats are checked (wave 5 fixes)** with `capabilities.check_limit(company, "seats")`, each company in its own
  tenant (row-level security): user creation / invitation (SaaS creates by invitation), re-activation, and an edit
  that gives an active user a company where it holds no seat (`UserService._check_new_seats`, the companies of
  `UserRepository.seat_companies`); a suspended seat is never counted nor given back here. Invitation acceptance
  checks the seat already counted (`adding=0`): over a plan that shrank since (a trial ended), 409
  `limit_reached` / `seats`, the link stays open. A Free company (1 seat) therefore invites nobody.
- Not wired yet: the two purge settings on the console screen (T11).
- The in-app notice is the `notice` field of `GET /api/account/trial`; there is no notification table.

**SaaS start-up on an empty database (wave 5 fixes)**
- In SaaS there is no default tenant: `create_app` runs the start-up (seed, demo data, first administrator) inside
  `tenant.use(tenant.first_company_id())`, the platform's own company, as a single-client server uses its only one.
- `AuthService.ensure_admin` in SaaS creates the first administrator in the platform's own account (the first one)
  with `ERP_ADMIN_EMAIL` (verified) and the platform operator role, only while that account has no user; without
  `ERP_ADMIN_EMAIL` it creates nobody and logs how to (`flask platform-operator <e-mail> --create`).
  `tests/test_saas_startup.py` starts the app in a child process on a fresh copy of the migrated template.
- `docker/README.md` "SaaS mode" lists the variables; `docker/docker-compose.yml` passes `ERP_ADMIN_EMAIL`,
  `ERP_SECRETS_KEY`, `ERP_PUBLIC_URL`, `ERP_SIGNUP`. The sign-up still needs a platform mail sender (SMTP with
  STARTTLS / SSL, or SES: `ERP_MAIL_FILE_DIR` is ignored in SaaS) and the two published policies.
- Single mode: `company.name` of `GET /api/account/capabilities` is the company's name (it was null).

**Integration (wave 5)**
- Migration chain: 0056 -> 0058 (no 0057 or 0059 this wave), one head.
- `platform_settings.inactive_purge_notice_days()` returns a list (largest first, each 1..3650, `[30, 7]` when unset
  or empty); one key, `platform.inactive_purge_notice_days`.
- The role with `crm.pipeline` reads the `customers` lookup (the lead form's customer field).
- Demo without SMTP: `ERP_MAIL_FILE_DIR` is honoured in SaaS mode only with `ERP_ENV=development`
  (`config.is_development()`): every platform-sender mail is written as an `.eml` there, `platform_ready()` counts it
  as configured (sign-up, invite, reset answer no 503), and the start-up logs a warning that no mail is sent. Unset
  or any other `ERP_ENV` (production): ignored in SaaS, as before. A company's own server still sends itself.

**Wave 6 (task E): the stored owner, the seats of a company added, demo follow-ups (migration 0063)**
- **Owner stored:** `accounts.owner_user_id` (migration 0063; down_revision 0062 after the wave 6 integration), set by the sign-up verification
  and backfilled with the account's oldest active user with an active administrator role. **No foreign key** on
  purpose: users already reference accounts and a cycle would break `Base.metadata.sorted_tables` (purge, exports,
  company copy, the tests' snapshot). `TrialRepository.owner_id` reads the stored owner while it is an active
  administrator of the account, else (null, or that user is gone) the oldest active administrator, as before.
- **Owner-only actions** (`trial.service.owner_only`, 403 `forbidden`/`owner`): start the trial, choose the seats,
  hand the account over. `GET /api/account/owner` (every user: `{owner: {userId, name}, isOwner}`) and
  `POST /api/account/owner {userId}` (the owner, a person: `TRIAL_OWNER_ENDPOINTS`): the target must be an active
  user of the account with an active administrator role and a usable password (422 `invalid_value`/`userId`, detail
  `not_admin` / `already_owner`; 422 `unknown_ref` for another account's or an unknown user). The account row is
  locked, then the caller is checked as the owner again. Audited in the request's transaction: security event
  `owner_transferred`, details `{from, to}`. The previous owner stays an administrator. `GET /api/account/trial`
  also answers `owner` and `isOwner`. SaaS only (404 on a single-client server).
- **Owner protection** (SaaS only; `UserService(owner=...)` wired to the container's `"owners"`): the owner cannot be
  switched off (409 `owner_protected`/`active`), lose the administrator role (409 `owner_protected`/`role`) or be
  deleted (409 `owner_protected`), whoever asks, the owner included: the owner hands the account over first. Checked
  after `last_admin` (that answer is unchanged). Not covered: a change of the ADMIN role itself (the role's
  `is_admin` is fixed for ADMIN).
- **A company added** (`POST /api/companies`, or `PUT` reactivating one; SaaS only): it starts on Free when it has
  no live tier (`TrialService.start_free`, event `free_started` with `{"after": "company_added"}`: section 4 "each
  extra company starts on Free"), then `capabilities.check_limit(company, "seats", adding=0)` in its tenant: the
  users of every company (`all_companies`, active) count there at once; over `limit.seats`, 409 `limit_reached`/
  `seats` (detail `{limit, used}`) and the request rolls back (no company).
- **"Demo ERP" banner:** `GET /api/auth/me` answers `demoData` (account module): always true on a single-client
  server (as before); in SaaS true only for a company whose onboarding first session was the demo
  (`companies.first_session = 'demo'`). A SaaS customer's own data and the platform operator's company show no
  banner. The System settings reset of a SaaS company does not set it (not tracked).
- **Screens:** My plan shows Start trial and the seat choice to the owner only (`isOwner`), the owner's name to the
  others; the login page shows "Create an account" (`/signup`) when `GET /api/public/config` answers `signup: true`
  (`static/js/signup-link.js`). Layout (decision 0032): `styles.css` gives a gap to a button or `.form-actions` row
  after `.form-grid` / `.field` / `.table-wrap` in every form, keeps a `.badge` in a field at its own width, and drops
  the margin of the first / last child of `.card-body`; Platform > Settings puts its mail sender fields two a row and
  its test card inside the form above Save. Not done: the transfer has no screen yet (API only).

**Integration (wave 6)**
- Migration chain: 0058 -> 0059 -> 0060 -> 0061 -> 0062 -> 0063, one head (0063 now revises 0062, not 0058);
  upgrade / downgrade base / upgrade and `alembic check` pass on a scratch database.
- `permissions.ENDPOINT_FEATURE_PREFIXES` names the real CRM blueprints of wave 6 (see 0041 §15, wave 6 notes).
- `tests/js/crm-import.test.mjs` joined the node list of `CONTRIBUTING.md` and the CI; `tests/js/help.test.mjs`
  `PENDING` is empty again (the CRM import, duplicates and report pages exist).
- Review follow-ups done (wave 6 fixes): `UserService.update` / `delete` lock the account row (SaaS) before the
  owner check, so a transfer runs before or after, never in between; only the owner changes the owner's e-mail or
  password (409 `owner_protected`/`email`, `owner_protected`/`password`; an Agent Key is never the owner; the owner's
  own change and its "forgot password" stay open); a company added with no Free plan in the catalog is created
  without a tier row (the account's 0038 limits apply to it, `capabilities`: no tier) instead of 409
  `trial_unavailable`; the company mail screen has its test card inside the form and Save at its end.
- Still open: the demo banner follows `first_session`, not the data (the operator's company never shows it):
  confirm with the client.

## Rejected alternatives
- **Keep 0038's a-la-carte, account-scoped, no-free model:** replaced by the client's v2 spec (answer 1).
- **Subscription per account covering all its companies:** the spec bills per company; one tier per company keeps
  seats, warehouses and usage simple and makes multi-company an Enterprise item.
- **Trial run by Stripe (`trial_period_days`):** needs a customer and usually a card; the spec wants no card and a
  fall back to Free without any Stripe object.
- **Meters by counting documents (`SELECT count(*)`):** races at the last unit and would give units back on deletion;
  the conditional `UPDATE` with a CHECK is atomic and never negative.
- **Granting rights on the Checkout redirect:** the redirect can be forged or lost; only a verified, re-read webhook
  (or the reconciliation) grants paid rights.
- **Stripe price ids sent by the browser / stored per mode:** allowlisted lookup keys resolved on the server work in
  test and live without copying ids.
- **Stripe keys in env:** the client asked for the AgriBridge way (operator settings, encrypted secrets); env keeps
  only `ERP_SECRETS_KEY`.
- **Registry in code only:** the client wants the operator to change plans, modules and features without a release.
- **Combining limits across several tier subscriptions (0038):** one tier per company plus items.

## Consequences
- New code asks `capabilities` (never reads subscriptions or `plan_features` directly); a background job and an
  agent action recheck at execution; a new screen sets a feature key, not a module key.
- A document write that is metered calls the meter **inside** its transaction; a quote revision never counts.
- Every new table follows 0038 (company_id, index leading with it, RLS). Money stays NUMERIC, half up (0004).
- Validation errors are 422 everywhere: tests and screens that expect 400 change in T0.
- Billing secrets live only encrypted in `settings`; losing `ERP_SECRETS_KEY` means entering the Stripe keys again.
- The seed is the only way commercial numbers reach a new database; a change of price or allowance is a new plan
  version / price row, never an edit of a published one.
- Single-tenant deployments see no change.

## Open questions (client)
1. Stripe Tax (automatic, extra fee) or app-computed GST / QST with Stripe Tax Rates (proposed)?
2. ~~Warehouses on Free and Team~~ Answered 2026-12-22: every plan has its own warehouse limit, set by the operator
   in the plan (`limit.warehouses`); the seed uses 1 for Free and Team.
3. ~~Purge clock~~ Answered 2026-12-22: closure request, or 365 days without any login with notices 30 and 7 days
   before; both periods configurable in the platform settings (section 8).
4. ~~Seats kept after a trial or a downgrade~~ Answered 2026-12-22: the owner always stays; the others are suspended,
   not deleted; the owner picks who keeps a seat within the new limit; suspended members return when the company
   pays again.
