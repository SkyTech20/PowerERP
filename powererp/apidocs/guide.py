"""The general sections of the API documentation (the description of the OpenAPI document, Markdown).

Each "## " heading is a page of the guide of the API documentation screen (#/api-docs). English only (decision 0036).
"""

from __future__ import annotations

TITLE = "PowerERP API"

GUIDE = """\
The HTTP API of PowerERP: the JSON routes under `/api` that the screens use, and the PowerWARE-compatible web
services under `/cgi-bin/` that SkyAI calls. Every route of the server is in this document: it is generated from
the code (the routes, their methods and who may call them) and checked by the tests, so it cannot drift from what the
server does.

## Getting started

1. An administrator creates an **Agent Key** in *Administration > API keys* and copies it (it is shown once).
2. Send it in the header `Authorization: Bearer perp_ak_...` with every request. A key acts as an administrator.
3. Read something:

```
curl -H "Authorization: Bearer $PERP_AGENT_KEY" "http://localhost:5050/api/suppliers?size=5"
```

4. Read one record. A change (POST, PUT, DELETE) sends JSON with `Content-Type: application/json` (see its operation in this document) and is real, written in the audit log under `agent:<name>`: try changes on a test copy of the database, never on the production data.

```
curl -H "Authorization: Bearer $PERP_AGENT_KEY" "http://localhost:5050/api/tax-codes/TPS"
```

A Postman collection and its environment are available on the same page (variables `base_url`, `agent_key`,
`api_key`). Dates are days `YYYY-MM-DD` in the business time zone (`ERP_TIMEZONE`), times of events are ISO 8601
with their offset, and amounts and quantities are answered as text (`"12.50"`, rounded half away from zero).

## Authentication

Three ways to call the API. Each operation says which ones it accepts and which it refuses.

| Scheme | How | Who | Notes |
|---|---|---|---|
| **AgentKey** | `Authorization: Bearer perp_ak_...` | an automated agent | Created by a signed-in administrator in *Administration > API keys*. Acts as the administrator `agent:<name>`: every route an administrator may call, and the PowerWARE services. Refused (403 `forbidden`) on the management of the keys, the saving of the backup settings and the download of a backup file. Never sets a password (403 `agent_no_password`), never creates nor changes an administrator (403 `agent_admin_protected`). No CSRF check. Every call is logged in the key's activity. |
| **ApiKey** | `X-API-Key: <ERP_API_KEY>` | SkyAI and scripts | One shared key set on the server. Opens the PowerWARE services and every `/api` route except the administrator ones (403 `forbidden`). Inside a route it is not an administrator. |
| **Session** | the cookie `powererp_session` of `POST /api/auth/login` | the screens, a person | Rights of the user's role (`<screen>:<action>` permissions; the administrator role has all). A change (POST, PUT, PATCH, DELETE) also needs the header `X-Requested-With: PowerERP` (CSRF protection), else 403 `csrf`; a request whose `Origin` (or `Referer`) is the same scheme and host as PowerERP also passes. |

- With several credentials, a valid `X-API-Key` is used first; a Bearer is never mixed with a session cookie (the
  cookie is ignored for that request).
- No credential: 401 `unauthorized`. An unknown, revoked, expired or malformed Agent Key: 401 `invalid_key`.
- The PowerWARE services do not accept a session: only `X-API-Key` (or an Agent Key).
- `GET /api/health`, `POST /api/auth/login` and `POST /api/auth/logout` are open.

## Errors

Every error of `/api` is JSON with an HTTP status of 4xx or 5xx:

```
{"error": "duplicate", "field": "cCode"}
```

- `error`: a code of the catalogue below (stable: a client tests the code, never a message).
- `field`: the field (or query parameter) the error is about, when there is one. For a line of a document it is
  the list (`lines`, `materials`...).
- `detail`: more information for some codes (a minimum length, a lot, a status).

Statuses: 400 the request cannot be read (`invalid_body`: not a JSON object, a part of the wrong shape; and
`mail_failed`, the mail server refused the e-mail), 401 not authenticated, 403 not allowed, 404 not found, 405 wrong
method (with the `Allow` header), 409 the state of the data does not allow it (posted, in use, duplicate, changed by
another request), 413 body too large, 422 a value or a rule refuses the request (`required`, `invalid_value`,
`unknown_ref`, `insufficient_stock`...; also an `Idempotency-Key` sent again with another request), 423 account locked,
429 too many calls, 500 unexpected (the cause is only in the server log).
The PowerWARE services keep their own error format (see *PowerWARE-compatible services*).

{catalogue}

## Lists

The list routes (`GET` on a collection) answer one page:

```
{"total": 64, "page": 1, "size": 25, "items": [...]}
```

| Parameter | Meaning |
|---|---|
| `page` | Page number, from 1 (default 1). |
| `size` | Items per page, 1 to 500 (default 25). |
| `q` | Search: the items containing this text (ignoring case) in the searched fields of the list. |
| `f_<field>` | Filter: the items whose `<field>` equals this value (ignoring case), e.g. `f_cStatus=draft`. Several filters add up. |
| `sort` | Field to sort on (numbers sort as numbers). |
| `dir` | `asc` (default) or `desc`. |

A value of `page` or `size` that is not a number is ignored (page 1 of 25). Some lists (the roles, the lot statuses)
answer every item unless `page` or `size` is sent; a few lists have their own filters, written on their operation.
The code + label lists of the form fields are `GET /api/lookups/<kind>`.

## Rate limits

- **Agent Key:** at most `ERP_AGENT_RATE_LIMIT` calls per minute per key (600 by default). Beyond: 429
  `{"error": "rate_limited"}` with the header `Retry-After` (the seconds left in the minute, 1 to 60).
- **Throttle per IP address:** after `ERP_LOGIN_IP_ATTEMPTS` failed sign-ins (or second signatures) from one address
  within `ERP_LOGIN_IP_MINUTES` minutes (20 in 10 by default), its sign-ins get 429 `{"error": "too_many_attempts"}`
  until the window ends, with no `Retry-After` header. The wrong Agent Keys of an address are counted the same way, apart: past the limit its wrong
  keys get 429 `too_many_attempts` (no longer 401). A valid key is looked up first and is never blocked by it.
- **Account lockout:** `ERP_LOCKOUT_ATTEMPTS` wrong passwords in a row (5) lock the account for `ERP_LOCKOUT_MINUTES`
  (15): 423 `locked`.
- **Body size:** `ERP_MAX_CONTENT_LENGTH` bytes (10 MB): 413 `too_large`.

## Request ids and retries

- **`X-Request-Id`:** every answer carries one. Send your own (1 to 128 letters, digits and `._:-`) to follow a call
  through PowerERP: it is kept as is, else PowerERP makes one. The audit log keeps it with the change, and the work
  the change starts later carries it too. Quote it when you ask for support.
- **`Idempotency-Key`:** the actions that say so take this header. Send a new key (a UUID) with each new request; if
  you do not know whether a call went through (a timeout, a lost answer), send it again with the same key and the same
  body: you get the first answer again (header `Idempotent-Replayed: true`) and nothing is done twice. The same key with
  another request: 422 `idempotency_mismatch`; while the first call still runs: 409 `idempotency_in_progress` (retry a
  moment later). An error answer does not keep the key: the request can be sent again with it. Keys are kept 48 hours.

## Versions and stale copies

- **`/api/v1`:** every route of `/api` also answers under `/api/v1` (`/api/v1/suppliers` is `/api/suppliers`: the
  same handler, rights and answers). New routes are written under `/api/v1` only (they say so in their path). The
  `/api` paths keep working for the screens and the integrations; prefer `/api/v1` in new clients. The PowerWARE
  services keep their paths.
- **`If-Match`:** a versioned document (the sales invoices, and the Sales v2 documents) has `iVersion` and is read
  with an `ETag` header (`"3"`). Send it back in `If-Match` (or `iVersion` in the body) with a change: if another
  request changed the document since, the change is refused with 409 `stale_version` (`detail`: the current version)
  and nothing is saved. Read it again and retry. Without the header the change is not checked (the `/api` routes).

## PowerWARE-compatible services

The services under `/cgi-bin/cgiip.exe/WService=wsbroker1/wm/custom/vol100/SkyAI/` copy the web services of the
PowerWARE ERP, so that SkyAI reads suppliers, GL accounts, purchase orders and receptions, and creates invoices and
purchase orders, the same way in PowerERP. They keep the **PowerWARE contract**:

- Same paths, parameters, XML documents and **field names** (`cCode`, `ttPOheader`, `cNoFourn`...): they are never
  renamed. The French names and messages are part of the contract.
- The reads answer XML (`dsGLCC`, `dsPO`, `dsPOdetail`, `dsReceiving`...); `getGLaccounts.p` answers JSON when asked.
- A missing parameter or a record not found answers JSON `{"error": "<French message>"}` with 400 / 404.
- The invoice services answer **200** with an XML `dsOutput`: `ttInvoice` when the invoice is created, `ttError`
  (with `cErreur`, the reason) when it is refused. A client must read the XML, not only the status.
- A wrong method answers 405 and an unexpected error 500, both as an XML
  `<dsOutput><ttError><cErreur>code</cErreur></ttError></dsOutput>`; a body too large 413 the same way.
- Authentication: `X-API-Key: <ERP_API_KEY>`, or an Agent Key. A session cookie does not open them (401).
"""


def guide_markdown(catalogue: list[dict[str, object]]) -> str:
    """The guide with the error catalogue as a table."""
    rows = "\n".join(f"| `{e['code']}` | {e['status']} | {e['meaning']} |" for e in catalogue)
    table = "### Error codes\n\n| Code | Status | Meaning |\n|---|---|---|\n" + rows
    return GUIDE.replace("{catalogue}", table)
