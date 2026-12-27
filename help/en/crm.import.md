# Import {#crm.import}

Brings customers, customer contacts or leads from a CSV or Excel file into the ERP, in three steps: the file, the preview (nothing is written yet), the confirm. Needs the **CRM advanced** feature of the plan (Team and up).

**Where:** **CRM > Import**.

## Content {#crm.import.kind}

**Customers**, **Customer contacts** (each row names its customer by its external ID or its code) or **Leads**.

## File {#crm.import.file}

A CSV file (separated by `;`, `,` or a tab; UTF-8, Windows-1252 or the Unicode text of Excel) or an Excel file (.xlsx, the first sheet). The first row names the columns. 5 MB and 10,000 rows at most.

## The columns {#crm.import.mapping}

Each column goes to a field, guessed from its name (English or French: *Nom*, *Courriel*, *ID externe*, *NEQ*...). Choose another field or **(do not import)**, then **Apply the columns**: the preview is computed again. The **Name** is required; a field cannot have two columns.

## The preview {#crm.import.preview}

Every row is planned, and nothing is written yet:

- **Create**: a new record.
- **Update**: the same **external ID** (or the same customer code) as an existing record: that exact record is updated. An empty cell never erases a value.
- **Possible duplicate**: a new record that looks like an existing one (a similar name, the same e-mail, phone or NEQ). It is created and flagged in **CRM > Duplicates** for review: it is never merged by itself.
- **Error**: the row is not written (a missing name, a bad e-mail, the same external ID twice in the file, a title over 200 characters...). Fix the file and import it again.

A role that does not see every record (**Records seen** in **Administration > Roles**) cannot update one it does not see: the row is an error, not found, and a possible duplicate it does not see is not named.

Click a figure to show only those rows.

## Confirm {#crm.import.create}

Writes the rows of the preview. A row refused at that moment becomes an error row; the others are kept. An import confirmed twice writes nothing the second time.

On the Free plan, an import that would pass the limit of 100 active contacts writes nothing: the message says how many can still be added.

## Recent imports {#crm.import.recent}

The last imports, with their result. **Open** shows the rows of one. You see your own imports only; a role that sees all the records sees everybody's.
