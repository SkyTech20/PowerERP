# 0036 - API documentation: OpenAPI built from the routes, an admin screen, Postman

- **Status:** Accepted
- **Date:** 2026-12-21
- **Decided by:** user (the choices of the API documentation request), powererp-developer (the implementation)

## Context
The client asked for "comprehensive, clear, and well-structured API documentation, including endpoints,
authentication, parameters, request and response examples, and error handling". PowerERP has about 300 routes under
`/api` and `/cgi-bin/`, three ways to call them (a session, an Agent Key of decision 0034, the SkyAI key
`X-API-Key`), and the PowerWARE-compatible services SkyAI uses, which keep the PowerWARE contract. A hand-written
document would drift from the code on the first new route.

## Decision
- **OpenAPI 3.1, built from the code plus hand-written metadata.** `powererp/apidocs` reads the Flask url_map (paths,
  methods, endpoint names) and the access rules of `powererp/core/permissions.py` (who may call each route: session
  with which permission, Agent Key, `X-API-Key`, accepted or refused and with which status). The per-area metadata in
  `powererp/apidocs/areas/*.py` (one `Op` per route: summary, description, parameters, body, errors) adds what the code
  cannot say. Shared parts are written once: the `Error` schema and the catalogue of error codes
  (`powererp/apidocs/errors.py`), paging / sorting / filters, the rate limit (429 + `Retry-After`), the IP throttle,
  401 `invalid_key`; the CRUD record schemas and the common error answers are `$ref` components.
- **Drift tests.** `tests/test_apidocs.py` fails when a route has no `Op`, when an `Op` names a route that does not
  exist, when the code raises an error code missing from the catalogue, when a module raises a literal error
  (code and status) that none of its own operations lists (a short `CROSS_PACKAGE` list in the test names the
  helpers shared between modules), when a route whose permission depends on a path part has no `path_enums`, when
  the lookup kinds differ from the lists the server registers, or when the committed copies in `docs/api/` differ
  from what the code generates.
- **The export needs no database.** `python -m powererp.apidocs export docs/api [--check]` reads the routes from
  `factory.routes_app()`: the modules register their routes on an app whose `ROUTES_ONLY` config skips their start-up
  work (secret key, first administrator, purge, backup scheduler). It never connects, migrates nor seeds.
- **One source for who is open.** `OPEN_PATHS` (answered before any authentication) and `PERSON_ENDPOINTS` (a
  person's own account: a key gets 401) live in `powererp/core/permissions.py`; the guard and the builder both read
  them.
- **Examples captured from the demo data, then kept by hand** in `powererp/apidocs/examples/*.json` (by operation
  key `"METHOD /rule"`). Secrets are never real: the Agent Key of the examples is
  `perp_ak_EXAMPLEkey...`, passwords are placeholders; a test checks that no other key-like string is in the files.
- **PowerWARE in its own group.** `x-tagGroups`: "PowerERP API" and "PowerWARE-compatible services (SkyAI)". The
  `/cgi-bin/*.p` services are documented as they answer: XML, 200 with `ttError` for a refused invoice, French
  messages; no field name is changed.
- **An admin-only screen without a CDN, and without a menu entry.** The page `/#/api-docs`
  (`static/js/screens/apidocs.js`) renders the document itself: no Swagger UI, no Redoc, no bundler. Theme tokens only
  (0032 / 0035), light and dark, 390 px. The document is served at `GET /api/admin/api-docs/openapi.json` to a
  signed-in administrator and to an Agent Key, refused to `ERP_API_KEY` and to other users (it lists every route and
  its access rules).
- **No menu entry (the user's choice, 2026-12-21).** The page is in no menu, not in the Administration group, not on
  the dashboard and not linked from any screen: it is opened by typing `/#/api-docs` while signed in as an
  administrator. Signed out, the address shows the sign-in, then the page; another user who types it gets the
  dashboard, like any administrator screen. Its help page (`help/<lang>/apiDocs.md`) opens from the page's "?" but is
  kept out of the Help contents and search (`HIDDEN_SCREENS` in `powererp/modules/manual/content.py`). The server
  routes keep their `/api/admin/api-docs/...` addresses: they are administrator routes like the other `/api/admin/...`
  ones.
- **Postman v2.1.** A collection (a folder per tag, collection auth `Bearer {{agent_key}}`, the PowerWARE folder with
  `X-API-Key: {{api_key}}`, `{{base_url}}`) and an environment (`base_url` `http://localhost:5050`, empty keys),
  both served by the admin routes. Only the environment is committed in `docs/api/`, next to `openapi.json`: the
  collection (about 1 MB, generated from the document) is downloaded from the page or written with
  `python -m powererp.apidocs export <folder> --postman-collection`. `docs/api/*.json` is marked
  `linguist-generated` in `.gitattributes`.
- **English-only endpoint texts.** The labels of the screen are EN/FR; summaries and descriptions of the operations
  are English (the API's field names are the same in both languages).
- The committed JSON files use `indent=1` and keep the key order of the code (served with `Response(dumps(...))`,
  not `jsonify`, which sorts the keys).

## Rejected alternatives
- Swagger UI / Redoc from a CDN or vendored: a CDN breaks the offline and Law 25 hosting rules; vendoring adds a large
  bundle and a second look and feel in a screen that must follow the theme.
- A hand-written document (Markdown or YAML) only: it would drift from the routes with no test to catch it.
- Generating from docstrings or decorators on each route: it spreads the documentation over every module and still
  needs the access rules, which live in `permissions.py`; the per-area metadata keeps it in one place.
- Public documentation (no login): it lists every route and its access rules; the admin and the Agent Keys are the
  readers.
- An entry under *Administration* in the menu (the first version): the user wants the page reachable only by typing
  its address.

## Consequences
- **Every new or changed route needs its `Op`** in `powererp/apidocs/areas/<area>.py` (and an example in
  `powererp/apidocs/examples/` when it is useful), then `python -m powererp.apidocs export docs/api`, or
  `tests/test_apidocs.py` fails. A new error code goes in `powererp/apidocs/errors.py`.
- A new permission rule or open endpoint in `permissions.py` may need a branch in `builder.access_of` (it raises for
  an endpoint it cannot place).
- PowerWARE / SkyAI field names are never renamed in the documentation either.
- Do not add a MENU entry, a dashboard tile or a link to `#/api-docs` (tests/js/nav.test.mjs checks the MENU).
- Example secrets stay fake; never paste a real key or password in `powererp/apidocs/examples/`.
