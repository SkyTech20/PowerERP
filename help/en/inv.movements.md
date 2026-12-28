# Stock movements {#inv.movements}

Every change of the stock: receipts, issues, transfers, adjustments, counts and reservations. A movement is posted when it is saved and can no longer be changed or deleted: a mistake is corrected by another movement (for example an adjustment the other way).

**Where:** **Inventory > Stock movements**. The movements made by the other screens (receptions, invoices, counts, production) are listed here too, with their document.

## List {#inv.movements.list}

Columns: #, Date, Type, Product, Description, Warehouse / location (with → for a transfer), Lot / serial, Quantity, Value, Document and User. The newest first.

Filters: Type and Warehouse. **New** creates a movement.

## Types of movement {#inv.movements.types}

| Type | What it does | Quantity |
|---|---|---|
| Receipt | Stock comes in (outside a purchase order reception). | Positive. |
| Issue | Stock goes out (consumption, sample, loss). | Positive: the quantity that leaves. |
| Transfer | Stock moves from a warehouse / location to another. | Positive. |
| Adjustment | Corrects the stock. | Positive adds, negative removes. |
| Count | The difference found by a physical count (usually made by **Physical count** when it is posted). | Positive or negative. |
| Reservation | Sets stock aside: it stays on hand but is no longer available. | Positive reserves, negative releases. |
| Value adjustment | Changes the value of the stock, not its quantity: written when a supplier invoice is posted at another price than its reception (document *Invoice*, see [Purchase price variance](#ap.ppv)). It cannot be typed here, and it is not on the stock card. | 0. |

## General {#inv.movements.general}

### Type {#inv.movements.cType}

The kind of movement: see [Types of movement](#inv.movements.types). *Transfer* shows the destination fields.

### Date {#inv.movements.dDate}

Date of the movement. Required. Today by default. Not in the future, and not before the last posted count of the warehouse (the count fixed the stock of that day).

### Product {#inv.movements.cProduct}

The product that moves. Only stocked products can be chosen: a product with *Stocked* unchecked has no stock.

### Description {#inv.movements.cDescFR}

Description of the product. Read-only.

### Quantity {#inv.movements.dQty}

In the stock unit of the product. Required, not zero. Receipts, issues and transfers take a positive quantity. Adjustments and reservations take a negative quantity to remove or to release. A product with serial numbers moves one unit at a time.

An issue, a transfer or a negative adjustment cannot take more than the available stock (on hand − reserved), unless the warehouse allows negative stock.

### Unit cost {#inv.movements.dUnitCost}

Cost of one stock unit of the stock that comes in. Empty: the average cost of the product. Shown for the movements that bring stock in. It changes the average cost of the product. Never negative. For a product at standard cost, the stock stays valued at the standard cost: the difference is in [Stock value variances](#ap.ppv.kind).

### Value {#inv.movements.dValue}

Quantity × cost of the movement. Read-only, shown once posted.

### Average cost after {#inv.movements.dAvgCostAfter}

The average cost of the product after this movement. Read-only, shown once posted.

## Warehouse and location {#inv.movements.place}

### Warehouse {#inv.movements.cWarehouse}

The warehouse of the stock (the origin, for a transfer). Required.

### Location {#inv.movements.cLocation}

The location inside the warehouse. Required in a warehouse that uses locations. A blocked or inactive location is refused. A location that does not accept several products refuses a second one. A location holds one lot of a product only: another lot of the same product is refused.

Before you save, the form checks the location that receives the stock (this location for a receipt or a positive adjustment, the *To location* for a transfer) with the same rules as Save: once the product and the location are chosen, a location that cannot take the product or its lot shows the reason under the field (the messages of [Common error messages](#inv.movements.errors)). In the list of locations, those that cannot take it show the reason after their name (⚠). They can still be chosen: Save decides.

### To warehouse {#inv.movements.cWhTo}

Transfers only: the warehouse the stock goes to. Required.

### To location {#inv.movements.cLocTo}

Transfers only: the location the stock goes to. The destination cannot be the same as the origin. As for the location of a receipt, the form shows before Save whether it can take the product and its lot.

## Traceability {#inv.movements.tracking}

### Lot {#inv.movements.cLot}

Required when the product has *Lot numbers* checked. The balance is kept by lot.

The list shows the lots of the product with stock on hand at the place chosen (the warehouse, and the location when one is chosen; otherwise every location of the warehouse), the first to expire first. Each lot shows its available quantity (on hand − reserved: what Save checks), its expiry date, its locations (when no location is chosen) and its quality status when it is not released (*On hold*, *Quarantine*, *Rejected*; see [Lot status](#qa.lots)). A lot with no stock there is not listed. The list is shown only to a role that can see Stock movements or Stock on hand.

- **Issue, transfer, reservation:** pick the lot in the list (they take stock that is already there). In a warehouse that allows negative stock, a lot can also be typed.
- **Receipt, adjustment, count:** pick a lot of the list or type a new one (decided by the type, not by the sign of the quantity).

A lot picked fills its expiry date, its location (when the lot is in one location only) and, for an issue, transfer or reservation, its serial number (when the lot has only one). It fills only empty fields: what you typed is kept. Picking another lot replaces what the previous pick filled.

A location holds one lot of a product at a time: a receipt, transfer or count bringing a second lot of the product into a location that still has the first one is refused; put it in another location.

### Serial number {#inv.movements.cSerial}

Required when the product has *Serial numbers* checked. A serial number can be in stock only once.

### Expiry date {#inv.movements.dExpiry}

Required on a receipt when the product has *Expiry date* checked. An expired lot is never sold.

A lot has one expiry date, the same everywhere. Empty: the date of the lot. While the lot is in stock, another date never makes it last longer: the whole lot keeps the **earliest** of the two dates, and a warning says so under the field. A transfer always keeps the date of the lot. For goods with a later date, use another lot number. An earlier date typed by mistake: adjust the lot to 0 everywhere, then bring it back in with the right date.

## Reference {#inv.movements.reference}

### Document type {#inv.movements.cDocType}

Where the movement comes from: *Manual* (typed here), *PO*, *Reception*, *Invoice*, *Sales order*, *Count* or *Production*. A movement typed here is always *Manual*; the other screens fill it in. A reservation typed here is for an administrator (the sales and the production reserve through their documents).

### Document number {#inv.movements.cDocNo}

The number of that document (for example the invoice number, or SO NC-3 for a credit note).

### Reason {#inv.movements.cReason}

Why the movement was made (for example *Breakage*, *Sample*).

### Comments {#inv.movements.cComment}

Free text.

## Common error messages {#inv.movements.errors}

| Message | Cause |
|---|---|
| Not enough stock available | The warehouse / location / lot does not have the quantity available (reserved stock does not count). |
| Not that much reserved | Releasing more than what is reserved. |
| This product is not stocked | The product has *Stocked* unchecked. |
| This location is blocked or inactive | Nothing goes in or out of a blocked location. |
| A lot number is required for this product | The product has *Lot numbers* checked. |
| A product with serial numbers moves one unit at a time | Quantity other than 1 for a product with serial numbers. |
| This location accepts one product only | The location has *Several products* unchecked. |
| This location already holds another lot of this product | The location still has stock of another lot of the product (shown in brackets). One lot per product per location. |
| The destination is the same as the origin | A transfer to the same warehouse and location. |
