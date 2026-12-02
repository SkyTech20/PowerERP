# 0028 - A material comes from its recipe line's warehouse, else its own default warehouse

- **Status:** Accepted
- **Date:** 2026-12-01
- **Decided by:** user ("column + product default"), orchestrator (powererp-developer: production)

## Context
Each recipe material line has a `cWarehouse` (`RECIPE_MATERIAL`), copied onto the production order's materials. The
recipe screen did not show it, so it was always empty, and an empty warehouse meant "the order's warehouse". An order
made in a warehouse that does not hold the materials (PUREE-FRAISE made in INT, its FRAISE-IQF stocked in MP) showed
0 available and a shortage, and the issue and the backflush looked for the lots in the wrong warehouse.

## Decision
- The *Materials* tab of a recipe has a *Warehouse* column (warehouses lookup) after *Issue*. A warehouse typed there
  must exist (400 `unknown_ref`, field `materials`, detail `line N: <code>`) and is written as the warehouse is coded.
  The same check runs on the demo recipes (`prepare_demo` gets the demo warehouses).
- A warehouse named by a recipe material line **or by a production order** (any status, its `cWarehouse`) can no
  longer be deleted: `WarehouseService.before_delete` now calls `references.check("warehouse", code)` (409 `in_use`),
  after the stock check. The production orders' checker was registered before but never called.
- When a production order is calculated (`ProductionOrderService.calc`: create, update, preview of a draft, release),
  each material gets `cWarehouse` = the recipe line's warehouse, else the component's default warehouse
  (`cDefaultWarehouse`, product *Inventory* tab) resolved through the warehouses and written as it is coded, else
  empty = the order's warehouse (as before). A default warehouse that no longer exists counts as none.
- The order's warehouse is always where the product made (and its co-products) goes in.
- Nothing else reads a different rule: the availability (`view`), *Show the lots* / issue and the backflush
  (`floor._allocate`) already read the material's `cWarehouse` and fall back on the order's; a return goes back to
  the warehouse of the issue it reverses; traceability reads the stock movements.

## Rejected alternatives
- Column only (an empty line stays the order's warehouse): rejected by the user; every recipe would need the column
  filled for the usual case, where the material sits in its own default warehouse.
- Resolving the default warehouse when the order is read or issued (not written on the order): rejected; a released
  order is frozen, and a later change of a product's default warehouse must not move the materials of an order
  already on the shop floor (some already issued from the old warehouse).

## Consequences
- Behaviour change: an order whose recipe lines have no warehouse now takes each material from that material's
  default warehouse, not from the order's. A material with no default warehouse still comes from the order's.
- Orders saved before this change keep what they have until they are calculated again: a **draft** gets the new
  warehouses on its next save, preview or on release; a **released / in progress** order keeps its empty warehouses
  (= the order's) until it goes back to draft (unrelease) and is released again. Nothing is migrated.
- Deleting a warehouse now also fails (409 `in_use`) while a recipe line or a production order, even closed or
  cancelled, names it. Another module that stores a warehouse code registers its own "warehouse" checker.
- Any new code that needs the warehouse of a material reads `material["cWarehouse"] or order["cWarehouse"]`; it never
  recomputes it from the product.
- The demo walkthrough (large factory, section 12) no longer needs the column: FRAISE-IQF (default MP) comes from MP
  for an order in INT; for the jam (order in PF) the purée comes from INT (its default warehouse) and the sugar,
  pectin and packaging from MP, with the column left empty.
