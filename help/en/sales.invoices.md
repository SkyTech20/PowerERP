# Sales invoices {#sales.invoices}

Invoices and credit notes to your customers (B2B, Quebec, in CAD). An invoice starts as a draft, is checked, then posted: only then does the stock go out and the invoice get its number. Payments are not followed yet (no accounts receivable).

**Where:** **Sales > Invoices**.

## List {#sales.invoices.list}

Columns: Draft #, Type (*Invoice* or *Credit note*), Invoice no., Invoice credited, Date, Customer, Name, Customer PO, number of lines, Total and Status.

Filters: Status, Type and Customer. **New** creates a draft invoice.

## Life of an invoice {#sales.invoices.cycle}

1. **Draft:** created with **New**. It gets a draft number (*Draft #*) and can be changed or deleted freely.
2. **Check:** tells whether the invoice can be posted and shows the stock that will go out. It changes nothing. See [Check](#sales.invoices.check).
3. **Post:** takes the stock out, gives the final invoice number and locks the document. A posted invoice can no longer be changed or deleted: to correct it, make a [credit note](#sales.invoices.creditnote). See [Post](#sales.invoices.post).
4. **Print:** prints or saves as PDF, in French or English. It also works on a draft, with a DRAFT watermark. See [Print](#sales.invoices.print).

## Header {#sales.invoices.header}

### Invoice credited {#sales.invoices.cOrigInvoice}

Credit notes only. The number of the invoice this note credits. Read-only.

### Customer {#sales.invoices.cCustomer}

The customer billed. Required. Only active customers can be picked. When you choose one, the system proposes the customer's default ship-to address, warehouse, language and payment term. On a credit note it comes from the invoice and cannot be changed.

When you change the customer of a draft, the currency, the terms, the taxes and the prices become the new customer's. The prices from a list are calculated again. A price typed by hand is kept only when the currency is the same. When the currency changes, a line without a price in the new currency needs one before you can save. Discounts are replaced with their prices, also those typed by hand. A notice lists the lines priced again, the prices kept, the lines without a price, the discounts and the header fields replaced: check them.

### Date {#sales.invoices.dDate}

Date of the invoice. It decides the price (validity of the price list) and the tax rates.

### Customer PO {#sales.invoices.cCustomerPO}

The customer's purchase order number. Printed on the invoice.

### Ship to {#sales.invoices.cShipTo}

The customer's delivery address. The taxes follow the place of delivery: shipping a Quebec customer's goods to Ottawa gives HST-ON instead of GST + QST.

### Tax group {#sales.invoices.cTaxGroup}

Read-only. The tax group of the ship-to address, else the customer's.

### Currency {#sales.invoices.cCurrency}

Read-only. The customer's currency. Every amount of the invoice is in this currency, on the screen and on the printout.

### Shipping warehouse {#sales.invoices.cWarehouse}

The warehouse the goods leave from when the invoice is posted.

### Invoice language {#sales.invoices.cLang}

*The customer's* (the one on the customer record), *French* or *English*, for this invoice only. It sets the language of the printout and of the product descriptions on the lines.

### Payment term {#sales.invoices.cTermCode}

Payment term printed on the invoice: the customer's when empty. Pick a term of the list, or type a code `nXX` (for example `n30`: invoice date + XX days). A new unknown code is refused. A draft that already has one can still be saved and posted: a notice says so, and the invoice is due on its own date. The due date is calculated from the term. Not shown on a credit note.

### Term description {#sales.invoices.cTermDesc}

Text of the payment term, printed (for example *net 30 days*). Filled in from the term code, and can be changed.

### Notes {#sales.invoices.cNotes}

Text printed on the invoice, above the company's note.

### Posted on {#sales.invoices.dPosted}

Date the invoice was posted. Posted invoices only.

### Due date {#sales.invoices.dDueDate}

The day the invoice must be paid, calculated from its payment term when it is posted. Posted invoices only.

### Posted by {#sales.invoices.cPostedBy}

User who posted the invoice. Posted invoices only.

### Cost of goods sold {#sales.invoices.dCost}

Cost of the stock that went out, at the cost of each lot. Posted invoices only.

## Lines {#sales.invoices.lines}

Prices, discounts, taxes and totals are recalculated as you type.

The GL account, cost center (CC1, CC2) and project of a line are in a row under it, closed: the ⚙ at the end of the line opens it (⚠ when the line has a product and no GL account), **Show accounting** opens them all. A save refused because of one of them opens the row of that line.

### Product {#sales.invoices.lines.cProduct}

A product that can be sold and is active. Choosing it fills in the description, the unit, the customer's price and discount.

### Description {#sales.invoices.lines.cDescription}

Comes from the product, in the language of the invoice. Can be changed.

### Quantity {#sales.invoices.lines.dQty}

Quantity sold, in the unit of the line.

### Unit {#sales.invoices.lines.cUOM}

Filled in with the product's sales unit. The list shows only the product's units: its stock unit, its packagings and the general conversions of the stock unit (for example KG, G and LB for flour).

### Unit price {#sales.invoices.lines.dPrice}

The customer's price on the invoice date and in its currency: from the customer's own price list, else its tier list, else the product's base price (Price 1) (see [How the price is found](#sales.priceLists.order)). A price typed by hand is kept. Changing the product, the quantity or the unit takes the customer's price again. A product whose base price is in another currency has no price: type it.

### Discount % {#sales.invoices.lines.dDiscountPct}

The customer's discount: from the price list line, else the price list category, else the customer. A discount typed by hand is kept.

### Net price {#sales.invoices.lines.dNetPrice}

Price × (1 − discount %). Calculated. Below the product's *Minimum price*, the invoice cannot be saved.

### Amount {#sales.invoices.lines.dAmount}

Quantity × net price. Calculated.

### Tax {#sales.invoices.lines.cTaxGroup}

Tax group of the line: the invoice's, except for zero-rated products (for example bread, group ZERO), which keep their own.

### Return {#sales.invoices.lines.lReturn}

Credit notes only. Checked: the goods come back into stock, into the same lot, expiry date, serial number and location they left from, at the cost they went out. Unchecked: nothing comes back into stock. With a price below the invoice's, it is a price adjustment: it credits an amount only, and the goods can still be returned later. Only for stocked products.

### GL {#sales.invoices.lines.cGL}

The GL account (revenue) the line is credited to. Empty, it is filled from the product when the line gets one: the product's *GL - sales*; on a credit note, the one of the invoice line it credits first. A value typed is kept. A product without it leaves it empty: the totals then show *Lines without a GL account*; saving still works. It is not printed.

### CC1 {#sales.invoices.lines.cCC1}

The department (cost center) the line is for, picked from the list (**General Ledger > GL Accounts / Cost Centers**, tab **Cost centers**). Required when the GL account of the line has *Requires a cost center*. Empty (with CC2), it takes the product's *Cost center* (on a credit note, the invoice line's first).

### CC2 {#sales.invoices.lines.cCC2}

A sub-department of the department in CC1 (the list shows only its own). Empty: the department itself.

### Project {#sales.invoices.lines.cProject}

The project of the line (**General Ledger > Projects**). Empty, it takes the product's project (on a credit note, the invoice line's first). It must exist and be active.

## Totals {#sales.invoices.totals}

- **Discounts given:** how much the customer saved with the discounts.
- **Subtotal:** sum of the lines.
- **Taxes:** one line per tax (GST, QST, HST...), calculated on the total of the lines of each tax group, at the invoice date.
- **Total.**

## Buttons {#sales.invoices.buttons}

### Save {#sales.invoices.save}

Saves the draft. Refused when a line's net price is below the product's minimum price.

### Check {#sales.invoices.check}

Shows *Ready to post* or *To fix before posting*, with the problems (for example not enough stock on line 1, an invoice with no lines, no warehouse). Also shows *Stock to take out*: which lot, serial number and location will go out, in each product's stock out order (FEFO, FIFO or LIFO). A lot expired today, or on the invoice's date, is never sold. Nothing is changed.

### Post {#sales.invoices.post}

Asks for confirmation, checks again and posts. If anything fails, nothing leaves the stock. After posting, the invoice is read-only and *Stock taken out* shows the cost of each line.

### Reprice {#sales.invoices.reprice}

Drafts only (not a credit note). After a confirmation, saves the draft and prices its lines again with the price lists valid on its date: useful when a price list changed after the draft was made. Prices typed by hand are kept. A posted invoice never changes. Plans Team and up.

### Print {#sales.invoices.print}

Opens the print page, to print or save as PDF from the browser. The language is the invoice's; to force one, add `?lang=en` or `?lang=fr` to the address of the page.

### Credit note {#sales.invoices.credit}

Posted invoices only. Makes a credit note from the invoice: see [Credit note](#sales.invoices.creditnote).

### Delete {#sales.invoices.delete}

Drafts only. A deleted draft does not use up an invoice number, since the number is given when posting.

## Numbering {#sales.invoices.numbers}

- Drafts: *Draft #* 1, 2, 3...
- Posted invoices: 1, 2, 3... or from the number in *Invoice numbers start at* (**Administration > System settings > Company profile**).
- Posted credit notes: NC-1, NC-2...

## Credit note {#sales.invoices.creditnote}

Gives goods back, or a price reduction, on an invoice already posted.

**How:** open the posted invoice, click **Credit note** and confirm. A draft credit note opens with every line of the invoice not credited yet.

What changes compared with an invoice:

- *Invoice credited* shows the invoice's number.
- Customer, Ship to, Shipping warehouse and Tax group come from the invoice and cannot be changed. There is no payment term.
- Each line credits a line of the invoice, at the invoice's price and discount unless you type others. The quantity cannot be more than what was invoiced and not credited yet. You can delete lines or lower quantities. A price adjustment (*Return* unchecked, a lower price) does not count in that quantity. The total credited never exceeds the invoice. A product that is not on the invoice is refused.
- *Return* decides whether the goods come back into stock: see [Return](#sales.invoices.lines.lReturn).

When posted, the note gets the number NC-n and the panel shows *Stock brought back*. **Inventory > Stock movements** shows a positive ADJ adjustment with document SO NC-n. The original invoice stays posted, with the same number.

Clicking **Credit note** again on the invoice brings only what is left to credit, at what is left of the price after a price adjustment. If the goods came back earlier at a lower price (a restocking fee), it proposes the amount kept back and a notice says so: delete the line to keep it. When everything is credited: *Every line of this invoice is already credited*.

The printout says NOTE DE CRÉDIT / CREDIT NOTE, with the number NC-n and the line *Facture créditée / Invoice credited*.

## Common error messages {#sales.invoices.errors}

| Message | Cause |
|---|---|
| The net price is below the minimum price of the product | The line's net price is lower than the product's *Minimum price*. |
| Not enough stock available | The warehouse does not have the quantity (expired lots do not count). |
| More than the quantity invoiced and not credited yet | A credit note with a quantity above what is left on the invoice line. |
| More than the amount left to credit on the invoice line | The credit notes of a line, price adjustments included, cannot exceed its amount. |
| This product is not on the invoice credited | A credit note with a product that was not on the invoice. |
| Only a posted invoice can be credited | Trying to credit a draft. |
| This product is not sold | The product has *Can be sold* unchecked or is not active. |
| Every line of this invoice is already credited | The invoice is fully credited. |
