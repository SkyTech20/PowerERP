# Purchase orders {#pur.po}

The orders sent to the suppliers, with their lines and totals. The receptions are made against them, and the supplier invoices bill them.

**Where:** **Purchasing > Purchase orders**.

## List {#pur.po.list}

Columns: PO number, Order date, Supplier code, Supplier name, Buyer name, Lines, Total, Blanket order, Not invoiced yet and Remainder closed. Filters: Not invoiced yet, Remainder closed. **New** creates a purchase order. **Inventory > Replenishment** can also create them from its suggestion.

## General {#pur.po.general}

### PO number {#pur.po.cPO}

Number of the order. Required, unique. It cannot be changed later.

### Order date {#pur.po.dCreationDate}

Date of the order. Today by default.

### Supplier code {#pur.po.cSupplierCode}

The supplier (**Accounts Payable > Suppliers**). Required. Choosing it fills the supplier name; a supplier without a TPS / TVQ number charges no TPS / TVQ.

### Supplier name {#pur.po.cSupplierName}

Filled from the supplier. Empty = the name of the supplier when saved.

### Buyer code {#pur.po.cBuyerCode}

Who buys. Choose from the list or type a code; choosing fills the buyer name.

### Buyer name {#pur.po.cBuyerName}

Name of the buyer.

### Requester {#pur.po.cApplicantCode}

Who asked for the purchase. Free text.

### Company {#pur.po.COMPANY}

The company of the order. Read only.

### Currency {#pur.po.cDevise}

The currency of the prices: *CAD*, *USD* or *EUR*. Empty on a new order: the company's currency. The receptions and the supplier invoices of the order take it, and it can no longer change once there is one. Empty on an older order: its currency is not known (pick it before receiving the rest).

### Blanket order {#pur.po.lBlanketOrder}

An open order for a period, received and billed in several times.

### Not invoiced yet {#pur.po.lUnbilled}

Checked: the order still waits for a supplier invoice (checked on a new order). Read only: the supplier invoices set it. It is unchecked once the invoices bill all the receptions of the order, and checked again when one of them waits for an invoice again (an invoice deleted, a reception corrected). Saving the order never changes it. The invoices do not change the quantity *on order* (see [Close the remainder](#pur.po.close)).

## Close the remainder {#pur.po.close}

The quantity *on order* of a product (Stock on hand, Replenishment) is what is still to receive: for each order, the quantity ordered minus what its receptions put in the stock, invoiced or not. A reception not put in the stock yet does not lower it, and receiving too much on one order takes nothing off the others.

When the supplier will not deliver the rest, **Close the remainder** (after you confirm) takes it off the quantity on order; the order shows *Remainder closed*. It can still be received and invoiced. **Reopen the remainder** puts it back. The two buttons save only that: save the other changes of the form first.

The ERP closed by itself the older orders of which nothing was ever put in the stock (invoiced, or received in full before the receptions went into the stock): they show *Remainder closed by the ERP*. Entering, correcting, deleting or putting in stock a reception of such an order opens it again; an order you closed yourself stays closed.

## Lines {#pur.po.lines}

One line per item ordered. A line with no item and no description is dropped when saved. The amount of a line is the quantity × the unit cost.

The GL account, cost center (CC1, CC2) and project of a line are in a row under it, closed: the ⚙ at the end of the line opens it (⚠ when the line has a product and no GL account), **Show accounting** opens them all. A save refused because of one of them opens the row of that line.

### # {#pur.po.lines.cUnique}

Number of the line. Given in order.

### Item {#pur.po.lines.cProductcode}

Code of the product ordered.

### Description {#pur.po.lines.cProductDesc}

What is ordered.

### Qty {#pur.po.lines.dQuantity}

Quantity ordered, in the stock unit.

### Unit cost {#pur.po.lines.dUnitCost}

Price of one unit.

### GL {#pur.po.lines.cGL}

The GL account the line is charged to. Empty, it is filled from the product when the line gets one: the product's *GL - inventory* when it is stocked, else its *GL - purchases / expenses*. A value typed is kept. A product without it leaves it empty: the totals then show *Lines without a GL account*; saving still works. The receptions and the supplier invoice of the order take it.

### CC1 {#pur.po.lines.cCC1}

The department (cost center) the line is for, picked from the list (**General Ledger > GL Accounts / Cost Centers**, tab **Cost centers**). Required when the GL account of the line has *Requires a cost center*. Empty (with CC2), it takes the product's *Cost center*.

### CC2 {#pur.po.lines.cCC2}

A sub-department of the department in CC1 (the list shows only its own). Empty: the department itself.

### Project {#pur.po.lines.cProject}

The project of the line (**General Ledger > Projects**). Empty, it takes the product's project. It must exist and be active.

## Totals {#pur.po.totals}

Subtotal (the lines), freight, taxes and total. The taxes are calculated by the server: each line from its product's purchase tax group (**Inventory > Products**, for example ZERO: no tax, QC: TPS + TVQ); the freight and the lines without a product or a group at 5 % TPS and 9.975 % TVQ. A supplier without a TPS number charges no TPS, without a TVQ number no TVQ. They are shown again when the supplier, the date, a product, a quantity, a price or the freight changes, and calculated again on Save.

### Freight {#pur.po.dFreight}

Shipping cost added to the order. It is taxed by the supplier's TPS / TVQ numbers.

### TPS {#pur.po.dGST}

The federal tax (GST). Calculated, read only.

### TVQ {#pur.po.dPST}

The Quebec tax (QST). Calculated, read only.
