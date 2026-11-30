# 0012 - Posting dates of the shop floor

- **Status:** Accepted
- **Date:** 2026-11-29
- **Decided by:** orchestrator (production review H2), powererp-developer

## Context
The operator's `dDate` on issue / return / report was used for everything: a future date let an expired lot be
picked (expiry compared with that date) and gave the lot made a longer shelf life.

## Decision
- `dDate` defaults to today; a date after today is refused (400 `future_date`); a date before the day the order was
  released is refused (400 `before_release`). Back-dating between the release and today needs no permission (kept
  simple: an operator records yesterday's shift).
- The expiry of the lots taken (FEFO, expired lots never used) is always checked on the **real today**, whatever the
  posting date.
- The shelf life of a lot made is counted from the posting date. Since that date is never after today, the expiry is
  never later than "today + shelf life" (a back-dated report gives an earlier, safer expiry: the product was made then).
- A typed expiry of a lot made is refused before the posting day (`expiry_before_day`) or after the posting day +
  the product's shelf life (`expiry_after_shelf_life`, when it has one).
- "Today" is the business day of decision 0019 (`ERP_TIMEZONE`), not the server's UTC date; `dReleased` is local
  wall time, compared on its date. A typed date is normalized (YYYY-MM-DD) before it is compared.
- The movements keep the posting date.

## Rejected alternatives
- Counting the shelf life from today for a back-dated report: it would overstate the life of food made the day before.
- A permission for back-dating: no need found while the window is limited to the order's release.

## Consequences
Tests must not post on the shop floor with fixed future dates; use today (no `dDate`). The screen limits the date
inputs to [release day, today].
