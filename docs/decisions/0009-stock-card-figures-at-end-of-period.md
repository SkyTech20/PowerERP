# 0009 - The figures of the stock card are those at the end of its period

- **Status:** Accepted (clarifies 0001, which stays Accepted). Partly superseded by 0048 (a past count posts the difference with the stock at its date)
- **Date:** 2026-11-29
- **Decided by:** user (fix all review findings), powererp-developer

## Context
Decision 0001 says the figures of the stock card (on hand / reserved / available) are computed from all the
movements of the stock line "up to the end of the period". `StockService.statement` took them from today's
balances instead: a card for October showed the stock of today, not the one at the end of October.

## Decision
`dQtyOnHand`, `dQtyReserved`, `dQtyAvailable` and `dExpiry` of `GET /api/inventory/stock/card` are the running
figures after the last movement dated on or before `to` (every movement of the line, whatever the type filter).
Without `to` they count every movement (today's stock). `dOpening` and `dClosing` keep their meaning (0001); with a
`from` after `to` (an empty period) they keep the previous behaviour. The movements of the card are read for the
product (and its lot / serial) only, not the whole ledger.

## Rejected alternatives
- Today's balances (the previous behaviour): they do not match the period shown.
- Hiding the figures when a period is given: the figures at the end of a month are what a user compares with a count.

## Consequences
The screen (`static/js/screens/stockcard.js`) shows the same fields; with a `to` date they are the figures of that day.
