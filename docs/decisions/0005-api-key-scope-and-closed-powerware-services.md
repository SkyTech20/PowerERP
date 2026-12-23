# 0005 - The API key opens the services, not the administration; PowerWARE services closed without a key; CSRF header

- **Status:** Accepted. Superseded in part by 0034 (the "second, administrator API key" rejected below: the Agent Keys) and by 0038 (`ERP_API_KEY` works only in single-tenant mode). Superseded in part by 0044 (single-tenant mode is retired: PowerERP is SaaS only).
- **Date:** 2026-11-29
- **Decided by:** user (fix all review findings), orchestrator

## Context
`powererp/modules/auth/__init__.py` `guard()`: the PowerWARE services (`/cgi-bin/`, read by SkyAI) were open to
anyone while `ERP_API_KEY` was empty; the API key bypassed every check, administrator routes included (users,
roles, backups, demo data reset / clear); changes sent with the session cookie had no CSRF protection beyond
`SameSite=Lax`; request bodies had no size limit.

## Decision
- `/cgi-bin/` needs the `X-API-Key` header equal to `ERP_API_KEY`. Without `ERP_API_KEY` they answer 401, unless
  `ERP_POWERWARE_OPEN=1` (explicit opt-out for local development: open to anyone, a warning is logged at start).
  When a key is set it is always required. A logged-in session does not open them.
- The API key opens the `/api` routes except `ADMIN_ENDPOINTS` (`powererp/core/permissions.py`: users, roles,
  permission catalog, backups, audit log, personal data, company profile save / logo, demo / reset / clear):
  403 `{"error": "forbidden"}` there. Those need a logged-in administrator.
- CSRF: a POST / PUT / PATCH / DELETE authenticated by the session cookie needs `X-Requested-With: PowerERP`, or an
  `Origin` / `Referer` whose scheme and host are the request's (`Origin: null` is refused); else 403
  `{"error": "csrf"}`. Behind a proxy that does not pass the scheme / host (no ProxyFix), only the header works,
  and the screens always send it. The API key calls, `/cgi-bin/` and the open paths are not checked. Login and
  logout stay open on purpose (no session to protect yet / nothing to gain): the cookie is `SameSite=Lax`, so a
  cross-site form POST does not carry it, which limits login / logout CSRF to forcing a log-out. `static/js/core.js` `api()`
  always sends the header.
- `MAX_CONTENT_LENGTH` = `ERP_MAX_CONTENT_LENGTH` bytes (default 10 MB); larger bodies: 413 `{"error": "too_large"}`
  (on `/cgi-bin/`: XML `<dsOutput><ttError><cErreur>too_large</cErreur></ttError></dsOutput>`).

## Rejected alternatives
- Keeping `/cgi-bin/` open without a key "so SkyAI works without change": any host that reaches the ERP could read
  suppliers, POs and invoices, and create POs (`apCreatePO.p`).
- CSRF tokens in the session: needs a token endpoint and changes every screen; a custom header cannot be sent
  cross-site without a CORS preflight the ERP never allows, which is enough here.
- A second, administrator API key: no need yet; scripts that administer log in. (Superseded by 0034: the Agent Keys.)

## Consequences
- Deployments must set `ERP_API_KEY` and configure SkyAI (APIs > Authentication "API Key", header `X-API-Key`)
  before upgrading, else SkyAI gets 401. Scripts that called administrator routes with the key must log in.
- Every new front-end call goes through `api()` (never a raw `fetch` for a change).
- Tests: the test client sends `X-Requested-With: PowerERP` by default (`tests/conftest.py`); the reset of the demo
  data in the fixtures is done by the logged-in administrator.
- `current_is_admin()` / `current_can()` (`powererp/core/security.py`) still give every right to the API key inside
  the routes it may call (e.g. approving a recipe); only the administrator routes are closed to it.
