# 0047 - Purchasing integrity: billing by quantity, on order, currencies, prices and versions

- **Status:** Accepted
- **Date:** 2026-12-27
- **Decided by:** user (phase 1 plan), powererp-developer (purchasing)
- **Supersedes in part:** 0008 (an invoice with a PO and no reception number billed every reception of the PO), 0024 (the
  same, the match of an invoice without a PO, the price of a product ordered at several prices), 0025 (an invoice in the
  company currency was compared with a reception in another one at a rate of 1). The lock order and the statuses of 0008,
  and the exchange rate of 0007, do not change.

## Context
The audit found purchases that lose money or stock without a message: a freight invoice closed a whole PO, the quantity on
order followed the invoices instead of the goods, a price in USD became a cost in CAD, a sub-cent price was cut to 2
decimals, and an old form overwrote a newer document.

## Decision
1. **An invoice bills the quantities of its lines, nothing else.** A line naming a reception bills that reception. A line of
   an invoice with a PO and no reception number bills the receptions of that PO, on what the named lines leave, the lines
   received at its price first, then the oldest. Freight and lines without a product bill no goods. The rest stays
   invoiceable, on one or several invoices (`matching.settle`, the only place that shares the quantities out).
2. **The billing flags** (`lUnbilled`, SkyAI's getUnbilledPO / getUnbilledReceiving) follow: a reception is billed when all
   it received is. A reception flagged billed that no invoice explains (older data) is reopened only by a change of an
   invoice that names it, or the delete of an invoice of its PO without reception numbers (it may be the old invoice that
   closed it), never by an invoice of the rest of its PO. A reception created is billed at once by an invoice
   entered before it, else its PO waits for an invoice again.
3. **On order = still to receive**, per PO and product: ordered less what its receptions **put in the stock**, never below 0,
   whatever the invoices. A PO whose rest will not come is **closed** (`lClosed`: `PUT` with only `lClosed` and `iVersion`
   changes only that). A closed PO can still be received and invoiced, and opened again. `cClosedReason` says who closed
   it: `user`, or the ERP (`migration`, `import`), which supposes the PO received. A PO closed by the ERP opens again by
   itself when a reception of it is entered, corrected (product, quantity, PO), deleted or put in the stock
   (`PurchaseOrderService.reopen_auto`); a PO closed by a person does not.
4. **A PO has a currency** (`cDevise`): the one given, else the company's; the replenishment takes the one of the supplier's
   line on the product and makes one PO per supplier and currency. NULL on the POs of before: not known, not compared. It
   no longer changes once a reception or an invoice refers to the PO. A reception without a currency takes the PO's
   (then 0007 asks for the rate); another one is a warning (`po_currency`). A `PUT` of a reception without its currency keeps it.
5. **An invoice is posted only in the currency of its receptions** (those its lines name, else those of its PO, else the PO's
   own): 409 `currency_mismatch` on the screens' path; a draft is saved with `currencyGap`. SkyAI's path accepts it, as
   before; its dsInput has no currency, so the invoice takes the receptions', else the PO's. On both paths the stock cost
   moves only for an invoice in the reception's currency.
6. **Unit cost of an invoice line: 4 decimals.** The amount is the one of the price typed; a line saved again with the same
   product, quantity and unit cost keeps its amount. The match compares the price really billed (amount / quantity when the
   unit cost shown does not give the amount), and accepts a line that costs the same to the cent.
7. **A product ordered at several prices** is matched by quantity: each quantity invoiced takes the quantity ordered at its
   price. What was received beyond the PO may be invoiced at any of them.
8. **An invoice that names receptions and no PO** takes their PO when it is one PO of its supplier; with several POs each line
   is matched with its own. It can no longer be posted above what was received. On any
   invoice, a product that is not stocked and is on neither the PO nor its receptions is a charge, as a line without a
   product: its match is `not_checked` (with `not_on_po` as information), not a refusal, whether the PO was typed, filled
   from a reception or found (this replaces 0024). Ordered or received, it is matched; a stocked product or an
   unknown code is still refused. A reception a Posted or Paid invoice names is not deleted, moved to another PO, nor
   lowered below what those invoices bill of a product (409 `in_use`); raising it or correcting the rest is allowed.
9. **Reception prices:** negative is 422 `negative/lines`; empty or 0 is a warning of the check (`zero_price`).
10. **Versions** (0041 section 11, 0045) on purchase orders, receptions, supplier invoices and suppliers: `iVersion` / `ETag`
    on GET one, POST and PUT; a PUT with an older one is 409 `stale_version`, without one it is accepted. The billing flags
    do not count as a change (an invoice does not make the open form of its PO stale); the entry into the stock does.
11. **None of the new fields is in the PowerWARE / SkyAI feeds.**

## Rejected alternatives
- Require a reception number on every line: SkyAI does not always have it, and the existing invoices do not.
- Recompute the billing flags of the existing POs in the migration: it would change SkyAI's lists silently. They are listed
  by a query, and are invoiceable again at once (the quantities, not the flags, decide).
- Guess the currency of the existing POs: a wrong currency is worse than none.
- Refuse a reception in another currency than its PO's: a supplier may do it; the rate of 0007 protects the cost.
- Close a PO by itself when it is invoiced in full: that is the defect that hid the goods still to come.

## Consequences
- Migration 0069 adds the columns. Of the POs of which nothing was ever put in the stock, it closes those already invoiced
  or received in full on paper, **only when their latest document (order, reception, invoice) is more than 90 days old**:
  a recent one may still be on its way and stays open. A PO invoiced with a part of it in the stock shows its rest on
  order again. The start-up data follows the same rule without the 90 days (its dates are fixed; `rec_replace_all`).
- A downgrade then an upgrade of 0069 loses the versions, the currencies and what users closed or opened again.
- What an invoice bills, or what is left, is asked to `BillingService.state`; do not sum the invoice lines elsewhere.
- A change that can move what is billed reads `BillingService.fully_billed` before it writes and passes it to `refresh`.
- A new field of a PO header must stay out of `_PO_HEADER_KEYS` (powerware/xml.py) unless SkyAI asks for it.

## Not done
- Supplier credits (phase 3): a negative quantity is only taken off the other lines of the same product and the same kind
  (same reception, or same PO without a reception number). A credit on a reception already invoiced in full is not handled.
- The amount of a price of more than 4 decimals does not change when the 4 decimals shown are typed again: the server cannot
  tell it from a new save of the same line.
