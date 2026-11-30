# 0021 - Receiving / shipping location of a warehouse by type; no standalone list of the locations

- **Status:** Accepted
- **Date:** 2026-11-30
- **Decided by:** user, orchestrator

## Context
The receiving location (`cReceivingLoc`) and the shipping location (`cShippingLoc`) of a warehouse only had to
exist in that warehouse: a picking or reserve location, or a blocked one, could be chosen, and the screen listed
every location of the warehouse. A reception put in stock uses the receiving location for a line without one
(`purchasing/receiving.py`, `production/floor.py`), so a wrong or blocked location broke the receptions later.
A location named by its warehouse could also have its type changed, be blocked, deactivated or deleted.

The locations are a tab inside each warehouse (`hideTab`); the old standalone list `#/inv/locations` was still
reachable, and the first crumb of a location form (and Back of "not found") opened it.

## Decision
- `cReceivingLoc` must be a location of the warehouse with `cType` `receiving`, `cShippingLoc` one with `cType`
  `shipping`; both active and not blocked. Otherwise 400 `wrong_location_type` or `blocked_location` on the field
  (`unknown_ref` when it does not exist). The code is saved as the location writes it.
- The lookup `locations` takes `?type=` (case-insensitive); with a type it leaves out blocked and inactive
  locations. The warehouse form asks `type: "receiving"` / `type: "shipping"`.
- While a warehouse names a location (compared ignoring case), the location cannot change its type, be blocked,
  be deactivated or be deleted: 409 `warehouse_default_location` (field `cType`, `lBlocked`, `lActive` or `cCode`).
  Other fields can change. Only a change is refused (type receiving -> other, not blocked -> blocked, active ->
  inactive): with older data, where the warehouse already names a location of another type, the location can still
  be edited. Once the warehouse names another location, the old one is free.
- The lookup with `?type=` is sorted by code, ignoring case; without a type it keeps the picking order
  (`iPickSeq`), which the movement, reception and production forms rely on.
- **Lock order:** the warehouse row, then the location (`get_for_update`, decision 0003). `LocationService.update`
  / `delete` lock the warehouse first; `WarehouseService.update` reads the warehouse locked before it checks its
  locations, so a save of the warehouse and a change of its location never both pass. `WarehouseService.delete`
  also locks the warehouse row before it deletes its locations and parameters (`before_delete`), never the other
  way round.
- No migration: a database whose warehouse names a location of the wrong type keeps it until the warehouse is
  saved again; that save then shows the error.
- **No standalone list of the locations.** The bare `#/inv/locations` is replaced (no history entry) by
  `#/inv/warehouses`; generally, the bare route of a `hideTab` resource goes to the first screen of its tab set
  (`redirectOf` in `routes.js`, `listRoute` in `views.js`). The forms `#/inv/locations/<warehouse>/<code>` and
  `#/inv/locations/new` stay (opened from the Locations tab of a warehouse). The first crumb and the Back of
  "not found" of a form use `listRoute(R)`. The API `/api/locations` is unchanged.

## Rejected alternatives
- A migration that clears or fixes the wrong values: it would change real data without the user knowing; the error
  on the next save lets the user choose the right location.
- Only filtering the screen's list: the API (PowerWARE, imports) could still save a wrong location.
- Locking the location first, then the warehouse: the warehouse save checks two locations, so the order would differ
  between the two flows (deadlocks).
- Pointing the first crumb of every tab-set resource to the first tab: a resource with its own tab keeps its own
  list (e.g. Tax groups), only a `hideTab` resource has no list to go back to.

## Consequences
- A new flow that changes a location or a warehouse's locations locks the warehouse row first.
- A new location type rule for a warehouse field goes in `WAREHOUSE_LOCATIONS` (`inventory/masters.py`).
- A new `hideTab` resource gets the redirect and the crumbs for free; links to it must go to its forms, never its
  bare route.
