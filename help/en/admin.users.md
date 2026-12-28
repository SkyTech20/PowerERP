# Users & security {#admin.users}

The people who can sign in to PowerERP, and the role of each one. The role decides which screens and buttons the user has: see [Roles](#admin.roles). Only the administrator role sees this screen.

**Where:** **Administration > Users & security**.

## List {#admin.users.list}

Columns: Username, Full name, Email, Role, Language, Status, Last sign-in and Locked (a user locked after too many failed sign-ins).

Filters: Role and Status. **New** creates a user.

## General {#admin.users.general}

### Username {#admin.users.username}

The name typed to sign in. Required, and unique (capital letters do not matter: `Marie` and `marie` are the same user). It cannot be changed later. The names the ERP writes itself are refused: `system`, `api`, `agent` and any name starting with `agent:` (the [API keys](#admin.agentKeys)).

### Full name {#admin.users.name}

The name of the person. Required.

### Email {#admin.users.email}

E-mail of the person. For information only.

### Role {#admin.users.role}

The role of the user: what the user can open and do. Required. The list shows only the active roles. A user has one role; to give someone different access, create another role for that person in **Administration > Roles**.

There must always be at least one active user with the administrator role: the system refuses to change the role of the last one (*There must be at least one active administrator*).

### Language {#admin.users.lang}

English or Français: the language of the screens when this user signs in. The user can still switch with the **EN** / **FR** button.

### Active {#admin.users.active}

Unchecked: the user can no longer sign in. The last active administrator who can sign in (with a password) cannot be made inactive.

### Every company and branch {#admin.users.allCompanies}

Shown when the account has companies and branches (Administration > [Companies](#admin.companies)). Checked: the user works in every company and branch of the account; the administrators always do. Unchecked: the user is a **sub-user**, who works only where the section *Companies and branches* says.

## Companies and branches {#admin.users.companies}

Where a sub-user works. Check at least one company (else *This field is required*); inside a checked company, check the branches the user works in, or none for every branch of that company. The user never sees the other companies and branches: not in the switcher of the top bar, not in any list. Every user counts in the users limit of the plans (see [My plan](#account.plan)).

## Password {#admin.users.passwordSection}

### New password {#admin.users.password}

At least 10 characters, not the user name nor one character repeated. Required for a new user. On the online service a new user is **invited** instead: the field is not shown, the user receives an e-mail at the address of the form (then required) and chooses a password from it. When changing a user, leave it empty to keep the current password. Each user can also change their own password in **My account**.

A user created by an [API key](#admin.agentKeys) has **no password** (badge *No password* in the list, a notice on the form): nobody can sign in with that user name until an administrator sets a password here. An API key can never set or change a password, nor create or change an administrator.

## When a change counts {#admin.users.when}

The server applies the new role at once, on every operation. The menu and the buttons of the user change when the user reloads the page or signs in again.

## Unlock {#admin.users.unlock}

After 5 failed sign-ins in a row, an account is locked for 15 minutes: the user sees *Too many failed sign-ins* and cannot sign in, even with the right password. The list shows *Locked*, and the user's form a yellow notice with the time it ends. **Unlock** lets the user sign in at once (for instance after you gave a new password). Every lockout and unlock is in the [Audit log](#admin.audit).

## Delete {#admin.users.delete}

Deletes the user. You cannot delete your own user, nor the last administrator who can sign in (an administrator without a password does not count). For someone who leaves, unchecking *Active* is enough and keeps the user on record.
