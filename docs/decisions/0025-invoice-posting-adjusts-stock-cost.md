# 0025 - Posting a supplier invoice adjusts the stock cost and records the purchase price variance

- **Status:** Accepted. Partly superseded by 0047 (an invoice in the company currency on a reception in another one)
  and 0048 (precision of the average cost; standard cost receipts have a stock value variance)
- **Date:** 2026-11-30
- **Decided by:** user (rules), orchestrator (open risks), powererp-developer (purchasing, inventory)
- **Refines:** 0008 (what Posted does; Posted / Paid read only on the form), 0018 (a new movement type, VAL; lock
  order), 0024 (the invoice from its PO and receptions; billing when a reception is deleted). Supersedes none.

## Context
A reception puts its goods in the stock at the reception's price (`PrixUnitaire`, converted with `dTauxChange`:
decision 0007). The supplier's invoice may bill another price (within the match tolerance of decision 0024, or any
price from SkyAI). Nothing followed the invoice: the average cost, the last cost and the stock value stayed at the
reception's price, and the difference of the goods already sold or used was nowhere for the accounting.

## Decision
1. **When:** an invoice adjusts the stock cost when it enters *Posted* from another status, or is created *Posted* /
   *Paid*: the invoice form (`InvoiceService.create` / `update`) and SkyAI's `apInvoiceWithPO.p` / `apInvoiceNoPO.p`
   (`add`). *Posted* is final: no reversal; *Posted -> Paid* adjusts nothing again (`update` returns before).
   A reception put in the stock **after** its invoice was posted is adjusted then
   (`ReceptionStockService.post` -> `on_stock_posted` -> `CostAdjustmentService.post_reception`).
2. **What** (`purchasing/cost_adjustment.py`, pure functions + `CostAdjustmentService`): each invoice line with a
   product and a reception number (`iNoReception`) of a reception in the stock, product stocked:
   - rate: invoice in the company currency -> 1; in the reception's currency -> the reception's rate
     (`ReceptionStockService.rate`); another currency -> not adjusted (`currency_mismatch`).
     The price billed is the line's amount / its quantity with the precision of a cost (`unit_cost(dMontant / qty)`;
     `compute_invoice` keeps storing `dCoutUnitaire` with 2 decimals, which would make a false difference against a
     reception booked at 4), else `dCoutUnitaire`. `conv = unit_cost(price x rate)` (same rounding as the reception,
     `receiving._entry`). A piece whose billed amount equals the booked amount to the cent
     (`money(conv x qty) == money(booked x qty)`, company currency) has no difference (`conv = booked`): 12.35
     billed for 12.3456 received is not a variance.
   - booked cost of each reception line: its REC movement (the movements of a product, in `iNo` order, are its lines
     with a quantity, in line order, as `post()` wrote them); else the weighted cost of the product's movements.
     Movement numbers are **not** stored on the reception lines (their JSONB `extra` is read by
     getReceivingDetails.p).
   - the invoice quantity is spread over the reception lines of the product in line order, each up to
     *received - what the variance rows already adjusted on it*; the rest is not adjusted (`qty_over_received`).
   - per piece (invoice line x reception line): `diff = conv - booked`, `total = money(diff x qty)`.
     **avg:** `stock_qty = min(max(on_hand - already absorbed by this invoice for the product, 0), qty)`,
     `stock_amount = money(diff x stock_qty)`, `amount = total - stock_amount` (the variance);
     `dAvgCost = unit_cost((on_hand x avg + stock_amount) / on_hand)` when on hand > 0, else unchanged (all variance).
     **std** (only a product at standard cost **with** a `dStdCost`; without one its stock is valued at the average,
     so it is adjusted as avg): `dStdCost` never changes; `amount = total`, `stock_amount = 0`; `dAvgCost` moves by the same formula,
     for information. `dLastCost = conv` in both (posting order wins). Always, no minimum. Decimal half up (0004).
   - The average never goes below 0: the stock absorbs at most its value (`stock_amount >= -(on_hand x avg)`), the
     rest is variance (only for a drop larger than the value on hand). Then `stock_qty` stays the quantity on hand the
     difference was applied to, and `stock_amount` is less than `diff x stock_qty`.
   - It never refuses (the SkyAI contract): a line it cannot adjust is skipped. The ERP invoice view says why
     (`costWarnings`: `no_reception`, `unknown_reception`, `not_in_stock`, `currency_mismatch`, `not_on_reception`
     (the reception received none of the product), `qty_over_received`); `apInvoiceWithPO.p`'s answer does not
     change. On SkyAI's path (`InvoiceService.add`) the adjustment runs in a savepoint: an unexpected error undoes
     only the adjustment and is logged (`logger.exception`), the invoice is kept (no warning is stored for it, so its lines then read `qty_over_received` with
     nothing adjusted, and nothing retries the adjustment later: the log is where the real reason is). The
     screens' path (`create` / `update`) stays strict: an error fails the request.
   - An invoice line with a PO and no reception number is not adjusted (documented, `no_reception`).
   - **Before 0041:** invoices posted before this change left no variance rows, so the quantity they billed is not
     known to the spread: a later invoice of the same reception line may be spread over quantities they already
     billed. Not corrected (no data to rebuild it reliably).
3. **Movement type VAL** (`schemas.MOVE_TYPES`, CHECK `ck_stock_movements_type`, migration 0041): a change of value
   without a quantity. `StockService.revalue` (the caller holds the product lock) writes the costs
   (`update_costs`) and one VAL movement: `dQty 0`, `dUnitCost = conv`, `dValue` = what the stock absorbed (0 for
   std), `dAvgCostAfter`, `cDocType INV`, `cDocNo` = the ERP invoice number, `cReason` = supplier, `cComment`
   `"<cNoFacture> · REC <no>-<line>"`, the reception's warehouse, no location / lot / serial, `dDate` = the posting
   day (0019); numbered by the sequence (0018). No VAL movement when nothing changed (diff 0; nothing on hand for avg;
   a std product whose average did not move). `ledger.effects()` gives nothing for VAL: balances, rebuild, picking,
   stock card, KPI and traceability ignore it; the valuation (balance x current cost) follows `dAvgCost`.
   `POST /api/stock-movements` refuses VAL (400 `invalid_choice`, field `cType`); the Stock movements form does not
   offer it (it shows it on a saved one). Known limit: the stock card lists quantities, so a VAL movement is in
   **Stock movements** and the report, not on the stock card.
4. **Table `purchase_price_variances`** (migration 0041): one row per piece, written once and never changed
   (except the user name by the privacy anonymization). `amount + stock_amount = total_diff`. `movement_no` is NULL
   when no VAL movement was written; a row with `amount 0` still counts the quantity adjusted on its reception line.
   `invoice_id` -> `ap_invoices.id` ON DELETE RESTRICT (a posted invoice is never deleted; the demo reset
   `inv_clear` deletes the rows first). Unique `uq_ppv_piece (invoice_id, invoice_line, reception_no,
   reception_line)`: a piece is never adjusted twice.
5. **Report:** `GET /api/invoices/price-variances?from=&to=&supplier=` (invoice date, inclusive, exactly
   `YYYY-MM-DD`; supplier ignoring case; 400 `invalid_date`): every piece with a difference (`total_diff <> 0`),
   with its variance column (`dAmount`) and its stock column (`dStockAmount`), so a difference the stock absorbed in
   full is listed too; by invoice date and number, with `dTotalAmount`,
   `dTotalStockAmount`, `dTotalDiff`; `/export?...&lang=` the same as CSV (UTF-8 with BOM; numbers as they are, a
   text that starts like a formula written as text). Screen **Accounts Payable > Purchase price variance**
   (`static/js/screens/ppv.js`, route `/ap/price-variances`), permission screen `ap.ppv` (view), given by migration
   0041 to every role that has `ap.invoices:view`.
6. **Lock order** (0008 + 0018, no new kind): the invoice row, its POs then receptions (sorted,
   `BillingService.lock_for`), the AP_INVOICE number (create / add), then **one** `stock.lock_products` with the
   products of the lines to adjust; on-hand, products, REC movements and variance rows are read after the locks.
   A reception being put in the stock: the reception, then its products (already locked by its check); only those
   products are adjusted.
7. **Small rules of the same change:**
   - A *Posted* / *Paid* invoice opens **read only** on the form (`lPosted` in the view: the status saved); a
     *Posted* one has the action **Mark as paid** (permission edit; a PUT with `cStatut` Paid, as before).
   - Picking a PO (or a reception) whose lines would replace lines typed, and answering *No*, puts the field back to
     its value before the pick (`form.js` `applyFill`).
   - Deleting a reception refreshes its PO's billing (`ReceptionService.delete`: PO locked, then the reception,
     `BillingService.refresh([], [po])`): a PO whose last unbilled reception is deleted is billed.

## Rejected alternatives
- An ADJ movement with quantity 0: ADJ is a quantity correction for the stock card, the count rules and the KPIs.
- Revaluing the whole difference into the average (no variance): the goods already gone would raise the cost of
  what is left.
- A minimum amount before adjusting: rejected by the user (always adjust).
- Reversing the adjustment when an invoice leaves Posted: Posted is final (0008).
- Storing the REC movement number on the reception lines: their JSONB `extra` is part of getReceivingDetails.p.
- A new SkyAI field or error: the feeds and their answers do not change.

## Consequences
- New code that posts a supplier invoice goes through `InvoiceService` (`on_posted`); a new way to put a reception in
  the stock calls `on_stock_posted` after its IN movements.
- Code reading `stock_movements` must accept `cType` VAL (no quantity, `dValue` only); `effects()` already ignores it.
- A database with VAL movements, or with variance rows that have a difference, cannot be downgraded below 0041 (the
  downgrade stops, changes nothing and lists them).
- `tests/js/forms.test.mjs`: the invoice resource now has `locked` (the assertion `R.locked === undefined` of decision
  0024 was replaced by the read-only rule).
