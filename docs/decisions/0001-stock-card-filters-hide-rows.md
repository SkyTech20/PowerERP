# 0001 - Stock card filters hide rows, balances always count every movement

- **Status:** Accepted
- **Clarified by:** 0009 (the figures on hand / reserved / available are those at the end of the period)
- **Date:** 2026-11-28
- **Decided by:** user (requirement), orchestrator (API format)

## Context
The stock card (`StockService.statement`, `GET /api/inventory/stock/card`, `static/js/screens/stockcard.js`) had a
period filter (`from` / `to`). A movement-type filter (IN, OUT, TRF, ADJ, CNT, RSV) was added. A filter that
recomputes the balance from the visible rows only would show balances that never existed in the warehouse.

## Decision
Every filter of the stock card only decides which rows are shown. The balance of each row, the opening balance,
the closing balance (`dClosing`) and the figures (on hand / reserved / available) are always computed from all the
movements of the stock line, up to the end of the period. The type filter is the `type` query parameter: one or
more codes separated by commas (trimmed, uppercased), an unknown code is `AppError("invalid_choice", "type")`,
checked before the product lookup (so a bad type is a 400 even for an unknown product); the response echoes the
normalized codes in `cTypes`, each once, in the order sent. The screen offers a single type at a time.

## Rejected alternatives
- Balance recomputed from the filtered rows only: the numbers would not match the stock on hand, and a user could
  not compare a line with the warehouse.
- `dClosing` taken from the last visible row (the previous behaviour): wrong as soon as the filter hides the last
  movement of the period.
- Multi-select on the screen: not needed for now (user choice); the API already accepts a list.

## Consequences
Any new filter on the stock card (user, document type...) follows the same rule: skip the row, keep accumulating
the balance. `dClosing` is the running balance after the last movement of the period, never `rows[-1]`.
