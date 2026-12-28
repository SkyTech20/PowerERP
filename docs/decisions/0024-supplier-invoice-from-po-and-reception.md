# 0024 - Supplier invoice from its PO and receptions: 3-way match, taxes proposed, billing by quantity

- **Status:** Accepted. Partly superseded by 0047 (billing without reception numbers, invoice of a reception without its PO, products at several prices, currency)
- **Date:** 2026-11-30
- **Decided by:** user, orchestrator (powererp-developer: purchasing)
- **Refines:** 0008 (a reception is billed by quantity, not by being named; lock order unchanged) and extends 0023
  (which left the supplier invoices out of scope) to the invoice form, with editable taxes
- **Refined by:** 0025 (posting adjusts the stock cost and records the purchase price variance; a Posted / Paid
  invoice opens read only, rule 6's "stays editable" is replaced by the action Mark as paid; a fill declined puts the
  field back; deleting a reception refreshes its PO's billing), 0027 (the PO named must exist and be of the
  invoice's supplier, on the screens and for SkyAI)

## Context
On the supplier invoice form (`invoices`), the PO (`cNoCommAch`) filled nothing: the lines, the reception number
(`iNoReception`, free text, never checked), the freight and the TPS / TVQ were typed by hand. Nothing compared the
invoice with its PO and receptions. A reception was billed as soon as one invoice line named it, whatever the
quantity.

The user reported that a reception's *Not invoiced yet* (`lUnbilled`) was never unchecked, and could no longer be
changed once the reception was put in the stock. Reproduced on the API: the invoice did bill the reception, but
**any save of the reception form sent `lUnbilled` and `ReceptionService.save` wrote it**. Check and Put in stock save
the form first (`recSaveThen`: PUT, then check / post); a form opened before the invoice was saved still held
`lUnbilled: true` and made the billed reception unbilled again, and the post then locked it. (An invoice saved
without a PO and without reception numbers bills nothing either: nothing links it.)

## Decision
1. **Fill from the PO / a reception.** `GET /api/invoices/billable?po=...&reception=...&inv=...` (permission: view
   of `ap.invoices`) answers the PO's supplier (`cNoFourn` / `cNomFourn`), the currency of its receptions
   (`cDevise`, else the company's) and one line per reception line with a product received and not invoiced yet:
   product, description, quantity left, unit cost (the reception's `PrixUnitaire`, else the PO's `dUnitCost`),
   `cGL` / `cCC1` / `cCC2` of the reception line, `iNoReception`. `reception=` brings only that reception (and gives
   its PO). `inv=` is the invoice being edited: its own lines do not count as invoiced. Reception lines without a
   product are not brought (they cannot be matched). The form uses a generic fill: a field's `onPick` may be a
   function `(code, model) -> { values, lines, empty }` (`form.js` `fillFrom`); lines already typed (`R.lines.typed`)
   are replaced only after a confirmation (`common.replaceLines`). The field `cFromReception` (not saved) picks one
   reception.
2. **Receptions checked on `/api/invoices`** (`InvoiceService.check_receptions`, field `lines`, detail
   `line N: <reception>`): unknown (400 `unknown_reception`), of another supplier (400 `reception_supplier`), of
   another PO than the invoice's when it has one (400 `reception_po`), or whose product on the line is already
   invoiced in full by the other invoices (or a PO-wide invoice bills it) (409 `reception_invoiced`). **Not** on
   `apInvoiceWithPO.p` / `apInvoiceNoPO.p` (`from_powerware` / `add`): their contract is unchanged. `iNoReception`
   is a lookup `billable_receptions` (args `supplier`, `po`, `inv`).
3. **3-way match** (`purchasing/matching.py`, pure functions), for an invoice with a PO, each line with a product:
   the quantity against what is received and not invoiced yet by the other invoices (on its reception, or on every
   reception of the PO when the line has no reception number; the lines of the invoice take it in order); the unit
   price against the PO line of that product (`price` when the difference is over the tolerance, `not_on_po`), and
   against the reception's price (`rec_price`, information only). Returned on `GET` / save (`lines[].match`,
   `matchSummary`) and by `POST /api/invoices/calc`; the form shows a read-only *Match* column (a line column's
   `fmt` in `form.js`) and a summary under the title (`sub2`). An invoice without a PO is not matched.
4. **Blocking rule:** a Draft / Approved invoice saves with its warnings; it cannot become Posted (nor be created
   Posted / Paid on `/api/invoices`) while a line has a `qty` or `price` issue: 409 `match_failed`, field `lines`,
   detail per line (`line 1: qty 4 > 3; line 2: price / PO 10 (20.00 %)`). This also applies when a SkyAI draft is
   posted from the ERP. SkyAI creating a Posted invoice is not refused.
5. **Price tolerance:** company setting `dMatchTolerancePct` (company profile, column `match_tolerance_pct`,
   migration 0040; System settings screen), percent from 0 to 100, 2 by default (an empty value is 2).
6. **Taxes proposed, editable.** `POST /api/invoices/calc` calculates TPS / TVQ with `purchase_taxes` (decision
   0023: lines by product purchase tax group; freight and lines without product / group by the supplier's numbers;
   a supplier without a number charges none) from the supplier, lines, freight and `dDateFacture`, and returns them
   in `dTotalTPSCalc` / `dTotalTVPCalc`. **Typed-by-hand rule** (`matching.follow_tax`): `dTotalTPS` / `dTotalTVP`
   follow the calculation while they still hold the last calculated value the form sent back (`...Calc`), or are
   empty; before any calculation, **only a new invoice** also follows from zero. Any other amount is the user's and
   is kept. Clearing the field (or typing the calculated amount) makes it follow again. **A saved invoice keeps its
   amounts**: `GET /api/invoices/<id>` returns them as saved, with `dTotalTPSCalc` / `dTotalTVPCalc` = the amounts
   calculated when it is read (and `taxDiff` when they differ), so on the form they follow the calculation only
   while they equal it; a 0 typed from the paper invoice, or sent by SkyAI, is never replaced on reopen. A Posted /
   Paid invoice is not calculated when it opens (`recalcOnOpen` is a function of the record): the form shows what
   was saved (taxes, total, a SkyAI total kept by `_keepTotal`). It stays editable so that Posted -> Paid is still
   done from the form. A kept amount that differs from the calculated one by more
   than 0.02 is listed in `taxDiff` and shown under the totals (a warning, never a refusal). The save stores the
   amounts sent (no recalculation on save); the web services keep the taxes they send.
7. Invoices without a PO stay as before (manual lines with GL, no match), like `apInvoiceNoPO.p`.
8. **Billing by quantity** (`BillingService.refresh`, replaces `mark_billed` / `unbill`): after an invoice is created,
   saved or deleted, the receptions it billed or bills are set again from all the invoices: a reception is billed
   when, for each product it received, the quantity of the invoice lines naming it (all statuses, deleted invoices
   gone) reaches the quantity received; an invoice of its PO without any reception number bills it whole (as before).
   A PO is billed when it has receptions and none is unbilled; unbilled again when one is. Lock order unchanged
   (decision 0008: invoice, POs, receptions); what the other invoices bill is read after the locks. There are no
   supplier credit notes today; when they exist, their lines must reduce the invoiced quantities here.
   **A reception save keeps `lUnbilled` as it is** (`ReceptionService.update`); the reception form shows it read only.
   A new reception always starts unbilled (`create` forces it). **A reception edited** (its quantities corrected
   before it is put in the stock) is billed again at the end of `update` (`refresh_billing`, i.e.
   `BillingService.refresh([no], [its POs])`, set by the module; the POs and the reception are already locked in
   the order of decision 0008): corrected above what is invoiced it waits for an invoice again, corrected down to
   it it is billed. getUnbilledReceiving.p / getUnbilledPO.p keep their field names.
9. **The PO's "Not invoiced yet" is automatic too** (user decision, 2026-11-30): the PO form shows `lUnbilled` read
   only; `PurchaseOrderService.update` keeps the stored flag (a form opened before the invoice no longer re-opens a
   billed PO for getUnbilledPO.p); `create` starts unbilled; only billing (`BillingService.refresh`) changes it. The
   POs of SkyAI requisitions (`apCreatePO.p`) and of the replenishment still start unbilled.
10. The receptions lookup `billable_receptions` is filtered by supplier / PO in the query
    (`repository.reception_details`) and answers nothing while neither a supplier nor a PO is given.
11. A fill (`onPick` function) asks before anything is applied: when the user keeps the lines typed, neither the
    header values nor the lines of the record picked are applied.

## Rejected alternatives
- Only warn (never block posting): rejected by the user; a mismatch must be fixed or the tolerance changed.
- Zero tolerance on the price: rejected; rounding and small supplier differences would block too many invoices.
- Read-only taxes (always the server's, as on POs and receptions): rejected; the supplier's paper invoice is the
  legal document and may differ.
- PO mandatory on every invoice: rejected; invoices without a PO (services, rent) stay manual.
- Recomputing the billing flags of every reception at each save: still rejected (decision 0008); only the receptions
  the invoice billed or bills are recomputed.

## Consequences
- New code that changes what an invoice bills calls `BillingService.lock_for` then `refresh`; nothing else writes
  the reception's or the PO's billing flag from a screen (rule 9: both forms show it read only).
- An API test that sets `lUnbilled` on a reception or PO PUT (or POST) now gets the value the invoices decided.
- A partly invoiced reception stays in getUnbilledReceiving.p, **with its full amounts** (`MontantRecu` is the
  reception's total, not what is left to invoice; the field names are unchanged). SkyAI sees it as waiting, and
  `GET /api/invoices/billable` gives what is left.
- A reception known only by its unbilled record (SkyAI data without a detail) has no line, so its open quantity is 0:
  an invoice line on it shows a `qty` issue and cannot be posted from the ERP (SkyAI can still send it posted).
- On an invoice that names receptions on some lines, a line without a reception number is matched against what is
  left on all the receptions of the PO, but it does not count as invoicing any of them (billing reads only the
  lines that name a reception; only an invoice with no reception number at all bills the PO whole).
- `tests/test_receptions.py` and `tests/test_purchase_orders.py` were adapted to the flags no longer being set by
  the forms.
- Tests that billed a reception with a token line (another product, a smaller quantity, another supplier) now
  invoice what it received (tests/test_invoices.py, tests/test_purchasing_integrity.py were adapted).
- `form.js`: `onPick` as a function (fill from another record), a line column's `fmt` (a calculated, read-only
  cell), `totals.warnings` as a function, exported `hasTyped`.
