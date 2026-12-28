# 0049 - Cost of a production report, work in progress, reversal of a report

- **Status:** Accepted. Supersedes the cost and variance rules of 0010 (its split between products stays)
- **Date:** 2026-12-27
- **Decided by:** user (phase 1 plan), powererp-developer

## Context
0010 valued a report at (actual cost so far x made / order quantity) less what earlier reports took. That is right only
when every material is issued before the first report. With backflush, or materials issued as the work goes, the goods
were undervalued, materials issued after a report reached no product, and the variance said 0. A return after the
report gave materials back that were already in the goods. A report could not be undone, nor a typing error stopped.

## Decision
**1. The rule.** `actual cost = dReportedCost + dVariance + work in progress`, to the cent, after every step.
- `dReportedCost`: what the outputs carry (the expensed shares of co-products not stocked included).
- `dVariance`: what no output carries. `dWip`: calculated, never stored; 0 once the order is completed.
- `dEstVariance` (new): actual - estimated, what `dVariance` said before.

**2. What the quantity made carries** (`costs.cost_due`), at every issue, report, return, reversal and completion:
- each material: what was issued, up to its need (required x made / order quantity), the first issued first. Issued
  above the requirement (real consumption): spread on the whole order;
- the operations: estimate x made / order quantity. Nothing consumed and no operation: the estimate.
- A report takes cost_due less what was carried or put in the variance before. The split per product is 0010's.

**3. A cost that comes after the report** goes on the goods of the order still in the stock (`StockService.revalue`: a
`VAL` movement, and an output row with no quantity). The share of the goods gone, or of a product at standard cost, is
`dVariance`. At completion the work in progress goes to `dVariance`; reopening brings it back.

Example: 100 units, one material at 10.00 per unit, operations 1.00 per unit (cost 11.00 per unit).

| Steps | In the products | dVariance | WIP | Before (0010) |
|---|---|---|---|---|
| 4 reports of 25, backflush | 275 + 275 + 275 + 275 (11.00 each) | 0 | 0 | 68.75, 206.25, 343.75, 481.25 |
| Material for 50 issued, 50 made | 550 | 0 | 0 | 275, and 275 lost |
| All issued (1000), 25 made | 275 | 0 | 750 | 256.25 |
| The same, then completed | 275 | 750 | 0 | 256.25, and the rest not shown |
| 100 made, then all issued | 100, then + 1000 | 0 | 0 | 100, and 1000 lost |
| 100 made, 40 sold, then all issued | 100, then + 600 | 400 | 0 | 100, and 1000 lost |
| 110 issued (1100), 50 made | 600 | 0 | 550 | 575 |

**4. Reports.** Each has a number (`iReport`, on its outputs and on the issues it backflushed). The order is locked
first. More than what is left: 409 `over_production` (`detail`: what is left) unless `lConfirmOver`; above 125 % of the
order: 422 `over_production_limit`, always. The shop floor routes take an `Idempotency-Key` (0042).

**5. Reversal.** `POST /api/v1/production-orders/<no>/report/reverse {iReport, cComment}`, permission `report`, order
in progress. Opposite movements (`ADJ`, document PROD: a reversal is no consumption): the goods out of the same lot and
location, the backflushed materials back in at the cost they left, at most what is still issued from that lot (a part
may have been given back by hand; an extra issue from another lot stays issued). The order gets back the cost the
quantity reversed no longer has to carry; for a product at standard cost, less its share of the variance (a late cost,
never carried): its stock value is the standard one, whatever the order cost. Nothing is erased: the reversal is an output row with a negative quantity; `costs.live_outputs` is what
the traceability and the figures read. Refused: 409 `report_not_on_hand`, `report_reversed`, `invalid_status`.

**6. Returns** take back at most what the quantity made did not need (409 `material_used`, `detail`: what can be
returned). For more, reverse the report first.

**7. Completing** with a material never issued: 409 `materials_never_issued` unless `lConfirm`.

**8. Lots with several nonconformances.** The lot stays held until the last open one asking for it is closed. The
strictest disposition wins: rejected, then rework (held until the lot is released by hand in Lot status), then released.
A rework counts even when its nonconformance did not ask for the hold: the safe side, a person releases the lot.

**9. Versions.** Recipes and production orders have a `version` (`iVersion`, like 0041): every change adds 1, and a
`PUT` with an older one is refused (409 `stale_version`).

## Rejected alternatives
- Value everything at completion only: the goods are sold before that, with no cost.
- Late costs always in the variance: simple, but a material issued one hour late would leave the stock undervalued.
- Post the unused materials back at completion: the stock would show materials nobody counted.
- Delete the movements of a reversed report: the stock history must stay whole.
- Correct old orders in the migration: amounts are never rewritten silently (query in the phase 1 report).

## Consequences
- Never write `reported_cost`, `variance` or an output outside `floor.py` / `costs.py`; a new step on the shop floor
  calls `settle` and the random sequence test (`tests/unit/test_phase1_production_costs.py`) learns it.
- An order in progress before 0049 is settled at its next step or completion: a `VAL` movement may appear. An order
  closed before is not touched; its old `variance` is shown as `dEstVariance`.
- A report made before 0071 has no number and cannot be reversed.
- The stock values what goes out at its average cost, rounded: a reversal may leave that rounding in `dVariance`
  (0.0001 per unit and 0.01 per output at most) while other reports stand; it is cleared once nothing made is left on the order. When all
  the goods left are taken out and the average moved in between (other receipts, sales), the difference is a real
  variance and stays.
- The accounting of the order uses the `dValue` of the movements, never quantity x cost.
- Real under-consumption cannot be returned once the whole quantity is reported: it is part of the cost of the goods.
