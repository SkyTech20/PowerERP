# Duplicates {#crm.duplicates}

The possible duplicates flagged by the imports and by **Look for duplicates**, for review. Nothing is merged by itself: you decide, pair by pair. Needs the **CRM advanced** feature of the plan (Team and up).

**Where:** **CRM > Duplicates**.

## Records {#crm.duplicates.kind}

**Customers** or **Leads**.

## Status {#crm.duplicates.status}

**To review** (the default), **Not a duplicate**, **Merged** or **All**.

## The list {#crm.duplicates.list}

The two records, why they look alike (name, e-mail, phone, NEQ) and what flagged them (an import or a scan). You see only the pairs whose two records you may see.

## Look for duplicates {#crm.duplicates.edit}

Compares the active customers and flags the new pairs. A pair marked **Not a duplicate** is not flagged again.

## Not a duplicate {#crm.duplicates.dismiss}

The two records are different: the pair leaves the review list.

## Merge {#crm.duplicates.merge}

Two customers only. Choose the **customer kept**: it keeps its code, its id and its history. For each field that differs, choose the value kept. The preview shows what moves to the customer kept (contacts, ship-to addresses, leads, activities, messages, open quotes, draft invoices) and what stays (the issued invoices and the quotes already sent never change). The open quotes keep their prices and their place of delivery; their taxes are recalculated for the customer kept, and an approved quote whose amounts change is a draft again.

The merge is done in one step: the other customer is archived and points to the customer kept (*Merged into*), the merge is written on both records and in the audit log. An import with the external ID of the merged customer updates the customer kept. When a customer was changed since the preview, the merge is refused: open it again.
