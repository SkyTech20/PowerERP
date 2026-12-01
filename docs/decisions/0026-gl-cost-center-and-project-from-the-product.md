# 0026 - GL account, cost center and project of a document line from its product; the projects master

- **Status:** Accepted
- **Date:** 2026-12-01
- **Decided by:** user (rules 1 to 5), orchestrator, powererp-developer
- **Refines:** 0024 (the invoice filled from its PO / reception also carries the project), 0017 (the printout does
  not change). Supersedes none.

## Context
The product had `cGLSales`, `cGLPurchase`, `cGLInventory`, `cGLCOGS`, `cCostCenter` (lookup `cc`, `CC1-CC2` or
`CC1`) and `cProject` (free text), and none was used: the GL account and cost center of the supplier invoice and
reception lines were typed by hand, the PO lines had none (only SkyAI data in the JSONB extra), and the sales
invoices had none. There was no list of projects.

## Decision
1. **Projects master** (`projects`, migration 0042): company-scoped, `cCode` (unique ignoring case, never changed),
   `cDesc` (French, required), `cDescEN`, `lActive`; `/api/projects`, lookup `projects` (active ones), screen
   **General Ledger > Projects** (`#/gl/projects`) with its own permission `gl.projects` (migration 0042 gives
   `gl.projects:<action>` to every role with `gl.accounts:<action>`). A project named by a product or by a document
   line (PO, reception, supplier invoice, sales invoice / credit note) is not deleted (reference `project`, 409
   `in_use`). The product's `cProject` must name an existing project (400 `unknown_ref`), saved as the project writes
   it. Migration 0042 creates one project per distinct non-empty project of the products (and of purchase lines whose
   extra held one), ignoring case and spaces (the code of the first in byte order, `COLLATE "C"`, the same on every
   server), description = code, then writes the products and the lines with the project's own code. Data loaded
   without a `projects` key (an older JSON dataset, `lifecycle.load`) gets the projects of its products the same way
   (ledger `after_load`). A product's cost center (`cCostCenter`) also counts as a use of the cost center
   (`cost_center_used`).
2. **Where the line fields live:** real columns, never the JSONB extra (getReceivingDetails.p / getPODetails.p read
   the lines, decision 0025's warning): `purchase_order_lines.gl_account / cc1 / cc2 / project` (new), `project` on
   `reception_lines` and `ap_invoice_lines`, `gl / cc1 / cc2 / project` on `sales_invoices_lines`. A value already in
   the extra is moved to its column by the migration. The feeds keep serializing their fixed key lists
   (`_PO_DETAIL_KEYS`, the ttRcvDetail template): no new key reaches SkyAI.
3. **Defaults** (`ledger/line_accounts.py`, pure; `LineAccounts` service "line_accounts"): a purchase line (PO,
   reception, supplier invoice) takes the product's `cGLInventory` when it is stocked (`lStocked`), else
   `cGLPurchase` (no fallback from one to the other); a sales line `cGLSales`; both the product's cost center
   (`CC1-CC2` split at the first `-` naming an existing cost center) and project. **Only empty fields are filled** (codes typed in
   another case are written as their record writes them: `prj-1` -> `PRJ-1`, also by the AccountingCheck);
   the cost center is one value: `cCC1` + `cCC2` are filled together and only when both are empty. Sources before the
   product: a reception line takes its PO line (first line of the same product); a supplier invoice line its
   reception line, then its PO line; a credit note line the invoice line it credits. These sources are given to the
   fill, never copied as they are: the browser does not copy the PO line's accounts into a reception
   (`receptionLinesFromPo`), and `/api/invoices/billable` passes the reception line as the first source, so an
   account, cost center or project that became inactive is dropped.
   **Cost:** one fill (or one check) reads each account, cost center, project and product once per distinct code,
   whatever the number of lines; the sales invoice fills all its lines in one call with the products its lines
   already read; a screen save of a PO or a reception fills once (`save(..., filled=True)`).
   **Browser:** the cost center is one value there too: a CC1 or CC2 typed while a recalculation is out puts both
   back over the server's answer (`mergeEdits`).
4. **Only usable values are filled**: an account / cost center / project of the product that does not exist or is
   inactive is left out, and so is an account that requires a cost center when the line ends without one. A fill
   therefore never makes a save fail, nor a SkyAI call.
5. **Where it runs** (server, every path): `PurchaseOrderService.save` (screens, apCreatePO.p, replenishment),
   `ReceptionService.save`, `InvoiceService._from_payload` / `add` (screens, apInvoiceWithPO.p / apInvoiceNoPO.p),
   `GET /api/invoices/billable`, and the calculations of the forms (`/calc` of POs, receptions, supplier and sales
   invoices), so the form shows the accounts as soon as the product is picked (the recalculation merges back what was
   typed meanwhile). Sales: `SalesInvoiceService.calc` (on save, check, post and preview). There are no sales orders
   yet; a future generator of invoices gets the fill by saving through the service.
6. **Checks** (`AccountingCheck`, now with the project, 400 `unknown_project`): purchase lines typed on the screens
   (POs now too, receptions, supplier invoices) and sales invoices / credit notes on save, check and post (not the
   preview). The SkyAI paths stay unchecked (their contract: values sent are kept, answers unchanged).
7. **Product without the account:** the line stays empty; the forms list "Lines without a GL account: n" under the
   totals (`totals.noGL` in `form.js`, the sales invoice's totals panel); saving and posting still work.
8. The printed sales invoice does not show the accounts (snapshot of decision 0017 unchanged). The purchase cost
   adjustment (0025) keeps copying the invoice line's `cGL / cCC1 / cCC2` into `purchase_price_variances`.

## Rejected alternatives
- Storing the new line fields in the JSONB `extra`: the extra of reception lines is read by getReceivingDetails.p
  (0025), and the sales lines have none.
- Filling on the client only (a product-defaults endpoint): SkyAI and the replenishment would not get them, and the
  rule would exist twice.
- Refilling a field when the product of the line changes: only empty fields are filled (user rule); the user clears
  the field to get the new product's.
- Filling an account that requires a cost center on a line without one: the save would fail with `cc_required`
  because of a value the user never typed.
- A downgrade that drops the sales line columns silently: it stops (changes nothing) while a sales line holds an
  account, a cost center or a project, like 0041; the purchase lines get theirs back in the extra. **So once sales
  lines have accounts (they get them on every save from now on), the database cannot go back below 0042.** It also
  stops while a project was entered by hand (description other than its code, an English description, inactive):
  the projects an upgrade would make again from the products (description = code, active) are dropped, the others
  would be lost.

## Consequences
- New code that writes PO / reception / supplier invoice lines goes through the services' `save` / `add` to get the
  fill; a new document with accounting lines uses `LineAccounts.fill` (container "line_accounts") and
  `AccountingCheck.lines`.
- New document line tables with accounts must be added to `ledger/repository._document_lines` (references
  `gl_account`, `cost_center`, `project`).
- `cProject` on a product is a reference: importing products with unknown projects fails until the projects exist.
