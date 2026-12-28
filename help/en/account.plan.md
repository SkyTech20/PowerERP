# My plan {#account.plan}

The plans of the account on the online service: what they open, their prices, the limits, and your data. Every user can read this page; only an administrator of the account asks for a plan or exports the data, and only its owner closes the account. Nothing is free: without an active plan, only this page and the account administration (users, roles, API keys, audit log) are open.

**Where:** **My plan**, at the bottom of the menu. A module locked in the menu (padlock, *Available in plan …*) opens this page on the plans that would open it.

## Plan of the company and free trial {#account.plan.trial}

The plan of the current company: *Free* or the *Trial* of the Business plan, with the end of the trial, its AI runs and the seats used. On the Free plan, the **owner of the account** (the person who signed up, or whom the owner handed the account to; the others see the owner's name) can start a **free 30-day Business trial**, once per company and without a card (10 seats, 2 warehouses, agents A1 to A6, 30 AI runs for the whole trial). A banner counts down the days and gives a tip on day 7 and a reminder on days 23 and 28 (also sent by e-mail). Without a paid plan at the end, the company goes back to Free: the data stays, the features outside Free become read and export only, and the seats over the Free limit are suspended.

## Seats {#account.plan.seats}

Shown when members of the company have a suspended seat. A suspended member cannot sign in; their data and history are kept, and they come back when the company pays again. The owner of the account always keeps a seat and is the only one who chooses who keeps the others (another administrator reads the list); until the owner chooses, the members who signed in most recently keep the other seats. The owner cannot be switched off, demoted or deleted by another administrator: the owner hands the account to another active administrator first.

### Keeps a seat {#account.plan.keepUserIds}

Check the members who keep a seat (at most the seats of the plan), then **Save the seats**: the others are suspended and signed out.

## My subscriptions {#account.plan.subscriptions}

Each plan of the account with its status, its price, its period and the modules it opens. *Active*: the modules are open. *Payment overdue*: still open for a few days of grace. *Suspended*, *Cancelled*, *Expired*: the modules of the plan are **read only** for 365 days (you can read and export the data, not change it), then locked; the data stays until the account is deleted.

## What your plans open {#account.plan.access}

On the online service: the screens the plan of the company opens, by menu group (in write, then read only), and its limits (seats, branches, warehouses, contacts) with what is used, the same answers as the menu. Over a limit, creating one more is refused with the name of the limit (*A limit of your plan is reached: Seats 1 / 1*). Otherwise: the modules open in write, the read-only ones with the day they stop being readable, and the limits of the plans: how many companies, branches, users and API keys the account uses and may have. Limits add up across the plans. Over a limit (after a plan ended), what exists keeps working; creating a new one is refused (*Your plans' limit is reached*).

## Plans on offer {#account.plan.available}

The plans you can ask for, with the modules they open and their prices (before GST and QST). The plans that open the module you came for are shown first and marked.

### Price {#account.plan.priceId}

How the plan is billed: per month, per year, or another period (a yearly price often has a discount). Pick one, then **Ask for this plan**: the request is sent, we activate the plan and confirm by e-mail. A plan the account already has is marked *Subscribed*.

## Export my data {#account.plan.export}

A zip file with every table of a company (Excel and JSON), prepared in the background and kept 7 days; the list shows the exports and their **Download** button once ready. Always available, even without a plan (Quebec Law 25: your data is yours). One export at a time per account.

### Company {#account.plan.exportCompany}

The company whose data is exported (each company of the account has its own data).

## Hand the account over {#account.plan.owner}

Shown to the owner of the account only. The owner starts the trial, chooses the seats and closes the account; to change who does it, pick another active administrator who signs in with a password and **Hand the account over** (a confirmation is asked). You stay an administrator; only the new owner can hand the account back. Audited.

### New owner {#account.plan.userId}

An active administrator of the account who has chosen a password (an invitation not accepted yet does not count). None in the list: add one in Administration > Users first.

## Close the account {#account.plan.close}

For the **owner of the account** only (the other administrators see who the owner is). The account becomes read only at once, and all its data, every company included, is deleted for good **30 days later**. The administrators get the date by e-mail.

Until that date the owner can still sign in, export the data and choose **Keep the account** here: the account goes on as before and the administrators are told. After it, nothing can be recovered; the billing records and the proofs of acceptance of the policies are kept, as the law requires.

### Your password {#account.plan.password}

Your own password, asked again before the account is closed. A wrong one counts like a refused sign-in.

### Confirmation {#account.plan.confirm}

**Close the account** asks for the exact name of the account (spaces and capitals aside) in a confirmation dialog; a different name is refused under the field.
