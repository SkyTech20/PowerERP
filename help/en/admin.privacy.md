# Personal data {#admin.privacy}

What PowerERP keeps on a person, the copy to give them, and how to anonymize it. This screen covers what Quebec's Law 25 (Act respecting the protection of personal information in the private sector) asks of the software. Only the administrator role sees this screen.

**Where:** **Administration > Personal data**.

The ERP keeps personal information on these persons:

- **User:** a user of the ERP (Administration > Users): name, e-mail, user name, language, role, the last sign-in. The user name is also written in the documents the user created, released, posted or signed, and in the audit log with the IP address.
- **Former user:** a user name that is still written in the documents or in the audit log, but whose user was deleted.
- **Customer contact:** a contact of a customer (name, title, phone, e-mail).
- **Ship-to contact:** the contact of a ship-to address of a customer (name, phone).
- **Warehouse manager:** the manager of a warehouse (name, phone, e-mail).
- **Prospect (CRM):** the person of a lead or an opportunity (name, company, e-mail, phones, address, consent), found by its number. Only the leads of the current company are shown: switch the company to search another one.

The customers and the suppliers are businesses: they are not listed. The free texts (comments, notes) are not searched: read them if a person asks.

## Find a person {#admin.privacy.search}

Type 2 characters at least of a name, a user name, an e-mail or a phone. The list shows each person found, the type, where the ERP keeps them (the user name, the customer, the warehouse) and the status. The list shows 200 persons and 200 prospects at most, and says when it is cut. Click **Open the file** to see everything about the person.

## File of the person {#admin.privacy.file}

- **What the ERP keeps:** the fields kept on the person.
- **Where the user name is written:** for a user, the documents that name them (production orders released, invoices posted, steps signed...), with the number of records and their numbers. For a prospect, the notes, history, activities, imported rows and quotes of the lead.
- **Audit log:** the events of the user, and the events whose details name the person (for example the change that created a contact). A contact, a manager or a prospect is recognized by the e-mail or the phone; the name alone counts only in the events of their own record. From the events of other records, the export gives only what is about the person, with the date, the screen and the action. The last 20 are shown.

## Export to Excel {#admin.privacy.export}

A spreadsheet with the whole file: a sheet for the person, one for the documents and one with every audit event (for a prospect, also one with the texts of the notes, history and activities). This is the copy to give a person who asks for their information (Law 25, section 27). The export is in the language of the screen.

## Export (JSON) {#admin.privacy.exportJson}

The same file in JSON, a structured and commonly used format: give it when the person asks for their information to be sent to another organization (portability, in force since September 2024).

## Anonymize {#admin.privacy.anonymize}

Removes the person from the ERP once their information is no longer needed (Law 25, section 23). **This cannot be undone:** export the file first if the person asked for it.

- **User:** must be deactivated first (Administration > Users), and you cannot anonymize yourself. The user name becomes *anon-* and a number everywhere it is written (documents, history, audit log), the name becomes *Anonymized*, the e-mail is emptied, the IP addresses of the user's events are emptied and the password can no longer be used. The user stays in the list of users, inactive.
- **Former user:** the user name is replaced in the documents and the audit log.
- **Customer contact:** the contact is removed from the customer.
- **Ship-to contact** and **warehouse manager:** the name, phone and e-mail are emptied.
- **Prospect (CRM):** the name, company, e-mail, phones, address and other fields of the prospect are emptied. Where the title, the notes, the history and the activities of the lead repeat them, they become *Anonymized*. If the lead came from the web form, **all its notes are erased**, also what your team added: the ERP cannot tell the prospect's message from the rest, so copy what you need first. The web form submission is cleaned too. The number, stage, status, amounts and dates stay, and so does the consent with its date (the proof); the lead is marked as not wanting e-mails. If the lead is linked to a customer, the customer, its contacts and its quotes do not change: anonymize the contact separately (search the person again, both are listed).

  The rows of the imports that made the lead are emptied, and so are the rows of this person in the imports **not confirmed yet** (their e-mail or phone column has this person's, and the row has no other name): they are then refused at the confirmation. In an import of customers, only the contact's cells are emptied. In the row of another person that quotes the e-mail or the phone, only that cell is emptied. A row with **only the same name**, or of an import whose columns are not matched yet, is not changed: the file lists it as *to check*.

### What can stay {#admin.privacy.remains}

A name can be an ordinary word (*Marc*, *Sales*, *Will*). So that nobody else's data is lost, the ERP leaves a text when it is not sure. Read the notes, history and activities of a lead before and after, and correct by hand:

- a detail about the person that does not repeat the fields, a nickname, a first name written in small letters or stuck to another word (*Jean-Marc*, *d'Anne*);
- the person's name, **e-mail or phone** in the notes of **another** record (a customer, another lead, an order), and the name in what the audit log kept of it without the e-mail or the phone;
- an import row or a saved view with only the same name, or the same words in another order (*Roy Anne*); an import row with the person's e-mail or phone under another name (that cell is emptied, the row stays);
- an e-mail or a phone that another record still has (a contact, a customer, a user, another lead): it stays in the copies of that record until it is anonymized too;
- the file you imported, on your computer.

After the anonymization, the screen lists the places where the name, the e-mail or the phone can still be read, with their number (one list for all the persons when you apply the retention rule). A same name can be another person.

The places searched: leads, notes and history, activities, customers with their contacts and addresses, warehouses, users, import rows, saved views, quotes, invoices, purchase orders, receptions, stock movements, production orders, nonconformances, branches, the company's own record and the audit log. The lines of the documents, the other records (suppliers, products, lots) and the files attached are not searched. A name of one word is searched only in the import rows and the saved views: it is too often an ordinary word.

In every case the e-mail and phone of the person are also replaced in what the audit log kept of the changes, unless another record still has them, and the name where it is with one of them or in the changes of the person's own record. The documents themselves (invoices, orders, lots, receptions) stay: they are needed by the tax and food safety rules; only who did them is no longer a person. The anonymization itself is kept in the audit log (event *Anonymize*), without the person's name.

The backups made before keep the old data until they are replaced ([Backups](#admin.backups)).

## Retention {#admin.privacy.apply}

The persons kept longer than the retention rule (see **Retention (months)** below):

- the inactive users whose last activity (sign-in or audit event) is older;
- the contacts and ship-to contacts of the inactive customers with no invoice since.

Review the list (deactivate a customer or a user only when you no longer need them), then click **Anonymize the persons** to anonymize all of them at once. The ERP does not do it by itself: come to this screen at least once a year.

## Privacy policy {#admin.privacy.policy}

What Law 25 asks the company to decide and to publish. Save the fields with **Save**.

### Person in charge {#admin.privacy.cOfficerName}

The person in charge of the protection of personal information. By default it is the person with the highest authority in the company (the president); the job can be delegated in writing.

### Title {#admin.privacy.cOfficerTitle}

The title of the person in charge. Law 25 asks the company to publish the title and the contact details on its website.

### E-mail of the person in charge {#admin.privacy.cOfficerEmail}

Where a person writes to ask for their information, to correct it or to complain.

### Hosted by {#admin.privacy.cHosting}

Who hosts the ERP and its database (for example *Amazon Web Services* or *own server*).

### Hosting region {#admin.privacy.cRegion}

Where the data is (for example *ca-central-1, Montreal*). When it is outside Quebec, Law 25 (section 17) asks for a privacy impact assessment before sending the information there.

### Retention (months) {#admin.privacy.iRetentionMonths}

How long a person is kept after their last activity: 24 months by default (from 1 to 600). The **Retention** list uses it. Do not go below what other rules ask: the food traceability records (SFCR) are kept 2 years, and the tax records 6 years (the documents stay, only the persons are anonymized).
