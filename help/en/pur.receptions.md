# Receptions {#pur.receptions}

The goods received against a purchase order. **Put in stock** brings the goods into the stock and lowers the quantity *on order* of the products, with their lot, the supplier's lot, expiry date and location: this is what lets you trace a lot back to its supplier (one step back of the food traceability rules, SFCR).

**Where:** **Purchasing > Receptions**.

## List {#pur.receptions.list}

Columns: Reception number, Reception date, PO number, Supplier code, Supplier name, Status, Lines, Total, Not invoiced yet and In stock. Filters: Not invoiced yet, In stock. **New** creates a reception.

## Life of a reception {#pur.receptions.cycle}

1. **New**, pick the PO: the supplier and the lines are filled. Change the quantities received, type the supplier's lot of each line, **Save**.
2. **Check**: shows where each line will go (location, lot, expiry) and what must be fixed first. Nothing is changed.
3. **Put in stock**: the goods go into the stock. The reception shows the badge *In stock* and can no longer be changed or deleted.

A reception named by a posted or paid invoice cannot be deleted, moved to another PO, nor lowered below what is invoiced.

A mistake found later is corrected with a movement in **Inventory > Stock movements** (an adjustment or a transfer).

## General {#pur.receptions.general}

### Reception number {#pur.receptions.NoReception}

Number of the reception, digits only. Required, unique. It cannot be changed later.

### Reception date {#pur.receptions.DateReception}

Day the goods arrived. Required. Today by default.

### PO number {#pur.receptions.NoBonCommande}

The purchase order received. Required: it must exist, and the supplier of the reception must be the one of the order (with a supplier picked, only its POs are offered). Choosing it fills the supplier (when empty), the currency of the order and, when the reception has no lines yet, one line per line of the order, with the quantity received equal to the quantity ordered.

### Status {#pur.receptions.Statut}

*Reçu*, *En cours* or *Partiellement reçu*, or any text. For information.

### Supplier code {#pur.receptions.CodeFournisseur}

The supplier. Filled from the purchase order; a supplier without a TPS / TVQ number charges no TPS / TVQ.

### Supplier name {#pur.receptions.Fournisseur}

Filled from the supplier. Empty = the name of the supplier when saved.

### Warehouse {#pur.receptions.Entrepot}

The warehouse that received the goods.

### Received by {#pur.receptions.ResponsableReception}

Who received the goods. Free text.

### Currency {#pur.receptions.Devise}

*CAD*, *USD* or *EUR*: the currency of the amounts, filled from the purchase order. **Check** warns when it is not the order's. A reception in another currency than the company's (**Administration > System settings**, Currency) needs its exchange rate to go into the stock.

### Exchange rate {#pur.receptions.dTauxChange}

The company currency for 1 unit of the reception's currency, for example `1.365` when 1 USD = 1.365 CAD. Required to put a reception in another currency into the stock: its unit costs go into the stock converted (average cost, last cost and stock value in the company currency). Empty for a reception in the company currency.

### Not invoiced yet {#pur.receptions.lUnbilled}

Checked: the reception still waits for a supplier invoice (checked on a new reception). Read only: the supplier invoices set it. It is unchecked once the invoices bill all it received (for each item, the quantity of the invoice lines with its reception number, and of the lines without a reception number of the invoices of its purchase order, reaches the quantity received). Deleting an invoice, lowering its quantities, or correcting the quantities received checks it again (and correcting them down to what is invoiced unchecks it). Saving the reception (Save, Check, Put in stock) never changes it by itself.

### Comments {#pur.receptions.Commentaires}

Free text (damage, missing boxes...).

### Put in stock on {#pur.receptions.dStockPosted}

When the reception was put into the stock. Shown once it is in stock.

### Put in stock by {#pur.receptions.cStockPostedBy}

The user who put the reception into the stock.

## Lines {#pur.receptions.lines}

One line per item received. A line with no item and no description is dropped when saved. The amount of a line is the quantity received × the unit cost. The quantities are in the **stock unit** of the product (like the PO lines).

The GL account, cost center (CC1, CC2) and project of a line are in a row under it, closed: the ⚙ at the end of the line opens it (⚠ when the line has a product and no GL account), **Show accounting** opens them all. A save refused because of one of them opens the row of that line.

To receive one item in two lots, add a second line with the same item and split the quantity.

### Item {#pur.receptions.lines.CodeArticle}

Code of the product received (filled from the purchase order). A line without an item (freight, a service) is not put in stock.

### Description {#pur.receptions.lines.Description}

What is received.

### Qty ordered {#pur.receptions.lines.QuantiteCommandee}

Quantity on the purchase order. For comparison.

### Qty received {#pur.receptions.lines.QuantiteRecue}

Quantity really received, in stock units. It is the quantity that goes into the stock, and then it is taken off the quantity on order. 0 = nothing received on this line.

### Unit cost {#pur.receptions.lines.PrixUnitaire}

Price of one unit, in the currency of the reception. It is the cost of the stock received, and it updates the average cost and the last cost of the product; in another currency than the company's it is converted with the exchange rate. It cannot be negative; a price empty or at 0 gives a warning on **Check**.

### Supplier lot {#pur.receptions.lines.cSupplierLot}

The supplier's lot number, as printed on the package or the delivery slip. Kept with the lot and shown on the stock movement: it answers "which lot of the supplier is in our lot?" in a recall.

### Lot {#pur.receptions.lines.cLot}

Our lot number in the stock. Leave it empty: for a product with lot control the ERP gives `<reception>-<line>` (for example `900107-1`). Type one only if you number your lots yourself. Products without lot control have no lot.

### Expiry {#pur.receptions.lines.dExpiry}

Expiry date of the goods. Leave it empty: for a product with expiry control the ERP takes the reception date + the shelf life of the product (**Inventory > Products**, Inventory tab). Required when the product has expiry control and no shelf life. A lot has one date: when it is already in stock with another one, the earlier of the two is kept, and a warning says so.

### Location {#pur.receptions.lines.cLocation}

Where the goods are put in the warehouse. Leave it empty: the ERP takes the default location of the product in this warehouse (**Inventory > Reorder parameters**), else the receiving location of the warehouse. When the default location already holds another lot of the product (one lot per location), it takes the receiving location instead. A location you type is kept as typed.

### Serial no. {#pur.receptions.lines.cSerial}

For a product with serial numbers: one line per unit, quantity 1, with its serial number.

### GL {#pur.receptions.lines.cGL}

The GL account of the line, for the supplier invoice. Empty, it takes the one of the PO line of the same item, else the product's: the product's *GL - inventory* when it is stocked, else its *GL - purchases / expenses*. A value typed is kept. A product without it leaves it empty: the totals then show *Lines without a GL account*; saving still works.

### CC1 {#pur.receptions.lines.cCC1}

The department (cost center) the line is for, picked from the list (**General Ledger > GL Accounts / Cost Centers**, tab **Cost centers**). Required when the GL account of the line has *Requires a cost center*. Empty (with CC2), it takes the one of the PO line, else the product's *Cost center*.

### CC2 {#pur.receptions.lines.cCC2}

A sub-department of the department in CC1 (the list shows only its own). Empty: the department itself.

### Project {#pur.receptions.lines.cProject}

The project of the line (**General Ledger > Projects**). Empty, it takes the product's project (after the PO line's). It must exist and be active.

## Totals {#pur.receptions.totals}

Subtotal (the lines), freight, taxes and total, in the currency of the reception. The taxes are calculated by the server: each line from its product's purchase tax group (**Inventory > Products**, for example ZERO: no tax, QC: TPS + TVQ); the freight and the lines without a product or a group at 5 % TPS and 9.975 % TVQ. A supplier without a TPS number charges no TPS, without a TVQ number no TVQ. They are shown again when the supplier, the date, a product, a quantity received, a price or the freight changes, and calculated again on Save.

### Freight {#pur.receptions.Transport}

Shipping cost of the reception. It is taxed by the supplier's TPS / TVQ numbers.

### TPS {#pur.receptions.TPS}

The federal tax (GST). Calculated, read only.

### TVQ {#pur.receptions.TVQ}

The Quebec tax (QST). Calculated, read only.

## Buttons {#pur.receptions.buttons}

### Save {#pur.receptions.save}

Saves the reception. It does not put anything in stock yet.

### Check {#pur.receptions.check}

Saves, then shows *What goes into the stock*: for each line the quantity, location, lot, supplier lot, expiry and serial number that will be used, or why the line is skipped (no item, product not stocked, nothing received). Above it, *Ready* or *To fix before putting in stock* with the problems: for example an item that is not in the products, a serial number missing, a blocked location, a location that already holds another lot. Warnings (it can still be put in stock): a product that is not on the purchase order, a quantity above what the order still waits for, no price or a price of 0, another currency than the order's, the conversion of another currency, a lot already in stock with another expiry date. Nothing is changed.

### Put in stock {#pur.receptions.post}

Asks for confirmation, checks again and puts every line into the stock at once (one stock movement per line, document *Reception* and the reception number). If anything fails, nothing goes in. After that the reception is read-only and *Put into the stock* lists its movements; click a movement number to open it. Needs the *Post* right of the Receptions screen (**Administration > Roles**).

### Delete {#pur.receptions.delete}

Only a reception that is not in stock yet and that no *Posted* or *Paid* invoice names.
