# Physical count {#inv.count}

Yearly counts and cycle counts: the system prepares a count sheet from the stock, you type what you count, and posting turns the differences into stock adjustments.

**Where:** **Inventory > Physical count**.

## List {#inv.count.list}

Columns: #, Date, Warehouse, Description, Lines, Counted (lines with a quantity typed) and Status (*Draft* or *Posted*).

Filters: Status and Warehouse. **New** creates a count.

## How a count goes {#inv.count.cycle}

1. **New:** choose the warehouse, and if needed the locations or products to count. When saved, the count sheet is filled with the stock of the warehouse (or of the locations / products chosen) at the end of the count's date.
2. **Count:** type the quantity found on each line. A line left empty is not counted and changes nothing. Add a line for a product found where the system has none.
3. **Refresh from stock** if movements dated on or before the count's date were entered since the sheet was made: see [Refresh from stock](#inv.count.generate).
4. **Post the count:** see [Post](#inv.count.post).

## General {#inv.count.general}

### Warehouse {#inv.count.cWarehouse}

The warehouse counted. Required. It cannot be changed once the count is created.

### Date {#inv.count.dDate}

Date of the count. Today by default. Never in the future. The count says what was there **at the end of that day**, the movements dated that day included: count after the last movement of the day, or enter that day's movements first. When the date of a draft changes, the expected quantities follow.

### Description {#inv.count.cDescription}

Free text, for example *Yearly count 2026* or *Aisle A-02*.

### Locations starting with {#inv.count.cLocationPrefix}

Counts only the locations whose code starts with this text, for example `A-02` for a cycle count of one aisle. Empty: every location.

### Products starting with {#inv.count.cProductPrefix}

Counts only the products whose code starts with this text. Empty: every product.

### Posted on {#inv.count.dPosted}

Date the count was posted. Posted counts only.

### Value of the differences {#inv.count.dValueDiff}

Total value of the adjustments made by the count (positive: stock found, negative: stock missing). Posted counts only.

## Count sheet {#inv.count.lines}

One line per product, location, lot and serial number in stock. The lines with a difference are highlighted. A product, location, lot and serial number can be on the sheet once only.

### Product {#inv.count.lines.cProduct}

The product counted. A product added by hand must be stocked.

### Description {#inv.count.lines.cDescFR}

Description of the product. Read-only.

### Location {#inv.count.lines.cLocation}

Where the product was counted.

### Lot {#inv.count.lines.cLot}

The lot counted, for products followed by lot. A new line with another lot of a product in a location that still holds a lot of it is refused when posting (one lot per product per location).

### Serial number {#inv.count.lines.cSerial}

The serial number counted, for products followed by serial number.

### Expected {#inv.count.lines.dQtyExpected}

The quantity the system has at the end of the count's date. Read-only. At posting it is calculated again for that date.

### Counted {#inv.count.lines.dQtyCounted}

The quantity found, in the stock unit. Empty: the line is not counted. 0: nothing was found, and the stock is set to zero.

### Difference {#inv.count.lines.dDiff}

Counted − expected. Read-only, filled in when the count is posted.

## Buttons {#inv.count.buttons}

### Refresh from stock {#inv.count.generate}

Drafts only. Rebuilds the sheet from the stock at the end of the count's date, after a confirmation. The quantities already counted are kept, even for a line that has no more stock: check them if goods moved since you counted.

### Post the count {#inv.count.post}

Asks for confirmation, then makes one *Count* movement for each counted line whose quantity differs from the stock **at the count's date**, dated that day. The movements made since stay: with 100 in stock on November 1, an issue of 30 on December 15 and a count of 100 dated November 30, there is no difference and 70 stay on hand today. All or nothing: every movement is checked before the first is posted. The count is then read-only. At least one line must have a counted quantity. A counted quantity below what is reserved is posted and shown as a warning: the reservations of that stock are then more than the stock.

**The stock changed since the sheet.** When a movement dated on or before the count's date was entered since the sheet was made, the program cannot know if you counted before or after it. It posts nothing and shows the lines, with the quantity expected on the sheet and the one of now. Goods counted **after** those movements: confirm, the count is posted against the new quantity. Counted **before**: cancel, choose [Refresh from stock](#inv.count.generate) and correct the counted quantities. Example: 100 on the sheet and 100 counted, then 30 go out the same day. Confirming says that 100 are still there after the issue (a gain of 30); if not, refresh and type 70.

Refused when:

- a later count of the same product, location, lot and serial number is already posted: it has fixed the stock since. Date the count after it.
- more went out since the count's date than what was counted, in a warehouse without *Allow negative stock*: check the quantity, the date and the movements made since.

### Delete {#inv.count.delete}

Drafts only. A posted count cannot be deleted: its movements are in **Stock movements**.
