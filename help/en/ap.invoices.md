# Supplier invoices {#ap.invoices}

The invoices received from the suppliers, typed here or sent by SkyAI. An invoice bills the receptions of a purchase order: once the invoices bill all the quantities a reception received, it is no longer *Not invoiced yet*. An invoice with a PO is matched against the PO and its receptions (3-way match): the summary under the title and the *Match* column show it.

**Where:** **Accounts Payable > Invoices**.

## List {#ap.invoices.list}

Columns: Invoice number, Supplier code, Supplier, Invoice date, PO number, Invoice total, Status and Source (*Manual entry* or *SkyAI*). Filters: Status and Source. **New** creates an invoice. The dashboard counts the *Draft* and *Approved* invoices as open.

## General {#ap.invoices.general}

### Supplier code {#ap.invoices.cNoFourn}

The supplier of the invoice. Required.

### Supplier {#ap.invoices.cNomFourn}

Name of the supplier. Read only, filled from the code.

### Status {#ap.invoices.cStatut}

*Draft*, *Approved*, *Posted* or *Paid*. A *Draft* or *Approved* invoice can be changed or deleted, and can become *Posted*. A *Posted* or *Paid* invoice opens read only: a *Posted* one can only be marked paid ([Mark as paid](#ap.invoices.markPaid)) and it cannot be deleted. *Paid* is final. Posting an invoice adjusts the cost of the stock it bills ([Stock cost adjusted at posting](#ap.invoices.costs)). An invoice with a PO is saved *Draft* or *Approved* whatever its match says, but it cannot become *Posted* while a line bills more than was received and not invoiced yet, or its unit price differs from the PO's by more than the tolerance (**Administration > System settings**, 2 % by default). An invoice from SkyAI arrives as *Posted*, or *Draft* when SkyAI found it incomplete (posting that draft here is matched). Deleting an invoice, or taking a reception off its lines, makes the receptions it billed *Not invoiced yet* again (unless another invoice bills them).

### Invoice number {#ap.invoices.cNoFacture}

The supplier's number of the invoice. Required. The same supplier cannot have two invoices with the same number.

### Invoice date {#ap.invoices.dDateFacture}

Date on the invoice. Required. Today by default.

### PO number {#ap.invoices.cNoCommAch}

The purchase order billed. It must exist and belong to the invoice's supplier, else saving is refused (SkyAI gets the same refusal). With a supplier picked, only that supplier's POs are offered; without one, every PO. Picking it fills the supplier, the currency and one line per reception line received and not invoiced yet (item, description, quantity left, the reception's unit cost, else the PO's, GL account, cost centers and reception number). Lines already typed are replaced only after you confirm. The invoice bills the quantities of its lines: a line without a reception number is taken off what the receptions of this order have left to invoice, and the rest can be put on another invoice. A line without an item and the freight bill no goods. When all the receptions of the order are billed, it is no longer *Not invoiced yet*. An invoice whose lines name the receptions of one order takes that order when this field is left empty. Without a PO the invoice is typed by hand (GL account on each line) and is not matched.

### Currency {#ap.invoices.cDevise}

*CAD*, *USD* or *EUR*: the currency of the amounts. It must be the one of the receptions billed (else of the PO): otherwise a warning is shown under the totals and the invoice cannot become *Posted*.

### Bring a reception {#ap.invoices.cFromReception}

The receptions of the supplier (and of the PO when one is picked) with something left to invoice. Picking one brings only its lines (and its PO), and the field keeps showing it until another PO is picked. It is not saved: it only fills the lines (each line shows its reception in the *Reception* column).

## Lines {#ap.invoices.lines}

One line per item or charge billed. A line with no item, no description and no amount is dropped when saved. The amount of a line is the quantity × the unit cost.

The GL account, cost center (CC1, CC2) and project of a line are in a row under it, closed: the ⚙ at the end of the line opens it (⚠ when the line has a product and no GL account), **Show accounting** opens them all. A save refused because of one of them opens the row of that line.

### Item {#ap.invoices.lines.cCodeProduit}

Code of the product billed. Empty = `LINE`.

### Description {#ap.invoices.lines.cDescription}

What is billed.

### Qty {#ap.invoices.lines.dQuantite}

Quantity billed. Empty = 1. A negative quantity is taken off the other lines of the same item and the same kind (same reception, or same PO without a reception number). A credit on a reception already invoiced in full is not handled yet.

### Unit cost {#ap.invoices.lines.dCoutUnitaire}

Price of one unit, kept with 4 decimals. The amount is the one of the price typed: with more decimals, it stays as it was when the invoice is saved again. Typing the 4 decimals shown again does not change it either: to change the amount, change the quantity or the price.

### GL {#ap.invoices.lines.cGL}

The GL account the line is charged to. Empty, it takes the one of its reception line, else of the PO line of the same item, else the product's: the product's *GL - inventory* when it is stocked, else its *GL - purchases / expenses*. A value typed (or sent by SkyAI) is kept. A product without it leaves it empty: the totals then show *Lines without a GL account*; saving and posting still work.

### CC1 {#ap.invoices.lines.cCC1}

The department (cost center) the line is for, picked from the list (**General Ledger > GL Accounts / Cost Centers**, tab **Cost centers**). Required when the GL account of the line has *Requires a cost center*. Empty (with CC2), it takes the one of the reception line, else of the PO line, else the product's *Cost center*.

### CC2 {#ap.invoices.lines.cCC2}

A sub-department of the department in CC1 (the list shows only its own). Empty: the department itself.

### Project {#ap.invoices.lines.cProject}

The project of the line (**General Ledger > Projects**). Empty, it takes the product's project (after the reception line's and the PO line's). It must exist and be active.

### Reception {#ap.invoices.lines.iNoReception}

The reception this line bills, picked among the receptions of the supplier (and PO) with something left to invoice. Saving is refused when the reception does not exist, is of another supplier or of another PO than the invoice's, or when the other invoices already bill all it received of this item. The reception is *Not invoiced yet* until the invoices bill all its quantities.

### Match {#ap.invoices.lines.match}

Shown when the invoice has a PO or a reception; calculated by the server. ✓: the line agrees with the PO and the reception. Otherwise what differs: *Qty over received* (the quantity left to invoice on the reception, or on all the receptions of the PO without a reception number), *Price % vs PO* (beyond the tolerance; for an item ordered at several prices, each quantity is compared with the quantity ordered at its price), *Not on the PO*, or the reception's price (information). A quantity over what is left, or a price beyond the tolerance, keeps the invoice from being *Posted*. A line without an item is not matched. An item that is not stocked (freight, a pallet, a service), is not on the PO and was not received on it shows *Not checked* and *Not on the PO*: it does not keep the invoice from being posted.

## Totals {#ap.invoices.totals}

Subtotal (the lines), freight, taxes and invoice total. The TPS and TVQ are proposed by the server, like on the POs and receptions: each line by its product's purchase tax group, the freight and the lines without a group by the supplier's numbers (a supplier without a number charges none). They stay editable: type the amount of the supplier's invoice when it differs. A tax follows the calculation (supplier, lines, freight, date) until you type another amount; from then on your amount is kept (type the calculated amount again, or clear it, to follow the calculation again). A typed amount that differs from the calculated one by more than 0.02 is shown under the totals; it is not refused.

### Freight {#ap.invoices.dTransport}

Shipping cost on the invoice.

### TPS {#ap.invoices.dTotalTPS}

The GST on the invoice: proposed by the server, editable.

### TVQ {#ap.invoices.dTotalTVP}

The QST on the invoice: proposed by the server, editable.

## Mark as paid {#ap.invoices.markPaid}

Shown on a *Posted* invoice: it becomes *Paid* (after you confirm), nothing else changes. *Paid* is final. It needs the *Edit* permission of the screen.

## Stock cost adjusted at posting {#ap.invoices.costs}

When the invoice becomes *Posted* (or arrives posted from SkyAI), each line with an item and a reception number of a reception already in the stock is compared with the unit cost that reception put in the stock (in the company currency: an invoice in the reception's currency uses the reception's exchange rate). The quantity still on hand absorbs the difference in the item's average cost; the rest, the goods already gone, is the purchase price variance (**Accounts Payable > [Purchase price variance](#ap.ppv)**). The invoice's unit cost becomes the item's last cost. For an item at standard cost, the standard cost does not change: all the difference is a variance. The panel shows, on a posted invoice, one line per invoice line and reception line: the received and invoiced costs, the difference, what the stock absorbed, the variance, the average cost before and after, and the *Value adjustment* stock movement. Under it, the lines not adjusted and why: no reception number, a reception not in the stock yet (adjusted when it is put in), an invoice in another currency than the company's and the reception's, or a quantity beyond what the reception received and other invoices did not adjust yet. *Posted* is final: marking the invoice paid adjusts nothing again.
