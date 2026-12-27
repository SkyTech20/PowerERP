# 0045 - CRM hardening: record scope, version, conversion and inactive references

- **Status:** Accepted (2026-12-27)
- **Date:** 2026-12-27
- **Decided by:** user (plan accepted), orchestrator from the assessment of the CRM (Fable 5.2). Completes 0039 (sections 2.3,
  2.6, 5, 7) and 0041 (sections 2.5, 11), after 0043 (automation) and 0044 (SaaS only); supersedes nothing.

## Context
The CRM of decisions 0039 / 0041 / 0043 was delivered (migrations 0054 to 0066) with bugs and with accepted points not
applied: the record scope of the leads (built in wave 6) does not reach the activities, a save overwrites somebody else's, reminders are shown nowhere,
prospects are outside the Law 25 module and a conversion cannot create the customer.

## Decision

### C1. Version of a lead
- `crm_leads.version` (migration 0067, integer NOT NULL default 1), API `iVersion`: 1 at creation, + 1 on every change of the
  lead (save, stage, convert, win, lose, restore, `mark_won`), never for `dLastActivity` alone. The routes that answer a
  lead use `core.http.versioned()` (`ETag`).
- `PUT /api/v1/crm/leads/<no>` checks `iVersion` (body) or `If-Match` on the locked row with `powererp.core.versioning`:
  409 `stale_version`, `detail` = the current version. Optional for an API client; the screen always sends it.
- The screen never sends `cStage` in a PUT (the stage has its own route); the server still accepts it.
- The POST actions are not versioned: the lock and the status check protect them.

### C2. Record scope of the leads (built in wave 6; kept, with the customer check added)
- `current_record_scope(teams_of)` applies to the list, item, kanban, won report, timeline, messages, activities and every
  write of a lead. Outside the scope: 404 `not_found`.
- A write that takes the lead out of the caller's scope is allowed (a salesperson may create for, or hand over to, a
  colleague) and answers 200 / 201 with the view built from the written row; the next read is a 404.
- System paths are not scoped: `mark_won`, the web form, the assignment, the `on_done` hook, `uses` (delete checks), the contact limit, clear, privacy.
- `cCustomer` of a lead must be in the caller's customer scope when it changes: 422 `unknown_ref/cCustomer`, no name copied.
- `teams_of` counts a team's leader as one of its members.

### C3. Record scope of the activities
- With a scope other than `all`, an activity is visible when it is assigned to the caller or its record is visible: a SQL
  condition given by the record's module (`RecordModel.visible`), so totals and pages are exact. It applies to the
  list (`user=*` too), read, edit, delete, done and cancel (404 otherwise).
- `counts` of `GET /api/v1/activities` are always the caller's own, whatever the filter.
- An assignee may finish an activity whose lead is outside its scope; that gives no access to the lead.

### C4. Permissions of the activities
`records.activity_item` (crud), `activity_done` and `activity_cancel` (edit) also open with `crm.pipeline`, the screen of the record.
Leads are the only record type with activities: a second one needs a check per `res_model`.

`Screen.shares` (`core/permissions.py`) opens the routes of another screen this way, and the audit log keeps the owner's name.
Lock order: the record first, then its activities (add, done, delete, anonymise).

### C5. Salespersons
`GET /api/lookups/salespersons` -> `[{"code": "mbenali", "label": "Mohamed Benali"}]`: the active users with access to the current
company who are administrators or have a `crm.*` or `sales.*` permission, by label. Read by the view of `crm.pipeline`,
`crm.activities`, `crm.teams`, `crm.setup`, `crm.report` or `sales.customers`. No other field of the user is given. The screens show a select, keep a current value
that is no longer in the list, and fall back to a text field when the list is empty. The stored user name takes the case of the account.

### C6. Inactive references
- A reference (team, salesperson, assignee...) is checked active only when it changes.
- `done`: the next activity goes to the type's default user, else the assignee, else (inactive) the caller.
- Kanban: an inactive stage that still has open cards is returned with `"lActive": false` (every stage has `lActive`); a last column
  `cCode: ""` holds the cards without a usable stage, only when there are some. The sum of the counts is the number
  of open opportunities. A card cannot be moved into either; it can be moved out.
- An opportunity entering a team with no open (not won) active stage: 422 `required/cStage`.

### C7. Amounts
Totals of the kanban and the won report: `powererp.core.values`, half up (0004), to the `iDecimals` of their currency. The exact
amounts are summed and the sum is rounded once.

Input: `cName` holds 200 characters, `cNotes` and a note 10,000 (422 `out_of_range`, only when changed). A NUL, a lone surrogate or a
number too large for the database is 422 everywhere (`core/http.py`, `core/values.py`), never a 500.

### C8. Conversion
`POST /api/v1/crm/leads/<no>/convert` takes `action`: `create`, `link` or `none` (absent: `link` when `cCustomer` is sent, else `none`).
- `create` needs `sales.customers:create` as well (403 `forbidden`; the screen hides the choice) and goes through the customers
  service (code sequence, contact limit, plan gate) in the same transaction: the prospect's name, address, e-mail,
  phone, language, currency, salesperson and team, and one primary contact when `cContactName` is filled. The lead gets
  `cCustomer` and `cContactUid`. 422 `required/cPartnerName` without a company name (the contact name is used for a person
  only when the user typed it as the name). Any failure leaves nothing written.
  The prospect already counts as a contact, so `create` is not refused when the plan's contacts are just full.
- `create` on a lead that already has a customer: 409 `invalid_status/cCustomer`. `link` without a customer: 422 `required/cCustomer`. `none` keeps the customer the lead has.
- The screen warns about possible duplicates (the customers' duplicates route) and never blocks.
- Consent stays on the lead until `customers_contacts` has its columns (0039 §2.6 stays open on that point).

### C9. Law 25
The columns `crm_leads.salesperson`, `activities.assigned_user`, `record_messages.author_user`, `crm_teams.leader`, `activity_types.default_user`
are user names of the privacy module, and a prospect is a person of kind `lead:<no>`: searched, exported, anonymised
(prospect fields, normalized e-mail / phone, and the text that repeats them in its messages, tracked changes and activities).
- `lead:<no>` covers the current company only (the number is unique per company); the other kinds cover the account.
- Kept: number, status, stage, amounts, dates, customer code, consent and its date; `lOptOut` becomes true. A linked customer, its
  contacts and its quotes are never changed: they are a file of their own.
- The copies are cleaned too: import rows, web submission, duplicate pairs, outbox, stored idempotent answers, audit events. With no
  contact nor company name, the title is the person's name and is replaced whole.
- Matching: an e-mail or a phone is matched in the company's copies when no other live record holds it. A name is replaced only in the
  lead's own fields and texts, and in the person fields of a copy that also carries that e-mail or phone; never in a path, a code, a
  user name or another record. In doubt the text stays: losing somebody else's data is worse than a mention removed by hand.
- An import row not confirmed yet is the person's when its mapped e-mail or phone column says so and it does not carry another name. A
  name alone, an e-mail quoted in another column or a row not mapped yet never empties it: the person's file lists it as "to check". So does
  the same name with its words in another order.
- The export of a person holds only their data: from an event that is not of their own record, only the parts that name them.
- What could not be cleaned is reported after the anonymisation (count by place), never left silently.
- The audit events of the activity routes carry `details.about` = {cResModel, iResId}, so the text of a deleted activity is found again.
  The anonymisation answers `left` [{table, count}] (a homonym may be counted).
- An e-mail or phone that no live record holds is emptied from another person's waiting import row; the rest of that row stays.
- Anonymising raises `iVersion`, so a form left open cannot write the data back.
- Later: old lost or unconverted leads in the retention rule, and an opt-out kept on the hash of the e-mail (0039 §7).

### C10. Screens
- An action beside the form (note, activity, older history, stage, won...) never loses what is typed and not saved; leaving a changed
  form asks first. A 409 `stale_version` keeps the typed values and offers "Reload".
- Reminders: a block on My activities (`GET /api/v1/activities/reminders`). No bell, no e-mail yet.
- Hidden until their wave, kept in the tables and the API: `cAlias`, `dMonthlyTarget`, `cRequirements`, and
  `iColor` where it has no effect. `lAssignEnabled`, `iCapacity` and `lPaused` stay shown: the assignment uses them (0043 §2).

### C11. Automation, import and merge (completes 0043)
- The web form never answers an error for a configuration fault: a team that is no longer usable is left out, and the settings give
  `warnings`. The assignment of a new lead runs in a savepoint: a failure leaves it unassigned and logged. Inactive users are skipped.
- Lock order: the assignment lock of the company ("Assign now", import of leads), the records in id order, the company's row (contacts
  limit), then the customer code sequence or the team's cursor.
- One "Assign now" call assigns at most 100 leads and reads at most 500 (`iNext` continues).
- A merge never changes where a quote delivers: its place is matched by the address, not by its code, and is added to the master when
  missing. The open quotes take the master's taxes and keep their prices and currency; an approved one whose amounts change is a draft again.
- One phone rule for leads and customers (`sales/normalize.py`): the last 10 digits without the extension; 0067 recomputes the stored ones.
- `POST /api/v1/crm/assign` answers `{assigned, left, failed, iNext}`; `iNext` (0 = finished) is sent back as `after`.
- An import (its list, rows and confirmation) belongs to its author unless the caller's scope is `all`. The preview never names a record
  outside the scope. How long the rows are kept is still to be decided.
- A pair of duplicate leads is visible only when both leads are.
- A customer merge moves the open quotes (draft, pending, approved); the others keep their customer and snapshot (0017). Revising a quote of a merged
  customer makes its new draft for the master.
- The assignment settings report an inactive team or user in `warnings` and can still be saved.
- The limit checks lock the company with `FOR NO KEY UPDATE`, before any insert: `FOR UPDATE` deadlocks with the foreign keys.

## Rejected alternatives
- Setting the roles made since migration 0056 to `all`: 0039 §5 makes `own` the default; the roles screen shows it.
- 403 when a salesperson hands a lead over: it blocks a normal hand-over (Odoo allows it too).
- A mandatory version on PUT: it breaks the API clients of the CRM that exist.
- A branch on the leads now: `crm_teams.branch_id` needs its own migration and rules; a lead stays visible to the whole company.

## Consequences
- Users of a role with scope `own` stop seeing their colleagues' activities; an administrator changes it on the roles screen.
- Any new query on `crm_leads` or `activities` says whether it is scoped; a system path says why it is not.
- Still to come (0041 §15): the merge of leads, CRM e-mail, calendar and attachments.
