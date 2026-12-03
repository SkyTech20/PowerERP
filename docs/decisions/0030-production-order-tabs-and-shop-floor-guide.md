# 0030 - Production order in tabs; the shop floor as a step-by-step guide

- **Status:** Accepted
- **Date:** 2026-12-03
- **Decided by:** user, orchestrator

## Context
The production order showed everything on one page (header, materials, co-products, recipe steps, shop floor,
lots, actual cost, operations, history). On the shop floor card, after a report nothing near the button said what
was made; Report with an empty quantity only showed a toast; Issue with everything issued answered "Nothing to
issue"; and with the location on "Automatic", in a warehouse with locations but no default location for the
product and no receiving location, the report failed without saying where the production would go. A material
that is not stocked never goes out, so it stayed "left to issue" for ever.

## Decision
- **Tabs** (`formTabs`): Order / Shop floor / Lots & cost / History. A released or in-progress order opens on
  Shop floor (`R.defaultTab(model)`, applied when the record loads; the opener's `setFormTab` still wins).
  `ctx.reload` of a panel keeps the tab. A header action that changes the status opens the new status's own tab
  when it differs from the old one (Release -> Shop floor, Complete -> Order); otherwise the tab stays.
- `ctx.reload(record)` returns false and draws nothing when the user has moved to another screen (decision 0016);
  a panel shows its success toast only on true. `ctx.live()` and a `ctx.error` that is silent off screen too.
- **Shop floor guide**: progress bar ① Materials ② Recipe steps (only when the recipe has steps) ③ Production
  ④ Complete, one card per step.
  - ① "Issue what is left" always goes through a **confirmation dialog** that lists the lots, locations and
    quantities (`issue/check`) before `issue`. It sends **no `lines`** (only `dDate`): the server computes what is
    left on the locked order, so a repeated request gets `nothing_to_issue` instead of issuing twice. While the
    issue is posted the dialog cannot be confirmed again nor closed (Confirm, date, Cancel, ✕, Esc, backdrop).
    "Adjust quantities" opens the per-line table and sends the typed lines; it also confirms.
    All issued: one line "All materials issued", never the server's "Nothing to issue".
  - ③ Only the quantity is in view, with "Made so far X of Y"; lot, expiry, location and date are a sentence
    of the values that will be used, "Change" opens the fields. Field errors are marked in the panel.
  - ④ "Complete the order" runs the header action `complete` through `ctx.action(id)` (same confirm, permission
    and toast).
- **API** (order view, every endpoint returning the order):
  - `reportLocation: {cLocation, cSource: "default"|"receiving"|"", lRequired}` only when the order is released
    or in progress: the location an Automatic report of the main product would use. `lRequired` when there is
    none and the warehouse uses locations; the screen then has no Automatic option and asks for the location.
    It shows the first choice only: at report time the fallback to the receiving location on a location holding
    another lot is unchanged.
  - `materials[].lStocked` (the product's, false when unknown): `false` = never goes out, nothing to issue.
    Absent (older server) = stocked.
- The shop floor service is reached from `ProductionOrderService` through `orders.floor`, set in
  `routes_orders.py` like `orders.records`.

## Rejected alternatives
- Issue in one click without confirmation: too easy to issue the whole quantity by mistake (the user chose the
  confirmation).
- Keeping the per-line table always open: the screen stayed heavy for the usual case (issue what is left).
- Resolving the automatic location on the screen: the rule lives in the server (`_location_source`); repeating it
  in JavaScript would drift.
- Passing `field` to `ctx.error` for the panel's fields: it would mark the order's own `dQty` and jump to the
  Order tab.

## Consequences
- A new part of the production order screen declares its `tab`.
- A change to how the report picks its location changes `_location_source` only; the view and the report follow.
- Any form can open on a tab that depends on the record with `R.defaultTab`; panels run header actions with
  `ctx.action(id)` instead of repeating them.
