# 0027 - A supplier invoice names only an existing PO of its supplier

- **Status:** Accepted
- **Date:** 2026-12-01
- **Decided by:** user, orchestrator (powererp-developer: purchasing)
- **Refines:** 0024 (an invoice without a PO stays allowed; the PO named is now checked, on the screens and for
  SkyAI). Lock order of 0008 unchanged.

## Context
`/api/invoices` and SkyAI's `apInvoiceWithPO.p` accepted any `cNoCommAch`: an invoice could name a PO that does not
exist, or the PO of another supplier. Such an invoice billed nothing, was not matched, and stayed in the books with a
reference to nothing. A reception already refuses this (`ReceptionService._check_po`).

## Decision
- When an invoice names a PO (`cNoCommAch` not empty), the PO must exist (400 `unknown_ref`, field `cNoCommAch`) and
  be of the invoice's supplier (400 `supplier_mismatch`, field `cNoFourn`, detail = the PO's supplier), compared
  ignoring case; a PO without a supplier code is accepted (as for receptions). `InvoiceService.check_po`.
- Checked on `create`, on `add` (SkyAI: `apInvoiceWithPO.p` / `apInvoiceNoPO.p` through `from_powerware`) and on
  `update` **only when the PO or the supplier changes**: an older invoice whose PO is gone can still be saved, posted
  or marked Paid while neither changes (like receptions). Posted -> Paid never checks it.
- The check runs after `BillingService.lock_for`, which already locks the invoice's PO (decision 0008: invoice, POs,
  receptions, products); no new lock order.
- SkyAI gets the usual answer: HTTP 200 with a `ttError` (same structure and field names), `cErreur`
  **"Bon de commande inexistant"** (unknown PO) or **"Bon de commande d'un autre fournisseur"** (supplier mismatch)
  (constants `NO_PO` / `PO_SUPPLIER` next to `DUPLICATE` in `integrations/powerware/__init__.py`). Nothing is created
  (the savepoint rolls back). Success answers are unchanged.
- An invoice without a PO stays allowed (decision 0024).
- SkyAI's `cNoCommAch` "0" means no PO, as for `iNoReception` (`from_powerware` normalizes it to ""): such an invoice
  is accepted as an invoice without a PO and is not checked.

## Rejected alternatives
- Checking the PO on every save: rejected; an older invoice whose PO was removed could no longer be saved or paid.
- Answering SkyAI with the raw error code (`unknown_ref`): rejected; its business messages are in French
  ("Facture existante"), and the code says nothing to the SkyAI user.

## Consequences
- Tests or tools that create invoices with an invented PO number must use a real PO of the supplier, or no PO
  (`tests/test_invoices_match.py`'s reception_supplier case now sends no PO).
- The screens translate the errors with the existing keys `err.unknown_ref` / `err.supplier_mismatch`.
- SkyAI invoices naming an unknown PO are refused instead of being kept; SkyAI shows the `cErreur` message.
