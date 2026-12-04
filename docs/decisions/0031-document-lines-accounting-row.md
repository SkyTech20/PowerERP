# 0031 - Document lines: accounting in a row under the line, read-only columns as text, totals beside the lines

- **Status:** Accepted
- **Date:** 2026-12-04
- **Decided by:** user, orchestrator

## Context
The lines of the sales invoice had 14 columns: the product, the quantities and prices, then GL, CC1, CC2 and
Project (`ACCOUNT_COLS`). The table was wider than the screen: the product name was cut, the tax showed "ZERC",
the unit took a wide select for "UN", the calculated values looked like grey inputs, and the totals were a
full-width card with the "Lines without a GL account" warning far from the lines. Purchase orders, receptions and
supplier invoices use the same grid and the same `ACCOUNT_COLS`.

## Decision
Generic options of a lines grid (`static/js/screens/form.js`), used by the four document screens:
- **`sub: true`**: the column goes into a row under each line, **closed by default**, opened by the line's ⚙
  button (⚠ when the column marked `flag`, `cGL`, is empty on a line that has a product, `L.product`: the same
  lines as the totals' "Lines without a GL account"; a new empty line shows ⚙) or by "Show accounting" for every
  line. The ⚙ / ⚠ follows a GL picked or cleared at once (redrawn in place, the GL has no recalc); a save error on a
  field of the row gives the ⚙ the warning style while it is shown, even closed. The open
  lines are kept per grid by index while the form is redrawn (recalc), shifted when a line is removed, dropped when
  the lines are replaced (fill from a PO / reception). GL, CC1, CC2 and Project are `sub`: they usually come from
  the product (decision 0026).
- **`codes`**: a save error whose detail starts with the line number (`"N: value"`, `AccountingCheck`) and whose
  code is one of the column's codes marks that field of that line and opens its row. A code no column claims
  marks nothing (e.g. a tax group error of a sales line): the toast says it.
  **The server numbers a line as the screen does** (its position in the request, empty lines included): lines the
  save drops become `{}` placeholders for the accounting check (purchase orders, sales invoices), or their screen
  position is passed through (`SalesInvoiceService._shown`). Supplier invoices and receptions check every line of
  the request, so their numbering already matches.
- **`ro` columns are text**, not read-only inputs; numbers right-aligned.
- **`short: true`**: a closed select shows only the code; the list keeps "CODE — label". Only the text shown
  changes, never the value. A short select draws its own arrow (`appearance: none`, padding 6 px left / 22 px
  right) so a narrow column shows the whole code.
- No name under the product: it repeated the Description column next to it (a `name` option was tried and removed).
- The ⚙ and ✕ columns have small header titles ("Accounting", "Delete"); every line cell is aligned to the top.
- Widths: the width class of a column is on its header too, so a grid with no line has the same columns as one
  with lines. `w-code` (96 px: a unit code and the arrow); `w-prod` / `w-desc` (30 % / 35 %) for the product and
  the description, so a long list of products does not widen its column.
- **`needsFirst: { f, msg }`** (resource): a field the lines need before anything is calculated. A line added, or a
  line field with `recalc` changed, while it is empty shows `msg` in the head of the lines card and marks the field
  (no error, nothing blocked); picking it removes both and its recalc prices the lines. The sales invoice uses it
  for the customer: without one its recalc asks nothing of the server, so a product picked filled nothing.
- **`lines.foot(model)`**: HTML at the bottom of the lines card; the sales invoice totals are there, the purchase
  totals block sits under the lines on the right with its warnings beside it.
- The minimum width of a grid is the sum of its columns' width classes (`gridMinWidth`), not columns × 115 px.
Nothing saved changes: same payloads, same recalc calls, same field names.

## Rejected alternatives
- The accounting row open by default: the fields usually come from the product; the user chose closed.
- A side panel for the selected line (like the recipe steps, `L.detail`): too slow for typing many lines.
- Only fixing the widths of the sales invoice: the same grid on four screens had the same problem.

## Consequences
- A new document with GL / cost centers on its lines reuses `ACCOUNT_COLS` and gets the row for free.
- A new line-level server error that names a field gives its code to that column's `codes`, with a detail
  starting with the line number.
- A calculated column is `ro` (text); a column whose select labels are long and whose code is enough is `short`.
- A document whose lines cannot be calculated without a header field sets `needsFirst` instead of failing quietly.
