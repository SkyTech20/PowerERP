# 0023 - Purchase taxes by the product's purchase tax group, calculated by the server

- **Status:** Accepted
- **Date:** 2026-11-30
- **Decided by:** user, orchestrator (powererp-developer: purchasing)

## Context
The purchase orders and the receptions calculated their TPS / TVQ in the browser (`supplierTaxes` in `core.js`):
5 % / 9.975 % of subtotal + freight when the supplier has a TPS / TVQ number. The product's purchase tax group
(`cPurchaseTaxGroup`) was ignored, so a zero-rated product (group ZERO, e.g. FRAISE-IQF) was charged 84.00 TPS +
167.58 TVQ on 1,680.00. The server stored whatever the screen sent. The automatic replenishment already used the
product's group (`po_taxes` in `inventory/replenishment.py`), so the two paths disagreed.

## Decision
1. **One rule on the server**, shared by the replenishment, the POs, the receptions and the POs of SkyAI requisitions
   (`apCreatePO.p`): `powererp/modules/purchasing/taxes.py` (`purchase_taxes()`, service `"purchase_taxes"` /
   `PurchaseTaxes`). The lines are grouped by their product's `cPurchaseTaxGroup` (the groups of all the lines are
   read at once); each group is calculated by `TaxCalculator.calc` on the total of its lines (Decimal, half up once
   per tax: decisions 0004 and 0013; lenient, not strict). Taxes of kind `gst` / `hst` are the TPS (`dGST`, `TPS`),
   the others the TVQ (`dPST`, `TVQ`).
2. A line without a product, a product without a purchase tax group, or a group that does not exist: the supplier's
   numbers, 5 % TPS / 9.975 % TVQ (as before).
3. A supplier without a TPS number charges no TPS; without a TVQ number, no TVQ, even when the product's group is
   taxable (the group's result is capped by the supplier's registration). This applies to the replenishment too.
   A compound group (TVQ on the amount + TPS) keeps its TVQ calculated on base + TPS even when the supplier has no
   TPS number and that TPS is not charged (no compound group exists today).
4. The freight is taxed by the supplier's numbers (5 % / 9.975 % when registered), together with the lines of
   rule 2 (one rounding on that total).
5. The server recalculates the taxes when a PO or a reception is saved from the ERP screens (`POST` / `PUT`
   `/api/purchase-orders`, `/api/receptions`: `create` / `update` with `recalc_taxes=True`). What the client sends
   in `dGST` / `dPST` / `TPS` / `TVQ` is ignored there. A PO already used by receptions or supplier invoices is
   recalculated too when it is edited and saved (its products and quantities stay locked, its taxes follow the rule).
6. The PowerERP web services (PowerWARE-compatible, `/cgi-bin/.../SkyAI/*.p`) keep the TPS / TVQ they send: a
   document saved with taxes given (`save()`, or `create` / `update` without `recalc_taxes`) stores them as given. No
   field is renamed. `apCreatePO.p` sends no taxes, so the ERP calculates them with this rule (the user decided it).
7. Records already stored keep their taxes until they are edited and saved from a screen (that save recalculates).
   Opening an existing, editable PO or reception asks `/calc` once, so the form shows what a save would store;
   nothing is written until Save. A locked (posted) or read-only record is not recalculated.
8. The screen shows the server's value: `POST /api/purchase-orders/calc` and `POST /api/receptions/calc` (permission:
   view of the screen) answer the record sent with its taxes and totals, nothing saved, lines in the same order; the
   totals count the same lines a save keeps (a line needs a product code or a description). The forms use the
   generic `R.recalc` of `form.js` (fields / columns with `recalc: true`, `totals.recalc` for the freight,
   `lines.recalcOnRemove`, `recalcOnOpen`); TPS / TVQ are read only (`totals.readonly`). `supplierTaxes` /
   `TAX_RATES` and `R.tax` are gone from the client. The totals are updated in place while a field is typed in (the
   input with the focus is never replaced), so leaving the freight always asks the server. The redraw after any
   `R.recalc` answer (all forms, sales invoices included) gives the focus and selection back to the field the user
   was in (`focusKey` / `focusSelector` in `form.js`), only when the focus was in the form.
9. **Tax date:** a PO is taxed at the date the form edits, `dCreationDate` (else `dOrderDate`, else today), and is
   saved with that date as its order date (`dOrderDate`), so the date stored and the taxes stored agree. A reception:
   `DateReception`.
10. **A tax without a rate at the date** (a code of a taxable group): not charged (lenient, like the sales preview,
    decision 0013); `/calc` lists it in `taxWarnings` ("GROUP: CODE date") and the form shows it under the totals
    (`common.taxWarnings`, EN / FR). The save does not refuse it.
11. A document in a foreign currency is taxed on its amounts in the document's currency, as before.

Supplier invoices (`invoices`: `dTotalTPS` / `dTotalTVP` typed from the paper invoice) are out of scope.

## Rejected alternatives
- Freight taxed by the main tax group of the lines: rejected, the user chose the supplier's numbers.
- Recalculating the taxes that the SkyAI / PowerWARE web services send: rejected, they keep what they send.
- `apCreatePO.p` keeping its own rate constants (5 % / 9.975 % on its subtotal, in float): rejected by the user, it
  uses the shared rule.
- Keeping the calculation in the browser with the product groups: two copies of the rule (server and client) would
  drift apart, and the stored value would still be the client's.
- A missing rate refusing the save (strict): rejected for purchases, like the sales preview it is shown, not blocked.

## Consequences
- Any new purchase document (or a new way to save a PO / a reception from the screens) gets its taxes from
  `container.get("purchase_taxes")`, never from its own rate constants.
- An API test that types taxes on `/api/purchase-orders` or `/api/receptions` now gets the server's values.
- A product's `cPurchaseTaxGroup` is no longer "for information only": it decides its taxes on POs and receptions.
- Decision 0016 mentioned `supplierTaxes()` in `core.js`: removed by this decision.
