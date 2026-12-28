# 0013 - Credit notes never credit more than the invoice; a missing tax rate is an error

- **Status:** Accepted; partly superseded by 0050 (a price adjustment no longer consumes the quantity of its line)
- **Date:** 2026-11-29
- **Decided by:** user (fix all review findings), powererp-developer (sales / taxes)

## Context
The review of the sales invoices found: a credit note could have a negative price or a price above the invoice's
(paying back more than was paid); two credit notes of one invoice posted at the same time both passed the
"quantity left" check; the credit notes of an invoice did not add up to it (each one rounded its own amounts and
taxes, a cent could be lost or gained); a credit note could be dated before its invoice; a tax code of a taxable
group without a rate at the invoice date (or a tax group that no longer exists) was silently charged 0.

## Decision
Credit notes (`powererp/modules/sales/invoices.py`):
- `dPrice` typed `< 0`: `AppError("negative", "lines")`; its net price (price x (1 - discount)) above the invoice
  line's net price: `AppError("above_invoice_price", "lines")`. A lower price (an adjustment) stays allowed.
- A line credits at most the quantity left (`over_credit`, as before) and at most the amount left of the invoice line
  (the amount is capped to it).
- The credit note that completes a line (all its quantity, at the invoice's net price) takes what is left of the line's
  amount; the credit note that completes the base of a tax group takes what is left of each tax of the group (base and
  tax). So the posted credit notes of an invoice add up to it to the cent.
- `dDate` before the invoice's: `AppError("before_invoice", "dDate")`; an empty date is today, never before the invoice.
- Posting a credit note locks the invoice it credits (`SELECT ... FOR UPDATE`, after the credit note itself; decision
  0003), then checks the quantities left on what the posted credit notes hold then.
- What was credited is read once per calculation, with a query on `cOrigInvoice` (not every invoice of the company).

Taxes (`powererp/modules/taxes/service.py`, `TaxCalculator.calc(group, base, on, strict=False)`):
- Decimal, each tax rounded half up to the cent (decision 0004).
- A tax code of a taxable group without a rate at the date, or no longer existing: `strict=True` raises
  `AppError("no_tax_rate", "lines", detail="GROUP: CODE date")`; `strict=False` charges nothing for it and lists it in
  `"warnings"` of the result.
- A sales invoice / credit note is calculated strict when it is saved, checked and posted (an unknown tax group of a
  line is `no_tax_rate` too); only the preview (`POST /api/sales-invoices/calc`, `/<no>/calc`) is lenient and answers
  `"warnings": [...]`. `GET /api/tax-groups/<code>/calc` stays lenient (with `warnings`).

## Rejected alternatives
- Capping a typed credit price silently to the invoice's: the user would not see that the amount changed.
- Recomputing the taxes of every credit note on the remaining balance: changes the credit notes already posted.
- Keeping a missing rate as 0 with only a log line: an invoice would be sent without the tax it owes.

## Consequences
- New error codes for the screens (EN / FR in `static/i18n-sales.js`): `negative`, `above_invoice_price`,
  `before_invoice`, `no_tax_rate`.
- A tax rate must exist for every date an invoice can have: add the rate line before the change of rate, not after.
- Callers of `TaxCalculator.calc` outside sales (replenishment) keep the lenient default; pass `strict=True` where a
  missing rate must stop the document.
