# 0034 - Agent Keys: named administrator API keys, managed by a logged-in administrator, every call logged

- **Status:** Accepted. Supersedes in part 0005 (its rejected "second, administrator API key"). Superseded in part by 0038 (an Agent Key belongs to an account and a company). Partly superseded by 0051 (a key never creates nor changes an administrator)
- **Date:** 2026-12-21
- **Decided by:** user (client request "Agent Key" with full administrative access, securely managed, activity
  logged; one key per agent; destructive operations allowed and logged; on 2026-12-21, after the security review: a
  key never sets a password), orchestrator, powererp-developer, security review

## Context
The client asked for "a dedicated API key called the Agent Key, which provides full administrative access to all
modules and functionalities, including user management, permissions, and the ability to create, update, and delete
records", securely managed, with its activity logged. `ERP_API_KEY` (0005, 0014) is one shared key for SkyAI and
scripts that is refused on the administrator routes and is not an administrator inside the routes.

## Decision
Keys and storage:
- Several named keys, one per agent, created only by a **logged-in administrator** in Administration > API keys
  (`admin.agentKeys`, route `#/admin/agent-keys`). Name: `[A-Za-z0-9][A-Za-z0-9._-]{0,59}`, unique ignoring case
  (a revoked key keeps its name). Optional last day (`expiresAt`, `YYYY-MM-DD`, not before today): the key works
  until the end of that day in the business time zone (0019). Revocation is for good. Keys are never deleted.
- Format `perp_ak_` + `secrets.token_urlsafe(32)` (51 characters). The full key is in the answer of the creation
  only (`key`); the table `agent_keys` (migration 0043) keeps `key_hash` = SHA-256 hex of the full key and `prefix` =
  the 8 characters after `perp_ak_` (shown in lists, indexed). The guard finds the rows of the prefix and compares
  the hashes with `hmac.compare_digest`. The key is never written to the database, the app log, the audit log, the
  activity or an error answer.

Authentication (`powererp/modules/auth` guard, `AgentKeyService.admit`):
- Header `Authorization: Bearer <key>`. A valid `X-API-Key` is checked first and keeps every rule of 0005 / 0014,
  whatever the Authorization header holds. A bearer is never rescued by a session cookie sent along (the cookie is
  ignored for that request).
- A valid key (not revoked, not expired) makes the request the administrator principal `agent:<name>`:
  `current_is_admin()` and `current_can()` are True, `current_username()` is `agent:<name>` (documents, movements,
  role history, audit log). It may call every route a logged-in administrator may call (ADMIN_ENDPOINTS included:
  users, roles, permissions, backups (read the settings, run one), audit log, personal data / Law 25 anonymization,
  company profile, demo data reset / clear) and `/cgi-bin/` (next to `X-API-Key`). It gets exactly what an administrator gets: a check refused
  to the administrator is refused to it (the manual RSV reservation is allowed because `current_can` allows it to
  an administrator, not because of the API key's rule). The routes of a person's own account (`/api/auth/me`,
  `password`, `lang`, `logout`) have no user behind a key: 401 / no effect. `/api/auth/me` is an open path: a
  Bearer there is not read (401 `unauthorized` without a cookie, no activity row).
- **A key never sets or changes a password** (user, 2026-12-21). `POST /api/users` and `PUT /api/users/<id>` with a
  key answer **403 `{"error": "agent_no_password", "field": "password"}`** when the body has a `password` field at all
  (even empty); `/api/auth/password` has no user behind a key (401). A user created by a key gets the password hash
  `NO_PASSWORD` (`"!"`, which werkzeug matches with no password): every login answers 401 `bad_login` until a human
  administrator sets a password on the Users screen (the list shows *No password*, the form a notice; the API gives
  `hasPassword`). Still allowed with a key: create, edit, switch off / on and delete users, and give any role,
  administrator included. Why: a leaked key must not be able to leave behind a login (a new administrator with a
  password the attacker chose, or a changed administrator password) that survives the revocation of the key, from
  which the attacker could sign in and create new keys. **Still open:** a key can give the administrator role to an
  existing human account (whose owner, or whoever knows that password, then signs in as an administrator). The way to
  review it is the key's activity and the audit log (`agent:<name>`, screen `admin.users`, event `edit`).
- **Backups: the folder and the files are for a logged-in administrator only** (user, 2026-12-21). A key may read the
  backup settings (`GET /api/admin/backup`) and run a backup (`POST /api/admin/backup/run`), into the folder an
  administrator chose; saving the settings (`PUT /api/admin/backup`, its own endpoint `backup.backup_settings_save`)
  and downloading a file (`GET /api/admin/backup/files/<name>`, `backup.backup_file`) are in
  `SESSION_ADMIN_ENDPOINTS`: **403 `{"error": "forbidden"}`** to a key. Why: a dump holds the password hashes of the
  users; a weak one cracked offline would be a login that survives the revocation of the key.
- **The last administrator who can sign in stays** (user, 2026-12-21). The last-administrator rule (409
  `last_admin` on delete, on a change of role to a non-administrator one, on a switch off) counts only the active
  administrators of an active administrator role **with a usable password** (`password_hash` not empty and not
  starting with `!`: neither `NO_PASSWORD` nor an anonymized user). So a key cannot create administrators without a
  password and then remove the human ones: the ERP always keeps one administrator who can sign in, for a key and for
  anyone. The rule only protects such an administrator: one without a password, or switched off, may be deleted or
  demoted. A login on a hash starting with `!` checks the password against a dummy hash (the same time as a real
  check) and fails.
- **Reserved user names**: `system`, `api`, `agent` and every name starting with `agent:` (any case;
  `powererp.core.security.reserved_username`) are refused for a user (create, or a new name sent on update: 400
  `invalid_value/username`; a user stored under such a name before can still be edited), and are never a person for Law 25: the privacy search never lists them as former users
  and `/api/privacy/former/<name>` answers 404 (their trail cannot be anonymized).
- **The session cookie never counts with a Bearer**: the guard gives the request a null session (read as empty, never
  saved), so a cookie sent along cannot change who acts (self-delete check, own-session renewal use the current user
  id, None for a key), and an administrator's cookie plus a key on the management routes is still 403. A header
  `Authorization` that is not `Bearer <token>` (Basic, a bare `Bearer`) is ignored: the cookie or the API key decide.
- No CSRF check (no cookie).
- Errors: unknown, revoked or expired key, malformed or not `perp_ak_`: **401 `{"error": "invalid_key"}`** (one answer
  for all). The key is looked up first: a valid key goes to its rate limit only and is never blocked by the failures
  of its address (an agent behind a shared address). A wrong key is counted per address like the login (0014:
  `ERP_LOGIN_IP_ATTEMPTS` within `ERP_LOGIN_IP_MINUTES`, in `audit_log` as security event `agent_key_failed`, user
  `agent`, details `reason` `invalid_key`); at the limit the wrong keys of that address get **429
  `{"error": "too_many_attempts"}`** and nothing more is written (a flood of wrong keys does not flood the audit log;
  the block ends `ERP_LOGIN_IP_MINUTES` after the failures). A request without an address (no `remote_addr`) is not
  throttled, as the login. Guessing a 256-bit key is not the risk the throttle guards against; it limits the noise.
- The management routes and the backup folder and files (`SESSION_ADMIN_ENDPOINTS` in `powererp/core/permissions.py`,
  also in ADMIN_ENDPOINTS) answer
  **403 `{"error": "forbidden"}`** to an Agent Key and to `ERP_API_KEY`; a non-administrator session 403, no login 401.

Management API (a logged-in administrator only):
- `GET /api/admin/agent-keys?q=&status=active|expired|revoked&page=&size=` (25 by default): `{total, page, size,
  items: [{id, name, prefix, createdBy, createdAt, expiresAt, expiresOn, revokedAt, revokedBy, lastUsedAt,
  lastUsedIp, status}]}`, newest first, never a hash or a key.
- `POST /api/admin/agent-keys {name, expiresAt?}` → 201, the same item plus `key`. Errors 400 `required/name`,
  `invalid_value/name`, `invalid_date/expiresAt`; 409 `duplicate/name`.
- `POST /api/admin/agent-keys/<id>/revoke` → the item; 404 `not_found`; 409 `already_revoked`.
- `GET /api/admin/agent-keys/<id>/activity?from=&to=&method=&status=&path=&page=&size=` (50 by default) → `{total,
  page, size, items: [{id, at, method, path, query, status, ip, durationMs, record}], key: <item>}`. `from` / `to`
  are UTC days as the audit log (400 `invalid_date`); `method` one of GET POST PUT PATCH DELETE (400
  `invalid_choice`); `status` a number or `2xx`..`5xx` (400 `invalid_value`); `path` contains, ignoring case.
- Creating and revoking are security events of the audit log, in the request's transaction: `agent_key_created` /
  `agent_key_revoked`, screen `admin.agentKeys`, record = the key id, details `{name, prefix[, expiresOn]}`, user =
  the administrator. These two routes are in the audit's NOT_CHANGES (no duplicate "change" event).

Activity and retention:
- Every request admitted with a key, reads and refusals included (403 on the management, 429 rate limited, 4xx,
  5xx), is a row of `agent_key_activity`: key, at, method, path, query (1000 characters at most), status, IP,
  duration ms, record (the view arguments, or for a successful JSON write the record the answer names, as the audit
  log's `record_of`). Never a request or response body. Written by an after_request hook registered before the commit
  hook (it runs after the commit: final status), in its own transaction; an exception that escapes the handlers is
  kept as 500 by a teardown hook; a failure to write is logged (`logger.exception`), never raised.
- The query is redacted by the name of each parameter (`secret_name` in `powererp/modules/agent_keys/service.py`):
  its value becomes `***` when the name contains token, password, passwd, pwd, secret, credential, signature,
  apikey, api_key, api-key or authorization (any case); or has key, auth, sig, otp, pin, hmac or jwt as a whole word
  (split on separators and camelCase: `access_key`, `cPin`, but not `monkey`, `f_cAuthor`); or is `code` alone or
  between separators `_ - . [ ]` (`code`, `otp_code`, `code_verifier`). A code glued to a word is a business code of
  the ERP feeds and is kept (`f_cCode`, `SupplierCode`, `TermCode`, `postalCode`): the PowerWARE / SkyAI field names
  must stay readable in the activity.
- The changes also appear in the audit log as usual, with the user `agent:<name>`.
- `last_used_at` / `last_used_ip` are written at most once a minute per key.
- Retention `ERP_AGENT_LOG_DAYS` (default 365, the client's spec; `0` keeps it for good): rows older are deleted at
  each start, at each read of an activity, and every `PURGE_EVERY` (1,000) calls recorded by a process (a server that
  runs for months without a restart or a read). Volume: one row per call, about 200 bytes plus indexes; an agent at
  1 call a second for a year is about 31 million rows (some GB): set a shorter `ERP_AGENT_LOG_DAYS` (90) for chatty
  agents. 365 was kept as the default because the request asked for a year of activity. The log holds IP addresses (Law 25). `agent_keys.created_by` / `revoked_by` are in the
  privacy module's USER_COLUMNS (a person's file lists them, anonymization replaces them).

Rate limit:
- `ERP_AGENT_RATE_LIMIT` requests per minute per key (default 600; `0` off), a fixed one-minute window kept on the
  key's row (`rate_window`, `rate_count`), counted by one atomic `UPDATE ... RETURNING` in its own transaction (the
  same statement writes the last use): every gunicorn process and container shares it, concurrent requests count one
  after the other on the row lock. Above it **429 `{"error": "rate_limited"}`** with `Retry-After` = the seconds
  left in the minute (1 to 60).

## Rejected alternatives
- Giving `ERP_API_KEY` the administrator rights: one shared key for SkyAI and every script, no per-agent revocation
  or log, and it would change the SkyAI contract of 0005 / 0014.
- Keys that manage keys: a leaked key could mint itself a successor and survive its revocation.
- Storing the key encrypted (to show it again): whoever reads the database and the secret could use every key. A
  lost key is revoked and replaced.
- bcrypt / scrypt for the hash: the key has 256 bits of randomness, a slow hash adds nothing but latency on every call.
- A separate table for the rate counter, or an in-memory counter: the key's row is already read on each call; memory
  is per process (README: nothing is kept in memory between requests).
- A dedicated failure counter table: the audit log already counts the login failures per address (0014).
- Logging bodies (even masked): too much personal data for Law 25 and too large; the audit log already keeps what a
  change sent, masked.

## Consequences
- New tables only through migration 0043; the CI's `alembic check` covers the models `AgentKey`, `AgentKeyActivity`.
- A new route that manages the keys, or that hands out or redirects data holding password hashes (a dump, an export of
  the users), goes into `SESSION_ADMIN_ENDPOINTS` (and ADMIN_ENDPOINTS); a route serving several methods with
  different rules is split into one endpoint per rule (as `backup_settings` / `backup_settings_save`).
- Code that needs "is a person" must use `current_user()`; `current_is_admin()` is True for an Agent Key.
- Screens: `static/js/screens/agentkeys.js`, texts `ak.*` in `static/i18n-admin.js`, help `help/<lang>/admin.agentKeys.md`.
- Deployment: give each agent its own key; keep `ERP_TRUSTED_PROXIES` right (0014) or the throttle and the logged IP
  are the proxy's.
- Deployment: a reverse proxy that forwards its own `Authorization: Bearer` (an oauth2-proxy with
  `--pass-authorization-header`, an SSO gateway) makes every screen request an invalid Agent Key (401 `invalid_key`):
  turn that forwarding off for the ERP, or strip the header before it.
