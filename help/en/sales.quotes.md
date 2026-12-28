# Quotes {#sales.quotes}

Quotes to your customers, with their revisions (R1, R2 …), the approval of large discounts, the sending by e-mail with the PDF, and the customer's answer (accepted or declined). The totals and taxes are always calculated by the server, line by line, the same way as on the invoices.

**Where:** **Sales > Quotes**. Included in every plan; the Free plan creates up to 10 new quotes a month (counted at the first save of a quote). The approval of discounts and the acceptance links are in the Team plan and up.

You see the quotes your role may see: a role limited to its own records sees its own quotes; a team role adds those of its teams.

## List {#sales.quotes.list}

Columns: Number (with the current revision, e.g. *Q-00012-R2*), Customer, Salesperson, Date, Valid until, Total (in the quote's currency) and Status. Click a row to open the quote. **New** creates a quote.

### Search {#sales.quotes.search}

Finds a quote by its number, its customer or its reference.

### Status {#sales.quotes.status}

Only the quotes whose current revision has this status.

### Customer {#sales.quotes.customer}

Only the quotes of one customer (its code).

### Salesperson {#sales.quotes.salesperson}

Only the quotes of one salesperson (the user name). **My quotes** puts your own name.

### Sort {#sales.quotes.sort}

The order of the list.

### Saved views {#sales.quotes.views}

Keeps the filters and the sort under a name, to open them again in one click. A default view opens when you open the list. A shared view is seen by the whole company (a role with the right to change the shared views).

## Life of a quote {#sales.quotes.cycle}

1. **Draft:** the quote is typed and saved. The first save gives its number. A draft can be changed freely.
2. **Pending approval:** a line has a discount above the threshold (15% by default): the quote is *held* and cannot be sent until a manager approves it. See [Approval](#sales.quotes.approval).
3. **Sent:** the PDF is produced in the language of the document, kept, and sent by e-mail (or marked as sent without e-mail). A sent revision can no longer be changed: make a new revision with **Revise**.
4. **Accepted** or **Declined:** the customer's answer, through the link of the e-mail or entered by hand. An accepted quote does not change anymore.
5. **Expired:** a sent revision past its validity date can no longer be accepted.

## Header {#sales.quotes.header}

### Customer {#sales.quotes.cCustomer}

The customer of the quote. Required. When you choose it, the quote takes its currency, language, price list, payment terms and main contact.

Changing the customer of a draft also calculates the prices of the lists again. A price typed by hand is kept only when the currency is the same; a notice lists what changed. An approval already given is lost.

### Contact {#sales.quotes.cContactUid}

The person the quote is for, among the customer's contacts. Proposed in the Send dialog.

### Currency {#sales.quotes.cCurrency}

The customer's currency. Every amount of the quote is in this currency. Read-only.

### Document language {#sales.quotes.cLang}

The language of the PDF and the e-mail: the customer's language, French by default.

### Date {#sales.quotes.dDate}

The date of the quote. It decides the prices (validity of the price lists) and the tax rates.

### Valid until {#sales.quotes.dValidUntil}

The last day the customer may accept the quote. Empty: the validity of the sales settings. After it, the quote expires.

### Price list {#sales.quotes.cPriceList}

The price list of the quote, the customer's by default. A product with no price in it takes its base price.

### Reference {#sales.quotes.cReference}

Your reference or the customer's (a request for quote number). Printed on the PDF.

### Bill to {#sales.quotes.cBillTo}

The customer's billing address printed on the quote.

### Ship to {#sales.quotes.cShipTo}

The delivery address. The taxes follow the place of delivery.

## Lines {#sales.quotes.lines}

Each change of a line sends the quote to the server, which returns the net prices, the amounts, the taxes and the totals. A line in error is outlined in red with its message. Drag a line by its handle to move it, or use the ↑ and ↓ buttons.

### Type {#sales.quotes.lines.cLineType}

*Product* or *Service*: a priced line. *Section*: a title that groups the lines under it. *Note*: a text printed between the lines. Sections and notes have no price.

### Product {#sales.quotes.lines.cProduct}

The product or service sold. Choosing it fills its description, its sales unit, its price and its discount.

### Description {#sales.quotes.lines.cDescription}

The text printed on the line. The product's name by default; it can be changed.

### Qty {#sales.quotes.lines.dQty}

The quantity. Must be greater than zero. A new quantity takes the price of its quantity tier again, unless you typed the price.

### Unit {#sales.quotes.lines.cUOM}

The unit of the quantity, among the units of the product.

### Price {#sales.quotes.lines.dPrice}

The unit price before the discount. Proposed by the price list; a price you type is kept. Cannot be negative.

### Disc. % {#sales.quotes.lines.dDiscountPct}

The discount of the line, from 0 to 100. Above the approval threshold (15% by default), the quote must be approved before it is sent.

### Taxes {#sales.quotes.lines.cTaxGroup}

The tax group of the line (e.g. QC = GST + QST). Proposed by the customer and the ship-to address.

### Net price {#sales.quotes.lines.dNetPrice}

The unit price after the discount. Calculated by the server.

### Amount {#sales.quotes.lines.dAmount}

Quantity × net price, before taxes. Calculated by the server.

## Totals {#sales.quotes.totals}

The discounts, the subtotal, each tax and the total, as calculated by the server. Each tax is rounded on each line, then added. Example: a net of 1,080.00 gives GST 54.00 and QST 107.73, total 1,241.73. The warnings of the calculation (a line without a price, a quantity of zero) are shown beside the totals.

## Terms and notes {#sales.quotes.terms}

### Payment terms {#sales.quotes.cTermCode}

The payment terms printed on the quote, the customer's by default.

### Delivery terms {#sales.quotes.cDeliveryTerms}

How and when the goods are delivered (e.g. "FOB Montréal, 3 weeks"). Printed.

### Terms and conditions {#sales.quotes.cTermsText}

The conditions of the offer, printed at the end of the PDF.

### Notes to the customer {#sales.quotes.cCustomerNotes}

A message printed on the PDF.

### Internal notes {#sales.quotes.cNotes}

For your team only: never printed nor sent.

## Save {#sales.quotes.save}

**Save** is at the bottom of the quote. If someone else changed the quote since you opened it, the save is refused and a message offers to **Reload** it. On the Free plan, the first save of a new quote uses one quote of the month: when they are all used, a message links to **My plan**.

## Revisions {#sales.quotes.revisions}

The bar above the quote lists its revisions R1, R2 … with their status. **PDF** opens the PDF kept when a revision was sent: old revisions stay available. **Revise** makes the next revision as a draft, with the same lines and prices; the previous one becomes *Superseded* and its acceptance links stop working. **PDF preview** shows the current draft with a DRAFT watermark (not kept).

## Approval {#sales.quotes.approval}

When a line's discount is above the threshold (15% by default, in the sales settings), the quote is *held*: **Submit for approval** sends it to a manager, who **Approves** it or **Rejects** it with a reason (it goes back to draft). Nobody approves their own quote, except the owner of the company. Changing an approved quote cancels the approval. Included in the Team plan and up.

## Send {#sales.quotes.send}

Sends the PDF by e-mail to the contacts you tick and the addresses you type, with the template and your message, in the language of the document. **Mark as sent without e-mail** records the sending (e.g. a quote handed over in person) without an e-mail. In both cases the PDF is kept and the revision becomes *Sent*.

## Accept by hand {#sales.quotes.accept}

Records an acceptance received outside the link: who accepted, on which date, and the evidence (a file such as the customer's e-mail or purchase order, or a note). The evidence is required. Only the current, sent and not expired revision can be accepted.

## Decline {#sales.quotes.decline}

Records that the customer declined the revision, with the reason.

## History {#sales.quotes.events}

The events of the quote, newest first: approval requested, approved, sent (to whom), viewed, accepted, declined, expired, superseded.
