# Purchase price variance {#ap.ppv}

What the posted supplier invoices billed at another price than their receptions put in the stock. When an invoice becomes *Posted* (or arrives posted from SkyAI), each line with an item and a reception number of a reception already in the stock is compared with the unit cost that reception put in the stock. The part of the quantity still on hand absorbs the difference in the product's average cost; the rest, the goods already gone, is the purchase price variance listed here, for the accounting. For a product at standard cost, the standard cost never changes: all the difference is a variance. The screen is read only.

**Where:** **Accounts Payable > Purchase price variance**. It needs the *View* permission of the screen.

## From {#ap.ppv.from}

The first invoice date of the period (30 days ago by default).

## To {#ap.ppv.to}

The last invoice date of the period (today by default). Empty: no limit.

## Supplier {#ap.ppv.supplier}

Only the invoices of this supplier. Empty: all the suppliers.

## Columns {#ap.ppv.columns}

One line per posted invoice line on one reception line (an invoice line on two reception lines of the same item gives two lines). Every line with a price difference is listed, whether the stock absorbed it, it is a variance, or both.

- **Invoice date**, **Invoice number** (click it to open the invoice) and **Supplier code.**
- **Reception:** the reception and its line.
- **Item:** the product; *Standard* for a product at standard cost.
- **Qty:** the quantity of the invoice line on this reception line.
- **Received cost:** the unit cost the reception put in the stock (company currency).
- **Invoiced cost:** the unit cost of the invoice in the company currency (with the reception's exchange rate when the invoice is in the reception's currency). It becomes the product's last cost.
- **Difference:** (invoiced cost - received cost) × quantity.
- **Absorbed by the stock:** the part of the difference added to the stock value (the quantity still on hand × the unit difference).
- **Price variance:** the difference less what the stock absorbed.
- **GL / CC:** the GL account and cost centers of the invoice line.

The totals at the bottom add up the lines shown.

## Reason (stock value variances) {#ap.ppv.kind}

The second table, **Stock value variances**, lists what the stock movements of the period are worth and the value of the stock did not take. It follows the dates above (here the date of the movement), not the supplier. The list **Reason** keeps one of them:

- **Cost other than the standard:** goods came in at another cost than the standard cost of the product. 100 units bought at 8.00 with a standard cost of 5.00 enter the stock for 500.00: the variance is 300.00.
- **Receipt into negative stock:** goods that had already gone out, at an estimated cost, came in at another cost.
- **Standard cost changed** and **Costing method changed** on a product with stock on hand: the value of that stock changed, without a movement.

**Variance** = value of the movement - change of the stock value. Above zero, more was paid than what the stock shows; below zero, less. For each product, the values of its movements less its variances give the change of its stock value.

It is not the purchase price variance of the first table, which compares the invoice with the reception: an amount is never in both. The variances are recorded since this feature exists; the earlier movements have none.

## Export {#ap.ppv.export}

**Export (CSV)** downloads the lines of the filters as a CSV file (comma separated), each table with its own button; the first with more columns: the costing method, the invoice price and currency, the exchange rate, the quantity on hand and the stock movement.

## How the variance is calculated {#ap.ppv.rules}

- The price billed is the line's amount divided by its quantity (so a price typed with 4 decimals counts in full). When the amount billed equals, to the cent, what the reception booked (e.g. 12.35 billed for 12.3456 received), there is no difference.
- An item at standard cost without a standard cost is treated like a moving-average item.
- The invoice must be in the company currency or in the reception's currency; in another currency the line is not adjusted.
- The quantity of an invoice line is taken on the reception lines of its item in their order, each up to what it received less what other invoices already adjusted; a quantity beyond that is not adjusted.
- An invoice line without a reception number, whose reception did not receive its item, or whose reception is not in the stock yet, is not adjusted at posting.
- Invoices posted before this feature left no record of what they billed: their quantities are not deducted when a later invoice of the same reception line is adjusted. A reception put in the stock after its invoice was posted is adjusted then.
- Every adjustment is a *Value adjustment* stock movement (no quantity) in **Inventory > Stock movements**, document *Invoice* and the invoice's number. It is not on the stock card, which lists quantities.
- *Posted* is final: marking the invoice *Paid* adjusts nothing again.
