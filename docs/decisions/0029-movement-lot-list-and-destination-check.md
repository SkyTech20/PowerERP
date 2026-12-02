# 0029 - Lot list of a manual movement; destination check before Save; generic lookup options of the form

- **Status:** Accepted
- **Date:** 2026-12-01
- **Decided by:** user (request), orchestrator and code-reviewer (review points), powererp-developer
- **Refines:** 0018 (rules of a manual movement), 0016 (front-end rules). Supersedes none.

## Context
On **Inventory > Stock movements > New**, the Lot field was free text: the browser only offered its own history, so
the user had to type lots that already sit in the chosen location. The user also wanted to see **before Save**
whether the location that receives the stock can take the product and its lot. The save already refuses it
(`StockService.check`: `blocked_location`, `location_mixed`, `location_mixed_lots`), so the same answer had to come
earlier, with no rule added (the user declined a quality-status / quarantine rule and a "lot exists at the source"
message).

## Decision
1. **Lookup `stock_lots`** (`?product=&warehouse=&location=`; `StockService.lots_at`): the lots of the product with
   a positive quantity on hand there (every location of the warehouse when no location), codes compared ignoring case,
   per company. Label: *available* quantity (on hand - reserved: what a save checks) + stock unit · earliest expiry ·
   locations (only without a location filter) · quality status when not released (the quality module, through
   `c.get("lot_status")`). Rows also carry `dQty` (on hand), `dAvailable`, `dExpiry`, `cSerial` (one serial only),
   `cLocation` (one location only). Sorted by expiry (none last), then lot. Empty without product or warehouse.
2. **Lookups that show stock** (quantities, which lot sits where, what a location holds) answer only to a role that
   may view `inv.movements` or `inv.stock` (`current_can`): `stock_lots` returns `[]`, and the `locations` lookup
   leaves out its refusals. The lookups route itself stays open to every logged-in user (permissions.py).
3. **Destination check reuses the save's rules.** The rules live once, as functions of `inventory/stock.py`:
   `location_closed(loc)` and `mixing_refusal(product, lot, warehouse, loc, bal)`; `check()` / `_place()` call them,
   and so do `StockService.destination_check` (`GET /api/stock-movements/check-destination?product=&warehouse=&location=&lot=`,
   permission `inv.movements:view`; `{"ok": true}` or `{"ok": false, "error", "detail"}`) and
   `destination_refusals` (the `locations` lookup with `?product=&lot=`: a refused row has `refusal` = the save's
   error code and `detail`). A pre-save check never adds a rule of its own.
4. **Generic form options** (`static/js/screens/form.js`, `lookups.js`):
   - `free` may be a function of the record (`isFree`): a text input with the list as suggestions in some cases, a
     select (pick from the list) in the others. The lists that depend on a typed code follow when it is left
     (`change`), not at each key. A typed code matches its row ignoring case.
   - `fillBlank`: a list of fields, or a function of the record giving it (`fillFields`). The row picked fills those
     fields when they are empty; a value the user typed is never overwritten; picking another row replaces (or
     clears) what the previous pick filled (`fillBlanks(model, row, fields, prev)`). No row (the code cleared, or a
     new code typed past one of the list: `bindDatalist` then calls `onPick(text, "", null)`) clears only what the
     previous pick filled. A field the pick filled that `fillBlank` no longer lists (the type changed) is cleared
     before the form is drawn, when it still holds that value (`dropFills`).
   - `pickInto(row, model)`: the row picked (and the row of a new record's default) sets other values of the record
     and returns true when it changed something; only then the form is drawn again (e.g. `lWhNegative` from the
     warehouses lookup's `lAllowNegative`). Not for a field whose `onPick` is async (the redraw would come first).
   - A lookup row may carry `refusal` / `detail`: the option shows "⚠" and a short text (`lk.refusal.<code>`, else
     the save's `err.<code>`); it stays selectable, Save decides. The full message is shown under the field by
     `R.warnings`.
5. **The movement form:** the Lot is picked from the list for OUT, TRF and RSV, and may be typed for IN, ADJ and CNT
   (**decided by the type**, not by the sign of the quantity, which does not redraw the form) and for any type in a
   warehouse that allows negative stock. A lot picked fills the expiry and the location, and the serial only for a
   movement of stock already there (not IN / positive ADJ or CNT). The destination (To location of a TRF; Location
   of an IN or a positive ADJ / CNT) is checked by `R.warnings` once product and destination are chosen.

## Rejected alternatives
- Checking the destination in the browser: the rules would exist twice and could disagree with the save.
- A select for a negative adjustment: the form would have to redraw on every key of the quantity (focus, cost).
- Disabling the refused locations in the list: the save decides (the stock may change before it), and a disabled
  option cannot show why in every browser.
- Importing the quality module's status words into inventory: modules reach each other through the container.
- Sending the typed lot with the location list at each key: one request per key.

## Consequences
- A new check before Save calls the save's rule functions (here `location_closed`, `mixing_refusal`); changing a rule
  changes both at once.
- A new lookup that shows stock quantities or what a place holds checks `inv.movements:view` or `inv.stock:view`.
- Screens may use `free` as a function, `fillBlank` (list or function), `pickInto` and rows with `refusal`; the plain
  `free: true` and `fillBlank`-less fields behave as before.
- Known limit: a warehouse given by another screen (prefill) does not run `pickInto` until it is picked again.
