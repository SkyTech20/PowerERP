# 0041 - Sales v2: CRM extras, catalog, quotes with revisions, orders with deliveries, invoices and cash, receivables, portal and marketing

- **Status:** Accepted (2026-12-22). Supersedes in part 0039 (sections 1, 3, 5 and 6, and the rejected "hard stock reservation";
  list in section 1) and the validation status code of 0033 (400 -> 422, section 11). Superseded in part by 0044 (the "always in single mode" rules are no longer a product target).
- **Date:** 2026-12-22
- **Decided by:** user (client spec v2 `docs/PowerERP-Casiano-v2.md` and the client's answers of 2026-12-22),
  backend-architect (design draft, from the audit in section 3 of `docs/PowerERP-v2-technical-assessment.md`)

## Context
The client's spec v2 (section "01 / SALES" and the test plan QA-01..QA-24, QA-40) describes the whole sales chain:
Company > Customer > Contact, Opportunity > Quote > Revision > Order > Delivery > Invoice > Allocation. The audit of
modules 07-12 and 19 (assessment, section 3) found that the operations core (stock ledger, invoices with numbering,
immutability, credit notes, the PriceResolver, GST/QST) is built and tested, but that CRM, quotes, orders,
deliveries, payments, receivables, the portal and marketing are missing. Decision 0039 (Accepted 2026-12-21, not
built) already designs the CRM and a simpler quote/order flow; the spec differs from it on 10 points (assessment,
"Where the brief contradicts the Accepted decision 0039").

Client answers recorded here (2026-12-22):
1. The new SaaS commercial model is accepted (Free plan, 30-day Business trial, one subscription per company,
   categories / 42 module IDs / features with 09A quotes and 09B orders, Stripe now). **It is recorded in decision
   0040**; this decision only uses its feature keys and its capability service. Tenant sales invoices
   (`sales_invoices`) are never mixed with SkyTNT's subscription invoices (Stripe, 0040).
2. The Sales changes to 0039 are accepted: quote revisions and approvals with a configurable 15% discount
   threshold, stock reservation, deliveries and backorders, invoicing from delivered lines only once, line-level
   cancel, idempotent quote -> order conversion, server-side PDF.
3. Validation errors become **HTTP 422** (instead of 400) across the JSON API. Sales documents are
   **multi-currency**: each document in the customer's currency, **no exchange revaluation for now**. Tax rounding:
   **per line, half up to cents, discount before tax** (fixture: 12 x 100 less 10% = 1,080.00 net,
   5% = 54.00, 9.975% = 107.73, total 1,241.73).
4. Sky AI Maestro is Mohamed's own external AI; PowerERP only integrates with it, and that comes **last** (a later
   decision). The market is Canada / Quebec only (Law 25, CASL, Bill 96 as in 0039).

## Decision

PowerERP builds the sales chain of spec v2 on top of 0038 (tenancy) and 0039 (CRM core), with: quotes in their own
tables with revisions (09A), orders converted once per accepted revision (09B) with per-line quantities, reservations
and deliveries, invoices only from delivered lines (once), multi-currency documents with per-line tax rounding,
customer payments with allocations, receivables, a separate customer portal and a consent-based marketing module.
Every write goes through the capability service of 0040, role permissions and record scope; every POST action takes
an `Idempotency-Key`; errors are 403 / 409 / 422.

### 1. What changes in 0039

0039 stays Accepted for everything not listed here (CRM tables and services 2.1-2.9, mail, web-to-lead, record
scope, privacy, the generic records / activities services). Superseded parts:

| # | 0039 said | 0041 says | Section |
|---|---|---|---|
| 1 | One `sales_orders` table for quotes and orders; statuses `draft / sent / confirmed / locked / cancelled` | Separate `sales_quotes` + `sales_quote_revisions` (09A) and `sales_orders` (09B); quote statuses Draft, Pending approval, Approved, Sent, Accepted, Declined, Expired, Superseded; order statuses Draft, Confirmed, Partially fulfilled, Fulfilled, Cancelled + separate billing status; `lock` / `unlock` dropped | 4, 5 |
| 2 | No revisions | Revisions: old PDF kept, old links invalidated, approval rerun | 4.3 |
| 3 | Confirm a quotation in place | Conversion of an accepted revision, unique per `(company_id, source_revision_id)`, retry returns the same order | 5.2 |
| 4 | No reservation (rejected alternative "hard stock reservation"), the invoice moves the stock, delivery document later | Reservation (Business), shortage proposal, deliveries and backorders now; the delivery moves the stock | 5.3, 5.4 |
| 5 | Invoice from the ordered remainder (`dQty - dQtyInvoiced`) | Invoice only from delivered lines, each delivery line billed once (unique index) | 5.5 |
| 6 | Cancel the whole order only | Cancel open quantity per line with a reason; whole-order cancel = all open lines | 5.6 |
| 7 | Orders in the company currency | Every sales document in the customer's currency | 7.1 |
| 8 | One plan key `quotes` | Features `sales.quotes` (09A, Free, quota 10 / month) and `sales.orders` (09B, Team+) through 0040 | 12 |
| 9 | Discount only checked 0-100 | Discount above a configurable threshold (default 15%) needs manager approval before sending | 4.4 |
| 10 | Browser HTML print | Server-side, numbered, stored PDF per revision / document in the buyer's language | 4.6 |
| 11 | `iContact` = row id of `customers_contacts` | `cContactUid` (stable UUID of the contact) | 2.2 |
| 12 | Anonymous `/q/<token>` page confirms the order | Per-recipient revision link (Team+, portal feature), accept records evidence; Free records acceptance manually with evidence | 4.5, 10 |
| 13 | Opportunity won when an order is confirmed | Same, but **once**: `crm_leads.iWonOrder`; later orders do not count again | 2.5 |
| 14 | Errors 400 | 422 for validation (section 11) | 11 |

0039's task 4 (sales orders) and task 10 (quotation / order screens) are replaced by the tasks of this decision.

### 2. CRM (module 07): 0039 plus the v2 items

#### 2.1 Kept from 0039
`crm_leads` (lead / opportunity in one table), teams, stages, tags, lost reasons, UTM, chatter (`record_messages`,
changes, attachments, followers), activities, mail, web-to-lead, assignment, scoring, reports, record scope. The
lost reason becomes **always required** on lose (spec 07 "Require a loss reason"; the 0039 company setting is
dropped): 422 `required/cLostReason` (QA-03).

#### 2.2 Customers and contacts (changes to existing tables)
- `customers` (+): `cStatus` (`prospect`, `active`, `on_hold`, `archived`; `lActive` stays, derived: false only when
  archived), `cCurrency` (ISO 4217, NOT NULL, default the company's; changing it is refused while the customer has
  an open quote, order, invoice or unapplied payment: 409 `currency_in_use`), `cExternalId` (import key; unique
  `(company_id, lower(external_id)) WHERE external_id <> ''`), `cSalesperson`, `cTeam` (0039), `cCustomerType`
  (free code, for audiences), `cTermCode` (FK to the new `payment_terms` master, section 7.2), `dCreditLimit`,
  `lCreditHold`, `cCreditHoldReason`, `cEmailNorm`, `cNameNorm` (lower, accents and legal suffixes `inc`, `ltée`,
  `ltd`, `llc` removed, spaces collapsed), `cMergedInto` (code of the master after a merge, empty = none),
  `iVersion` (stale check, section 11). Index `ix_customers_name_trgm GIN (name_norm gin_trgm_ops)`,
  `(company_id, email_norm) WHERE email_norm <> ''`.
- `customers_contacts` (+): `cUid` (UUID, generated on insert, **kept when the row comes back on save**: the
  CrudService matches child rows by `cUid` and updates them in place instead of delete / insert; unique
  `(company_id, uid)`), `lBilling` (today's `lInvoices`, renamed in the API with an alias kept for one release),
  `lPurchasing`, `lPrimary`, `cMobile`, consent fields of 0039. Documents, activities, portal users and campaign
  recipients reference `cContactUid`.
- Free plan limit: 100 active contacts (0040 `contacts` limit = active `customers_contacts` rows, 1 for an active
  customer without contact (client answer, 0040 wave 5 notes), + open leads with no customer). Checked by lock + count on create / reactivate / import, 409 `limit_reached` (0040).

#### 2.3 Saved views (generic)
`saved_views`: `id`, `company_id`, `user_id` (NULL = shared with the company, needs the screen's `edit_shared_views`
action, managers), `screen` (screen key), `name`, `filters` (JSON, validated against the screen's filter allow-list),
`sort`, `columns`, `is_default`, `created_at`. Unique `(company_id, coalesce(user_id, 0), screen, lower(name))`.
Used by every list screen (`static/js/screens/list.js`); not plan-gated (shared feature).

#### 2.4 Import with external id and duplicate flag; merge preview
- `import_jobs`: `id`, `company_id`, `kind` (`customers`, `contacts`, `leads`, `items`), `filename`, `status`
  (`validating`, `ready`, `running`, `done`, `failed`), `dry_run`, counts (`created`, `updated`, `flagged`,
  `errors`), `created_by`, `created_at`, `finished_at`. `import_rows`: `job_id`, `row_no`, `external_id`, `action`
  (`create`, `update`, `flag`, `error`), `record_code`, `error` (code/field), `candidate` (code of the possible
  duplicate). CSV (UTF-8, `;` or `,`), max 10,000 rows per job, one transaction per 500 rows.
- Rule (QA-01): a row with an `external_id` already on a customer **updates that customer** (never another one); a
  row without a known `external_id` whose normalized e-mail matches, or whose normalized name has
  `similarity >= 0.6` with an existing customer, is **created and flagged** (`crm_duplicate_candidates`), never
  merged; otherwise created.
- `crm_duplicate_candidates`: `id`, `company_id`, `kind` (`customer`, `lead`), `record_a`, `record_b` (ids, a < b),
  `score`, `reasons` (JSON: `email`, `name`, `phone`), `status` (`open`, `dismissed`, `merged`), `decided_by`,
  `decided_at`. Unique `(company_id, kind, record_a, record_b)`.
- Merge of customers (manager, action `merge`): `GET .../merge-preview` shows, per field, the master value, the
  values of the others and the value kept, and the counts of what moves (contacts, leads, activities, messages,
  open quotes / orders, drafts). `POST .../merge` (Idempotency-Key, `iVersion` of each) locks the customers in id
  order (decisions 0003, 0018); contacts, leads, activities, chatter and **open** documents (draft quotes and
  orders, draft invoices) are re-pointed to the master; **issued documents are never changed** (they keep their
  customer code and snapshot, decision 0017): the merged customer stays as a row with `cMergedInto`, `cStatus`
  archived and a `system` message. Every read of "the documents / balance of a customer" uses the **customer
  group** = the customer and every code merged into it (`customer IN (...)`), so history and balance are preserved.
  Cannot be undone.

#### 2.5 Timeline, related panel, follow-ups, won once, reports
- Timeline: `GET /api/v1/customers/<code>/timeline` merges `record_messages` and activities of the customer, its
  contacts, leads, quotes, orders, invoices, payments and disputes (one query per `res_model` with keyset paging on
  `created_at, id`), **each source filtered by the user's permission on its screen** (no quote rows for a user
  without `sales.quotes:view`).
- Related panel: `GET /api/v1/customers/<code>/summary`: open tasks, open opportunities (count, value per
  currency), quotes, orders, invoices, payments counts and the outstanding balance **per currency** (section 9),
  each part present only when permitted.
- Follow-ups: 0039 `activities` (+) `remind_at TIMESTAMPTZ`, `reminded_at`. A scheduler job (every 5 minutes, the
  0039 scheduler thread) sends the assignee an in-app notification and an e-mail (outbox) once; reassigning or moving
  the deadline resets `reminded_at`. Overdue = open and `deadline < business today` (decision 0019, controlled
  clock, section 11.6). Completion history: done / cancelled activities are kept with `done_by`, `done_at`,
  feedback and an `activity_done` message (0039).
- Won once (QA-03): `crm_leads` (+) `iWonOrder` (order id, 0 = none). `crm.mark_won(lead_id, order_id)` locks the
  lead; when it is already won it does nothing (returns `already_won`); otherwise it moves to the first won stage
  and stores the order. An authorized explicit win (`crm.pipeline:close`) sets `iWonOrder` 0. Win reports count
  the lead once, its value = `dExpectedRevenue` (or the order total when won by an order).
- Reports (0039 2.9 plus): "by owner": open value, weighted value (x probability) and overdue activities per
  salesperson, **summed per currency** (no conversion, section 7.1).

### 3. Catalog and prices (module 08)
- **Variants**: `item_attributes` (TableSpec, key `cCode`, `cDescFR`, `cDescEN`), `item_attributes_values` (child,
  `cCode`, `cDescFR`, `cDescEN`, `iSeq`). `items` (+) `lTemplate` (a template is not sold, stocked or priced
  itself), `cTemplate` (code of the template of a variant); `items_variant_values` (child of the variant:
  `cAttribute`, `cValue`); unique `(company_id, template, combination_key)` where `combination_key` is the sorted
  `attr=value` list. A variant is an ordinary item with its own SKU (unique per company, QA-04), stock, prices and
  barcode, so documents, stock and pricing need no change. `POST /api/v1/items/<code>/variants` generates the
  missing combinations (SKU pattern from the template). Team+ (`sales.pricing_advanced`).
- **Barcode**: `cUPC` unique `(company_id, upc) WHERE upc <> ''`, GTIN-8/12/13/14 check digit (422
  `invalid_value/cUPC`), `GET /api/v1/items/by-barcode/<code>`.
- **Archive**: an archived item stays on issued documents and PDFs (snapshots); a new line with it is 422
  `inactive/cProduct` (QA-04).
- **Dated price lists and tiers**: `price_lists` (+) `cKind` (`customer`, `tier`), `cCurrency` (NOT NULL);
  `price_lists_lines` (+) `dStartDate`, `dEndDate` (nullable = open), `dMinQty` (default 1). Saving a list refuses
  two lines of the same item and unit with the same `dMinQty` whose date ranges overlap: 422 `price_overlap/lines`
  with the line numbers in `detail`.
- **Resolution** (`PriceResolver.price(customer, item, qty, uom, on, currency)`), first match wins, only lines in
  the document currency, valid on the document date and with `dMinQty <= qty` (highest `dMinQty` first):
  1. the customer's own list (`customers.cPriceList`, kind `customer`) (Team+);
  2. the tier list: `customers.cTierList`, else `company_profile.cDefaultTierList` (kind `tier`) (Team+);
  3. the item's base price, if `items.cCurrency` = the document currency; else no price: the line needs a typed
     price (warning `no_price_in_currency`, and 422 `required/lines[n].dPrice` on save).
  Two eligible lines at the same step and `dMinQty` (data saved before the overlap check) is 422 `ambiguous_price`.
  On Free the resolver uses step 3 only. QA-05: base 100, tier 95 from 10, override 90 -> 12 units = 90; with the
  override expired a new draft gets 95; accepted / issued documents keep their stored prices.
- **Rule shown**: every resolved line stores `cPriceSource` (`customer_list`, `tier_list`, `base`, `manual`) and
  `cPriceRule` (text such as `CUST-C01 #12, 2026-12-01..2026-12-31, min 10`), shown on the line.
- **Reprice**: only a Draft revision / draft order / draft invoice. `POST .../reprice` with `{"confirm": false}`
  returns the per-line before / after; `{"confirm": true, "iVersion": n}` applies it. Lines with `manual` source
  are kept unless listed in `lines`. Never automatic.
- **Cost and margin**: new action `inv.items:cost`. Without it, every API response, export, print, PDF and agent
  tool omits `dCost`, `dAvgCost`, `dMargin`, `dMarginPct` (serializer allow-list, not a UI hide;
  `inventory/stock.py:696-705` fixed). Quote / order lines store `dCostSnapshot` for margin, same rule. QA-23.

### 4. Quotes (09A)

#### 4.1 Tables (`powererp/models/sales_quotes.py`)
- `sales_quotes` (root): `id`, `company_id`, `branch_id` NOT NULL, `cQuoteNo` (`doc_sequences` `SALES_QUOTE`, branch
  prefix as 0038; given at the **first save**, which is when the Free quota of 10 / month is consumed, section 12),
  `cCustomer`, `cContactUid`, `iOpportunity` (`crm_leads.id`, 0 = none), `cSalesperson`, `cTeam`, `cCurrency`,
  `cLang`, `iCurrentRevision`, `cStatus` (status of the current revision, for lists), `cUtmCampaign` (from the
  opportunity, section 10.3), `iVersion`, `dCreated`, `cCreatedBy`. Unique `(company_id, quote_no)`.
  Indexes `(company_id, status, created)`, `(company_id, lower(customer))`, `(company_id, salesperson, status)`,
  `(company_id, branch_id, status)`, `(company_id, opportunity) WHERE opportunity <> 0`.
- `sales_quote_revisions`: `id`, `company_id`, `quote_id` FK, `iRevision` (1, 2, ...), `cStatus`, header
  (`cReference`, `dDate`, `dValidUntil`, `cBillTo` / `cShipTo` codes and their address snapshots, `cDeliveryTerms`,
  `cTermCode`, `cPriceList`, `cNotes` (internal), `cCustomerNotes`, `cTermsText`), totals (`dSubTotal`,
  `dDiscountTotal`, `dTaxTotal`, `dTotal`), `dMaxDiscountPct`, approval (`cApprovalStatus` `not_required`,
  `pending`, `approved`, `rejected`; `cApprovedBy`, `dApproved`, `cApprovalHash`, `cRejectReason`), sending
  (`dSent`, `cSentBy`), outcome (`dAccepted`, `cAcceptedBy`, `cAcceptMethod` `portal` / `link` / `manual`,
  `cDeclineReason`, `dDeclined`, `dExpired`, `dSuperseded`), `iPdfAttachment` (FK `record_attachments`),
  `cPdfSha256`, `snapshot` (JSON, frozen at send, decision 0017), `iVersion`. Unique `(company_id, quote_id,
  revision)`; partial unique `(company_id, quote_id) WHERE status = 'accepted'` (one accepted revision per quote).
- `sales_quote_lines`: `id`, `company_id`, `revision_id` FK cascade, `iSeq`, `cLineType` (`product`, `service`,
  `section`, `note`), `cProduct`, `cDescription`, `dQty` (> 0), `cUOM`, `dPrice` (>= 0), `dDiscountPct` (0-100),
  `dNetPrice`, `dAmount`, `cTaxGroup`, `cPriceSource`, `cPriceRule`, `dCostSnapshot`, accounting (`cGL`, `cCC1`,
  `cCC2`, `cProject`, decision 0026). `sales_quote_line_taxes`: `line_id`, `cTaxCode`, `dRate`, `dBase`, `dTax`
  (rounded per line, 7.2).
- `sales_quote_events` (evidence, append-only): `id`, `company_id`, `quote_id`, `revision_id`, `kind` (`sent`,
  `viewed`, `accepted`, `declined`, `approval_requested`, `approved`, `rejected`, `expired`, `superseded`,
  `link_revoked`), `actor_kind` (`user`, `buyer`, `link`, `system`), `actor` (user name / portal user id /
  recipient e-mail), `recipients` (JSON), `terms_hash` (sha-256 of the snapshot shown), `attachment_id` (evidence
  file), `ip_hash`, `user_agent`, `correlation_id`, `created_at`.
- `sales_quote_links`: `id`, `company_id`, `revision_id`, `recipient_email`, `contact_uid`, `token_hash`
  (sha-256, the token is only in the e-mail), `expires_at` (= `dValidUntil` end of day, company time),
  `revoked_at`. Index `(token_hash)` unique.

#### 4.2 Statuses (one state machine in `quotes.py`, every change locks the root then the revision, 0003)
| From | Action | To | Rule |
|---|---|---|---|
| Draft | edit (PUT) | Draft | server recompute; `iVersion` checked |
| Draft | `submit` | Pending approval | only when approval is required (4.4) |
| Draft | `send` | Sent | approval not required |
| Pending approval | `approve` / `reject` | Approved / Draft | manager; reject needs a reason |
| Approved | edit | Draft | the approval is void (hash differs) |
| Approved | `send` | Sent | `cApprovalHash` = hash of the current priced content, else 409 `approval_stale` |
| Sent | `accept` | Accepted | current revision, not expired, not superseded |
| Sent | `decline` | Declined | reason required |
| Sent | expiry (job / check) | Expired | `dValidUntil` < business today |
| Draft, Pending, Approved, Sent, Declined, Expired | `revise` | old: Superseded; new revision N+1: Draft | copies header and lines, prices kept (reprice is explicit) |
| Accepted | none | (terminal) | changes go through the order |

A Sent revision cannot be edited (409 `invalid_state`): revise it. A Draft quote may be deleted only if it was never
sent (its number stays used; the quota is not given back, 0040).

#### 4.3 Revisions
`revise` creates revision N+1 in Draft, sets the old one Superseded, **revokes all its links** (`revoked_at`) and
keeps its PDF and snapshot (staff can still open them, QA-08). Approval is evaluated again on the new revision.
Accept on a superseded or expired revision, by any channel, is 409 `revision_superseded` / `quote_expired` with no
change (QA-08). The nightly job (company time zone) marks Sent revisions past `dValidUntil` Expired and revokes their
links; `accept` also checks the date itself (the job may not have run yet).

#### 4.4 Discount approval
- Settings (`sales_settings`, one row per company): `lDiscountApproval` (default true), `dDiscountApprovalPct`
  (default 15.00). A revision needs approval when any line's `dDiscountPct` **>** the threshold (15% is eligible,
  16% is held, QA-07). Effective only when the company holds the `approvals` feature (Team+, 0040); on Free there
  is one user and no approval.
- `send` on a revision that needs approval and is not Approved: 409 `approval_required`. `approve` needs
  `sales.quotes:approve` (manager) and is refused to the revision's own author unless the author is the owner
  (409 `self_approval`). `cApprovalHash` = sha-256 of (lines: product, qty, unit, price, discount; currency;
  terms); any edit changes it, so the approval no longer matches (QA-07 "changing the discount invalidates").
- A per-role threshold is not built now (rejected alternatives).

#### 4.5 Sending and acceptance evidence
- `send` (Idempotency-Key): body `{"revision", "recipients": [{"contactUid"} | {"email"}], "templateCode",
  "message"}`; renders and stores the PDF (4.6), freezes the snapshot, queues the template e-mail (0039 mail outbox,
  PDF attached), records a `sent` event with recipients and the PDF hash, and (Team+, `portal` feature) creates one
  link per recipient. "Mark as sent" (no e-mail) is `send` with `{"recipients": [], "manual": true}`.
- Acceptance channels:
  - **Manual (every plan)**: `accept` by staff with `{"revision", "acceptedBy", "acceptedAt", "evidenceAttachmentId"
    or "evidenceNote"}`; the evidence is required (422 `required/evidence`).
  - **Link (Team+)**: `/q/<token>` shows the frozen revision (buyer view, 10.2) in its language with a FR / EN
    switch; Accept needs the typed name and the terms checkbox; the event stores the recipient, typed name,
    `terms_hash`, time, IP hash.
  - **Portal (Team+)**: section 10.
- Accept is idempotent: a second accept of the same revision returns the recorded acceptance (200, no new event,
  QA-18); accepting another revision of an already accepted quote is 409 `already_accepted`. The acceptance is
  committed **before** the owner is notified (notification through the outbox, same transaction).

#### 4.6 PDF (shared by quotes, orders, invoices, credit notes, statements)
- `powererp/core/pdf.py`: interface `PdfRenderer.render(template, context, lang) -> bytes`; implementation
  **WeasyPrint** rendering the existing Jinja print templates (FR / EN, decision 0032 identity, company logo);
  tests use a fake renderer, and one CI test renders the real one in the Docker image (it needs Pango).
- A PDF is rendered at `send` / `issue`, stored as a `record_attachments` row (`sha256`), numbered (`cQuoteNo`
  + `-R<n>`), in the document language (`cLang` of the revision: the customer's, else `fr`, Bill 96). A draft PDF on
  demand carries a "DRAFT / BROUILLON" watermark and is not stored. Stored PDFs are never regenerated (QA-04: an
  archived item does not change an existing PDF).
- Rejected: Chromium headless (a 300 MB image dependency), ReportLab (a second layout to maintain).

### 5. Sales orders and fulfillment (09B)

#### 5.1 Tables (`powererp/models/sales.py`, replaces 0039 section 3)
- `sales_orders`: `id`, `company_id`, `branch_id` NOT NULL (the warehouse's branch, else the user's), `cOrderNo`
  (`doc_sequences` `SALES_ORDER`), `cStatus` (`draft`, `confirmed`, `partially_fulfilled`, `fulfilled`,
  `cancelled`; the last three derived from the lines), `cBillingStatus` (`nothing`, `to_invoice`,
  `partially_invoiced`, `invoiced`), `cCustomer`, `cContactUid`, `cBillTo` / `cShipTo` + snapshots, `cWarehouse`,
  `cCurrency`, `cLang`, `cTermCode`, `cCustomerPO`, `dDate`, `dCommitmentDate`, `cSalesperson`, `cTeam`,
  `iOpportunity`, `iSourceQuote`, `iSourceRevision` (revision id, NULL for a direct order), `cUtmCampaign`,
  totals, `dConfirmed`, `cConfirmedBy`, `snapshot` (on confirm), `iVersion`.
  **Unique `(company_id, source_revision_id) WHERE source_revision_id IS NOT NULL`** (one order per accepted
  revision). Indexes as 0039 plus `(company_id, billing_status) WHERE billing_status IN ('to_invoice',
  'partially_invoiced')`.
- `sales_orders_lines`: `id`, `company_id`, `order_id`, `iSeq`, `cLineType`, `cProduct`, `cDescription`, `cUOM`,
  `dPrice`, `dDiscountPct`, `dNetPrice`, `dAmount`, `cTaxGroup`, line taxes as 4.1, `cPriceSource`, `cPriceRule`,
  `dCostSnapshot`, accounting, `iSourceQuoteLine`, and the quantities **`dQtyOrdered`, `dQtyReserved`,
  `dQtyDelivered`, `dQtyCancelled`, `dQtyInvoiced`**. `CHECK (qty_delivered + qty_cancelled <= qty_ordered)`,
  `CHECK (qty_reserved <= qty_ordered - qty_delivered - qty_cancelled)`, `CHECK (qty_invoiced <= qty_delivered)`.
  Open quantity = ordered - delivered - cancelled. The cached quantities are updated in the same transaction as the
  reservation / delivery / cancel / invoice rows that are their truth; a maintenance command rebuilds them.
- `sales_order_line_cancellations`: `id`, `company_id`, `order_line_id`, `dQty`, `cReason` (required), `cBy`,
  `dAt`.

#### 5.2 Conversion (QA-09)
`POST /api/v1/quotes/<id>/convert` `{"revision": n}` with `Idempotency-Key`, needs `sales.quotes:convert` and the
`sales.orders` feature (Team+; Free gets 403 `upgrade_required`). In one transaction: lock the quote root; the
revision must be the current one and Accepted (409 `not_accepted`); the customer must not be on credit hold (409
`credit_hold`, manager override `sales.orders:override_hold`); look up an order with that `source_revision_id`: if
it exists, return it (200, `"replayed": true`); otherwise insert the order (status `confirmed`) with the **exact
accepted lines, prices, discounts, taxes and terms** (no repricing), reserve stock (5.3, Business) and call
`crm.mark_won`. A concurrent request with another key blocks on the quote lock and then finds the order (or, if the
insert races, the unique index makes it 409 `conflict` and the client re-reads). Never two orders, never two
reservations. A direct order (no quote, Team+) starts Draft; `confirm` reserves and marks won.

#### 5.3 Reservations and shortage (Business, feature `sales.reservations`)
- `stock_reservations`: `id`, `company_id`, `branch_id`, `cWarehouse`, `cProduct`, `order_line_id`, `dQty`,
  `status` (`active`, `released`, `consumed`), `created_at`, `released_at`. The ledger's reserved quantity
  (`ledger.py:43-44`) is the sum of active rows.
- Reserving locks the item-warehouse balance row (`FOR UPDATE`, product order of decision 0018) and reserves
  `min(open unreserved, on hand - reserved)`; two orders for the same 8 units never reserve more than 8 (QA-13).
  Service lines (and items with `lStock` false) reserve and move nothing (QA-13 S1).
- **Planning** (`POST /api/v1/planning/run`, and after each receipt): for each item-warehouse, shortage = open
  unreserved demand - (open PO quantity not yet received + open proposals). One `purchase_proposals` row per
  `(company_id, warehouse, item) WHERE status = 'proposed'` (partial unique), its quantity adjusted, its source
  order lines in `purchase_proposals_sources`. Approving (`purchasing.proposals:approve`) creates a draft PO with
  `cApprovalStatus` `pending`; a PO is **sent only when approved** (new PO approval: `purchasing.orders:approve`).
  After the 4 units are received, planning reserves them for the oldest confirmed order line (by
  `dCommitmentDate`, then `dConfirmed`) and no second proposal remains (QA-10).
- On Team (no reservations), fulfillment is recorded manually (deliveries without reservation, 5.4).

#### 5.4 Deliveries (partial, backorders)
- `sales_deliveries`: `id`, `company_id`, `branch_id` NOT NULL, `cDeliveryNo` (`SALES_DELIVERY`), `order_id`,
  `cWarehouse`, `cStatus` (`draft`, `done`, `cancelled`), `dShipped`, `cCarrier`, `cTracking`, `iVersion`.
  `sales_delivery_lines`: `id`, `company_id`, `delivery_id`, `order_line_id`, `cProduct`, `dQty` (> 0), lots
  (through `picking.py`, FEFO / FIFO), `movement_id`.
- `POST /api/v1/orders/<id>/fulfill` (Idempotency-Key) creates and validates a delivery: each quantity <= open
  quantity (422 `over_delivery/lines`); consumes the reservation first, then free stock (409 `insufficient_stock`
  when a stock line would go negative); writes the stock movement (doc type `SD`) and updates `dQtyDelivered`. What
  is left open is the backorder (no separate document). `POST /deliveries/<id>/cancel` reverses a delivery that is
  not invoiced.
- **Stock flow change**: an invoice line made from a delivery line moves no stock (the delivery did); a standalone
  invoice line (no order, Free) keeps moving stock on issue as today.

#### 5.5 Invoicing from delivered lines, once (QA-11, QA-12)
- `sales_invoices_lines` (+) `iOrderLine`, `iDeliveryLine`; `sales_invoices` (+) `iOrder`.
- `sales_delivery_billing`: `company_id`, `delivery_line_id` **UNIQUE**, `invoice_line_id`, `created_at`. The row is
  written when the delivery line is put on a (draft) invoice and deleted when that draft line is removed or the
  invoice is voided. A second invoice for the same delivery is refused at draft creation: 409
  `already_invoiced/deliveryLineIds` (QA-12).
- `POST /api/v1/orders/<id>/invoice` `{"deliveryLineIds": [...]}` (empty = all delivered and not billed) builds a
  draft invoice in the order's currency with the order's prices; issuing it adds to `dQtyInvoiced`. A whole delivery
  line is billed at once (no partial quantity of a delivery line).
- Fixture: deliver 8 and invoice = 720.00 + 36.00 + 71.82 = **827.82**; deliver 4 and invoice = 360.00 + 18.00 +
  35.91 = **413.91**; together 1,241.73 (QA-11).

#### 5.6 Changes and cancellation
- A confirmed order may add lines and raise quantities (reserved again); lowering a quantity is a cancel.
- `POST /api/v1/orders/<id>/lines/<lineId>/cancel` `{"qty", "reason"}` (manager, `sales.orders:cancel`): qty <= open
  quantity (422 `over_cancel/qty`), reason required, releases the matching reservation and reduces the proposals;
  delivered history stays (QA-12: cancel the remaining 4 -> open 0, the 8 stay delivered and billable once).
  `POST /orders/<id>/cancel` `{"reason"}` cancels every open line. Order status: `cancelled` when nothing was
  delivered and everything is cancelled, `fulfilled` when open = 0 and something was delivered.
- Completed lines are corrected by returns and credit notes (credit line `iOrderLine`, `lReturn` returns the stock
  and lowers `dQtyDelivered` / `dQtyInvoiced`).

### 6. Invoices (module 10)

#### 6.1 Statuses
API status: `draft`, `issued`, `partially_paid`, `paid`, `voided`. Stored: today's `cStatus` (`draft`, `posted`)
stays (the posting code and SkyAI-facing code are not renamed) plus `lVoided` and a cached `dBalance` /
`cPaymentStatus`; the API maps `posted` to `issued` / `partially_paid` / `paid` from the balance. Overdue is
**derived**: issued, `dDueDate < business today` and balance > 0; never stored.
- `issue` (today's `post`, Idempotency-Key): assigns the number, freezes the contents, computes and stores
  `dDueDate` from `payment_terms`, consumes the Free quota of 5 issued invoices / month in the same transaction
  (0040, 409 `quota_exhausted`), renders the PDF, writes the outbox event `sales.invoice.issued`.
- `void` (finance, `sales.invoices:void`, reason required): only an issued invoice with no allocation,
  no credit note and no accounting export failure pending; keeps its number, reverses stock and accounting by
  events, deletes its `sales_delivery_billing` rows. Otherwise 409 `invalid_state`.
- Issued documents stay immutable (today's rule): PUT on an issued invoice is 409 `immutable` (QA-16).

#### 6.2 Credit notes (decision 0013 kept, plus)
- `sales_invoices` (credit kind) (+) `cCreditReason` (FK `credit_reasons` master, required: 422
  `required/cCreditReason`), author = `cUser`.
- `POST /api/v1/invoices/<id>/credit` (finance, Idempotency-Key) `{"lines": [{"invoiceLineId", "qty"}], "reason",
  "return": bool, "note"}` creates **and issues** the credit note linked line by line to the original; per line,
  the credited quantity + already credited <= invoiced (422 `over_credit/lines`); amounts at the original net price
  with the per-line tax rule. Fixture: 1 discounted unit = 90.00 + 4.50 + 8.98 = **103.48**, balance 1,241.73 ->
  **1,138.25** (QA-16).
- A credit note linked to an invoice reduces that invoice's balance; what exceeds the balance becomes customer
  credit (unapplied, 6.3). A refund is a separate action (6.3), never automatic.

### 7. Money: currency, rounding, terms

#### 7.1 Multi-currency
- Every quote, order, delivery valuation, invoice, credit note and payment carries `cCurrency` = the customer's
  currency at creation (copied, not re-read). Price lists have a currency (section 3). The `currencies` master
  gives `iDecimals` (CAD, USD, EUR = 2).
- **No exchange revaluation**: issued invoices / credits / payments store `dExchangeRate` to the company currency
  (from the rate of the issue date; required when the currency differs: 422 `exchange_rate_required`, like 0007)
  only for the accounting events. Payments are allocated only to documents of the **same currency** (422
  `currency_mismatch`); no realized or unrealized exchange gain / loss is computed (the payment's journal entry uses
  the invoice's rate). Balances, aging, statements and reports are given **per currency**, never converted.

#### 7.2 Rounding and terms
- One calculator (`powererp/modules/sales/calc.py`), used by quotes, orders, invoices and credit notes, extracted
  from `invoices.py:194-274`: net = qty x price, discount applied before tax, line amount rounded half up to the
  currency's decimals (decision 0004 `round_half_up`); **each tax of each line rounded half up**; the tax totals per
  code and the document total are sums of rounded line values. Supersedes the per-tax-group rounding in
  `invoices.py:241-251` for drafts; issued invoices keep their stored figures. Fixture test: 12 x 100 less 10% =
  1,080.00, GST 54.00, QST 107.73, total 1,241.73 (QA-06).
- `payment_terms` master (TableSpec, key `cCode`, `cDescFR`, `cDescEN`, `iDays`, `cBasis` `invoice_date` /
  `end_of_month`); replaces the free-text term on customers, quotes, orders and invoices (`cTermDesc` kept as the
  printed text). `dDueDate` stored at issue.
- Validation (QA-06): `dQty` <= 0 is 422 `positive/lines[n].dQty`; a negative price 422
  `non_negative/lines[n].dPrice`; a discount outside 0-100 422 `range/lines[n].dDiscountPct`.

### 8. Payments and cash application
- `customer_payments`: `id`, `company_id`, `branch_id` NOT NULL, `cPaymentNo` (`CUST_PAYMENT`), `cCustomer`, `dDate`,
  `cMethod` (`cheque`, `eft`, `card`, `cash`, `wire`, `other`), `cReference`, `dAmount` (> 0), `cCurrency`,
  `dExchangeRate`, `cStatus` (`posted`, `reversed`), `dUnapplied` (cache), `cReversalReason`, `dReversed`,
  `cReversedBy`, `iVersion`, `cCreatedBy`, `dCreated`. Index `(company_id, lower(customer), status)`.
- `payment_allocations`: `id`, `company_id`, `payment_id` (or `credit_note_id`, exactly one), `invoice_id`,
  `dAmount` (> 0), `dAllocated`, `cBy`, `dReversed` (NULL = active). Partial index `(company_id, invoice_id) WHERE
  reversed IS NULL`.
- `customer_refunds`: `id`, `company_id`, `branch_id`, `payment_id` or `credit_note_id`, `dAmount`, `cMethod`,
  `cReference`, `dDate`, `cBy`; reduces the unapplied amount.
- Rules (one transaction; locks: the payment, then the invoices in id order, decisions 0003 / 0018):
  - Allocation only to issued, not voided invoices of the **same customer group** (2.4) and the same currency
    (422 `customer_mismatch` / `currency_mismatch`, QA-15); sum on an invoice <= its balance (422
    `over_allocation`); sum on a payment <= its amount.
  - Invoice balance = total - linked issued credit notes - active allocations. Status from the balance.
  - What is not allocated stays `dUnapplied` for that customer (QA-15: pay 1,300 on 1,241.73 -> 58.27 unapplied).
  - Replay of `POST /payments` or `/allocate` with the same `Idempotency-Key` returns the first result; nothing is
    recorded twice (QA-14). A new payment with the same customer, reference, amount and date gets a warning
    `possible_duplicate` (not an error).
  - `reverse` (finance, reason required): sets `reversed`, reverses its allocations, recomputes balances, audit
    event and `sales.payment.reversed` outbox event.
  - When an invoice reaches balance 0, its queued reminders are cancelled (QA-14).

### 9. Receivables (module 19), recurring invoices and reminders
- **Aging**: `GET /api/v1/receivables/aging?asOf=&currency=&customer=` buckets by due date (current, 1-30, 31-60,
  61-90, 90+) on balances as of the date (allocations and credits dated <= `asOf`), per customer group and currency.
- **Statements**: `GET /api/v1/customers/<code>/statement?from=&to=&currency=` (JSON and PDF FR / EN): opening
  balance, invoices, credits, payments, refunds, closing balance; `POST .../statement/send` queues it.
- **Promises to pay**: `payment_promises`: `id`, `company_id`, `cCustomer`, `invoice_id` (nullable), `dAmount`,
  `dPromised`, `cStatus` (`open`, `kept`, `broken`, `cancelled`), `cBy`, `dCreated`. The nightly job marks a promise
  kept (balance reduced by the amount by the date) or broken. Reminders skip an invoice under an open promise until
  its date.
- **Credit hold**: `customers.lCreditHold` set by hand (`ar.collections:credit_hold`, reason required) or by the
  nightly rule (`sales_settings`: `iHoldOverdueDays`, `lHoldOverLimit`). On hold: convert / confirm order is 409
  `credit_hold` (manager override); quotes and issuing invoices for delivered goods still work.
- **Recurring invoices** (Team+): `recurring_invoices`: `id`, `company_id`, `branch_id`, `cCustomer`, `cCurrency`,
  `cFrequency` (`monthly`, `quarterly`, `yearly`), `iInterval`, `dNextIssue`, `dEnd`, `lPaused`, `lAutoIssue`,
  `lAutoSend`, lines (child, same shape as invoice lines). `recurring_invoice_runs`: `schedule_id`, `period_start`,
  `invoice_id`, **UNIQUE (schedule_id, period_start)**. The daily job inserts the run row first; a second run of the
  job finds it and does nothing (QA-22).
- **Reminders** (Team+): `reminder_steps` per company (`iDaysFromDue` e.g. -3, 7, 21, 45; template code), and
  `invoice_reminders`: `invoice_id`, `step`, `status` (`sent`, `held`, `skipped`), `at`, **UNIQUE (invoice_id,
  step)**. Before sending, the job re-reads the balance, the open dispute and the promise: balance 0 -> skipped;
  open dispute -> held; after the dispute closes, **only the next step not yet due** is sent, never the ones missed
  during the dispute (QA-19). Reminders are operational mail: marketing opt-out does not stop them, a hard-bounce
  suppression does.
- **Disputes**: `invoice_disputes`: `id`, `company_id`, `branch_id` (the invoice's), `invoice_id`, `cCustomer`,
  `cContactUid`, `cReason` (code), `dAmount`, `cDescription`, `attachment_id`, `cStatus` (`open`, `in_review`,
  `resolved`, `rejected`), `cResolutionNote` (required to close, 422), `cOpenedBy` (`portal:<id>` or user),
  `cAssignedTo` (finance), timestamps. Partial unique `(company_id, invoice_id) WHERE status IN ('open',
  'in_review')`. Opening notifies finance (outbox) and holds reminders.
- **Accounting events and sync**: on issue / void / credit / payment / reversal / allocation / refund, an outbox
  event with a stable `event_id` (UUID) and payload (amounts in document currency and in company currency at the
  stored rate; GL lines from the line `cGL` and the tax `cGLCollected`). The consumer `accounting.journal` (only
  when the company holds the `accounting` feature, Business+) writes `journal_entries` / `journal_lines` with
  **UNIQUE (company_id, source_event_id)** so a retry never duplicates (QA-22). Each document shows its sync state
  (`pending`, `synced`, `failed`) with a retry action (`ar.accounting:retry`). `GET /api/v1/receivables/
  reconciliation` compares customer balances with the AR control account per currency. An external accounting
  connector is an adapter on the same events, later.

### 10. Customer portal (11) and marketing (12): design level

#### 10.1 Portal identity (Team+, feature `portal`)
- Buyers are **not users**: `portal_users` (`id`, `company_id`, `cCustomer`, `cContactUid`, `email`, `name`,
  `lang`, `password_hash`, `status` `invited` / `active` / `revoked`, `last_login_at`), unique `(company_id,
  lower(email))`; never in `users` / `user_companies`, never a seat (0040).
- `portal_invitations`: `portal_user_id`, `token_hash`, `expires_at` (7 days), `used_at`, `revoked_at`, `sent_by`.
  Invite (`portal.access:invite`), revoke (also kills the sessions), reissue (new token, the old one revoked).
- Separate session (`portal_sessions`, cookie scoped to `/portal`, login throttling of decision 0014) and a
  separate guard: `/portal/api/v1/*`. The guard sets the tenant to the portal user's company and every query adds
  `customer IN (customer group)`; another customer's or company's record is 404 with no content; **revocation is
  checked on every request, downloads included** (QA-17).

#### 10.2 Buyer views and actions
- Read: current quote revisions (Sent, Accepted, Declined, Expired), orders (confirmed+, with delivered / open
  quantities), issued invoices, credits, payments / receipts, balance per currency, PDFs. Serializers are
  **allow-lists** ("buyer view"): never `cNotes` (internal), costs, margins, salesperson notes, staff-only
  attachments (`record_attachments.portal_visible` false by default) (QA-18).
- Accept / decline the current revision (`POST /portal/api/v1/quotes/<id>/accept` with `{"revision", "termsHash"}`,
  Idempotency-Key; a confirmation summary first): same rules as 4.5; the accepted revision, buyer, time and terms
  hash are committed before the owner is notified.
- Open a dispute on an invoice (`POST /portal/api/v1/invoices/<id>/disputes`) and follow its status.

#### 10.3 Marketing (Team+, feature `marketing`)
- `communication_preferences` (append-only): `id`, `company_id`, `subject_kind` (`contact`, `lead`, `portal_user`),
  `subject_ref`, `email_norm`, `channel` (`email`), `status` (`express`, `implied`, `opt_out`), `source` (`form`,
  `import`, `portal`, `unsubscribe`, `staff`, `purchase`), `evidence`, `implied_expires_at` (CASL: 2 years after a
  purchase, 6 months after an inquiry), `recorded_by`, `recorded_at`. The current state is the latest row per
  `(company_id, email_norm, channel)`. 0039's `cConsent` / `lOptOut` columns become a cache of it.
- `mail_suppressions`: `company_id`, `email_norm`, `reason` (`bounce`, `complaint`, `invalid`, `manual`), `at`;
  unique `(company_id, email_norm)`.
- `audiences`: `id`, `company_id`, `name`, `filters` (allow-list: language, province / region, customer type,
  purchase history (invoiced in the last N days, total over X), pipeline stage, tag). `POST .../preview` returns the
  count after dedupe by `email_norm` and exclusions (opted-out, expired implied consent, suppressed, invalid).
- `campaigns`: `id`, `company_id`, `name`, `cStatus` (`draft`, `scheduled`, `sending`, `completed`, `cancelled`),
  `audience_id`, `template_code` (FR required, EN optional, Bill 96), `scheduled_at` + `timezone`, `cApprovedBy`,
  `cUtmCampaign` (code in `utm_campaigns`). Test send to staff addresses only.
- `campaign_recipients`: **UNIQUE (campaign_id, email_norm)**, `status` (`queued`, `sent`, `failed`, `excluded`),
  `reason`, `sent_at`. At dispatch each recipient's eligibility is checked again (opt-out after scheduling ->
  `excluded`); the send goes through the outbox with the dedupe key `campaign:<id>:<email_norm>`, so a retried job
  sends once (QA-20). CASL footer and `/u/<token>` unsubscribe (0039).
- `campaign_events` (`delivered`, `failed`, `unsubscribe`, `click`) and the click redirect `/c/<token>` (sets the
  UTM on a lead created from it). The campaign code travels lead -> quote -> order (`cUtmCampaign`).
  `campaign_attributions`: **UNIQUE (campaign_id, order_id)**, order total and currency at confirm; rule:
  last-touch, the order's `cUtmCampaign`; a replayed event adds nothing (QA-21).

### 11. Cross-cutting contracts (C1-C8)
1. **`/api/v1` (C2).** New endpoints exist only under `/api/v1`. Existing JSON routes get a `/api/v1` alias over the
   same handlers; `/api/...` stays for the current screens and integrations until they move. Lists: SQL paging
   (`page`, `size` <= 200, `sort`), documented filters, `X-Total-Count`.
2. **Errors (C4), supersedes the 400 of 0033.** Body as 0033 `{"error", "field", "detail"}`. **422** for every
   validation error (required, format, range, unknown reference, business-rule field errors such as
   `over_credit`); **409** for state: `invalid_state` (detail = current status), `stale_version` (sent `iVersion`
   or `If-Match` differs; `detail` = current version), `conflict` (lock / race), `quota_exhausted` /
   `limit_reached` (0040), `already_invoiced`, `credit_hold`, `approval_required`, `revision_superseded`,
   `quote_expired`; **403** `forbidden` (role), `upgrade_required` / `module_read_only` / `feature_unavailable`
   (0040); **404** `not_found` (also a record outside the record scope or customer scope). The PowerWARE XML
   routes (`/cgi-bin/`, ttError) do not change. The switch is one task (W0): `core/errors.py`, the screens'
   `api()` helper, the tests, and a note to the SkyAI repository for its JSON calls, if any.
3. **Idempotency (C3).** `idempotency_keys`: `company_id`, `actor` (user / agent key / portal user), `route`,
   `key`, `request_hash`, `status` (`in_progress`, `done`), `response_status`, `response_body`, `created_at`;
   unique `(company_id, actor, route, key)`; kept 48 hours. Required on the POST actions of section 13 (missing:
   422 `required/Idempotency-Key`). Same key and body -> the stored response (header `Idempotent-Replay: true`);
   same key, other body -> 422 `idempotency_key_reuse`; still running -> 409 `request_in_progress`. The domain
   uniqueness (conversion, billing, runs, recipients, attributions) also holds for **different** keys.
4. **Roles and enforcement (C5).** Section 12. Checked in services, exports, background jobs and agent tools (the
   Agent Key acts for a named user with that user's role, not as admin, for these modules).
5. **Outbox (C6).** `outbox_events`: `id`, `event_id` UUID unique, `company_id`, `branch_id` (nullable), `topic`,
   `aggregate`, `aggregate_id`, `payload`, `dedupe_key` (unique per company when set), `consumer`, `status`
   (`pending`, `processing`, `done`, `failed`, `dead`), `attempts`, `next_try_at`, `last_error`, `created_at`.
   Written in the business transaction; one worker (scheduler lock of 0039) with bounded retries (1 min, 5 min,
   30 min, 2 h, 12 h, then `dead`); screen `admin.jobs` lists failed / dead events with **replay**. 0039's
   `mail_outbox` keeps its table and uses the same retry policy and screen.
6. **Audit and clock (C7).** The audit log (+) `company_id`, `actor_kind`, `action`, `object_type`, `object_id`,
   `before`, `after` (JSON, personal data masked: e-mails, phones, addresses), `correlation_id`. `X-Correlation-Id`
   read or generated per request, echoed in the response, put on outbox events and logs; never credentials.
   `powererp/core/clock.py` (`now()`, `business_today()`) is the only time source of these modules, overridable in
   tests (the "controlled clock" of the spec).
7. **Domain chain (C1).** Every link is a column with a company-scoped FK and line-level source ids:
   lead -> quote (`iOpportunity`), revision -> order (`iSourceRevision`, `iSourceQuoteLine`), order line ->
   delivery line -> invoice line (`iOrderLine`, `iDeliveryLine`) -> allocation. Issued records keep immutable price
   and tax snapshots.
8. **Interface quality (C8).** Loading / empty / error with retry on every new screen, unsaved draft kept on a 422
   (form state not cleared), keyboard and labels, responsive at 390 px, timestamps in company time, localized dates,
   currency and decimal separators (QA-24).

### 12. Plans and roles

#### 12.1 Features (registered in 0040's registry; checked by its capability service)
Every `Screen` action declares a feature key. Until 0040's service lands, the keys map onto today's module keys
(`crm`, `quotes`, `sales`, `ar`) through the existing gate. The plan lines below are the **initial data** of the
registry; the operator can move them (nothing commercial is code, 0040).

| Feature | Free | Team | Business | Industry | Actions it gates |
|---|---|---|---|---|---|
| `crm.basic` | yes (100 contacts) | yes | yes | yes | customers, contacts, pipeline, activities, follow-ups, timeline, saved views, export |
| `crm.advanced` | - | yes | yes | yes | import, merge, assignment, scoring, web-to-lead, team inbox, CRM reports |
| `sales.catalog` | yes | yes | yes | yes | items, services, base price, barcode, archive |
| `sales.pricing_advanced` | - | yes | yes | yes | variants, customer / tier lists, dated lines, reprice |
| `sales.quotes` (09A) | yes (10 new / month) | yes | yes | yes | quote create, send, revise, manual accept, PDF |
| `approvals` (40) | - | yes | yes | yes | discount approval, PO approval |
| `sales.orders` (09B) | - | yes | yes | yes | convert, direct order, confirm, cancel lines, manual fulfill, invoice from order |
| `sales.reservations` | - | - | yes | yes | reserve, planning, shortage proposals, split deliveries from reservation |
| `sales.invoices` | yes (5 issued / month) | yes | yes | yes | standalone invoice, issue, credit, void, PDF |
| `ar.payments` | yes | yes | yes | yes | payments, allocation, unapplied, reversal, refund |
| `ar.receivables` | - | yes | yes | yes | aging, statements, promises, credit hold, reminders, disputes, recurring invoices |
| `accounting` | - | - | yes | yes | journal sync of the events, reconciliation |
| `portal` | - | yes | yes | yes | invitations, links, portal accept, buyer views |
| `marketing` | - | yes | yes | yes | consent, audiences, campaigns, attribution |

When a feature ends (downgrade or trial end, 0040): its writes answer 403 `module_read_only`, reads and exports stay;
portal logins and quote links stop (history kept); scheduled campaigns, recurring schedules and reminders pause;
reservations stay but no new ones; the resolver falls back to base prices for new drafts; issued and accepted
documents never change.

#### 12.2 Role presets (seeded roles, editable; record scope of 0039)
| Area | rep (scope own) | manager (team) | finance (all) | marketing (all) | owner (all) |
|---|---|---|---|---|---|
| CRM | full on own; no merge | + merge, assign, import, close others' | view | view, consent | all |
| Catalog | view, no cost | + edit, cost | view, cost | view | all |
| Quotes | create, edit, send, revise, manual accept, convert | + approve, reprice, override hold | view | - | all |
| Orders / deliveries | view, create from quote | + confirm, cancel lines, fulfill | view, invoice | - | all |
| Invoices / credits | view | view | create, issue, void, credit, send | - | all |
| Payments / AR | view balance | view | record, allocate, reverse, refund, credit hold, disputes, statements, accounting retry | - | all |
| Portal | invite own customers' contacts | invite, revoke | invite, revoke | - | all |
| Marketing | - | view | - | audiences, campaigns, approve | all |
| Plans, roles | - | - | - | - | yes |

**buyer** is the portal identity (10.1), not a role. QA-23: a rep calling credit (`/invoices/<id>/credit`) gets 403
`forbidden`, an export of items without `inv.items:cost` has no cost columns, and a manager-only action called
through an agent key acting for a rep is 403 (the Maestro part of QA-23 is tested with the Maestro integration,
last).

### 13. API contract (all under `/api/v1`, JSON, errors as section 11.2)
`IK` = `Idempotency-Key` required. `V` = `iVersion` (or `If-Match`) required.

| Method | Path | IK | V | Body (main fields) | Success | Errors |
|---|---|---|---|---|---|---|
| GET/POST/PUT/DELETE | `/saved-views[?screen=]`, `/saved-views/<id>` | | | `screen, name, filters, sort, columns, isDefault, shared` | 200/201 | 422 `invalid_filter` |
| POST | `/customers/import` (multipart, `dryRun`) ; GET `/imports/<id>` | yes | | `kind, file` | 202 job | 422 `invalid_file`, 409 `limit_reached` |
| GET | `/customers/duplicates` ; POST `/duplicates/<id>/dismiss` | | | | 200 | |
| GET | `/customers/<code>/merge-preview?others=a,b` | | | | 200 field table | 422 |
| POST | `/customers/merge` | yes | yes | `master, others[], fields{}` | 200 | 403, 409 `stale_version`, 422 `same_customer` |
| GET | `/customers/<code>/timeline`, `/summary`, `/statement` | | | | 200 | 404 |
| POST | `/customers/<code>/credit-hold` | yes | yes | `hold, reason` | 200 | 422 `required/reason` |
| GET | `/pricing/resolve?customer&item&qty&uom&date&currency` | | | | 200 `{price, discountPct, source, rule}` | 422 `ambiguous_price` |
| POST | `/items/<code>/variants` | yes | | `attributes{}` | 201 list | 422 |
| GET/POST | `/quotes` ; GET/PUT/DELETE `/quotes/<id>` | | PUT | header + `lines[]` (current draft revision) | 200/201 | 409 `quota_exhausted`, 409 `invalid_state`, 422 |
| POST | `/quotes/calc` | | | header + lines | 200 (lenient, `warnings`) | |
| POST | `/quotes/<id>/submit`, `/approve`, `/reject` | yes | yes | `revision`, (`reason`) | 200 | 403, 409 `self_approval`, `approval_stale` |
| POST | `/quotes/<id>/send` | yes | yes | `revision, recipients[], templateCode, message, manual` | 200 + event | 409 `approval_required`, 422 `no_consent`, 503 `mail_not_configured` |
| POST | `/quotes/<id>/accept` | yes | | `revision, acceptedBy, acceptedAt, evidenceAttachmentId \| evidenceNote` | 200 | 409 `revision_superseded`, `quote_expired`, `already_accepted`; 422 `required/evidence` |
| POST | `/quotes/<id>/decline` | yes | | `revision, reason` | 200 | 409 |
| POST | `/quotes/<id>/revise` | yes | yes | `revision` | 201 new revision | 409 `invalid_state` |
| POST | `/quotes/<id>/reprice` | | yes | `confirm, lines[]` | 200 preview / applied | 409 `invalid_state` |
| POST | `/quotes/<id>/convert` | yes | | `revision` | 201 / 200 replay | 403 `upgrade_required`, 409 `not_accepted`, `credit_hold`, `conflict` |
| GET | `/quotes/<id>/revisions`, `/revisions/<n>/pdf`, `/events` | | | | 200 | 404 |
| GET/POST | `/orders` ; GET/PUT `/orders/<id>` | | PUT | | 200/201 | 403, 422 |
| POST | `/orders/<id>/confirm` | yes | yes | | 200 + reservations | 409 `credit_hold`, `invalid_state` |
| POST | `/orders/<id>/lines/<lineId>/cancel` ; `/orders/<id>/cancel` | yes | yes | `qty, reason` | 200 | 422 `over_cancel`, `required/reason` |
| POST | `/orders/<id>/reserve` ; `/planning/run` | yes | | | 200 | 403 `upgrade_required` |
| GET/POST | `/purchase-proposals` ; POST `/purchase-proposals/<id>/approve` | yes | yes | | 200 + PO draft | 409 |
| POST | `/orders/<id>/fulfill` | yes | yes | `warehouse, shippedAt, lines[{orderLineId, qty, lots[]}]` | 201 delivery | 422 `over_delivery`, 409 `insufficient_stock` |
| GET | `/deliveries`, `/deliveries/<id>` ; POST `/deliveries/<id>/cancel` | cancel | cancel | | 200 | 409 `already_invoiced` |
| POST | `/orders/<id>/invoice` | yes | | `deliveryLineIds[]` | 201 draft invoice | 409 `already_invoiced`, `nothing_to_invoice` |
| GET/POST | `/invoices` ; GET/PUT `/invoices/<id>` (alias of `/api/sales-invoices`) | | PUT | | 200/201 | 409 `immutable`, 422 |
| POST | `/invoices/<id>/issue` | yes | yes | | 200 | 409 `quota_exhausted`, 422 `no_tax_rate`, `exchange_rate_required` |
| POST | `/invoices/<id>/void` | yes | yes | `reason` | 200 | 409 `invalid_state` |
| POST | `/invoices/<id>/credit` | yes | yes | `lines[{invoiceLineId, qty}], reason, return, note` | 201 issued credit note | 403, 422 `over_credit`, `required/cCreditReason` |
| POST | `/invoices/<id>/send` | yes | | `recipients[]` | 200 | 503 `mail_not_configured` |
| GET/POST | `/payments` ; GET `/payments/<id>` | POST | | `customer, date, method, reference, amount, currency` | 201 | 422, warning `possible_duplicate` |
| POST | `/payments/<id>/allocate` | yes | yes | `allocations[{invoiceId, amount}]` | 200 balances | 422 `customer_mismatch`, `currency_mismatch`, `over_allocation`; 409 `invalid_state` |
| POST | `/allocations/<id>/unallocate` ; `/payments/<id>/reverse` ; `/payments/<id>/refund` | yes | yes | `reason` / `amount, method, reference` | 200 | 409, 422 |
| GET/POST/PUT | `/recurring-invoices[/<id>]` ; POST `/<id>/pause`, `/resume` | pause | yes | schedule + lines | 200 | 403 |
| GET | `/receivables/aging`, `/receivables/reconciliation` | | | | 200 | 403 |
| GET/POST/PUT | `/payment-promises[/<id>]` | POST | | | 200/201 | 422 |
| GET | `/disputes` ; POST `/disputes/<id>/resolve` | yes | yes | `outcome, note` | 200 | 422 `required/note` |
| GET | `/accounting/events?status=` ; POST `/accounting/events/<id>/retry` | retry | | | 200 | 403 |
| GET/PUT | `/sales/settings` | | yes | thresholds, approval, validity days, hold rules, reminder steps | 200 | 422 |
| POST | `/portal-invitations` ; `/<id>/revoke`, `/<id>/reissue` | yes | | `customer, contactUid` | 201/200 | 409 `already_active`, 403 `upgrade_required` |
| GET/POST | `/audiences[/<id>]` ; POST `/audiences/<id>/preview` | | | `filters` | 200 count | 422 `invalid_filter` |
| GET/POST/PUT | `/campaigns[/<id>]` ; POST `/test-send`, `/approve`, `/schedule`, `/cancel` | yes (actions) | yes | | 200 | 409 `invalid_state` |
| GET/POST | `/communication-preferences`, `/suppressions` | POST | | | 200/201 | 422 |
| GET/POST | `/portal/api/v1/me`, `/quotes`, `/orders`, `/invoices`, `/payments`, `/balance`, `/documents/<kind>/<id>/pdf`, `/quotes/<id>/accept`, `/decline`, `/invoices/<id>/disputes` | POST | | | 200 | 401, 404, 409 |
| GET/POST | `/q/<token>`, `/q/<token>/accept`, `/decline` ; `/c/<token>` ; `/u/<token>` (public) | accept | | | 200 / 302 | 404 `link_invalid`, 409 |

Example, conversion (spec "Example contract"):
```http
POST /api/v1/quotes/77/convert
Idempotency-Key: 6f1c2b8e-1d9a-4c55-9a7e-0b5d1f3e2a10
X-Company: 12
Content-Type: application/json

{"revision": 2}
```
```json
{
  "orderId": 5012, "orderNo": "SO-00012", "status": "confirmed", "billingStatus": "nothing",
  "sourceQuoteId": 77, "sourceRevision": 2, "currency": "CAD",
  "subTotal": "1080.00", "taxTotal": "161.73", "total": "1241.73",
  "taxes": [{"taxCode": "GST", "rate": "5", "base": "1080.00", "tax": "54.00"},
            {"taxCode": "QST", "rate": "9.975", "base": "1080.00", "tax": "107.73"}],
  "lines": [{"id": 9001, "product": "P100", "qtyOrdered": "12", "qtyReserved": "8", "qtyDelivered": "0",
             "qtyCancelled": "0", "qtyInvoiced": "0", "price": "100.00", "discountPct": "10",
             "amount": "1080.00", "sourceQuoteLine": 4410}],
  "shortages": [{"product": "P100", "warehouse": "MTL", "qty": "4", "proposalId": 31}],
  "replayed": false
}
```
201 the first time; 200 with `"replayed": true` on a replay or a second request (another key) for the same
revision. Errors: `403 {"error": "upgrade_required", "field": "sales.orders", "detail": "team,business,industry"}`;
`409 {"error": "not_accepted", "field": "revision", "detail": "sent"}`;
`422 {"error": "required", "field": "revision"}`.

Example, allocation (QA-15):
```json
POST /api/v1/payments/88/allocate   (Idempotency-Key, iVersion 1)
{"iVersion": 1, "allocations": [{"invoiceId": 7001, "amount": "1241.73"}]}
-> 200 {"paymentId": 88, "amount": "1300.00", "unapplied": "58.27", "currency": "CAD",
        "invoices": [{"invoiceId": 7001, "balance": "0.00", "status": "paid"}]}
{"allocations": [{"invoiceId": 7105, "amount": "58.27"}]}   (invoice of C02)
-> 422 {"error": "customer_mismatch", "field": "allocations[0].invoiceId"}
```

Example, quote validation (QA-06): `422 {"error": "positive", "field": "lines[0].dQty"}`.

### 14. Tables: tenant columns (decision 0038 rules)
Every new table: `company_id BIGINT NOT NULL` FK `companies`, every index leading with `company_id`, case-insensitive
keys with `<col>_ci` / `lower()`, an RLS policy in its migration (0038 §8), composite FK `(company_id, branch_id) ->
branches (company_id, id)` where `branch_id` exists.
- `branch_id` **NOT NULL** (documents and stock): `sales_quotes`, `sales_orders`, `sales_deliveries`,
  `customer_payments`, `customer_refunds`, `recurring_invoices`, `stock_reservations` (the warehouse's branch),
  `purchase_proposals`, `invoice_disputes` (the invoice's). Children and revisions inherit through their parent.
- `branch_id` **nullable**: `outbox_events`, `activities`, `crm_leads` (0039).
- **Company-wide** (no branch): `saved_views`, `import_jobs`, `crm_duplicate_candidates`, `item_attributes`,
  `payment_terms`, `credit_reasons`, `sales_settings`, `payment_allocations` (a payment of one branch may settle an
  invoice of another; the user must see both branches, else 404), `payment_promises`, `portal_users`,
  `communication_preferences`, `mail_suppressions`, `audiences`, `campaigns` and their children,
  `idempotency_keys`, `journal_entries` (branch on the lines).
- Migration numbers: **not assigned here**. They are handed out in the wave plan once 0040's migrations are
  numbered (0048 / 0049 are 0038's, 0050-0055 are reserved by 0039's CRM tasks 1-3, 5 and 12). Parallel tasks of a
  wave share the current head as `down_revision`; the merge migration closes each wave. Every migration is
  reversible (downgrade drops the new tables / columns); backfills: `customers.cCurrency` = company currency,
  `customers_contacts.cUid` generated, `price_lists.cKind` = `customer`, `cCurrency` = company currency.

### 15. Task breakdown (waves of about 5 parallel tasks)
Agents: `powererp-developer` (default), `database-optimizer` reviews each wave's tables before code,
`frontend-developer` for non-generic screens, `api-tester` writes the QA tests with each wave (QA-ID markers,
0040 / Task 2), then `code-reviewer` and `reality-checker`. 0039's tasks 0-3, 5-9 and 12 keep their content, placed
below. The orchestrator writes the shared-file blocks (routes, i18n, permissions, schemas) before each wave.

| Wave | Tasks in parallel | QA cases closed |
|---|---|---|
| W0 Foundations | F1 `/api/v1` aliases, 422 switch (errors, screens, tests, SkyAI note), `iVersion` / `If-Match` stale check · F2 outbox + worker + `admin.jobs` replay · F3 `idempotency_keys` + decorator · F4 audit before / after, correlation id, masking, `core/clock.py` · F5 `calc.py` per-line rounding, `currencies` decimals, `cCurrency` on customers / invoices, `payment_terms`, `dDueDate`, fixture tests | QA-06 (calculation), base of QA-09/14/22 |
| W1 CRM core (after 0039 T0 skeleton) | 0039 T1 records / activities + `remind_at` job · 0039 T2 CRM core + `mark_won` once + required loss reason · 0039 T3 mail · C4 customers v2 (status, external id, contact `cUid` and roles, norms, credit fields) + role presets and record scope · P1 variants, barcode, archive check, cost visibility (`inv.items:cost`) | QA-02, QA-03, QA-04, QA-23 (cost export) |
| W2 CRM extras and pricing | Import + duplicates + merge preview / merge · saved views + timeline + related panel + owner report (with 0039 T6) · 0039 T7 + T8 pipeline and activities screens · 0039 T5 assignment, scoring, web-to-lead · P2 resolver v2 (customer -> tier -> base, dated lines, overlap, rule, currency) + reprice | QA-01, QA-05 |
| W3 Quotes 09A | Q1 quote tables, service, revisions, state machine, server recompute, quota hook · Q2 approval settings, submit / approve, send, evidence, links, expiry job, manual accept · Q3 `core/pdf.py` (WeasyPrint) + FR / EN templates (quote, invoice, credit, statement) · Q4 quote screens (editor with live totals, revisions, approval, send dialog) · 0039 T9 CRM setup screens + roles screen | QA-06 (PDF), QA-07, QA-08 |
| W4 Orders 09B | O1 orders, idempotent conversion, confirm, line cancel, `mark_won` · O2 reservations, planning, purchase proposals, PO approval · O3 deliveries / fulfill, services without stock, invoice from deliveries + `sales_delivery_billing` · O4 order and delivery screens · I1 invoice statuses (issued / paid / voided, overdue), void, credit reasons and the credit action | QA-09, QA-10, QA-11, QA-12, QA-13, QA-16 |
| W5 Cash and receivables | I2 payments, allocations, unapplied, reversal, refunds · I3 recurring invoices + reminder steps + promises · R1 aging, statements (PDF), credit hold · R2 accounting events -> journal, sync state, retry, reconciliation · I4 payment / AR / dispute-desk screens | QA-14, QA-15, QA-22, QA-23 (credit by rep) |
| W6 Portal and marketing | X1 portal identity, invitations, guard, buyer views, accept / decline, disputes (+ reminder hold) · X2 portal screens (390 px first) · M1 consent log, suppressions, audiences + preview · M2 campaigns, dispatch, tracking, attribution · M3 marketing screens | QA-17, QA-18, QA-19, QA-20, QA-21 |
| W7 Closing | QA-40 end-to-end (lead -> quote -> portal accept -> 8 + 4 deliveries -> two invoices -> settlement, history export, C02 denied) · Playwright 390 / 1440 px, FR / EN, save failure and retry, print (QA-24) · feature keys wired to 0040's capability service (if landed) and plan-split tests · demo data and help pages · final merge migration | QA-24, QA-40 |

Each wave ends with `code-reviewer` per task, `reality-checker` on the merged tree, the user's browser test and a
fix round (assessment section 7: 2-3 hours of agent time per wave, about 1-1.5 working days end to end).

#### Implementation notes (wave 4: F1, F5, 0039 T0-T1, P1, C4; migrations 0053-0056)
Departures from this decision and choices made while building; later tasks follow them.

**F1 (`/api/v1` and stale checks)**
- `/api/v1` is one WSGI path alias (`core/api_version.py`): `/api/v1/<rest>` is rewritten to `/api/<rest>` unless a
  route is written under `/api/v1`, so every guard sees the path it knows. New routes live under `/api/v1` only.
  Exception kept from wave 4: the `item-attributes` CRUD is under `/api` (reachable through the alias); new work
  follows the `/api/v1`-only rule.
- `core/versioning.py` is the one stale check: `iVersion` in the body or `If-Match`, checked on the locked row,
  409 `stale_version` (`detail` = current version). Optional on existing `/api` routes, `required=True` for new
  Sales v2 actions. The generic form sends the whole model, so screen saves of sales invoices are now version-checked.
- Invoice `iVersion` is 0 on rows written before 0053 and 1 on new ones. Customers (C4) have their own `iVersion`
  check written before the helper existed (no `If-Match` yet): move it onto `core/versioning.py` in a later task.

**F5 (calculator and money masters)**
- `sales/calc.py` is the one calculator (quotes, orders, invoices, credits); `TaxCalculator` only supplies rates.
  Per-line rounding of section 7.2 is in effect on invoices.
- `currencies` and `payment_terms` are per-company tables with code fallbacks (CAD/USD/EUR; DUE, N15...EOM30); an
  unknown `N<days>` code is read as days, an empty or unknown term is due on the invoice date; `dDueDate` is set at
  posting. Migration 0053's `due_date` backfill only reads `N<days>` codes (EOM30 history gets the invoice date).
- They ride on the `admin.taxes` permissions until they get a screen.
- Not adopted yet: the 7.2 validation codes (`positive`, `non_negative`, `range` on lines); invoices still raise
  `negative` / `out_of_range` (I1/Q1).

**0039 T0-T1 (CRM skeleton, activities; migration 0054)**
- The stage key is `cCode` only (unique per company) with a `cTeam` field (empty: every team), replacing 0039's
  `(cTeam, cCode)`; a stage of another team is 422 `stage_not_in_team`.
- `crm_leads` and `activities` are Core tables with their own repositories (nullable `branch_id`, scope
  `branch_id IS NULL OR IN tenant.branch_ids()`).
- Entering or leaving a won stage by any path needs `crm.pipeline:close` (403 `forbidden/cStage`, detail
  `close_required`); `mark_won` is exempt.
- Interfaces: `container.get("crm").mark_won(no, order_id)` -> `won` / `already_won`; `for_quote(no)`;
  `container.get("activities").register_model(...)`; outbox `activity.reminder` {activity, user, resModel, resId,
  deadline, summary}; `container.get("crm_teams").teams_of(user)` gives the active teams a user leads or belongs to
  (used by the `team` record scope).
- `permissions.SCREEN_FEATURES` (screen -> plan feature) is new; CRM screens are `crm.basic`. The CRM screens are MENU entries marked
  `soon: true` (`static/js/routes.js`: drawn as a disabled placeholder, never opened, route reserved:
  `/crm/pipeline`, `/crm/activities`, `/crm/teams`, `/crm/setup`) so `test_screens_are_menu_entries` holds and the
  roles screen names them (EN / FR menu texts); `crm.opportunities` gave way to `crm.pipeline`. The screens wave
  drops `soon` on each entry it builds and takes it out of `PENDING` in `tests/js/help.test.mjs`.
- The `cReferredBy` column is `referrer` (any `*_by` column is treated as a user name by privacy).

**P1 (catalog v2; migration 0055)**
- The variant values table is `products_variant_values` (the items table is `products`).
- Archive is not a new status: `cStatus` in {inactive, discontinued}; `ProductService.for_new_line` is the check
  quote and order lines call. Sales invoices keep `not_sellable/lines`.
- Cost hiding (`inv.items:cost`) covers the item master only; stock, valuation, reports and Agent Keys still show
  costs (follow-up). The migration grants `inv.items:cost` to every role with `inv.items:view` (nobody loses
  anything), so upgraded databases and demo resets differ for rep-like roles until the presets decide.
- The variants plan gate (`sales.pricing_advanced`, Team+) is not wired: the feature key does not exist yet.

**C4 (customers v2, record scope; migration 0056)**
- `core/record_scope.py` is the one record-scope helper: out of scope is 404, `find()` between modules stays
  unscoped; Agent Keys, the API key and jobs are `all`. Existing roles were set to `all`; new roles default to `own`.
- `customers.salesperson`, `team` and `customers_contacts.mobile` are in 0056: the CRM tasks must not add them again.
- `lPrimary` is stored in `is_primary`; the contacts grid sends `lBilling`; the `lInvoices` alias goes next release.
- The contact uid is globally unique (child tables have no `company_id`), not `(company_id, uid)`.
- An empty customer code takes the next `CUSTOMER` number (`cCustomerPrefix` + `iCustomerDigits`).
- Follow-ups: `customers.salesperson` is not in privacy `USER_COLUMNS` yet; `cTermCode` is still free text (payment
  terms now exist: make it a reference); the roles and customer screens do not show the new fields yet.

#### Implementation notes (wave 5: the CRM screens of 0039 and the meters of 0040 T5)
Departures from this decision and choices made while building; later tasks follow them.

- **CRM screens built** (`static/js/screens/pipeline.js`, `lead.js`, `activities.js`, `crm-common.js`,
  `crm-dialog.js`; `static/js/resources/crm.js` for teams, stages and setup; texts in `static/i18n-crm.js`, French
  block first, loaded by `static/index.html`). `soon` is gone from the four CRM menu entries; their feature is
  `crm.basic` (Free), drawn by the menu from `GET /api/account/capabilities`.
- `tests/test_static.py` reads i18n files whose French block comes first (it assumed English first).
- `crm.pipeline` reads the `customers` lookup (the lead form's customer field). The `salespersons` lookup (0039 §5)
  is not there yet: owner and assignee are free text.
- `api()` in `core.js` sends no `Idempotency-Key` (optional on the server); the CRM POSTs go without one.
- Backend follow-ups: `GET /crm/pipeline` returns open cards only (the Won column is always empty; a won opportunity
  is reopened from its form); the lead form reads its team's stages through
  `GET /api/v1/crm/pipeline?team=X&salesperson=__none__` (a light stages-of-team read would be cleaner).
- **Meters of section 12 / 0040 §6:** invoices consume one `invoices` unit at posting (request id
  `sales_invoice:<iNo>`; credit notes are not counted); quotes must consume at the first save of a quote root
  (`quote_root:<id>`) when the quotes screens land. Contacts follow §2.2 (see 0040 wave 5 notes): a new lead with no
  customer, a lead becoming a prospect again and a customer (re)activated with contacts check `limit.contacts`.
- Feature key naming: `sales.pricing_advanced` (§12.1) everywhere; 0040 §2 was corrected to match (0040 wave 5
  notes).
- Nobody has opened the CRM screens in a browser yet (1440 / 390 px, FR / EN).

#### Implementation notes (wave W2, task P2: price resolver v2 and reprice; migration 0062)
Departures from this decision and choices made while building; later tasks follow them.

- One resolver: `container.get("pricing")` (`powererp/modules/sales/pricing.py`). `price(customer, item, qty, uom,
  on, currency)` answers the V2 fields plus `cCurrency`, `cPriceRule`, `iPriceLine`, `warnings`; `reprice(lines,
  customer, on, currency, only)` answers the per-line before / after without changing anything (the document applies
  `after` to the lines marked `lRepriced` and saves with its version). Quotes (W3) and orders (W4) call both; sales
  invoices already do (`POST /api/v1/sales-invoices/<no>/reprice`; `/quotes/<id>/reprice` follows the same body).
- Sources renamed as §3 says: `customer_list`, `tier_list`, `base`, `manual`. Invoice lines saved before keep
  `price_list` / `product` (the screens read both). `cPriceRule` is stored on invoice lines (`price_rule`); the
  invoice grid does not show it (no room at 1280 px); the quote editor should.
- "Customer overrides" are the customer's own list (kind `customer`); there is no per-customer override table.
  Existing lists became kind `customer`, currency = the company's. A list keeps its kind while customers use it (422
  `invalid_choice/cKind`); `customers.cPriceList` must be a `customer` list, `cTierList` / `cDefaultTierList` a `tier`
  list (422 `invalid_choice`). Lookups `price_lists` (customer kind) and `tier_lists`.
- `dMinQty` keeps its default 0 (= from any quantity), not 1. List-level dates (`dStartDate` / `dEndDate` of the
  list) are kept and apply with the line dates. Dates are days of the company's time zone (`values.today()` on
  `core/clock.py`); the document date wins when given.
- Discounts: the winning line's, else the category's in the customer list then in the tier list, else the
  customer's. A product whose base currency (`products.cCurrency`, the company's when empty) is not the document's
  has no price: the save is 422 `required/lines` (detail `line n: dPrice`), the preview warns `no_price_in_currency`;
  its minimum price is not checked.
- Plan gate: the resolver uses steps 1-2 only when `sales.pricing_advanced` is writable (Team+; read mode falls back
  to base); `/api/v1/pricing/resolve` follows its screens (base price always); reprice is `sales.pricing_advanced`
  (`ENDPOINT_FEATURES`), permission `sales.invoices:edit`. Reprice of a posted invoice or a credit note: 409
  `invalid_state` (detail `posted` / `credit`).
- `permissions.ENDPOINT_FEATURE_PREFIXES` (new) gives the CRM routes of W2 their feature by endpoint prefix
  (`crm.import*`, `crm.duplicate*`, `crm.merge*`, `crm.assignment*`, `crm.scoring*`, `crm.webform*`,
  `crm.web_to_lead*`, `crm.report*` -> `crm.advanced`; `crm.views*`, `crm.saved_view*`, `records.saved_view*`,
  `crm.timeline*`, `crm.customer_timeline*`, `crm.customer_summary*`, `crm.related*` -> `crm.basic`). The screen
  permissions of those routes still go in `SCREENS`. **Replaced at the wave 6 integration** (below): the prefixes
  are now the real blueprints'.

#### Implementation notes (wave 6 = W2: CRM import / duplicates / merge, saved views / history / report, assignment / scoring / web-to-lead; integration)
Departures from this decision and choices made while building; later tasks follow them. A supersession of the
parts of decision 0039 listed under task C is still to be proposed as its own decision (0039 is Accepted).

- **Migrations, one chain:** 0058 -> 0059 (CRM import, duplicates, merge) -> 0060 (saved views) -> 0061 (assignment,
  scoring, web form) -> 0062 (price resolver v2) -> 0063 (account owner, 0040 §16). Every new table has RLS through
  0050's `enable_rls()`.
- **Endpoint features** (`permissions.ENDPOINT_FEATURE_PREFIXES`, first match wins): `crm_data.*` -> `crm.advanced`;
  `crm_insights.owner_report` -> `crm.advanced`; other `crm_insights.*` -> `crm.basic`. Task C's routes have their
  own `ENDPOINT_FEATURES` lines. The saved views (`views.*`) are `OPEN_ENDPOINTS`: the service checks
  `<screen>:view` and the screen's feature for the screen named.
- **Task A (import, duplicates, merge; `powererp/modules/crm_data`).** Routes differ from §13:
  `GET|POST /api/v1/imports` (kind in the body; multipart or JSON base64), `GET /api/v1/imports/<id>`,
  `POST /api/v1/imports/<id>/preview {mapping}`, `POST /api/v1/imports/<id>/confirm`;
  `GET /api/v1/crm/duplicates?kind=customer|lead&status=` (the form warning keeps `GET /api/v1/customers/duplicates`),
  `POST /api/v1/crm/duplicates/scan`, `POST /api/v1/crm/duplicates/<id>/dismiss`,
  `GET /api/v1/customers/<code>/merge-preview?others=`, `POST /api/v1/customers/merge {master, others[],
  fields{field: code of the customer whose value is kept}, versions{code: iVersion}}` (versions required, 409
  `stale_version`). Added at the integration: `GET /api/v1/crm/leads/<no>/duplicates` -> `{items: [{iNo, cName,
  cEmail, dScore, reasons}]}` (the open pairs of a lead, the other side; caller's branches; permission
  `crm.pipeline:view`, feature `crm.advanced`), read by the lead form.
  - The import runs in the request's transaction with a savepoint per row (not batches of 500); 5 MB / 10,000 rows.
    The Free contacts limit is all-or-nothing at confirm (409 `limit_reached/contacts`, detail with `fit`).
    "raison sociale" maps to the legal name. Duplicates are flagged (trigram >= 0.6, e-mail, phone, NEQ), never merged.
  - Merge: the master keeps its code and id; the others are archived with `merged_into`, their external id cleared;
    children move by SQL; issued invoices stay. `crm_data` reads and writes the tables of customers, leads, records
    and draft invoices through the models (a merge is cross-module by nature): an exception to "through the
    container" to confirm with the architect. `tenant.branch_scope(t, shared=True)` is the "no branch or my
    branches" rule.
  - Not done: editing a merged customer is not blocked; no lead merge (pairs of leads can only be dismissed); no
    `cBusinessNo` on the customer form. Role presets done in the wave 6 fixes: the manager preset
    (`auth/roles.py` PRESETS, in code, no migration) has `crm.import:*`, `crm.duplicates:*` (merge included),
    `crm.pipeline:view` + `edit_shared_views` and `crm.report:view`. The cross-module merge is recorded in 0043 §4.
- **Task B (saved views, history, related panel, owner report).** `saved_views` table (private, team or company;
  `GET|POST /api/v1/saved-views?screen=`, `PUT|DELETE /api/v1/saved-views/<id>`), generic
  `powererp/modules/views` (`ViewScreen` per screen; the pipeline registers its filters, sorts, columns).
  `GET /api/v1/crm/leads/<no>/history` (messages + activities + audit, cursor `iso|rank|id`),
  `GET /api/v1/crm/leads/<no>/related`, `GET /api/v1/customers/<code>/timeline|summary`,
  `GET /api/v1/crm/reports/owners?from=&to=&team=&salesperson=` (screen `crm.report`, `#/crm/report`, feature
  `crm.advanced`). The existing lead routes (list, item, pipeline, timeline) still ignore the record scope; the new
  ones apply it. Quotes / orders join the related panel through `insights.register_related(name, fn)`.
  - Badges, wired at the integration: the score badge reads `score` (task C always sends it) and is hidden at 0
    (no rule scored the lead); the lead form lists `GET .../leads/<no>/duplicates` (task A). The list / kanban
    duplicate badge reads `iDuplicates` on the lead rows, which no endpoint sends yet: hidden.
- **Task C (assignment, scoring, web-to-lead; `crm/automation.py`, `assign.py`, `scoring.py`, `capture.py`).**
  Settings under `/api/v1/crm/settings/{assignment,scoring,web-form}`, `POST /api/v1/crm/assign`,
  `POST /api/v1/crm/leads/<no>/assign`, `POST /api/v1/crm/scoring/recompute`,
  `POST /api/v1/crm/settings/web-form/token`, public `POST|OPTIONS /api/v1/public/crm/web-leads`. Departures from
  0039: the token `wf_<company>_<random>` is a plain public identifier in the body (not an `X-Capture-Key` header
  stored as sha-256); CORS `*` (no allowed origins); no signed form timestamp; Turnstile through the container's
  `captcha` (0039 had it out of scope); the form answers 404 when off or the plan lacks `crm.advanced`, and 200
  `{ok:false}` when contacts are full (owner told once per 24 h). Assignment: first matching rule wins (territory /
  source), a rule's user beats the team's round robin (alphabetical, locked cursor per team), capacity = leads of
  the last 30 days; only on create and "Assign now" (no 15-minute scheduler). Scoring is rule based (<= 50 rules,
  0..100, `crm_leads.score`), not naive Bayes, and does not change `dProbability`. Review follow-ups: hash the IP
  with an HMAC / daily salt, count failed captcha / 422 posts in the limits, check the idempotency key before the
  captcha, reserve the `web` user name.
- **Screens and menu:** CRM menu adds `crm.report` (`/crm/report`), `crm.import` (`/crm/import`), `crm.duplicates`
  (`/crm/duplicates`), wired in `router.js`, `canOpen` and `activeMenuRoute`; the menu texts are in
  `static/i18n-crm.js` (the A / B blocks; task E's duplicate block was dropped). Task C's tabs live under
  `/crm/setup`. Not tested in a browser yet (1440 / 390 px).

#### Implementation notes (wave 7 = W3: quotes backend, PDF, quote screens, CRM follow-ups; integration)

- **Quotes API (task A; `sales/quotes.py`, `quotes_repository.py`, `quotes_api.py`, migration 0065).** Tables
  `sales_settings`, `record_attachments` (0039 §2.1), `sales_quotes`, `sales_quote_revisions`, `sales_quote_lines`,
  `sales_quote_line_taxes`, `sales_quote_events` (no UPDATE for `powererp_app`), `sales_quote_links`, all under RLS.
  Departures from §4 / §13 (the list is also at the top of `quotes.py`):
  - The revision status "pending approval" is stored and answered as **`pending`** (not `pending_approval`).
  - Every change is checked against the **root's** `iVersion` (body or `If-Match`); the action bodies' `revision`
    is the revision **number** (`iRevision`); another revision than the current one answers 409
    `revision_superseded`.
  - Existing codes reused: negative price 422 `negative`, bounds 422 `out_of_range`, approver who wrote the revision
    403 `self_approval` (owner / administrator may approve their own); `no_consent` is never answered (operational
    mail). New codes: `approval_required`, `approval_stale`, `revision_superseded`, `quote_expired`,
    `already_accepted`, `link_invalid`. The `detail` of 409 `approval_required` is the quote's largest discount, not
    the threshold; the threshold is the revision's `dApprovalThreshold`.
  - An edited approved revision goes back to Draft but keeps its approval and old hash: send answers 409
    `approval_stale` while an approval is still needed. Approvals apply only when the setting is on and the plan has
    `module.40`; Free sends as is.
  - The quote e-mail goes through the mail service's after-commit queue (the link token is never stored); 503
    `mail_not_configured` before anything is written. Links are `q<company>_<random>`, stored as sha-256, made only
    with `sales.quote_links` (always in single mode) and a non-manual send. Their base address is **`ERP_PUBLIC_URL`**
    (http(s) with a host, else 503), never the request's host: every deployment that sends quotes must set it.
  - Extra routes: `POST /api/v1/quotes/<id>/attachments` (evidence: multipart `file` or JSON base64, 201 `{id}`;
    permission `accept`), `GET|PUT /api/v1/sales/settings` (PUT needs `approve`),
    `GET /api/v1/crm/leads/<no>/quotes` (permission `crm.pipeline:view`, feature `sales.quotes`, the lead through the
    CRM's scoped `get`: 404 outside the caller's scope). `iOpportunity` is the lead **number** (`iNo`), resolved on
    the server; never a raw id.
  - Numbers `<branch prefix>Q-00001` (sequence `SALES_QUOTE`), quota consumed at creation (`quote_root:<id>`), never
    given back on delete. Revise copies the stored revision (no recompute) and keeps the validity length. Expiry:
    at accept time on the company's business day, and an hourly `sales.quotes_expiry` job.
  - Permissions: screen `sales.quotes` (plan module `sales`), actions view, create, edit, delete, send, accept,
    approve, reprice, print. **Submit and revise are `edit`**, reject is `approve`, decline is `accept`, the PDF is
    `print`. No `revise` or `edit_shared_views` action (the list's saved views are private / team only for now).
    The editor also reads `sales.customers_item` and the lookups customers, customer_terms, customer_addresses,
    price_lists, sellable_products, product_uoms, taxgroups (the taxgroups lookup now also opens on module `sales`).
  - Saved views of the list: `ViewScreen("sales.quotes")` declared with `views.declare(c, spec)`: the saved views
    service is made by the CRM module (after sales), so a module registered before it is kept in the container
    (`saved_view_screens`) and added when the service is made. Sorts: the repository's (`dCreated`, `cQuoteNo`,
    `cCustomer`, `cStatus`); no sort on total or validity yet.
- **The links feature `sales.quote_links` (fix round of wave 7).** The per-recipient acceptance links (§4.5) are
  their own released feature: `sales.quote_links`, module 09, code 09A, lowest tier TEAM (`powererp/seed/registry.py`),
  read by the send, the public `/q/<token>` pages and `lLinksFeature` of `GET /api/v1/sales/settings`. They were gated
  by `sales.portal`, which belongs to module 11 (customer portal, unreleased until W6), so no plan ever had links.
  `sales.portal` stays for the portal itself (invitations, buyer views). The seed adds the feature to a new database
  but never touches a published version that already has v2 features, so **migration 0066** (data only) registers it
  and adds it to every plan version (any status) of the tiers TEAM, BUSINESS and INDUSTRY that grants `sales.quotes`,
  and to the `features` snapshots (trials) of those plans; no price or negotiated row is read or written.
  **Enterprise versions are not given `sales.quote_links` automatically** (neither by the seed nor by 0066): the
  operator adds it to the signed entitlements. The links need the feature **in write**: on a downgrade, trial end,
  unpaid or suspended account (also during the read window) `/q/<token>` answers 404 `link_invalid`; the link rows
  and events stay, and a link still valid works again if the feature comes back. A later feature
  added to the registry for existing plans follows the same pattern (a data migration, not the seed).
- **PDF (task B; `powererp/core/pdf.py`, `templates/print/`).** One renderer for every sales document:
  `get_renderer()` by `ERP_PDF` = `weasyprint` (default) | `fake` (the tests; `tests/conftest.py` sets it); any other
  value is a ValueError on the first PDF (not checked at start yet). `ERP_PDF_PAPER` (letter | A4) is the default
  paper (no company setting yet: a follow-up with a migration); `ERP_PDF_REQUIRE_REAL=1` (CI) fails the real-render
  tests instead of skipping them. WeasyPrint fetches only `data:` URIs (no file, no network). The context shape is
  the docstring of `pdf.py` (company, doc, customer, lines, totals, terms, acceptance, paper; statement entries and
  aging). Departures from §4.6: the draft watermark is in the **document's language only** (BROUILLON or DRAFT, not
  both); the CI real render runs on the runner with the same apt libraries (Pango, HarfBuzz, DejaVu), not in the
  Docker image. The image grows about 68 MB. `GET /api/sales-invoices/<no>/print?format=pdf` returns the invoice /
  credit PDF (not stored); `format=html` or none is the HTML print; another value 422 `invalid_choice/format`;
  503 `pdf_unavailable` without WeasyPrint. The invoice PDF formats amounts in the invoice currency; the HTML print
  still shows "$".
  - Integration: the quotes render through `get_renderer()` (a `pdf_renderer` in the container wins, for tests);
    task A's minimal `pdf.py` (and its `default_renderer`) was replaced by task B's.
- **Quote screens (task C; `screens/quotes.js`, `quote-editor.js`, `i18n-quotes.js`, help `sales.quotes`).** Menu
  Sales > Quotes (`/sales/quotes`, plan module `sales` like the server's screen), list, editor, revision bar, approval
  panel, send / accept / decline dialogs, events. The screen never computes a tax (`POST /quotes/calc`, 400 ms).
  Aligned at the integration with task A: status `pending`, revise needs `edit`, evidence upload to
  `/api/v1/quotes/<id>/attachments`, events `{cKind, cActor, dAt, detail{}}` (only a `detail.reason` is shown), the
  "held" threshold from `dApprovalThreshold`, the approval state read from the stored revision on load. `api()` takes
  `opts.headers` (Idempotency-Key) and `formDialog` a `type: "file"` field. Not tested in a browser yet.
- **CRM follow-ups (task D).** The older lead routes (list, kanban, won report, item, timeline, messages, activities,
  stage, convert, win, lose, restore) now apply the record scope (own / team / all): outside it 404, the lists
  filtered in SQL. This **replaces** the wave 6 line "the existing lead routes still ignore the record scope".
  Writes answer the lead without the scope check (a rep may hand a lead to a colleague), and so do `mark_won` and
  the web-to-lead form (`LeadService.find_unscoped`). `iDuplicates` is on lead rows and kanban cards (gated by
  `crm.advanced`; always in single mode). The count and the lead form's list (`GET .../leads/<no>/duplicates`) apply
  the caller's record scope to the other lead of each pair (the same pairs in both); the list of a lead outside the
  scope is 404. The review screen `/api/v1/crm/duplicates?kind=lead` (a manager's) still filters leads by branch only. The lead
  form has "Create quote" (`POST /api/v1/quotes {iOpportunity, cCustomer}` with no lines, then the editor) and a
  Quotes block (`GET .../leads/<no>/quotes`). The roles screen has a record-scope select and a preset picker.
- **Role presets (§12.2, `auth/roles.py`).** Rep: own CRM (pipeline view / create / edit / convert / close,
  activities all) and quotes view, create, edit, send, accept, print, convert (`convert` is an action of
  the `sales.quotes` screen ahead of its route, which comes with the orders, W4); **no delete**
  (not in the matrix), no approve, no reprice. Manager: pipeline without delete, activities all, every quote action.
  Finance: pipeline view, quotes view and print. Marketing: pipeline view.
- **Quote PDF totals.** Each tax line of the totals is one table row (`tr.tax`: the label, its rate and, on a second
  line, the registration number; the amount on the label's first line, `vertical-align: baseline`), FR and EN; a
  real-render test reads the layout text (`tests/test_pdf.py`, run where WeasyPrint is installed).
- **Tests and checks.** `tests/test_quotes.py`, `tests/test_pdf.py`, `tests/test_crm_scope.py`,
  `tests/unit/test_auth_role_presets.py`, `tests/js/quotes.test.mjs` (in the node list of CONTRIBUTING.md and CI).
  `tests/test_entitlements.py` now expects the taxgroups lookup to open on module `sales` too. With `pytest -n auto`
  on a PostgreSQL with `max_locks_per_transaction` = 64, the per-worker data reset can fail with "out of shared
  memory" when other runs share the server; raise it to 128 on the test server if it shows.

## Rejected alternatives
- Keep 0039's single quotes / orders table: revisions, per-revision acceptance and unique conversion need a
  quote root, revisions and a separate order.
- Invoice from the ordered quantity (0039): the spec bills what was delivered, once; the delivery line is the unit
  of billing.
- Convert currencies in reports / revalue open balances: the client chose no revaluation for now; reports per
  currency avoid a wrong rate.
- Tax rounded once per tax group (today): the client chose per line; multi-line documents can differ by a cent.
- 422 only on `/api/v1`, 400 kept on `/api`: the client chose 422 across the API.
- A per-role or per-user discount threshold: one company setting now; a role override can be added later.
- Buyers as users with a "buyer" role: they would count as seats and share the staff guard; a separate identity
  and guard is simpler to keep isolated (QA-17).
- An anonymous acceptance page that confirms the order (0039): acceptance now records evidence on one revision and
  conversion is a separate, idempotent action.
- Chromium / ReportLab for PDFs: section 4.6.
- Partial billing of one delivery line: one billing row per delivery line keeps "never twice" a unique index.

## Consequences
- Posting / issuing a sales invoice from an order no longer moves stock; deliveries do. Standalone invoices keep
  today's behaviour.
- The invoice calculator moves to `sales/calc.py` and rounds tax per line; existing draft invoices recompute on
  their next save, issued ones never change.
- Every JSON validation error becomes 422: tests, the screens' `api()` helper and any external JSON caller must
  accept it; PowerWARE XML routes are untouched.
- New generic services: outbox, idempotency, clock, PDF, saved views; later modules must use them rather than send
  mail or events after commit.
- `customers_contacts` rows keep a stable `cUid`; child-row saving updates in place.
- Every new read of customers' documents uses the customer group (merge) and, for buyers, the portal guard.
- Decision 0040 must register the feature keys of section 12.1 and the quota meters `quotes_month`,
  `invoices_month`, `contacts`.
- When this decision is Accepted: 0039's status says "Superseded in part by 0041" (done) and 0033's status should
  say "Superseded in part by 0041" (422).

## Questions for the client
Open (do not block W0-W2):
1. Quote links (spec "invalidate old links") are designed as per-recipient links on Team+, and Free records
   acceptance manually with evidence. Confirm that an e-mail link without a portal login is acceptable as evidence
   on Team+ (assessment question 12).
2. Variants: which attributes are needed first (size, colour, ...)? The design is generic.
3. Accounting: PowerERP's own journal is the "connected" ledger for v2; an external connector (which one?) is later.
4. Attribution rule: last-touch (the order's campaign code) is proposed; confirm.
