# System settings {#admin.settings}

The company profile printed on the invoices and the other documents. Only the administrator role sees this screen.

A company cannot empty its data nor load the demo data again from here: the example data is chosen once, in the onboarding of a new company, and the backups are made by the PowerERP platform.

**Where:** **Administration > System settings**.

## Company profile {#admin.settings.company}

Everything here is printed at the top of the invoices and credit notes. **Save** keeps the changes; they count for the next printouts, including those of invoices already posted.

### Logo {#admin.settings.cLogo}

The company logo, printed at the top left of the invoices and credit notes and at the top of the *Summary* sheet of the traceability spreadsheet (**Production > Traceability > Export to Excel**).

- **Choose an image…** picks a PNG, JPEG, GIF or WebP file of 5 MB at most. It is saved at once (no need to press **Save**) and shown in the box.
- A big image or a phone photo is made smaller automatically (600 × 240 pixels at most, the proportions are kept), so the invoices stay light.
- A wide logo on a white or transparent background prints best.
- **Change the logo…** replaces it; **Remove the logo** prints the documents without one again.

### Name {#admin.settings.cName}

The usual name of the company. Required.

### Legal name {#admin.settings.cLegalName}

The registered name. When filled in, it is the one printed on the invoice.

### Address line 1 {#admin.settings.cAddress1}

Address of the company on the invoice. The same goes for the fields below.

### Address line 2 {#admin.settings.cAddress2}

Second line of the address.

### City {#admin.settings.cCity}

City of the company.

### Province / State {#admin.settings.cProvince}

Province of the company (for example QC).

### Postal code {#admin.settings.cZipCode}

Postal code of the company.

### Country {#admin.settings.cCountry}

Country of the company.

### Phone {#admin.settings.cPhone}

Printed under the address.

### E-mail {#admin.settings.cEmail}

Printed under the address.

### Website {#admin.settings.cWebsite}

Printed under the address.

### Quebec enterprise number (NEQ) {#admin.settings.cNEQ}

The Quebec enterprise number, printed next to the tax numbers.

### Invoice numbers start at {#admin.settings.iInvoiceStart}

The first invoice number. Empty or 0 starts at 1. With 1001, the next invoice posted gets 1001. It only counts from now on: invoices already posted are not renumbered.

### Currency (costs and stock) {#admin.settings.cCurrency}

The company's currency, a code of 3 letters (CAD by default). The costs and the stock values are in this currency: a reception in another currency needs its exchange rate to go into the stock.

### Supplier invoice price tolerance (%) {#admin.settings.dMatchTolerancePct}

How far, in percent, the unit price of a supplier invoice line may differ from the price of its purchase order line (3-way match). Beyond it the invoice is saved with a warning but cannot be posted. From 0 to 100; 2 by default.

### Default tier list {#admin.settings.cDefaultTierList}

The code of the price list of kind *Tier* (**Sales > Price lists**) that gives the quantity tiers of the customers without a *Tier list* of their own. Empty: none.

### Invoice note (French) {#admin.settings.cInvoiceNoteFR}

Text at the bottom of the invoice for French-speaking customers (for example payment conditions, bank details, thanks).

### Invoice note (English) {#admin.settings.cInvoiceNoteEN}

The same for English-speaking customers.

### Tax registration numbers {#admin.settings.taxNumbers}

The GST / HST and QST numbers are not typed here. They come from the tax codes in **Administration > Taxes** (the registration number of each tax) and are shown here only to check them.
