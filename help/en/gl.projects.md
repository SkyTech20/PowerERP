# Projects {#gl.projects}

The projects of the accounting, like the GL accounts: a contract, a site, a job. A **product** names its project (tab **Taxes and accounting**), and each **document line** names one too: purchase order, reception, supplier invoice, sales invoice and credit note. With the GL account and the cost center, it says what an amount is, who spends it and for which project.

When a line gets a product, its empty **Project** takes the product's one (a project typed on the line is kept). The same goes for the GL account and the cost center.

**Where:** **General Ledger > Projects**. A role needs the permission of this screen; it is separate from the GL accounts.

## List {#gl.projects.list}

Columns: Code, Description (in the language of the screen) and Active. Filter: Active. **New** creates a project. A project still named by a product or a document line cannot be deleted: make it inactive instead.

### Code {#gl.projects.cCode}

Code of the project, as in the accounting system (for example `P-2026-01`). Required, unique (ignoring case). It cannot be changed later.

### Active {#gl.projects.lActive}

Unchecked: the project is kept (its history stays) but is no longer proposed in the lists, and a product or a new line can no longer use it.

### Description (French) {#gl.projects.cDesc}

Name of the project in French. Required. It is the one shown when the English one is empty.

### Description (English) {#gl.projects.cDescEN}

Name of the project in English, shown when the screen is in English.
