# 0039 - CRM module (leads, pipeline, activities, e-mail) and sales quotations / orders

- **Status:** Accepted (2026-12-21); Superseded in part by 0041 (quotes / orders, section 3; parts of sections 1, 5, 6); Superseded in part by 0043 (web form 2.4, assignment 2.7, scoring 2.8)
- **Date:** 2026-12-21
- **Decided by:** user (client request: a complete CRM, comparable to Odoo CRM Community, sold as the paid module
  "crm" of the online SaaS), database-optimizer (design draft)

## Context
PowerERP has customers (with ship-to addresses and contacts), price lists, the PriceResolver and sales invoices
(draft / posted, credit notes, decisions 0013 and 0017), but no CRM and no quotation or order: the menu entries
`crm.contacts`, `crm.opportunities`, `sales.quotes`, `sales.orders` are disabled placeholders. The client wants to sell
a CRM module to other companies, at the level of Odoo CRM Community, and the CRM needs quotations and orders to close
an opportunity. Decision 0038 (written in parallel) defines the SaaS accounts, companies, branches and plans.
The market is Canada, Quebec first: personal information under Law 25, commercial e-mail under CASL (Canada's
anti-spam law), customer-facing texts under the Charter of the French language (Bill 96).

## Decision

### 1. Scope columns, plans, languages
Every new table has `company_id BIGINT NOT NULL` (FK `companies.id`), and every business key is unique per
`(company_id, lower(code))` as the TableSpec tables do (`powererp/models/master.py`). **The exact definition of these
columns (type, FK, index, how the current company / branch is chosen) follows decision 0038**; where this decision
and 0038 differ, 0038 wins. Every index below starts with `company_id`: every query of the module is filtered by it.

`branch_id` (FK `branches.id`, 0038):
- `sales_orders`: **NOT NULL**, like `sales_invoices` (an order is shipped and invoiced by one branch; default the
  branch of its warehouse, else the user's current branch). An invoice made from an order takes the order's branch.
- `crm_leads`: **nullable**. Leads arrive through company-wide channels (web form, team e-mail address, import)
  before anyone decides which branch serves them; forcing a branch would mean a fake default and hide the lead from
  the right branch's sub-users. It is filled from the team (`crm_teams.branch_id`, nullable) or by the salesperson,
  and is set (required) when an order is made from the opportunity. A lead with no branch is visible to every user
  of the company who may see CRM records (rule below).
- `activities`: **nullable**, copied from the record it belongs to (a customer has no branch).
- `crm_teams`: nullable `branch_id` (a team of one branch, or of the whole company).

Sub-users (0038: users limited to some companies / branches, `user_branches`): the tenant filter of 0038 runs first
(company, then `branch_id IN (user's branches)`, and for `crm_leads` / `activities` also `OR branch_id IS NULL`);
the record scope of section 5 (`own` / `team` / `all`) is then applied on top. Both are `AND`-ed in the repository,
so a sub-user with `all` still sees only its branches.

Plans (0038): two separately sold module keys, `crm` (the `crm.*` screens) and `quotes` (`sales.quotes`,
`sales.orders`, in the Sales menu; `MODULE_REQUIRES`: `quotes -> sales`, since an order is invoiced by
`sales_invoices`). The operator decides which plans include them. The opportunity's "New quotation" button shows only
when `quotes` is held. **When a plan ends, its module becomes read only**: reads, lists, reports, prints and exports
still work; every write of the module answers 403 `{"error": "module_read_only", "field": "crm"}` (or `quotes`);
the public routes of the module refuse the same way (web form, quotation acceptance page shows "no longer
available"); the background jobs of that module stop for that company (assignment, scoring, IMAP polling, outbox
sending; the IMAP poller keeps `last_uid`, so mail arriving meanwhile is read when the module is bought again; queued
mails are held and the ones older than 7 days at that time become `failed`). Each job checks the company's
entitlement before every run.

Languages (Bill 96): every customer-facing text exists in French: e-mail templates (`cSubjectFR` / `cBodyFR`
required, EN optional), the quotation / order print, the public quotation page, the web-to-lead snippet and its
answer. The customer's or lead's `cLang` chooses the version (`fr` when empty or when the EN version is missing).

Two kinds of tables:
- **TableSpec** (API field names, `cCode` -> `code`, children `<name>_<key>`): the masters and the documents with
  a screen (`powererp/models/crm.py`, `powererp/models/sales.py`). References to other records by code, like
  `sales_invoices.customer` today; users by user name (like `cUser`, `cPostedBy`).
- **Plain SQLAlchemy Core tables** (snake case, `res_model` + `res_id`): the generic tables any module will reuse
  (messages, attachments, followers, activities, e-mail), in `powererp/models/records.py` and `powererp/models/mail.py`.

### 2. CRM tables (`powererp/models/crm.py`, module `powererp/modules/crm/`)

**Leads and opportunities: one table `crm_leads` with `cType` (`lead`, `opportunity`).** Converting a lead is an
update of the same row: its number, chatter, activities, attachments and history stay; the pipeline, forecast and
win/loss reports read one table; duplicate detection and merge work across both. "Use leads" is a **per-team
setting** (`crm_teams.lUseLeads`, like Odoo), **default on**: web forms and incoming e-mail create unqualified
contacts that someone must qualify before they enter the pipeline. A small team turns it off and works with
opportunities only: what its channels create is then an opportunity in the first stage. Rejected: two tables (conversion would copy a row and move every
child, every report would `UNION`).

| Table | Key | Columns (API name, kind) |
|---|---|---|
| `crm_teams` | `cCode` | `cDescFR`, `cDescEN`, `cLeader` (user), `iSeq`, `lUseLeads` (default true), `branch_id` (nullable), `cAlias` (team part of the incoming address, unique per company when not empty, see 2.3), `cAssignDomain` (json filter, see 2.7), `lAssignEnabled`, `dMonthlyTarget`, `lActive` |
| `crm_teams_members` (child) | | `cUser`, `iCapacity` (leads per 30 days, 0 = none by the rules), `cAssignDomain` (json), `lPaused` (skipped by the rules), `lActive` |
| `crm_stages` | `(cTeam, cCode)`, `cTeam` empty = every team | `cDescFR`, `cDescEN`, `iSeq`, `lWon`, `lFold`, `cRequirements` (text shown on the card), `dDefaultProbability` |
| `crm_tags` | `cCode` | `cDescFR`, `cDescEN`, `iColor` |
| `crm_lost_reasons` | `cCode` | `cDescFR`, `cDescEN`, `lActive` |
| `utm_sources`, `utm_mediums`, `utm_campaigns` | `cCode` | `cDescFR`, `cDescEN`, `lActive` (generic: the future marketing module reuses them) |
| `crm_leads` | `iNo` (doc_sequences `CRM_LEAD`) | see below |
| `crm_leads_tags` (child) | | `cTag` |
| `crm_scoring_frequencies` | `(cTeam, cVariable, cValue)` | `dWon`, `dLost` (see 2.8) |
| `crm_capture_keys` | `cCode` | `cKeyHash` (sha-256, the key is shown once), `cKeyHint` (last 4), `cTeam`, `cSource`, `cMedium`, `cCampaign`, `cAllowedOrigins` (text, one per line), `iRatePerHour`, `lActive`, `dLastUsed` |

`crm_leads` fields:
- Identity: `iNo`, `cType`, `cName` (title), `cStatus` (`open`, `won`, `lost`), `lActive` (archived = false),
  `branch_id` (nullable, section 1).
- Pipeline: `cTeam`, `cStage`, `cSalesperson` (user name, empty = unassigned), `cPriority` (`0`..`3`), `iColor`.
- Customer: `cCustomer` (code of `customers`, empty for a prospect), `iContact` (id of `customers_contacts`, 0 = none).
- Prospect (used while `cCustomer` is empty, copied to the customer on conversion): `cPartnerName`, `cContactName`,
  `cTitle`, `cEmail`, `cPhone`, `cMobile`, `cWebsite`, `cAddress1`, `cAddress2`, `cCity`, `cProvince`, `cZipCode`,
  `cCountry`, `cLang`, `cFunction`.
- Consent (CASL, Canada): `cConsent` (`none`, `implied`, `express`), `dConsentDate`, `lOptOut`.
- Money: `dExpectedRevenue`, `cCurrency` (ISO, default the company's), `dRecurringRevenue`, `cRecurringPlan`
  (`""`, `monthly`, `yearly`).
- Probability: `dProbability` (what the reports use), `dAutoProbability` (computed, 2.8), `lProbabilityManual`
  (true once the user typed it; "back to automatic" sets it false and copies the automatic one).
- Marketing: `cSource`, `cMedium`, `cCampaign`, `cReferredBy`.
- Dates: `dExpectedClose` (date), `dCreated`, `cCreatedBy`, `dConverted` (lead -> opportunity), `dAssigned`,
  `dStageChanged`, `dLastActivity`, `dClosed` (won or lost), `cClosedBy`.
- Closing: `cLostReason`, `cCloseNote`.
- Duplicates (filled by the service, read only): `cEmailNorm` (lower, trimmed), `cPhoneNorm` (digits only, last 10),
  `iMergedInto` (0 = not merged).
- Description: `cNotes` (internal description; long texts go to the chatter).

Rules:
- `cStage` must be a stage of `cTeam` (or a stage for every team): `stage_not_in_team/cStage`.
- Moving to a stage with `lWon` sets `cStatus` won, `dProbability` 100, `dClosed`; leaving it reopens.
- Lost: `POST .../lose` with `cLostReason` (required when the company setting "lost reason required" is on) and
  `cCloseNote`: `cStatus` lost, `lActive` false, `dProbability` 0. Restore sets it back to open and active.
- Every status change locks the row first and checks the status on what it read (decision 0003).

Indexes (in the model file after `register_specs`, like `uq_sales_invoices_number`):
- `ix_crm_leads_board (company_id, team, stage) WHERE status = 'open' AND active` : the kanban and the pipeline report.
- `ix_crm_leads_salesperson (company_id, salesperson, status)` : "my pipeline" and the "own records" rule (section 5).
- `ix_crm_leads_branch (company_id, branch_id)` : the sub-user branch filter of 0038.
- `ix_crm_leads_close (company_id, expected_close) WHERE status = 'open' AND active` : the forecast.
- `ix_crm_leads_closed (company_id, closed_at) WHERE status <> 'open'` : win / loss.
- `ix_crm_leads_customer (company_id, lower(customer))` : the opportunities of a customer (customer form, delete check).
- `ix_crm_leads_email (company_id, email_norm) WHERE email_norm <> ''`, `ix_crm_leads_phone (company_id, phone_norm)
  WHERE phone_norm <> ''` : duplicates.
- `ix_crm_leads_partner_trgm GIN (lower(partner_name) gin_trgm_ops)` : similar company names (migration runs
  `CREATE EXTENSION IF NOT EXISTS pg_trgm`; available on RDS / Aurora PostgreSQL).
- `ix_crm_leads_unassigned (company_id, created) WHERE salesperson = '' AND status = 'open' AND active` : the
  assignment run.

Changes to existing tables (same migration):
- `customers`: `cSalesperson`, `cTeam` (defaults of new opportunities and orders).
- `customers_contacts`: `cMobile`, `cConsent`, `dConsentDate`, `lOptOut`.
- `roles`: `record_scope VARCHAR(10) NOT NULL DEFAULT 'own' CHECK IN ('own', 'team', 'all')` (section 5); the
  migration sets the roles that already exist to `all` (no change for today's users); a new role gets `own`.
- `company_profile`: `cCustomerPrefix` (e.g. `C-`, default `C-`), `iCustomerDigits` (default 5) for the customer
  code sequence (2.6).

#### 2.1 Chatter: generic messages, field history, attachments, followers (`powererp/models/records.py`)
For any record of any module, identified by `(res_model, res_id)` = (table name, `id` of the row). `res_id` is the
row id, not the business code, so renaming a code never orphans its history.

- `record_messages`: `id`, `company_id`, `res_model VARCHAR(40)`, `res_id BIGINT`, `kind` (`note` internal,
  `comment` sent to followers, `email_out`, `email_in`, `tracking`, `activity_done`, `system`), `subject`,
  `body_html` (sanitized on write: allow-list of tags, no script / style / on* attributes), `author_user`,
  `author_email`, `author_name`, `message_id VARCHAR(250)` (RFC Message-ID, unique per company when not empty),
  `in_reply_to`, `created_at TIMESTAMPTZ`.
  Index `(company_id, res_model, res_id, created_at DESC)`; unique `(company_id, message_id) WHERE message_id <> ''`.
- `record_message_changes`: `id`, `message_id` FK cascade, `field`, `label_key` (i18n key), `old_value`,
  `new_value` (text, formatted). A `TableSpec` declares `tracked=(fields...)`; `CrudService` and the document services
  call `RecordLog.track(model, id, before, after)` after a change: one `tracking` message with one row per changed
  field. CRM tracks stage, salesperson, team, expected revenue, probability, expected close, status, lost reason.
- `record_attachments`: `id`, `company_id`, `res_model`, `res_id`, `message_id` (nullable FK), `filename`, `mime`,
  `size_bytes`, `sha256`, `content BYTEA` (or `storage_key` once an object store in Canada is chosen), `created_by`,
  `created_at`. Index `(company_id, res_model, res_id)`. Storage per company is **unlimited for now** (0038
  `max_storage_mb` = -1); the service still sums `size_bytes` per company so the limit can be enforced later, and a
  technical cap of 25 MB per file protects the server.
- `record_followers`: `id`, `company_id`, `res_model`, `res_id`, `user_name` or `email`, unique per record and
  follower. The salesperson and the creator follow automatically; a `comment` is e-mailed to the followers.

Service interface (fixed here, so the tasks can work in parallel): `container.get("records")` with
`log(model, res_id, kind, body_html="", subject="", author=None, attachments=())`,
`track(model, res_id, before, after, fields)`, `timeline(model, res_id, page)`, `move(model, from_ids, to_id)`
(merge), `follow(model, res_id, user_name=None, email=None)`.

#### 2.2 Activities (`powererp/models/records.py`, generic, plain Core)
- `activity_types` (TableSpec, key `cCode`): `cDescFR`, `cDescEN`, `cCategory` (`call`, `meeting`, `todo`, `email`,
  `deadline`, `upload`), `iDelayDays`, `cDelayFrom` (`today`, `previous_deadline`), `cNextType` (chained activity),
  `cDefaultUser`, `cIcon`, `lActive`. Seeded with Call, Meeting, To-do, E-mail, Deadline (codes in EN, texts EN / FR).
- `activities`: `id`, `company_id`, `branch_id`, `res_model`, `res_id`, `type_code`, `summary`, `note_html`,
  `assigned_user`, `deadline DATE`, `starts_at`, `ends_at TIMESTAMPTZ` (meetings: the calendar), `all_day`, `location`,
  `status` (`open`, `done`, `cancelled`), `done_at`, `done_by`, `feedback`, `created_by`, `created_at`.
  Overdue / today / planned is computed against the business day (decision 0019), never stored.
  Marking done writes an `activity_done` message on the record (with the feedback) and creates the chained activity.
- `activities_attendees`: `activity_id` FK cascade, `user_name` or `email` + `name`, `response` (`needs_action`,
  `accepted`, `declined`).
- Indexes: `(company_id, assigned_user, deadline) WHERE status = 'open'` (my activities, overdue count),
  `(company_id, res_model, res_id)`, `(company_id, starts_at) WHERE starts_at IS NOT NULL` (calendar range),
  `(company_id, done_at) WHERE status = 'done'` (activity report).
- Calendar: `GET /api/activities?from=&to=&user=` returns the meetings and the dated activities of the range; a
  personal ICS feed (`/ics/<token>.ics`, token per user, revocable) lets Google / Outlook subscribe read only. Two-way
  sync is out of scope (section 4).

#### 2.3 E-mail (`powererp/models/mail.py`, module `powererp/modules/mail/`)
Two modes per company, chosen on the admin screen `admin.mail`:
- **Own servers**: the company enters its own SMTP and IMAP (its Microsoft 365, Google or hosting mailbox).
- **Platform default** (no company settings needed, what a company without its own servers uses): **configured by
  the operator in the platform settings, owned by decision 0038** (its settings screen): provider (`ses` or `smtp`),
  host / region, from address, the inbound IMAP catch-all mailbox and the team address domain, credentials encrypted
  with `ERP_SECRETS_KEY`. No domain is hard-coded; examples below use `example.com`. Sending:
  `From: "<company name> via PowerERP" <noreply@mail.example.com>` (the configured from address), `Reply-To` = the
  team address below or the salesperson's e-mail; SPF, DKIM, DMARC on that domain are the operator's setup (with
  SES, in the Canada (Central) region). Incoming: each team gets `<alias>.<company slug>@<configured domain>`
  (e.g. `sales.acme@in.example.com`), delivered to **the configured catch-all mailbox, read by the same IMAP
  poller**; the recipient is read from `Delivered-To` / `X-Original-To` (then `To` / `Cc`).
  **Not configured:** if a company has no own servers and the platform default is not configured either (or not
  for that part), sending fails with 503 `{"error": "mail_not_configured", "field": "smtp"}` (as in 0038) (the outbox keeps
  nothing; the screen says to configure e-mail in Administration > E-mail), and the team addresses on the platform
  domain are unavailable (the team form shows no address, `cAlias` stays usable for an own mailbox).
  Chosen over SES inbound (receipt rule -> S3 -> SNS): one code path for both modes (own and platform mail
  are routed the same way), no webhook endpoint to secure, and SES e-mail receiving is offered only in some AWS
  regions, which may not include a Canadian one (Law 25: data kept in Canada). SES inbound stays possible later as a
  second reader feeding the same routing if the volume needs it. The catch-all mailbox should be hosted in Canada.
  With the SES provider, bounces and complaints (SNS) mark the address: a complaint sets `lOptOut` (CASL).

- `mail_servers` (one per company, only in "own servers" mode): SMTP host, port, security (`starttls`, `ssl`), user,
  password, from address; IMAP host, port, user, password, folder, `poll_minutes`, `last_uid`, `last_poll_at`,
  `last_error`. Passwords encrypted with `ERP_SECRETS_KEY` (same as the platform settings of 0038), never returned
  by the API. The platform sender and mailbox are platform settings (0038), never per company.
- `mail_templates` (TableSpec, key `cCode`): `cModel` (`crm_leads`, `sales_orders`...), `cSubjectFR`, `cBodyFR`
  (required, Bill 96), `cSubjectEN`, `cBodyEN` (optional), Jinja2 `SandboxedEnvironment` with only the fields of the
  record view, `lAttachPdf`, `lActive`. The recipient's `cLang` chooses the version (section 1). Seeded FR / EN
  templates: quotation, order confirmation, lead acknowledgement.
- CASL: every template mail carries the sender's identification (company name, address from `company_profile`) and
  an unsubscribe link (`/u/<token>`, sets `lOptOut`, works for 60 days at least); sending a template to a lead or
  contact with `cConsent = none` or `lOptOut` is refused (`no_consent`), one-to-one replies to a message received
  stay allowed.
- `mail_outbox`: `id`, `company_id`, `res_model`, `res_id`, `message_id` (FK `record_messages`), `to`, `cc`,
  `subject`, `body_html`, `status` (`queued`, `sent`, `failed`), `attempts`, `next_try_at`, `last_error`,
  `created_at`, `sent_at`. Index `(next_try_at) WHERE status = 'queued'`. Sending writes the `email_out` message in
  the request transaction and queues; a worker thread sends after commit (retry 1 min, 5 min, 30 min, then failed).
  The sender is the company's own SMTP, else the platform default. To protect the platform domain's reputation the
  platform sender has a **per-company daily cap of 2,000 mails**, a platform setting of 0038 (unlimited for "own
  servers"); over it, the mails stay queued until the next day (`next_try_at`) and the admin mail screen shows it.
- **Incoming mail: IMAP polling**, by a thread started like the backup scheduler (`BackupService.start_scheduler`,
  one holder per deployment through the gunicorn lock; `MAIL_SCHEDULER=0` in tests): the company's own mailbox, or
  the platform catch-all (the company and team then come from the recipient address). Routing of each new message
  (UID above `last_uid`):
  1. `In-Reply-To` / `References` matches a `record_messages.message_id` of the company: `email_in` message on that
     record (attachments kept), the followers notified.
  2. Else the recipient is a team's address (own mailbox: local part = `cAlias`; platform: `<alias>.<company slug>`):
     a new lead of that team (an opportunity in the first stage if the team does not use leads), `cConsent` `implied`,
     `cName` = subject, `cEmail` / `cContactName` from `From`, the body as the first message, source `EMAIL`.
  3. Else kept in `mail_inbound_rejects` (`company_id`, `received_at`, `from`, `subject`, `reason`) for 30 days.
  Loop protection: ignore `Auto-Submitted` other than `no`, our own `Message-ID` domain, and more than 20 mails per
  hour from one sender.

#### 2.4 Web-to-lead capture
`POST /public/crm/leads` (outside `/api`, no session, CORS limited to `cAllowedOrigins`), header
`X-Capture-Key: <key>` (looked up by sha-256 in `crm_capture_keys`, which gives the company and the defaults).
Body: `cName`, `cContactName`, `cPartnerName`, `cEmail`, `cPhone`, `cNotes`, `cConsent`, plus the anti-spam fields.
Anti-spam: a honeypot field (`website_url` must be empty), a signed form timestamp (`ts` from
`GET /public/crm/form-token`, refused under 3 s or over 24 h), a rate limit per key (`iRatePerHour`) and per IP
(20 / hour, same mechanism as login throttling, decision 0014), lengths capped, at least an e-mail or a phone, HTML
stripped. Answer 201 `{"ok": true}` (never the lead number). The setup screen shows a copy-paste HTML form snippet.
A captcha service is out of scope.

#### 2.5 Duplicate detection and merge
- On create, convert and on demand (`GET /api/crm/leads/<no>/duplicates`): open or recent leads and customers /
  contacts with the same `cEmailNorm`, the same `cPhoneNorm`, or `similarity(lower(partner_name)) >= 0.6`
  (pg_trgm, uses the GIN index). Shown as a warning on the form; never blocks.
- Merge (`POST /api/crm/leads/merge` with 2 to 5 numbers): locks every row in ascending id order (decisions 0003,
  0018); the master is the opportunity with the highest stage, else the oldest; empty fields of the master are filled
  from the others in that order; tags united; the messages, activities, attachments and followers moved
  (`records.move`); the others get `iMergedInto`, `lActive` false and a `system` message. Cannot be undone.

#### 2.6 Conversion
`POST /api/crm/leads/<no>/convert` with `{"action": "create" | "link" | "none", "cCustomer": "...", "cTeam",
"cSalesperson"}`: `create` builds a customer and a contact from the prospect fields; `link` uses an existing one
(the duplicates suggest it); sets `cType` opportunity and `dConverted`. The lead's `cConsent`, `dConsentDate` and
`lOptOut` go to the contact.

Customer code: **automatic sequence per company** through `doc_sequences` doc type `CUSTOMER`, with the prefix and
digits of `company_profile` (`C-00001`). The conversion dialog (and the new-customer form) shows the next code as a
preview, editable; the number is taken only on save, under the `doc_sequences` row lock: if the field still holds
the preview (or is empty) the code is the next number then (a preview taken by someone else meanwhile moves on to
the next one); a typed code is kept as typed (unique per company, the usual error if it exists). Customers created
by import or the API keep their typed codes.

#### 2.7 Assignment rules
Run by the same scheduler thread every 15 minutes per company where some team has `lAssignEnabled`, and by
"Assign now" on the teams screen. For each team in `iSeq` order: open, active, unassigned leads without a team that
match the team domain go to the team; then, inside the team, each lead goes to the active, not paused member whose
domain matches and whose leads assigned in the last 30 days are under `iCapacity`, the one with the most capacity
left first (ties: alphabetical). Domains are JSON lists of `[field, operator, value]` over a fixed allow-list of lead
fields and operators (`=`, `!=`, `in`, `ilike`, `>=`, `<=`), translated to bound SQL parameters; never raw SQL.
Each assignment writes a tracking message.

#### 2.8 Predictive lead scoring
Naive Bayes as Odoo: `P(won | values) = P(won) x Π P(value | won) / (that + same for lost)`, per team.
- **Stored** in `crm_scoring_frequencies` (variables: stage, source, medium, country, province, lang, tag, email
  state, phone state; the company chooses which in its CRM settings).
- **Recompute:** nightly job per company, one transaction: `DELETE` the company's rows, then one
  `INSERT ... SELECT variable, value, count(*) FILTER (won), count(*) FILTER (lost) ... GROUP BY` over the closed
  leads since the setting "scoring start date"; then the open leads' `dAutoProbability` updated in batches of 1,000
  (and `dProbability` where `lProbabilityManual` is false). Incremental: won / lost adds 1 to the lead's rows
  (`INSERT ... ON CONFLICT DO UPDATE`); a write of a scoring field recomputes that lead only.
  With under 50 closed leads the automatic probability is the stage's `dDefaultProbability`.

#### 2.9 Reports (screen `crm.reports`)
Plain aggregate queries on the indexes above; volumes are per company (thousands to a few hundred thousand leads),
so **no materialized view** (a refresh per company per change costs more than the query and would be stale).
- Pipeline: count and sum of `dExpectedRevenue` and weighted revenue (`x dProbability / 100`) by team / stage /
  salesperson (`ix_crm_leads_board`).
- Forecast: weighted revenue by month of `dExpectedClose`, next 12 months, overdue bucket (`ix_crm_leads_close`).
- Win / loss: by month of `dClosed`, won count / amount, lost count by `cLostReason`, win rate, average days to
  close (`ix_crm_leads_closed`).
- Activities: done / overdue / planned by user and type (`activities` indexes).
- Every report filters by date, team, salesperson, source, branch, and exports to Excel (`powererp/core/spreadsheet`).
  Reconsider a materialized view only if `EXPLAIN ANALYZE` of a report passes 300 ms on real data.

### 3. Quotations and sales orders (`powererp/models/sales.py`, `powererp/modules/sales/orders.py`)
One table for both, like Odoo: a quotation is an order not yet confirmed.

- `sales_orders` (TableSpec, key `iNo`, internal number), number `cOrderNo` from `doc_sequences` doc type
  `SALES_ORDER` (prefix set in the company profile, e.g. `SO-`), given at creation (the quotation sent to the
  customer already carries it). Unique `(company_id, order_no) WHERE order_no <> ''`.
- Input fields: `cCustomer`, `iContact`, `cShipTo`, `dDate`, `dValidUntil`, `dCommitmentDate`, `cWarehouse`,
  `cCustomerPO`, `cLang`, `cTermCode`, `cTermDesc`, `cPriceList` (copied from the customer, may be changed in draft),
  `cSalesperson`, `cTeam`, `iOpportunity` (`crm_leads.iNo`, 0 = none), `cNotes`, `cTermsText` (terms printed),
  `branch_id` (NOT NULL, section 1). `cLang` (empty = the customer's, then `fr`) chooses the printed language and
  the e-mail template version (Bill 96).
- Extra (calculated / read only): `cStatus` (`draft`, `sent`, `confirmed`, `locked`, `cancelled`), `cInvoiceStatus`
  (`nothing`, `to_invoice`, `partial`, `invoiced`), `cCustomerName`, `cTaxGroup`, `dSubTotal`, `dDiscountTotal`,
  `dTaxTotal`, `dTotal`, `cUser`, `dCreated`, `dSent`, `dConfirmed`, `cConfirmedBy`, `dCancelled`, `cAcceptedName`,
  `dAccepted` (online acceptance, below), `cAccessToken` (hash), `snapshot` (json, decision 0017, set on confirm).
- Lines `sales_orders_lines`: `iSeq`, `cLineType` (`product`, `section`, `note`), `cProduct`, `cDescription`,
  `dQty`, `cUOM`, `dPrice`, `dDiscountPct`, `dNetPrice`, `dAmount`, `cTaxGroup`, `cPriceSource`, `dMinPriceWarn`,
  `cGL`, `cCC1`, `cCC2`, `cProject` (decision 0026), `dQtyInvoiced` (cache, see below).
- Taxes `sales_orders_taxes`: same shape as `sales_invoices_taxes`, strict calculation on save / confirm (0013).
- Indexes: `(company_id, status, date)`, `(company_id, lower(customer))`, `(company_id, opportunity)
  WHERE opportunity <> 0`, `(company_id, salesperson, status)`, `(company_id, branch_id, status)`.
  On the lines: `ix_sales_orders_lines_product (lower(product), parent_id)` (the committed quantity of a product).

From the PriceResolver (`powererp/modules/sales/pricing.py`, `price(customer, product, qty, uom, on=dDate)`), when a
line is added or its product / quantity / unit changes in a draft: `price` -> `dPrice`, the discount -> `dDiscountPct`,
`source` -> `cPriceSource`, and the minimum price -> `dMinPriceWarn` (a warning, as on the invoice). A typed price or
discount wins (`cPriceSource` `manual`). Confirming **freezes** them: they are never resolved again.

Flow and rules (every status change locks the order first, decision 0003):
- `draft` -> `sent` (`POST .../send`: the template e-mail with the PDF, or "mark as sent"), back to `draft` on edit.
- `confirm` (from draft or sent): customer active, at least one product line, taxes strict (0013), not past
  `dValidUntil` unless the setting allows; sets `dConfirmed`, the snapshot, `cInvoiceStatus` `to_invoice`; when
  `iOpportunity` is set, the opportunity (locked after the order) moves to the first won stage of its team (won,
  probability 100) and the order is logged on its chatter. Other open quotations of the same opportunity stay as
  they are.
- Online acceptance: the quotation e-mail carries a link `/q/<token>` (public page in the order's language with a
  FR / EN switch: the printed quotation, "Accept" with the typed name, "Decline" with a reason); accepting confirms it with `cAcceptedName` and `dAccepted`. No
  e-signature or payment service.
- `cancel` (draft, sent, or confirmed with nothing invoiced). `lock` / `unlock` (confirmed: no more changes).
- A confirmed order may change its quantities (not below `dQtyInvoiced`) and add lines; price of an added line is
  resolved at the order's date.
- **Stock, first delivery of the module: today's flow is kept.** The invoice takes the stock out when it is posted
  (doc type `SO`, as today); a confirmed order reserves nothing. The quantity of confirmed orders not yet invoiced is
  shown as "committed" (a query on the orders, `ix_sales_orders_lines_product`) in the stock screen and is a demand
  of the replenishment. **A delivery document (`sales.shipping`: pick, ship before invoicing, partial deliveries,
  stock reservation) is a later step with its own decision**; the order lines will then get `dQtyDelivered`, and the
  invoice from an order will take what was delivered instead of moving stock itself.

Invoicing from the order (partial):
- `POST /api/sales-orders/<no>/invoice` with `{"lines": [{"iLine": 1, "dQty": "4"}...]}` (empty = everything left)
  creates a **draft** `sales_invoices` with header `cOrderNo` and, on each line, `cOrderNo` + `iOrderLine` (new
  columns of `sales_invoices` and `sales_invoices_lines`, migration of task 4), the order's net price, discount, tax
  group and accounting copied (`cPriceSource` `order`). The draft can be edited as any invoice.
- Posting the invoice (existing `post()`) locks its order(s) after the invoice (0003 order: the document, then what
  it draws from), checks that each line's quantity is not above what is left (`dQty - dQtyInvoiced` of the order
  line, read on the locked row): `over_order/lines`, then adds to `dQtyInvoiced` and updates `cInvoiceStatus`.
- A posted credit note whose original line has `iOrderLine` (copied to the credit line) and `lReturn` subtracts its
  quantity from `dQtyInvoiced`. The truth stays computable by a query on the posted invoices and credit notes
  (`ix_sales_invoices_lines_order (company_id, order_no, order_line) WHERE order_no <> ''`); `dQtyInvoiced` is the
  cache the screens read, rebuilt by a maintenance command if ever wrong.
- An invoice may still be created without an order, as today.
- Currency: orders are in the company currency, like the invoices (decision 0007); `crm_leads.cCurrency` is only
  for the opportunity amount.

### 4. Out of scope (needs a paid or third-party service)
VoIP / click-to-call, SMS, WhatsApp, IAP lead enrichment, lead mining / website visitor reveal, partner
geolocation (maps API), captcha services, inbound mail webhooks (Mailgun, SES inbound: 2.3), two-way Google / Outlook
calendar sync (needs OAuth apps registered by the platform; read-only ICS feed instead), e-signature service, online
payment of quotations (Stripe comes with decision 0038), AI-written e-mails or summaries (LLM cost), the mobile app,
mass mailing / marketing automation (a separate module later; it reuses the UTM tables, templates and outbox).
The platform default sender (2.3) may be a paid service (e.g. Amazon SES), chosen and paid by the operator, not by
each company. Also later, not out of scope for cost: the delivery document (section 3).

### 5. Permissions (`powererp/core/permissions.py`)
New screens (`Screen(key, module, actions, crud, routes, reads)`); each is a menu entry (test
`test_screens_are_menu_entries`):

| Screen | Module | Actions |
|---|---|---|
| `crm.pipeline` (kanban, list, lead / opportunity form) | crm | view, create, edit, delete, convert, close (won / lost / restore), merge, assign |
| `crm.leads` (the lead list, teams using leads) | crm | view, create, edit, delete, convert |
| `crm.activities` (my activities, calendar) | crm | view, create, edit, delete |
| `crm.contacts` (people: customer contacts and prospects, read view with links) | crm | view, edit |
| `crm.reports` | crm | view, export |
| `crm.teams` (teams, members, stages, assignment) | crm | view, create, edit, delete, assign |
| `crm.setup` (tags, lost reasons, UTM, activity types, mail templates, capture keys, scoring settings) | crm | view, create, edit, delete |
| `sales.quotes` (quotations: draft / sent) | sales (plan module `quotes`) | view, create, edit, delete, send, confirm, print |
| `sales.orders` (confirmed orders) | sales (plan module `quotes`) | view, edit, cancel, lock, invoice, print |
| `admin.mail` (mode, own SMTP / IMAP, team addresses) | admin | administrators of the account only (`ADMIN_ENDPOINTS`) |

- The chatter, attachment and activity routes of a record take the permission of the record's screen
  (`res_model` -> screen map in `powererp/modules/records/`): view to read, edit to post a note / attach / plan.
- `sales.orders` reads the order item routes owned by `sales.quotes` (`reads`); `sales.invoices` reads the order
  item (an invoice shows its order). The customer form reads the customer's opportunities and orders.
- New lookup kinds in `LOOKUP_SCREENS`: `crm_teams`, `crm_stages`, `crm_tags`, `crm_lost_reasons`, `utm_sources`,
  `utm_mediums`, `utm_campaigns`, `activity_types`, `mail_templates`, `salespersons` (active users with a CRM or
  sales screen).
- **Record scope**, a role option (`roles.record_scope`, on the roles screen): `own` (**default of a new role**:
  `cSalesperson` = the user or empty, plus activities assigned to the user), `team` (records whose `cTeam` is one of
  the user's teams, plus own and unassigned), `all` (the roles that exist before the migration, so nobody loses
  access). It is applied after the company / branch filter of 0038 (section 1): a sub-user only ever sees its
  companies and branches, whatever its scope. Applied in the repositories of `crm_leads`, `activities`
  (through their record) and `sales_orders` as a `WHERE` built by the service from the current user; lists, item,
  reports, lookups, calendar and exports all go through it; another record answers 404 `not_found` (not 403, so its
  existence does not leak). Administrator roles are always `all` (the option is hidden for them); the Agent Key is
  `all` within its account (0038).
- Plans (0038): `Screen.plan` = `crm` for the `crm.*` screens and `quotes` for `sales.quotes` / `sales.orders`; the
  two keys are added to the module catalog (`powererp/core/modules.py`) with `quotes -> sales` in
  `MODULE_REQUIRES`. The plan gate answers 403 `module_read_only` to the writes of a module whose plan ended
  (section 1), and the public routes of section 6 check the same entitlement.

### 6. API outline
Errors as decision 0033 (`{"error": "<code>", "field": "...", "detail": "..."}`).

| Method | Path | What |
|---|---|---|
| GET / POST | `/api/crm/leads` | list (filters: `type`, `team`, `stage`, `salesperson`, `status`, `active`, `q`, `tag`, `page`, `size`) / create |
| GET / PUT / DELETE | `/api/crm/leads/<no>` | item (`?full=1` adds tags, activities summary, duplicates count) |
| GET | `/api/crm/pipeline?team=&salesperson=` | the kanban: stages with folded flag, cards (light view), count and sum per stage |
| POST | `/api/crm/leads/<no>/stage` | `{"cStage"}` (drag and drop; won stage = won) |
| POST | `/api/crm/leads/<no>/convert`, `/win`, `/lose`, `/restore` | conversion and closing |
| GET | `/api/crm/leads/<no>/duplicates` | candidates |
| POST | `/api/crm/leads/merge` | `{"numbers": [..]}` |
| POST | `/api/crm/leads/<no>/quotation` | new draft `sales_orders` from the opportunity (customer required) |
| POST | `/api/crm/assign` | run the assignment rules now (`{"team": ""}`) |
| CRUD | `/api/crm/teams`, `/stages`, `/tags`, `/lost-reasons`, `/capture-keys`, `/api/utm/<sources\|mediums\|campaigns>` | masters |
| GET / PUT | `/api/crm/settings` | lost reason required, scoring variables and start date ("use leads" is on each team) |
| POST | `/api/crm/scoring/recompute` | rebuild the frequencies now |
| GET | `/api/crm/reports/<pipeline\|forecast\|winloss\|activities>` (+ `/export`) | reports |
| GET / POST | `/api/records/<model>/<id>/messages` | timeline (paged) / post a note or comment (`kind`, `body_html`, `attachments`) |
| POST / GET | `/api/records/<model>/<id>/attachments`, `/api/attachments/<id>` | upload (multipart) / download |
| GET / POST / DELETE | `/api/records/<model>/<id>/followers` | followers |
| GET / POST | `/api/activities` | list / calendar range (`from`, `to`, `user`, `status`) / create |
| PUT / DELETE | `/api/activities/<id>` ; POST `/api/activities/<id>/done`, `/cancel` | |
| CRUD | `/api/activity-types`, `/api/mail/templates` | masters |
| POST | `/api/records/<model>/<id>/email` | send with a template or free text (queued) |
| GET / PUT | `/api/admin/mail-server` ; POST `/api/admin/mail-server/test` | admin: mode (`platform` / `own`), own SMTP / IMAP, the team addresses |
| POST | `/public/crm/leads` ; GET `/public/crm/form-token` | web-to-lead |
| GET / POST | `/api/sales-orders` ; GET / PUT / DELETE `/api/sales-orders/<no>` | quotations and orders |
| POST | `/api/sales-orders/calc`, `/<no>/calc` | preview (lenient, `warnings`, as invoices) |
| POST | `/api/sales-orders/<no>/<send\|confirm\|cancel\|lock\|unlock>` | status |
| POST | `/api/sales-orders/<no>/invoice` | draft invoice of what is left (partial) |
| GET | `/api/sales-orders/<no>/print?lang=` | the quotation / order page |
| GET / POST | `/q/<token>` ; `/q/<token>/accept`, `/decline` | public quotation page (FR / EN) |
| GET | `/u/<token>` | CASL unsubscribe |

Every write route of the `crm` / `quotes` modules, and their public routes, answer 403
`{"error": "module_read_only", "field": "crm"}` (or `quotes`) when the company's plan for it has ended (section 1).

Opportunity (`GET /api/crm/leads/1042`):
```json
{
  "iNo": 1042, "cType": "opportunity", "cName": "ERP for 3 plants", "cStatus": "open", "lActive": true,
  "cTeam": "DIRECT", "cStage": "PROPOSAL", "cSalesperson": "mbenali", "cPriority": "2",
  "cCustomer": "C0012", "iContact": 88, "cPartnerName": "Usinage Tremblay inc.", "cContactName": "Julie Tremblay",
  "cEmail": "julie@example.com", "cPhone": "514-555-0101", "cConsent": "express", "dConsentDate": "2026-11-02",
  "dExpectedRevenue": "45000.00", "cCurrency": "CAD", "dProbability": "40", "dAutoProbability": "32.5",
  "lProbabilityManual": true, "tags": [{"cTag": "MANUFACTURING"}],
  "cSource": "WEBSITE", "cMedium": "FORM", "cCampaign": "FALL2026", "dExpectedClose": "2027-02-15",
  "cLostReason": "", "cCloseNote": "", "dCreated": "2026-11-02T10:14:00", "dConverted": "2026-11-05T09:00:00",
  "dClosed": null, "branchId": null, "nextActivity": {"id": 5531, "cType": "CALL", "dDeadline": "2026-12-22"}
}
```
Error: moving it to a stage of another team, 400 `{"error": "stage_not_in_team", "field": "cStage"}`; losing it
without a reason, 400 `{"error": "required", "field": "cLostReason"}`; two users closing it at once, 409
`{"error": "conflict"}`.

Sales order (`GET /api/sales-orders/318`):
```json
{
  "iNo": 318, "cOrderNo": "SO-00318", "cStatus": "confirmed", "cInvoiceStatus": "partial",
  "cCustomer": "C0012", "cCustomerName": "Usinage Tremblay inc.", "iContact": 88, "cShipTo": "PLANT2",
  "dDate": "2026-12-01", "dValidUntil": "2026-12-31", "dCommitmentDate": "2027-01-10", "cWarehouse": "MTL",
  "cPriceList": "DIST", "cSalesperson": "mbenali", "cTeam": "DIRECT", "iOpportunity": 1042, "cLang": "fr",
  "branchId": 1,
  "dSubTotal": "1800.00", "dDiscountTotal": "200.00", "dTaxTotal": "269.55", "dTotal": "2069.55",
  "dConfirmed": "2026-12-03T15:20:00", "cConfirmedBy": "mbenali",
  "lines": [
    {"iSeq": 1, "cLineType": "product", "cProduct": "PUMP-50", "cDescription": "Pump 50 mm", "dQty": "10",
     "cUOM": "EA", "dPrice": "200.00", "dDiscountPct": "10", "dNetPrice": "180.00", "dAmount": "1800.00",
     "cTaxGroup": "QC", "cPriceSource": "price_list", "dQtyInvoiced": "4"}
  ],
  "taxes": [{"cTaxGroup": "QC", "cTaxCode": "GST", "cKind": "", "dRate": "5", "dBase": "1800.00", "dTax": "90.00"},
            {"cTaxGroup": "QC", "cTaxCode": "QST", "cKind": "", "dRate": "9.975", "dBase": "1800.00", "dTax": "179.55"}]
}
```
Errors: confirming a quotation past its validity, 409 `{"error": "expired", "field": "dValidUntil"}`; invoicing more
than is left, 400 `{"error": "over_order", "field": "lines", "detail": "PUMP-50: 6"}`; a missing tax rate, 400
`{"error": "no_tax_rate", "field": "lines", "detail": "QC: QST 2026-12-01"}` (0013); the `quotes` plan ended,
403 `{"error": "module_read_only", "field": "orders"}`.
(`branchId`: the API name of the branch follows 0038.)

### 7. Personal information (Law 25, `powererp/modules/privacy/service.py`)
- New person kinds: `lead:<id>` (the prospect contact of a lead without a customer: name, e-mail, phones, address),
  `attendee:<id>` (an external attendee of an activity), `sender:<email>` (the author of incoming e-mails and of
  web-to-lead submissions). The search, the file, the export and the anonymization cover them; anonymizing a lead
  empties its prospect fields, `cEmailNorm`, `cPhoneNorm`, and replaces the author e-mail / name of its incoming
  messages; the bodies of incoming messages of that sender are replaced by "Anonymized".
- `USER_COLUMNS` adds every user-name column: `crm_leads.salesperson`, `created_by`, `closed_by`,
  `crm_teams.leader`, `crm_teams_members.user`, `activities.assigned_user`, `done_by`, `created_by`,
  `record_messages.author_user`, `record_attachments.created_by`, `record_followers.user_name`,
  `sales_orders.salesperson`, `user`, `confirmed_by` (tests/test_privacy.py checks it).
- CASL consent (`cConsent`, `dConsentDate`, `lOptOut`) is kept with the person and shown in its file; it is the
  proof of consent, so anonymizing keeps `lOptOut` true on the e-mail's hash (no mail is ever sent to it again).
- Retention: lost leads and leads never converted, inactive for longer than the retention period of the privacy
  policy, are anonymized by the retention rule.

## Task breakdown
Migrations 0050 onwards (0044 to 0049 are 0038's). The tasks of one wave are written in parallel from the same
parent (the last 0038 migration) as separate Alembic heads; task 12 adds the merge migration. Every backend task adds
its routes to `powererp/apidocs/areas/` (decision 0036), its unit tests (`tests/unit/`) and runs the CONTRIBUTING
checks. Every agent follows `CONTRIBUTING.md`.

| # | Task | Agent | Files (main) | Migration | Depends on | Size |
|---|---|---|---|---|---|---|
| 0 | Skeleton: menu keys (plain strings, one per line, CRM block on its own lines), `static/i18n-crm.js` with the menu texts EN / FR loaded by `index.html`, empty `powererp/models/crm.py`, `records.py`, `mail.py` imported by `models/__init__.py`, one marked block per task in `permissions.py` | powererp-developer | `static/js/routes.js`, `static/index.html`, `static/i18n-crm.js`, `powererp/models/__init__.py`, `powererp/core/permissions.py` | none | 0038 merged | S |
| 1 | Records: messages, changes, attachments, followers, activities, activity types; `RecordLog`; `tracked=` on TableSpec / CrudService; record routes; ICS feed; privacy kinds `attendee` | powererp-developer | `powererp/models/records.py`, `powererp/modules/records/`, `powererp/models/master.py`, `powererp/core/crud.py` (tracking hook), privacy | 0050 | 0 | L |
| 2 | CRM core: teams, stages, tags, lost reasons, UTM, leads (+ tags), customers / contacts / roles / company profile columns, lead service (stage, win / lose / restore, convert with the `CUSTOMER` sequence, duplicates, merge), pipeline route, record scope combined with the 0038 branch filter, `module_read_only` checks, privacy `lead` | powererp-developer | `powererp/models/crm.py`, `powererp/modules/crm/`, `powererp/schemas.py` (CRM block), privacy | 0051 | 0; uses the 2.1 interface of 1 | L |
| 3 | E-mail: own servers or the platform default of 0038's settings (SES or SMTP; `mail_not_configured` when neither), daily cap, servers, FR / EN templates, outbox, inbound rejects, unsubscribe; SES / SMTP sender, SMTP worker, IMAP poller (own mailbox or platform catch-all), routing to records / team addresses, SES bounces / complaints; jobs stop when the module is read only; admin mail screen; privacy `sender` | powererp-developer | `powererp/models/mail.py`, `powererp/modules/mail/`, `static/js/screens/mailserver.js` | 0052 | 0; uses 1 and `crm.create_from_mail` of 2 | L |
| 4 | Sales orders (plan module `quotes`): tables (`branch_id` NOT NULL), `sales_invoices` order columns, `orders.py` (PriceResolver, calc, send, confirm -> opportunity won, cancel, lock, invoice from order, posting check `over_order`, credit notes, committed quantity), FR / EN printing template, public quotation page | powererp-developer | `powererp/models/sales.py`, `powererp/modules/sales/orders.py`, `invoices.py`, `printing.py`, `templates/`, `powererp/schemas.py` (sales block) | 0053 | 0; calls `crm.mark_won` of 2 (interface fixed here) | L |
| 5 | Assignment rules, predictive scoring (frequencies, nightly job, incremental), web-to-lead (public route, keys, anti-spam, FR / EN snippet); jobs skip companies whose `crm` is read only | powererp-developer | `powererp/modules/crm/assign.py`, `scoring.py`, `capture.py`, `crm_scoring_frequencies`, `crm_capture_keys` | 0054 | 2 | M |
| 6 | CRM reports (queries + export) and the screen | powererp-developer (API) + frontend-developer (screen, plain SVG charts) | `powererp/modules/crm/reports.py`, `static/js/screens/crmreports.js` | none | 2, 1 (activities) | M |
| 7 | Pipeline kanban (drag and drop, quick create, folded stages, totals), lead / opportunity form panels: chatter, activities, duplicates warning, won / lost dialogs | frontend-developer | `static/js/screens/pipeline.js`, `static/js/screens/chatter.js` (reusable), `static/js/resources/crm.js` (lead form) | none | API of 1 and 2 (can start on this contract) | L |
| 8 | Activities: my activities list, calendar (month / week / day), activity dialog | frontend-developer | `static/js/screens/calendar.js` | none | API of 1 | M |
| 9 | Generic CRM screens: teams (+ members, stages), tags, lost reasons, UTM, activity types, templates, capture keys (snippet), CRM settings, contacts view, roles screen `record_scope` | powererp-developer | `static/js/resources/crm.js` (setup part), `static/js/screens/roles.js` | none | 2, 3, 5 | M |
| 10 | Quotation / order screens: list (quotes / orders filters), form with sections / notes, actions, "Invoice" dialog with quantities left; invoice form shows its order | powererp-developer | `static/js/resources/sales.js`, `static/i18n-sales.js` | none | 4 | M |
| 11 | API tests: `tests/test_crm.py`, `test_records.py`, `test_mail.py` (fake SMTP / IMAP), `test_capture.py` (spam, rate), `test_sales_orders.py` (partial invoicing, credit notes, concurrency 409), record scope | api-tester | `tests/` | none | 1 to 5 (can write from this contract in parallel) | L |
| 12 | Merge migration, demo data (teams, stages, a pipeline), help pages, final checks | powererp-developer | `migrations/versions/0055_merge_crm.py`, `data/demo/` (CRM files only), `powererp/modules/help` | 0055 | all | S |

Waves: **0** -> **1, 2, 3, 4 in parallel** (interfaces fixed in 2.1, 2.6 and section 3; each in its own worktree)
-> **5, 6, 7, 8, 10, 11 in parallel** -> **9** -> **12** -> code-reviewer, reality-checker.

Owners of the shared files:
- `static/js/routes.js`: task 0 adds the entries; then only the task of a screen turns its own line into a route
  (7: `crm.pipeline`, `crm.leads`; 8: `crm.activities`; 6: `crm.reports`; 9: `crm.teams`, `crm.setup`,
  `crm.contacts`; 10: `sales.quotes`, `sales.orders`; 3: `admin.mail`).
- `static/index.html`: task 0 (loads `i18n-crm.js`); nobody else.
- `static/i18n.js`: not touched (common keys only); `static/i18n-crm.js`: task 0 creates it with one section per
  task (comment headers); each task writes only in its section. `static/i18n-sales.js`: task 10.
- `powererp/models/__init__.py`: task 0 only.
- `powererp/core/permissions.py`: task 0 writes the marked blocks; each backend task fills its own block with its
  `Screen` entries and lookups when its routes exist (`test_rules_name_existing_routes` refuses an endpoint that does
  not exist yet).
- `powererp/schemas.py`: task 2 the CRM block, task 4 the sales order block, task 1 / 3 the records / mail block.
- `powererp/modules/privacy/service.py`: tasks 1, 2, 3 each add their kind; order them 1 -> 2 -> 3 on merge.

## Rejected alternatives
- Two tables for leads and opportunities: see section 2.
- A per-module chatter (`crm_lead_messages`...): every module would rebuild it; one generic table indexed by
  `(company_id, res_model, res_id)` serves them all.
- Business code as `res_id`: a renamed code would orphan the history.
- Materialized views for the reports: section 2.9.
- Hard stock reservation on confirmation: needs allocation rows and their release on every change; the committed
  quantity covers the planning need until the delivery document (a later decision) exists.
- `branch_id` NOT NULL on leads: section 1.
- Locking the module's data when a plan ends: the company would lose access to its own records (Law 25 right of
  access, exports); read only keeps them readable and exportable.
- SES inbound for the platform addresses: 2.3 (one IMAP path, Canadian data residency).
- Re-resolving prices when an order is invoiced: the customer accepted the order's prices.
- An inbound webhook for the companies' own mail: needs a relay and an MX on our domain; IMAP works with the
  mailbox the company already has.
- A separate quotations table: confirmation would copy every line; Odoo keeps one.

## Consequences
- New generic services `records` and `mail` that later modules (purchasing, production, quality) can plug into
  with `tracked=` and the chatter panel.
- Two new background jobs in the scheduler thread (mail, assignment / scoring); they must hold the same deployment
  lock as the backup scheduler, be off in tests, and check the company's entitlement before each run.
- The platform default e-mail works only once the operator configures it in the platform settings (0038): a
  sending domain verified (SPF, DKIM, DMARC; SES in ca-central-1 or an SMTP relay), an inbound subdomain whose MX
  points to one catch-all mailbox, and the daily cap (2,000). Until then only companies with their own servers send
  and receive mail. This decision depends on 0038 for that screen and for `ERP_SECRETS_KEY`.
- Every customer-facing text added later (templates, prints, public pages) needs its French version first.
- `pg_trgm` becomes a required PostgreSQL extension.
- Every query of `crm_leads`, `activities` and `sales_orders` goes through the record scope filter; a new route that
  reads them must use the repository, never a raw `store()` read.
- Posting a sales invoice now also locks and updates its order lines.

## Questions for the client
Answered (2026-12-21) and written above: Canada / Quebec only; use leads per team, default on; today's stock flow,
delivery document later; customer code by sequence with prefix; `crm` and `quotes` sold separately, read only
when a plan ends; attachments unlimited for now; e-mail own servers or the platform default; record scope of a
new role `own`, administrators `all`, as in Odoo.

Also answered: the platform default sender, inbound mailbox and address domain are configured by the operator in
the platform settings (0038), none hard-coded; the daily cap on the platform sender is 2,000 per company.

Nothing is left open.
