# 0033 - API error format, lookups by screen, purchase order checks

- **Status:** Superseded in part by 0042 (validation errors are 422)
- **Date:** 2026-12-21
- **Decided by:** user (client request "all APIs fully functional"; lookups restricted by screen), orchestrator,
  powererp-developer (API audit fixes)

## Context
An audit of every route (182 rules, 298 rule + method pairs, 1,392 live calls) found: some errors answered as
Flask HTML pages (405, any uncaught exception), a 500 on a malformed lot hold, purchase orders accepting an unknown
supplier, negative quantities or costs and a number like `../x` that could no longer be reached, `/api/lookups/<kind>`
open to every logged-in user whatever their screens, and a few routes giving different statuses for the same case.

## Decision
Errors:
- Under `/api` every error is JSON `{"error": "<code>"}` (plus `field` / `detail` where the code has one). A Werkzeug
  HTTP error uses its name in snake case (`method_not_allowed`, with the `Allow` header). An uncaught exception is
  logged (`logger.exception`) and answers 500 `{"error": "server_error"}` with no detail; it is re-raised when
  `PROPAGATE_EXCEPTIONS` is on (tests, debug). Other paths keep Werkzeug's answer.
- The PowerWARE services (`/cgi-bin/`) keep their success answers and the error answers their routes build
  (SkyAI contract, 0005); their swallowed exceptions are now logged. Two error cases that used to be Flask HTML
  pages now answer the XML `<dsOutput><ttError><cErreur>…</cErreur></ttError></dsOutput>`: a wrong method
  (`method_not_allowed`, 405) and an exception outside a route's own `try` (`server_error`, 500). A 404 under
  `/cgi-bin/` stays JSON `{"error": "not_found"}` on purpose (the 404 handler runs first, as before).
- Same case, same status: a status conflict such as `recipe_locked` is 409; an unknown reference in a request body
  (`unknown_ref`, e.g. a step) is 400; a key that cannot exist on a CRUD route (`CrudService.find`) is 404; a missing
  required query parameter is 400 `required`; a report or card date filter is exactly `YYYY-MM-DD`
  (`filter_day`) or 400 `invalid_date`; an unknown language is 400 `invalid_choice`.
- `/api/roles` and `/api/lot-status` page only when `page` / `size` are sent (`page_when_asked`); without them they
  return the whole list, as their screens read it.
- Flask's default `/static/<path>` route is off (`static_folder=None`); files are served only at `/assets/`.

Lookups:
- `/api/lookups/<kind>` is allowed to a role that can view one of the screens listed for that kind in
  `LOOKUP_SCREENS` (`powererp/core/permissions.py`): the screen that owns the data plus every screen whose form,
  grid, filter or page reads it. `roles` is for administrators only. Administrators read every lookup; the API key
  is unchanged (0005). An unknown kind is 403 for a non-administrator.

Purchase orders (`/api/purchase-orders` create and update only):
- The number matches `PO_NUMBER` (`[A-Za-z0-9][A-Za-z0-9._-]{0,29}`, no `..`), else 400 `invalid_value/cPO`.
- A saved line with a negative `dQuantity` or `dUnitCost` is 400 `negative/lines` (zero is allowed).
- An unknown supplier is 400 `unknown_ref/cSupplierCode`; on update it is checked only when the supplier changes,
  and the negative check applies only to new or changed lines, so an existing PO keeps saving.
- `save()`, used by `apCreatePO.p` and the replenishment, is not checked by these rules.

## Rejected alternatives
- Changing the `/cgi-bin/` error formats to one shape: SkyAI reads them as they are.
- `internal` as the 500 code: `server_error` was already used by the DB handler and has its EN / FR text.
- Refusing the suppliers and GL lookups to the Items screen: its form reads them (supplier grid, GL / cost center /
  project fields); the selects would be empty.
- Paging `/api/roles` and `/api/lot-status` always: their screens read the whole list.

## Consequences
- A new lookup kind, or a screen that starts reading one, must be added to `LOOKUP_SCREENS`; a node test
  (`tests/js/forms.test.mjs`) and a Python test fail otherwise.
- A discount on a purchase order cannot be typed as a negative unit cost any more (the user confirmed the client does
  not use negative costs).
- The `login` and `role` test fixtures live in `tests/conftest.py`.
- The API documentation (planned) lists these codes per route.
