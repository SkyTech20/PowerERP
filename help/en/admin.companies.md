# Companies {#admin.companies}

The legal entities of the account (an operating company and its holding, for instance). Each company keeps its **own** data: suppliers, customers, items, documents and numbers are never shared between companies. You work in one company and one branch at a time, chosen in the top bar. For the administrators of the account.

**Where:** **Administration > Companies**. The subtitle shows how many companies the plans allow.

## List {#admin.companies.list}

Columns: Code, Name, Legal name, NEQ, Province and Status. **New** creates a company (refused over the limit of the plans: *Your plans' limit is reached*). A new company gets a main branch.

## Company {#admin.companies.identity}

### Code {#admin.companies.code}

Short code of the company, unique in the account. Required; it cannot be changed later.

### Name {#admin.companies.name}

The name shown in the app (the switcher, the lists). Required.

### Legal name {#admin.companies.legalName}

The name registered with the governments, printed on the documents.

### Active {#admin.companies.active}

Unchecked: nobody can work in the company any more; its data stays.

## Registration numbers {#admin.companies.registration}

Spaces and dashes are ignored; a number in the wrong format shows a warning and is refused on save.

### Business number (BN) {#admin.companies.bn}

The 9 digits given by the Canada Revenue Agency.

### GST / HST number {#admin.companies.gstNumber}

The business number, `RT` and 4 digits (`123456789RT0001`).

### QST number {#admin.companies.qstNumber}

The Revenu Québec number: 10 digits, `TQ` and 4 digits (`1234567890TQ0001`).

### Quebec enterprise number (NEQ) {#admin.companies.neq}

The 10 digits of the Registraire des entreprises du Québec.

## Settings {#admin.companies.settings}

### Province {#admin.companies.province}

Where the company is established.

### Currency {#admin.companies.currency}

The currency of the company's books: CAD.

### Time zone {#admin.companies.timezone}

The time zone of the business day (today, due dates). Empty: the server's. A branch may have its own.
