# 0010 - Co-products and by-products of a production order

- **Status:** Partly superseded by 0049 (the cost of a report and the variance)
- **Date:** 2026-11-29
- **Decided by:** user (implement co-products fully), powererp-developer (production review)

## Context
A recipe listed its co-products and by-products (`recipes_outputs`: product, kind, qty per base quantity, unit,
`dCostPct`), but an order ignored them: nothing went into the stock, the traceability did not know the lots, and the
variance compared the whole actual cost with the main product's share of the estimate (a false overrun).

## Decision
- An order copies the recipe outputs for its quantity into a child list `coproducts` (table
  `production_orders_coproducts`: product, kind, descriptions, `dQtyPlanned` in the co-product's **stock unit**,
  `cUOM`, `dCostPct`, `dQtyDone`). Recalculated with the order while it is a draft.
- A report posts one IN movement (document PROD) per output: the main product and each stocked co-product /
  by-product, quantity = planned x reported / order quantity (stock precision, 4 decimals). One lot per report for
  all of them: typed, else the order's lot, else `MO<order>` (used by every lot-controlled output of the report);
  expiry = the product's shelf life from the posting day (else the typed expiry, within decision 0012's bounds);
  location = its default location in the warehouse, else the receiving location. A recipe lists a co-product once,
  never the product itself.
- Every lot made is kept in `production_orders_outputs` with its `cProduct` and `cKind` (`main`, `coproduct`,
  `byproduct`); migration 0037 fills the rows already there with the order's product and `main`.
- Cost of a report = the actual cost of the order so far (materials issued net of returns, the backflush of this
  report included, + estimated operations for the quantity made) x min(1, made / order quantity), less what earlier
  reports already took (`dReportedCost` on the order: the whole cost of each report, before its split); nothing
  consumed yet -> the estimate for the quantity. It is split on the **cumulative** cost, in cents (0004, like the
  credit-note remainder of 0013): with `before` / `after` = dReportedCost before / after the report, a co-product
  gets round(after x share) - round(before x share), and the main product the rest of the report. So after every
  report the stock values of the outputs plus the expensed shares add up to dReportedCost exactly (no cents lost or
  gained over partial reports). The IN movement gets a unit cost precise enough (10 decimals) that qty x cost rounds
  to that value; the order keeps the 4-decimal unit cost.
- A co-product **not followed in the stock** goes nowhere: its share of each report is an expense of the order. It
  stays in the actual cost (`actuals()`), is counted in `dReportedCost` (so a later report never gives it to the main
  product), and the main product's actual unit cost is still actual cost x main share / quantity made.
- `actuals()`: variance = actual cost - estimated cost of the **whole** order x made / quantity (no false overrun);
  actual unit cost = actual cost x main share / quantity made.
- Traceability follows the lots of co-products like any lot made (origin, uses, recall; the source says
  `cOutputKind`); a "hold the lot" deviation also holds the co-products of the same lot.

## Rejected alternatives
- Co-products as separate orders: their cost and genealogy would not come from the same consumption.
- Valuing at the estimate (as the main product was): the stock would never carry the real consumption.
- Absorbing all consumption at the first report: a first partial report would carry the whole material cost.

## Consequences
Code that reads `outputs` must use `out["cProduct"] or order["cProduct"]` (helper `trace.output_key`). An order whose
materials are issued in full but completed short of its quantity keeps the unabsorbed part as variance at closing.
