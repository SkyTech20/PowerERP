# 0017 - A posted invoice reprints what it printed: the snapshot of its master data

- **Status:** Accepted
- **Date:** 2026-11-29
- **Decided by:** user (fix all review findings), powererp-developer (sales)

## Context
`GET /api/sales-invoices/<no>/print` built the page from today's customer (name, billing and ship-to addresses,
exemption number), today's company profile (name, address, NEQ, GST / QST numbers, invoice note) and today's tax codes
(labels, registration numbers). Reprinting an invoice after a customer moved or a registration number changed gave a
document different from the one sent.

## Decision
- `post()` keeps on the invoice (and on the credit note) a snapshot of what it prints, in the JSONB column
  `sales_invoices.snapshot` (migration 0036; API field `snapshot`, read only, left out of the list):
  `{"company": <company profile view without the logo>, "customer": {cName, cLegalName, cAddress1, cAddress2, cCity,
  cProvince, cZipCode, cCountry, cTaxExemptNo}, "shipTo": {cName + address fields} | null,
  "taxCodes": {CODE: {cCode, cDescFR, cDescEN, cRegistrationNo}}}` (the tax codes of its taxes).
- `SalesInvoiceService.print_sources(inv)` gives what to print: the snapshot of a posted invoice; today's data for a
  draft and for an invoice posted before the snapshot existed (no data is rewritten).
- The logo stays today's (it is not a legal mention; the snapshot would copy an image per invoice).
- Prices print with the precision they were calculated with (`unit_cost`: 2 to 4 decimals), amounts with 2.

## Rejected alternatives
- Versioning the customers and the company profile: a much larger change for one printout.
- Storing the rendered HTML: the language could no longer be chosen at print (`?lang=`), nor the layout improved.

## Consequences
- A new field printed from the master data must be added to the snapshot (`CUSTOMER_PRINTED`, `ADDRESS_PRINTED`,
  `TAX_CODE_PRINTED` in `powererp/modules/sales/invoices.py`, and the company view) and read in `printing.context`.
- Backups and the demo reset carry the snapshot like any other column (it is empty in the demo data).
