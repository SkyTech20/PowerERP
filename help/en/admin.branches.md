# Branches {#admin.branches}

The places of business (établissements) of each company: another address of the same company, with the same business number. Documents, warehouses and stock movements belong to a branch; a user may work in some branches only (see [Users](#admin.users.companies)). For the administrators of the account.

**Where:** **Administration > Branches**. The subtitle shows how many branches the plans allow.

## List {#admin.branches.list}

Columns: Company, Code, Name, City, Document prefix, Main and Status. **New** creates a branch (refused over the limit of the plans: *Your plans' limit is reached*).

## General {#admin.branches.general}

### Company {#admin.branches.companyId}

The company of the branch. Required; it cannot be changed later.

### Code {#admin.branches.code}

Short code of the branch, unique in its company. Required; it cannot be changed later.

### Name {#admin.branches.name}

The name of the branch (shown in the switcher of the top bar). Required.

### Document prefix {#admin.branches.docPrefix}

Up to 6 capital letters or digits put in front of the numbers of the documents made in this branch (`MTL-PO000123`). The numbering stays the company's: one series without gaps per company, as the rules in Canada and Quebec ask.

### Time zone {#admin.branches.timezone}

The time zone of the business day in this branch. Empty: the company's.

### Main branch {#admin.branches.isMain}

One per company: the head office. It cannot be deactivated (*The main branch of a company stays active*).

### Active {#admin.branches.active}

Unchecked: nobody can work in the branch any more; its documents stay. Reactivating counts in the limit of the plans.

## Address {#admin.branches.address}

The address printed on the documents of the branch (the legal identity stays the company's).

### Address {#admin.branches.address1}

First line of the address.

### Address (line 2) {#admin.branches.address2}

Second line of the address.

### City {#admin.branches.city}

The city.

### Province {#admin.branches.province}

The province or territory.

### Postal code {#admin.branches.postalCode}

The postal code.

## Delete {#admin.branches.delete}

Deletes a branch that has no document nor warehouse (else *in use*: deactivate it instead).
