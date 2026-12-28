# 0048 - Stock: value variances, exact average, counts at their date, one expiry date per lot

- **Status:** Accepted. Supersedes in part 0004 (decimals of the average cost), 0009 (a count dated in the past) and
  0025 (decimals of the average cost; variances of the products at standard cost)
- **Date:** 2026-12-27
- **Decided by:** user (phase 1 plan), powererp-developer (agent B, Stock)

## Context
The audits of the stock found that a count dated in the past erased the movements made since (C4), that the stock unit
of a product in stock could change (C5), that the difference between the standard cost and the price paid disappeared
(C6, and M6 for a receipt into a negative stock), that a negative cost was accepted (C7), that an average cost with 4
decimals lost money on cheap goods, that a transfer lost the expiry date of a lot (M5) and that a second entry changed
the expiry date of a whole lot (production M2).

## Decision

### Value of the stock
- The **average cost is stored with 10 decimals and shown with 4** (`exact_cost` / `unit_cost`). `dLastCost`,
  `dUnitCost` and `dAvgCostAfter` of a movement and the PowerWARE / SkyAI feeds stay at 4.
- A **movement is worth the change it makes in the value of the stock** (`value after - value before`), so the cents of
  the roundings follow the goods and the last unit out takes what is left. It can differ by a cent from quantity x cost.
- A **foreign reception is worth quantity x price x rate**: the cost converted goes to the stock with all its decimals
  and is only shown with 4. A supplier invoice is compared with the **value** its reception booked, not with the cost
  shown (this replaces `conv = unit_cost(price x rate)` of 0025): at the price of the reception, no difference; at
  another, the amount billed converted less the share of that value. A reception booked at a rounded cost before this
  gets back, with its invoice, what the rounding took (at most 0.00005 a unit).
- A receipt whose cost is not the one that values the stock keeps `dValue` = quantity x cost paid, and the difference is
  a row of **`stock_value_variances`**: `standard_price`, `negative_stock`, `standard_change`, `method_change` (the last
  two have no movement). `amount` = change of the stock value - value of the movement. For each product, from this
  version on: **change of the stock value = sum of the movement values + sum of the variances**.
- A production report reversed (`ADJ`, document `PROD`, with its unit cost) of a product at standard cost goes out at the
  cost it came in: its `standard_price` variance is taken back.
- Only the stock service writes them, in the transaction of the movement. No double count with
  `purchase_price_variances` (0025): that one is invoice against reception, this one reception against stock.
- Shown on Purchase price variance: `GET /api/v1/inventory/value-variances` (and `/export`), with `dVariance` =
  `-amount`, the sign of 0025 (above 0: more was paid than what the stock shows).
- `StockService.revalue(..., doc_type="INV")` is the only way to change the value without a quantity (`PROD`: a cost of
  a production order known late). The `dValue` of the movement it returns is what the stock absorbed (None: nothing, at
  standard cost or with nothing on hand); the caller books the rest as its own variance.
- A **negative cost** is refused by the stock service (`check` and `post`) for every caller: 422 `negative`.

### Counts
- A count says what was there **at the end of its date**, the movements dated that day included. The counted quantity
  is compared with the book quantity of that moment (balances of today less the movements dated after) and the
  difference is posted at that date. On hand today = quantity of today + difference.
- The book quantity at posting must be the one of the sheet (`dQtyExpected`). When a movement of that day or before was
  entered since, nobody but the user knows whether the goods were counted before or after it: 409 `count_changed`, the
  lines in `detail`, nothing posted. The user refreshes the sheet and corrects the counted quantities, or confirms that
  they were counted after those movements (`lConfirm: true` on the post). The same for the API clients.
- The movements dated after the count are added up by the database, by day and stock line, for the counted products only.
- Refused: a date in the future (`future_date`); a later posted count of the **same stock line** (`before_count`; the
  counts of other lines do not matter, for cycle counts); a result that is negative at the end of any day since, where
  negative stock is not allowed (`insufficient_stock`).
- The difference is valued at the cost of today: the past average is not recalculated.

### Expiry date of a lot
- A lot has **one expiry date** in the whole company. While it is in stock, an entry with another date gives the whole
  lot the **earliest** of the two and the movement answers a warning (`warnings`: `lot_expiry_kept`,
  `lot_expiry_earlier`). No date given = the lot's. A transfer always keeps the lot's. A lot with nothing left takes
  the date of its next entry.
- Not refused, because the receptions and the shop floor calculate the date and would be blocked in the middle of
  their work; the earliest is the safe side for food and medicine.

### Product
- The **stock unit** cannot change once the product had a movement: 409 `unit_in_use`. Lot or serial control is not
  turned on over stock kept without one: 409 `stock_without_lot`, `stock_without_serial`.
- `products` and `warehouses` have a version (`iVersion`, as in 0045): an edit from an older read is refused (409
  `stale_version`), without a version it is accepted as before. A stock movement does not change it.
- Lock order: the product lock of 0018, then the row of the product.

## Rejected alternatives
- Average with 4 decimals plus a rounding variance: a variance on almost every movement, nobody would read them.
- Store the value of the stock instead of the average: exact, but every reader of `dAvgCost` changes.
- Refuse a count dated before any movement: a count is typed the next day, when the stock has already moved.
- Recalculate every cost after a movement of the past: it changes the cost of posted documents.
- Refuse a second entry with another expiry date: see above. Ask the user to choose: the documents have no user there.
- Convert the quantities when the unit changes: the posted documents would still show the old unit.

## Consequences
- Never write `avg_cost`, `std_cost` or a movement value outside the stock service; round `dAvgCost` with `unit_cost`
  before showing or storing it in a document.
- The variances start with migration 0070; nothing is calculated for the past movements, and no stored amount, cost or
  date is changed. A lot already kept with two dates takes the earliest at its next entry.
- Stock without a lot number keeps the date of the last entry: only a lot can tell two dates apart. A transfer of it
  carries the date it had, never the one given.
- Manual movements dated in the future, and the documents (receptions, sales, production) dated before a posted count,
  are still accepted.
