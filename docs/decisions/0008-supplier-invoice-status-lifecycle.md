# 0008 - The statuses of a supplier invoice, and what each one allows

- **Status:** Accepted. Partly superseded by 0047 (what an invoice without reception numbers bills)
- **Date:** 2026-11-29
- **Decided by:** user (fix all review findings), powererp-developer

## Context
`InvoiceService` (`/api/invoices`) saved any text as `cStatut`, let a posted or paid invoice be edited or deleted,
and deleting an invoice (or taking a reception off it) left its receptions and its PO marked as invoiced
(`mark_billed`): they never came back to getUnbilledReceiving.p / getUnbilledPO.p for SkyAI. A PO could also be
deleted, or its quantities changed, while receptions and invoices referred to it.

## Decision
- `cStatut` is one of `Draft`, `Approved`, `Posted`, `Paid` (else 400 `invalid_choice`). Allowed changes:

  | from \ to | Draft | Approved | Posted | Paid |
  |---|---|---|---|---|
  | Draft | yes | yes | yes | no |
  | Approved | yes | yes | yes | no |
  | Posted | no | no | (no change: 409 `posted`) | yes |
  | Paid | no | no | no | (409 `posted`) |

  Another change is 409 `invalid_transition` (detail `from -> to`). A new invoice may start in any status (SkyAI
  sends posted ones, `from_powerware`).
- Draft / Approved: everything may change. Posted: a PUT only saves the payment (`cStatut` Paid), the rest of the
  payload is ignored. Paid is final. Delete: Draft / Approved only (409 `posted` after).
- Update and delete lock the invoice row first and read the status after the lock (decision 0003).
- What an invoice bills (`BillingService.covered`): the receptions of its lines, else (a PO and no reception
  number) every reception of its PO. Deleting an invoice, or saving it without one of its receptions, makes those
  receptions unbilled again (`BillingService.unbill`) unless another invoice still bills them, and their PO with
  them. An unbilled-only record (SkyAI data without a detail) is removed when billed and cannot come back.
- A PO a reception or a supplier invoice refers to (references kind `purchase_order`) is not deleted (409
  `in_use`), and its products, quantities and supplier do not change (409 `po_in_use`); its prices, dates and other
  header fields still may.

- **One invoice per supplier and number:** supplier + invoice number are unique per company, ignoring case
  (`ix_ap_invoices_supplier_number` on `company_id, lower(supplier_code), lower(invoice_number)`, unique since
  migration 0036), so SkyAI retrying apInvoiceNoPO.p / apInvoiceWithPO.p never creates the same invoice twice. The
  index is partial (`WHERE supplier_code IS NOT NULL AND invoice_number IS NOT NULL AND invoice_number <> ''`): an
  invoice without a supplier or without a number, or with an empty number, is never a duplicate. Migration 0036
  never merges or renumbers existing duplicates (they are accounting documents): it stops, changes nothing, and
  lists them (first 20) with what to fix by hand (change the number of the extra copy or delete it), then the
  upgrade is run again.

- **Lock order of purchasing** (no cycle, with decision 0018 after it): the supplier invoice row, then the POs
  (sorted), then the receptions (sorted), then the products. `BillingService.lock_for(invoices)` locks the POs and
  receptions an invoice billed or bills before it is created, saved or deleted (the PO of an invoice too, so a PO
  being deleted and an invoice attaching to it wait for each other); a new reception locks its PO before checking
  it (`_check_po`), a reception edit locks its PO(s) before the reception, a reception post locks the reception and
  then its products. What the other invoices still bill is read after the locks (two invoices of one reception
  deleted together: the second sees the first gone and unbills it). The PO of each reception is read again once the receptions
  are locked: when it changed in between (the reception moved to another PO), that PO would have to be locked after
  a reception, so the request answers 409 `conflict` (nothing written; the user retries).
- The billing flags are written column by column (`rec_set_billed` / `rec_set_unbilled`, `po_set_billed` /
  `po_set_unbilled`), never the whole document: a reception put into the stock, or a PO edited, at the same time
  keeps its change. A billed PO keeps its blanket-order flag, which comes back when it is unbilled.

## Rejected alternatives
- A status machine with more states (approved by, cancelled): not needed by the screens or SkyAI today.
- Recomputing the unbilled flags of every reception from all the invoices after each change: correct but reads
  everything at each save; the difference before / after the change is enough.

## Consequences
New code that changes an invoice goes through `InvoiceService` (never `repository.inv_put` directly) so the
status rules and the billing flags stay right. The invoice form keeps its 4 statuses.
