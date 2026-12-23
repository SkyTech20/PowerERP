# 0020 - "Clear all data" leaves the standard units of measure and conversions

- **Status:** Accepted. Superseded in part by 0044 (`POST /api/clear` and the "Clear all data" card are gone; `DataLifecycle.clear()` stays internal).
- **Date:** 2026-11-30
- **Decided by:** user, orchestrator

## Context
**Administration → System settings → Clear all data** (`POST /api/clear`, `DataLifecycle.clear()`) emptied every
table of the demo, the units of measure (`uoms`) and the general conversions (`uom_conversions`) included. Those are
the same for every company (a metre stays a metre), so after a clear they had to be typed again or added back with
"Standard conversions". A cleared ERP must also be the same for every client: the units a client added by hand
must not stay.

## Decision
- `DataLifecycle.add(..., clear_to=<function>)` marks a reference table that is the same for every company: `clear()`
  loads the rows the function returns (`replace_all`) instead of emptying the table. `reset` / `seed()` still loads
  its demo rows (a demo scenario may bring its own units).
- The catalog registers `inv_uom` with `standard_units()` and `inv_uom_conversions` with `standard_conversions()`
  (`STANDARD_UNITS` / `STANDARD_CONVERSIONS` in `powererp/modules/catalog/__init__.py`, the same list as the
  "Standard conversions" button). The units and conversions added by hand are deleted, and a standard unit whose
  description was changed or that was deactivated gets its standard values back. The categories, the products
  and their packaging conversions (`products.conversions`) are business data and are emptied.
- `has_data()` ignores the `clear_to` tables: a cleared ERP still counts as empty, so the start-up seeds it as before
  (decision 0006 unchanged).

## Rejected alternatives
- Keeping every unit and conversion on a clear: the ones a client added would stay, and a cleared ERP would differ
  from client to client (the user chose the standard list).
- A separate "Restore standard units" button, or a choice in the clear confirmation: more to explain for the same need.
- Counting the reference tables in `has_data()`: a cleared database would never be seeded again at start-up.

## Consequences
- A new reference table that does not depend on the company (e.g. a list of countries) is registered with
  `clear_to=` its standard rows.
- To change the units a cleared ERP starts with, change `STANDARD_UNITS` / `STANDARD_CONVERSIONS`.
- The reference tables only point to each other (`uom_conversions` → `uoms`); business data is never kept by a clear.
