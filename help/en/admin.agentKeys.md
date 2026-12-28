# API keys {#admin.agentKeys}

The Agent Keys: named keys that let an automated agent (an AI agent, an integration script) call PowerERP with the rights of an administrator, without signing in. Only the administrator role sees this screen, and only an administrator signed in on this screen can create, revoke or list the keys: a key can never manage the keys.

**Where:** **Administration > API keys**.

A key can do everything a signed-in administrator can do, in every module: read and change the records, users, roles and permissions included, run a backup, reset or clear the demo data, anonymize a person (Law 25). What an administrator cannot do, a key cannot do either. A key cannot change the backup settings nor download a backup file (a backup holds the password hashes of the users): only a signed-in administrator can. And it cannot remove the last administrator who can sign in: an administrator without a password does not count. One more limit: **a key never sets or changes a password**. It can create, change, switch off and delete users, but a user it creates has no password until an administrator sets one on the [Users](#admin.users) screen, so a leaked key cannot leave behind a sign-in that still works once the key is revoked. And **a key never touches an administrator**: it cannot create one, give the administrator role, nor change the e-mail, the role or the active state of an administrator, invite, unlock, anonymize or delete one. Read its [activity](#admin.agentKeys.activity) and the [Audit log](#admin.audit) to review what it changed. The agent sends the key in the header `Authorization: Bearer <key>`; its changes appear in the [Audit log](#admin.audit) under the user `agent:<name>`.

Keep each key secret, like an administrator password. Give each agent its own key, so its calls can be told apart and it can be revoked alone. The key of SkyAI (`ERP_API_KEY`, header `X-API-Key`) is a different key and is not listed here.

## Keys {#admin.agentKeys.list}

The keys, newest first: the name, the first characters of the key (the prefix, enough to recognize a key without showing it), the status, who created it and when, the last day it works, and its last use (date and IP address, updated at most once a minute).

- **Active:** the key works.
- **Expired:** its last day has passed; it no longer works.
- **Revoked:** an administrator revoked it; it no longer works.

### Search {#admin.agentKeys.q}

Part of a name or of a prefix.

### Status {#admin.agentKeys.status}

Shows only the active, the expired or the revoked keys.

## New key {#admin.agentKeys.new}

**New key** opens the form. **Create the key** creates it and shows it once.

### Name {#admin.agentKeys.name}

The agent that will use the key, for example `skyai-agent`. Letters, digits, `.`, `_` and `-`, 60 characters at most, and unique (a revoked key keeps its name). Required.

### Expires {#admin.agentKeys.expiresAt}

The last day the key works (included). Empty: the key works until it is revoked. A day in the past is refused.

### The key {#admin.agentKeys.key}

The whole key, `perp_ak_` followed by 43 characters, is shown **only once**, right after it is created. **Copy** puts it on the clipboard: paste it in the settings of the agent, or in a password manager. PowerERP keeps only a fingerprint of it (SHA-256), so nobody can show it again: a key that was lost is revoked and replaced by a new one.

## Revoke {#admin.agentKeys.revoke}

Stops the key at once, for good: every call made with it afterwards is refused. Revoke a key that is no longer used, or that may have been seen by someone else. Creating and revoking a key are written in the [Audit log](#admin.audit) (who, when, which key).

## Activity {#admin.agentKeys.activity}

Every call made with the key, reads included, newest first: when, the call (method, address and parameters), the result (the HTTP status), the record it touched when known, the IP address and the duration. The content sent and answered is never kept, and the values of the parameters whose name looks secret (token, password, secret, key, auth, sig, otp, pin, a code alone such as `code` or `otp_code`...; the business codes such as `SupplierCode` stay readable) are shown as `***`. Calls refused because the key was wrong are not here: they are in the [Audit log](#admin.audit) (*API key refused*), by IP address.

The activity is kept `ERP_AGENT_LOG_DAYS` days (365 by default), then deleted (at each start, at each read of an activity and every 1,000 calls): it holds IP addresses (Quebec's Law 25).

Too many wrong keys from one address make that address's wrong keys refused for a few minutes, as for the sign-in (a valid key is never blocked by it). A key makes at most `ERP_AGENT_RATE_LIMIT` calls a minute (600 by default); beyond that the calls are refused until the next minute.

### From {#admin.agentKeys.activity.from}

The first day shown. Empty: since the first call.

### To {#admin.agentKeys.activity.to}

The last day shown (included). Empty: until now.

### Method {#admin.agentKeys.activity.method}

Only the calls of one HTTP method: GET reads, POST / PUT / PATCH / DELETE change.

### Result {#admin.agentKeys.activity.status}

Only the calls that succeeded (2xx), were refused (4xx: wrong data, a record not found, too many calls...) or failed on the server (5xx).

### Path {#admin.agentKeys.activity.path}

Only the calls whose address contains this text, for example `suppliers`.
