# 0014 - Login throttling, one answer for every refused login, session revocation, trusted proxies

- **Status:** Accepted
- **Date:** 2026-11-29
- **Decided by:** user (fix all review findings), orchestrator, powererp-developer (auth / admin / audit / privacy)

## Context
The security review of `powererp/modules/auth`, `admin`, `audit` and `privacy` found: the second signature of the
shop floor (`AuthService.signer`) never counted failed passwords (unlimited guessing); the failed-login counter was a
read-then-write (two requests at once counted one); the answers told an unknown user (401) from a locked one (423);
nothing limited one address; a session cookie stayed valid after a logout or a password change (signed cookie, no
server state); the audit log trusted any `X-Forwarded-For`; the API key was an administrator inside the routes; the
first administrator password was printed in the log; spreadsheet exports could carry formulas; the Law 25 export of a
person took any event whose text merely contained their name.

## Decision
- **One password check** (`AuthService._verify`) for the login and the second signature: same lockout counter
  (`users.failed_logins`, one atomic `UPDATE ... SET failed_logins = failed_logins + 1 ... RETURNING`), same lock.
- **Same answer**: unknown user, inactive user, wrong password, the attempt that locks, and a wrong password on a
  locked account all answer `401 {"error": "bad_login"}` (signature: `400 bad_signature`), after a check against a
  dummy hash (same time). Only the **right password of a locked account** answers `423 locked` (minutes in `detail`):
  whoever knows the password may know the account is locked.
- **Throttle per address**: `ERP_LOGIN_IP_ATTEMPTS` (default 20) failed logins / signatures from one address in
  `ERP_LOGIN_IP_MINUTES` (default 10) → `429 {"error": "too_many_attempts"}` without checking the password. Counted
  in `audit_log` (events `login_failed` / `signature_failed` with that `ip`), so every process and container sees the
  same count; the throttled attempts are counted too (the window slides while the attack goes on). `0` turns it off.
- **Own password change**: the current password is checked through `_verify` too, so a wrong one counts toward the
  lockout and the throttle of the address (`password_failed` is one of `FAILURE_EVENTS`): a stolen session cannot
  guess it without limit. `400 bad_password`, `423 locked` while locked, `429 too_many_attempts` when throttled.
- **Sessions**: `users.session_version` (migration 0038) is kept in the cookie (`sv`); `current_user()` compares it.
  +1 on **every logout** (ends all the user's sessions, also on other computers), on a password change (own: the
  session that changed it gets the new number; by the administrator: all end), on a deactivation, on an
  anonymization. `current_user()` is read once per request (`flask.g`). The new number is written to the cookie
  **only after a successful commit** (after_request hook `_apply_new_session`, which runs after the commit hook): if
  the commit fails, the cookie keeps the old number, which the database still has.
- **Password policy**: `MIN_PASSWORD = 10`, not the user name, not one repeated character (`password_short` with the
  minimum in `detail`, `password_weak`). `ERP_ADMIN_PASSWORD` shorter than that is accepted at the first start with a
  warning.
- **First administrator**: without `ERP_ADMIN_PASSWORD` the generated password is written once to
  `instance/initial-admin-password.txt` (or `ERP_ADMIN_PASSWORD_FILE`; mode 0600) and never logged; if the file cannot
  be written the start fails.
- **Address of the caller**: `request.remote_addr`. `ERP_TRUSTED_PROXIES=N` (default 0) wraps the app in werkzeug
  `ProxyFix(x_for=N)`; with 0 `X-Forwarded-For` is ignored.
- **API key inside the routes**: `current_is_admin()` is False for it; `current_can()` stays True (the guard already
  lets it call every non-administrator route; SkyAI / scripts keep approving, the dashboard keeps all figures).
- **Spreadsheets**: every `.xlsx` export passes its cells through `powererp.core.spreadsheet.row()` / `cell()`: a text
  starting with `= + - @ \t \r` gets a leading `'`.
- **Law 25 file / export**: an event is the person's when the user did it, or its `record` or a value sent is
  exactly one of the person's values (the same test as the anonymization's `_scrub`); `LIKE` is only a pre-filter.
- **Sensitive reads are audited** (kind `security`): `backup_downloaded`, `audit_exported`, `privacy_viewed`,
  `privacy_exported`.
- **Backups**: `BackupService` (container `"backups"`); the folder may not be a network path (`\\server\share`,
  `//server`) nor inside the ERP folder except `backups/` (`static/` is served without a login). A folder saved
  before it was refused makes the run fail with `folder_not_allowed`, reported in the status (`lastError`,
  `lastErrorCode`, `lastErrorPath`); the schedule does not retry it until the folder is changed in the settings.
  Backup file names use the **UTC** start time (`powererp-YYYYMMDD-HHMMSS.dump`), so they sort in the order of the
  backups and the rotation never removes the wrong file across a change of hour (DST).
- `privacy` "former" never applies to a user name that exists, nor to `system` / `api` (404).

## Rejected alternatives
- Keeping 423 for the lockout attempt: tells an attacker which user names exist (unknown users never lock).
- An in-memory throttle per process: each gunicorn worker / container would count apart (N times the limit), and it
  forgets on restart. A dedicated table: the audit log already has every failed attempt with its address.
- Server-side session store (Redis / table): a larger change; the version number gives revocation with one column.
- Logout ending only this browser: a stolen copy of the cookie would stay valid until it expires (12 h).
- Making the API key lose `current_can()` too: breaks SkyAI flows and the "API key: all" dashboard contract.

## Consequences
- **Deployment**: behind nginx / a load balancer set `ERP_TRUSTED_PROXIES=1` (number of proxies), else every user
  has the proxy's address: the audit log loses the client address and the throttle counts the whole office as one
  address (20 failures in 10 minutes then block everyone for a while). `docker/docker-compose.yml` defaults it to 1
  (the port is bound to 127.0.0.1, only the local proxy reaches it); set 0 when `ERP_BIND=0.0.0.0` without a proxy.
  Set `ERP_SECRET_KEY` in production (a backup of the database holds the stored key).
- Throttle limits: one shared address (NAT) shares the budget; an attacker with many addresses is limited by the
  per-account lockout only.
- Users must use passwords of 10 characters or more (existing passwords keep working until changed). Tests create
  users with passwords such as `"Secret-123"`; `"secret1"` is refused now.
- Screens: `err.password_weak`, `err.too_many_attempts`, `auth.throttled` (login), `err.folder_not_allowed`.
- New `.xlsx` exports use `powererp.core.spreadsheet`; new code that needs "is admin" for the API key must not rely on
  `current_is_admin()`.
- A second-signature failure now counts toward the signer's lockout (operators who mistype lock the signer's
  account like a login would).
