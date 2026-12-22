# 0042 - API foundations: clock, Idempotency-Key, outbox, correlation id

- **Status:** Proposed; section 7 (validation errors are 422) Accepted (2026-12-22)
- **Date:** 2026-12-22
- **Decided by:** agent (backend-architect), from the technical assessment (`docs/PowerERP-v2-technical-assessment.md`,
  contracts C3, C6, C7 and the test clock), phase 0 of the Sales v2 work; section 7 (422): user (client accepted), powererp-developer

## Context
Sales v2 (quotes, orders, cash application, portal, marketing), the SaaS trials and Maestro need four things the code
did not have: a clock the tests can move (periods, trials, monthly resets), a safe retry of a POST action (no second
document after a timeout), work done after a change without losing it (mail, other systems, other modules) and one id
that follows a request through its audit rows and the work it starts. They are built small and generic here; the
business events and routes that use them come with their own tasks.

## Decision

### 1. The clock (`powererp/core/clock.py`)
- The one place the code reads the time: `clock.utcnow()` (aware, UTC: timestamps), `clock.now()` (the same instant in
  the tenant's business time zone, `values.business_tz()`), `clock.today()` (the tenant's business day).
  `values._clock()` (and so `values.today()`, `now()`, `now_local()`) reads it.
- Tests use the `clock` fixture of `tests/conftest.py`: frozen at the real instant from the start, then
  `clock.set(datetime | "ISO text")`, `clock.advance(days=30)`, `clock.now()`, `clock.today()`; back to the real clock
  after the test. A frozen clock is the whole process's (all threads): tests and scripts only.
- New code never calls `datetime.now()` / `date.today()`; a timestamp column of a new table is written by the app from
  the clock (its `server_default now()` is only a fallback).
- Switched: `entitlements.now`, `settings.now`, `auth.service._now`, `auth.roles` (role history), `agent_keys._now`,
  `backup._now`, `companies` and `MailService` defaults, `privacy` (today: the business day, it was the server's day;
  the export date). **Left on purpose:** the SES request signature (`SesTransport.now`: AWS refuses a skewed time) and
  the `.eml` file name of the file transport. **Left for later** (they bypass the test clock): the `server_default
  now()` of the existing columns (`audit_log.at`, `mail_log.at`, `created_at` / `updated_at` of the core and billing
  tables, `posted_at`...), `audit.service._now` (unused) and the `func.now()` of `billing/repository.py`.

### 2. Idempotency-Key (`powererp/core/idempotency.py`, table `idempotency_keys`)
- A POST action opts in with `@idempotent` (under `@bp.route`). Without the header nothing changes.
- Key: 1 to 255 printable ASCII characters, else 422 `invalid_value` (`field` `Idempotency-Key`). Unique per company
  (`UNIQUE (company_id, key)`); `request_hash` = SHA-256 of method, path, sorted query and body (JSON in canonical form).
- A new key is claimed (`in_progress`) in a transaction of its own; the route runs; its success answer (status, JSON
  body) is kept in the **request's** transaction, so it is saved only with the change it answers.
- Same key, same request, done: the kept answer again, header `Idempotent-Replayed: true`, nothing done.
  Same key, another request: **422 `idempotency_mismatch`**. First call still running: **409 `idempotency_in_progress`**.
- An error answer (the route's, or the commit refused: 409 / 500) frees the key (deleted), so the client can send it
  again. A claim older than 10 minutes whose request died is taken over by the same request.
- Keys are purged 48 hours after their claim (job `idempotency.purge`, hourly); an expired key not purged yet is new.
- First route: `POST /api/sales-invoices/<no>/credit` (each call made a new draft credit note).

### 3. Outbox (`powererp/core/outbox.py`, table `outbox_events`)
- `outbox.publish(type, payload, company_id=None)` writes the event in the current transaction (the request's or a
  `unit_of_work`): saved with the change or not at all. It keeps the correlation id of the request.
- Handlers: one per type, `container.get("outbox_handlers").register(type, fn)`; `fn(event)` gets id, company, type,
  payload, correlation id, attempts.
- Dispatcher (`container.get("outbox")`, job `outbox.dispatch` every 15 s): oldest due pending event first, one
  transaction per event, row locked `FOR UPDATE SKIP LOCKED` (several dispatchers never take the same event); the
  handler runs under `tenant.use(company)` and `correlation.use(id)`, in a savepoint: its writes are saved with the
  event marked `published`, or rolled back when it raises.
- Failure: `attempts + 1`, `last_error`, next attempt after 30 s, 1, 2, 4... min (at most 1 h); after 8 attempts the
  event is `failed` (the failed list: `failed()`; `retry(id)` puts it back with 0 attempts). A type without a handler
  fails the same way.
- **At least once**, no order across retries: a handler deduplicates on the event id (a unique key on what it makes).
- Published events are purged after 7 days (job `outbox.purge`); failed ones stay until retried.
- No business event is wired yet. The "Failed jobs" screen and its routes come with the first real handler.

### 4. Correlation id (`powererp/core/correlation.py`) and the audit log
- Every request has an id: the caller's `X-Request-Id` when plain (1 to 128 of `A-Za-z0-9._:-`), else a new one
  (32 hex). Every answer carries it in `X-Request-Id`, errors included. Jobs and the dispatcher run under
  `correlation.use(id)`.
- `audit_log` gets `correlation_id` (`''` for the rows before), `before` and `after` (JSONB, null when not given).
  `AuditService.record(..., correlation_id=None, before=None, after=None)`: the id defaults to the current one;
  before / after are masked like `details`. The writers do not pass before / after yet.

### 5. Periodic jobs (`powererp/core/jobs.py`)
- `container.get("jobs").add(name, fn, every)`; one daemon thread in the process that holds the scheduler
  (`BACKUP_SCHEDULER`, the gunicorn worker with the scheduler lock); `BACKUP_SCHEDULER=0` (tests, other workers)
  starts nothing and the tests call `run_due()` / `run(name)`. A job that raises is logged; the others go on.
- The jobs are platform jobs (every company): their unscoped statements are listed in `UNSCOPED_CALLERS` of
  `tests/conftest.py`. Under row-level security (T8) they need the owner connection.

### 6. Tests
- The template clone of the test databases retries on SQLSTATE 55006 (`object_in_use`), never on the English text of
  the message (decision 0037).

### 7. Validation errors are 422 (supersedes part of 0033; accepted by the client)
- An `AppError` without a status of its own answers **422 Unprocessable Entity**: the request was read, a value or a
  rule refuses it. That covers every field code (`required`, `invalid_value`, `invalid_choice`, `invalid_date`,
  `numeric`, `positive`, `negative`, `out_of_range`, `unknown_ref`, `bad_code`, `password_short`, `invalid_token`,
  `captcha_failed`...) and the business rules that were 400 (`insufficient_stock` where it was 400, `unknown_gl`,
  `supplier_mismatch`, `below_min_price`, `no_lines`...). The catalogue (`powererp/apidocs/errors.py`) gives each one.
- **Stays 400** (`BAD_REQUEST_CODES` of `powererp/core/errors.py`): `invalid_body` (not a JSON object, or a part of
  the wrong shape: the request cannot be read), `mail_failed` (the outside mail server refused the message: not a value
  of the request; a 502 would fit better, left as it was), and Werkzeug's own `bad_request` (a malformed JSON body).
- **Unchanged:** 401, 403, 404, 405, 409 (`duplicate`, `in_use`, `invalid_status`, `posted`... and the codes raised
  with `status=409`), 413, 423, 429, 500, 503. A code raised with an explicit status keeps it (e.g. `duplicate/lines`
  of a stock count or a recipe is 422: a repeated value of the request, not a stored record).
- The body is unchanged (`{"error", "field"?, "detail"?}`, decision 0033).
- **The PowerWARE services (`/cgi-bin/`, SkyAI contract) do not change:** their routes build their own answers
  (XML `ttError`, JSON `{"error": "<French message>"}` with 400, `{"status": "error"}` with 400); an `AppError` that
  reaches the error handler under `/cgi-bin/` with 422 is still answered 400.
- A new error: raise `AppError(code, field)`; pass `status=` only for another meaning (409 state, 404, 403...). The
  catalogue entry and the route's `errors` list say 422 (`"422 required/cCode"`); `tests/test_apidocs.py` checks it.

## Rejected alternatives
- **The idempotency answer kept after the commit, in its own transaction:** a crash between the two leaves a change
  with no kept answer, and the retry does it twice. Kept in the request's transaction instead.
- **Claim in the request's transaction:** a second call would wait on the unique index for the whole first call, and
  could never answer 409.
- **Keep the error answers too (as Stripe does):** a client that fixes its body would need a new key; and a refused
  commit (409 `conflict`) is not an answer to keep. Errors free the key.
- **Sending mail and calls in `after_request`** (as `mail.py` does today): lost on a crash, no retry. The mail moves
  to the outbox with its own task.
- **A message broker (Redis, RabbitMQ, SQS):** one more service to run and back up; PostgreSQL with `SKIP LOCKED` is
  enough for the volumes of a company ERP, and the event is in the same transaction as the change.
- **`X-Correlation-Id`** (the assessment's name): `X-Request-Id` is what proxies and load balancers already set and log.
- **422 only for the field codes, 400 kept for the business rules (`insufficient_stock`, `unknown_gl`...):** two
  statuses for "the request is refused by a rule", which a client cannot tell apart any better than by the code; one
  rule (400 unreadable, 422 refused) is simpler. A business-state conflict is 409 as before.
- **Changing the `/cgi-bin/` statuses too:** SkyAI reads them as they are (decision 0005, 0033).
- **A clock passed to every service:** a lot of signatures for little gain; one module with a test switch is enough.

## Consequences
- New time reads: `clock.utcnow()` / `clock.now()` / `clock.today()` (or `values.today()`); tests freeze it with the
  `clock` fixture, not with `monkeypatch` of each module.
- A new POST action that creates something a retry would duplicate takes `@idempotent`, documents the header
  (`IDEMPOTENCY_KEY` of `apidocs/model.py`) and its errors (`IDEMPOTENCY_ERRORS`).
- Work after a change goes through `outbox.publish` + a handler, never in `after_request`.
- The audit log can be searched by correlation id; the screen and the export do not show it yet.
- Open: a replayed answer is still written to the audit log as a change (the audit hook sees a 201); the audit hook
  should skip answers with `Idempotent-Replayed`. The 422 rule for validation errors is section 7.
- Clients of the API (screens, Agent Keys, Maestro) read the error code; a client that tested `status == 400` for a
  refused value must test 422 (the screens do not test the status of a refused value).
