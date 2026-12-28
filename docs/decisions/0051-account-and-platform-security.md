# 0051 - Account and platform security: closing in 30 days, agent keys and administrators, outside mail servers, headers

- **Status:** Accepted. Supersedes in part 0038 (§5: the closing of an account) and 0034 (what an Agent Key may do to an
  administrator)
- **Date:** 2026-12-27
- **Decided by:** user (phase 1 plan), powererp-developer

## Context
The security review of the account area found that any administrator closed the account in one step and the data was
purged the same day; that a leaked Agent Key could make its own administrator, or take over one by changing its e-mail;
that a company could make the ERP connect to any address of its own network through "own mail server" and read the
answer; and that the answers carried no security header. The company profile could also be overwritten by an older screen.

## Decision
1. **Closing an account.** Only its owner, in a session, with the account's name typed and the password asked again (a
   wrong one counts like a refused sign-in: lockout and throttle). The purge comes `CLOSING_DAYS` = 30 days later
   (business date). Until then the account is `closing`, read only as before, and the owner
   (`POST /api/v1/account/close/cancel`) or the platform operator (`POST /api/platform/accounts/<id>/cancel-closing`)
   cancels: it gets back the status it had (`accounts.closing_from`), so a suspended account stays suspended. The
   administrators are mailed on both. The purge job checks each account again on its locked row: still closing with its
   date reached, or still inactive. A new subscription does not cancel a closing. An account already closing keeps the
   date stored when it was asked. A single-client server has no closing (404), as it has no purge. The
   account of a platform operator cannot be closed (409 `platform_account`).
2. **Agent Keys and administrators.** A key never creates an administrator, gives the administrator role, changes the
   e-mail, role or active state of an administrator, nor invites, unlocks, anonymizes or deletes one: 403 `agent_admin_protected`.
   A platform operator is protected the same way, and where it works too. The retention rule applied by a key is
   refused as a whole when its list has one of them: a person applies it.
   An administrator is a user whose role is one, active or not, and the platform operator. Name and language stay open.
   Only the built-in administrator role gives administration rights, and no route edits it: a key that edits a role
   gives none.
3. **A company's own mail server** (`core/netguard.py`). Checked at the save, the test and each sending: ports 25, 465,
   587, 2525; every address of the name public (IPv4, IPv6, and the IPv4 inside a mapped, 6to4 or NAT64 one). The
   connection goes to the address checked, TLS checks the host name. The company reads `mail_failed` or
   `mail_server_refused` with no detail; the log has the reason. `ERP_MAIL_ALLOW_PRIVATE=1`, off everywhere by default,
   lifts it for a self-hosted server. An exchange with such a server lasts 20 s at most, however slowly it answers. The platform's own sender is set by the operator and is not restricted.
4. **Security headers** (`core/security_headers.py`) on every answer: nosniff, no framing, referrer policy, HSTS over
   HTTPS, and an enforced Content-Security-Policy: scripts from the ERP's files only, the inline scripts of
   `index.html` / `signup.html` by hash, inline styles allowed.
5. **Company profile, companies, branches and a company's mail settings**: `iVersion`, as 0041 §11.2; optional in a
   save. Mail settings never saved are version 0. Making a branch the main one also changes the version of the branch
   that was; an answer of the onboarding that the company form shows changes the company's.
6. A number of the path PostgreSQL refuses as out of range is 404 when it is over 2^31 - 1 (the id columns are INTEGER
   or BIGINT); with a smaller id the same database error stays a 500.

## Rejected alternatives
- Purge the same day, with a stronger confirmation: a mistake or a stolen session stays without remedy.
- Refuse only the private addresses the settings name literally: a name can resolve to one, and change between the check
  and the connection.
- `'unsafe-inline'` scripts, or a report-only policy: the screens need neither.
- The operator's cancel under `/api/v1/platform/` only: the guard of the operator's routes is on the path
  `/api/platform/`, whose alias already answers under `/api/v1`.

## Consequences
- A new inline script goes in the page's file (its hash follows) or, better, in a file; an `onclick="..."` attribute
  does not run. An outside script, frame or image needs `security_headers.py`.
- A new route that changes a user passes `by_agent` to the service; a new outside connection to a host a client typed
  goes through `netguard`.
- The terms and the privacy policy published by the operator must state the 30 days: the seed texts do, a published
  version is changed only by publishing a new one.
