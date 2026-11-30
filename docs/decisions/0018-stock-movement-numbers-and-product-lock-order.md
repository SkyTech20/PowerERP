# 0018 - Stock movement numbers from a sequence; one lock order for the products; rules of a manual movement

- **Status:** Accepted
- **Date:** 2026-11-29
- **Decided by:** user (fix all review findings), orchestrator

## Context
The stock movements were numbered from the row `STOCK_MOVE` of `doc_sequences`, read and updated in the request:
a request waiting for the lock of one product held that row, so every other movement of the company waited behind
it. The documents that move stock (receptions, counts, sales invoices and credit notes, the shop floor of the
production orders) locked their products one by one, in the order of their lines: two documents with the same
products in another order could deadlock. A manual movement on the Stock movements screen could take any document
type, reserve stock by hand and be dated before a posted count, changing a balance that was counted.

## Decision
- **Movement numbers** come from the PostgreSQL sequence `stock_movement_no_seq` (migration 0035, which continues
  after the highest number given; `powererp.stock.next_movement_no()`). `nextval()` takes no row lock. A number is
  never given twice; a transaction that rolls back leaves a gap (gaps are normal, never renumbered).
  `set_next_movement_no()` (after a reset or a load of movements) uses `setval`, which is **not transactional**:
  it stays even if the request rolls back.
- **Lock order** of every flow that moves stock: the document row first (`get_for_update` / `lock_row`, decision
  0003; a credit note then locks the invoice it credits), then `stock.lock_products(codes)` with every product the
  flow moves in **one call** (sorted, upper case, once each: `StockService.lock_products` ->
  `powererp.stock.lock_products`), then the stock is read, checked and posted. Used by receptions
  (`purchasing/receiving.py`), counts (`inventory/counts.py`), sales invoices and credit notes
  (`sales/invoices.py` `post()`) and the production floor (`production/floor.py`: materials, the product made, its
  co-products and by-products).
- **Manual movements** (`StockService.add_manual`, `POST /api/stock-movements`): the document type is always `MAN`
  (the documents post their own movements: REC, SO, CNT, PROD); a manual reservation (`RSV`) needs
  `inv.movements:reserve` (`current_can`; it is not an action of the screen, so no role is given it: an
  administrator or the API key only; 403 `forbidden` otherwise; the sales and the production reserve through their
  documents); a movement is never dated before the last posted count of its warehouse (or of the warehouse it
  transfers to): 400 `before_count`, detail = the date of the count.

## Rejected alternatives
- Keep `doc_sequences` with `SELECT ... FOR UPDATE`: the hot row serializes every movement of the company.
- `max(no) + 1` at insert: two requests get the same number (unique violation, 409 to the user).
- Locking each product when its line is posted: the order depends on the document's lines (deadlocks).
- One lock for the whole stock: every document of the company would wait for every other.

## Consequences
A new flow that moves stock locks its document, then calls `stock.lock_products(...)` once with all its products,
before reading balances; never `lock_product` line by line. Code and tests never assume movement numbers without
gaps. A test or a reset that sets the next number knows `setval` survives a rollback. A role that must reserve
by hand needs a new decision (a `reserve` action on the screen `inv.movements`).
