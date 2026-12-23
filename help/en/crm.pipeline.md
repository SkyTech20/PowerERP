# Pipeline {#crm.pipeline}

The leads and the opportunities of the sales teams. A **lead** is a contact that came in (a web form, an e-mail, a trade show) and is not qualified yet; an **opportunity** is a sale being worked on, in a stage of its team's pipeline. Qualifying a lead turns it into an opportunity: it keeps its number, its history and its activities.

**Where:** **CRM > Pipeline**. The **Kanban** shows the open opportunities by stage; the **List** shows every lead and opportunity, with filters.

## The kanban {#crm.pipeline.board}

One column per stage of the team, in the order of the stages (**CRM > Sales teams**, tab **Stages**). Each column shows how many opportunities it holds and their expected revenue, **per currency** (amounts in different currencies are never added together); hold the mouse over the total to see the weighted revenue (each revenue × its probability). A card shows the title, the company, the expected revenue, the probability, the priority (stars), the expected close date and the owner. Click a card (or press Enter on it) to open it.

The won stage stays empty: a won opportunity leaves the kanban (find it in the list, status *Won*). A **folded** stage is drawn as a narrow column: click its arrow to open it.

## Moving a card {#crm.pipeline.move}

Drag a card to another column, or, from the keyboard, put the focus on the card (Tab) and press **Shift + right arrow** (next stage) or **Shift + left arrow** (previous stage). The probability becomes the default probability of the new stage, unless it was typed by hand.

Moving a card **into a won stage wins** the opportunity, and moving one **out of a won stage reopens** it. Both need the **Close** permission of this screen (Administration > Roles): without it the columns that would need it are dimmed while you drag, the move is refused and a message says why. On a phone, open the opportunity and click its stage in the stage bar.

## Team {#crm.pipeline.team}

The pipeline of one team (its stages and the stages of every team), or of all teams together.

## Everyone / Mine {#crm.pipeline.salesperson}

**Mine** shows only the opportunities you own (you are their owner). In the list, type a user name to see that user's leads.

## The list {#crm.pipeline.list}

Every lead and opportunity, 25 per page, newest first. Click a line to open it. The filters can be combined.

## Search {#crm.pipeline.search}

Finds the leads whose title, company, contact, e-mail or phone holds the text.

## Type {#crm.pipeline.type}

Leads only, or opportunities only.

## Stage {#crm.pipeline.stage}

The leads in one stage.

## Status {#crm.pipeline.status}

Open, won or lost.

## Archived {#crm.pipeline.active}

A lost lead is archived. **Active** (the default) hides them; **Archived** shows only them.

## Tags {#crm.pipeline.tag}

The leads that carry one tag.

## Sort {#crm.pipeline.sort}

The order of the list: newest, oldest, title, expected revenue, expected close, stage, priority or owner.

## A lead or an opportunity {#crm.pipeline.form}

Open one from the kanban or the list; **New** creates one (from the **+** of a column: an opportunity in that stage). Click **Save** to keep the changes. A won or lost one is read only: click **Restore** to change it again.

### Title {#crm.pipeline.cName}

What is being sold, e.g. *ERP for 3 plants*. Required.

### Type {#crm.pipeline.cType}

**Lead** (to qualify) or **Opportunity** (in the pipeline at once). Chosen when it is created; a team that does not use leads makes it an opportunity.

### Priority {#crm.pipeline.cPriority}

0 to 3 stars. The kanban shows the cards with the most stars first.

### Team {#crm.pipeline.cTeam}

The sales team that works on it. Its stages are the stages of this team and the stages of every team.

### Stage {#crm.pipeline.cStage}

The stage of a new opportunity (empty: the first stage of its team). After that the stage changes from the stage bar or the kanban.

### Stage bar {#crm.pipeline.stagebar}

The stages of the opportunity's team: the current one is highlighted. Click another stage to move it there (the same rules as on the kanban: a won stage needs the **Close** permission).

### Owner {#crm.pipeline.cSalesperson}

The user name of the salesperson in charge. Empty: nobody yet. A role limited to its own records sees the leads it owns and the leads nobody owns.

### Tags {#crm.pipeline.tags}

Free labels (CRM setup, tab **Tags**), e.g. *Manufacturing*, *Large account*. Used by the filters of the list.

### Customer {#crm.pipeline.cCustomer}

An existing customer. Empty for a prospect: fill in the company and the contact below.

### Company {#crm.pipeline.cPartnerName}

The name of the prospect's company (filled with the customer's name when a customer is chosen).

### Contact {#crm.pipeline.cContactName}

The person you are talking to.

### Title (Mr., Ms.) {#crm.pipeline.cTitle}

How to address the contact.

### Job position {#crm.pipeline.cFunction}

The contact's position, e.g. *Plant manager*.

### Language {#crm.pipeline.cLang}

The language of the documents and e-mails sent to the contact (French when empty).

### E-mail {#crm.pipeline.cEmail}

The contact's e-mail. Used to find the duplicates.

### Phone {#crm.pipeline.cPhone}

The contact's phone.

### Mobile {#crm.pipeline.cMobile}

The contact's mobile.

### Website {#crm.pipeline.cWebsite}

The company's website.

### Address {#crm.pipeline.cAddress1}

The street address of the prospect.

### Address (line 2) {#crm.pipeline.cAddress2}

Suite, unit, building.

### City {#crm.pipeline.cCity}

The city.

### Province {#crm.pipeline.cProvince}

The province or state.

### Postal code {#crm.pipeline.cZipCode}

The postal or ZIP code.

### Country {#crm.pipeline.cCountry}

The country code, e.g. `CA`.

### Expected revenue {#crm.pipeline.dExpectedRevenue}

The amount the sale should bring. Cannot be negative.

### Currency {#crm.pipeline.cCurrency}

The currency of the expected revenue; empty: the company's currency. The totals of the kanban are given per currency.

### Probability (%) {#crm.pipeline.dProbability}

The chance of winning, 0 to 100. Automatic: the default probability of its stage. Typed by hand, it stays as typed when the stage changes; **Back to automatic** puts the stage's probability back. A won opportunity is at 100, a lost one at 0.

### Expected close {#crm.pipeline.dExpectedClose}

When the sale should be signed (the forecast).

### Source {#crm.pipeline.cSource}

Where the lead comes from, e.g. *Website* (CRM setup, tab **Sources**).

### Medium {#crm.pipeline.cMedium}

How it came, e.g. *Form*, *E-mail*, *Trade show* (tab **Mediums**).

### Campaign {#crm.pipeline.cCampaign}

The marketing campaign that brought it (tab **Campaigns**).

### Referred by {#crm.pipeline.cReferredBy}

Who recommended the prospect (free text).

### Consent {#crm.pipeline.cConsent}

Canada's anti-spam law (CASL): **Express** (the person agreed in writing to receive e-mails), **Implied** (an existing business relationship, limited in time) or **None**.

### Consent date {#crm.pipeline.dConsentDate}

When the consent was given (the proof of consent).

### Does not want e-mails any more {#crm.pipeline.lOptOut}

The person asked to receive no more commercial e-mails: none is sent to them.

### Description {#crm.pipeline.cNotes}

An internal description. Exchanges are better written as notes in the history.

## Qualify {#crm.pipeline.convert}

Turns a lead into an opportunity: choose its team, its owner and, if it is already one, the customer. It enters the first stage of its team. Needs the **Qualify** permission.

## Won / Lost / Restore {#crm.pipeline.close}

- **Won** closes the opportunity as won: it goes to the won stage of its team, probability 100.
- **Lost** asks for the **loss reason** (always required: the win / loss reports use it, CRM setup tab **Loss reasons**) and a note. The lead is archived, probability 0.
- **Restore** reopens a won or lost one (a won one goes back to the first stage of its team). An opportunity won by a sales order stays won.

These need the **Close** permission.

## Delete {#crm.pipeline.delete}

Deletes the lead with its history and its activities. An opportunity won by a sales order cannot be deleted.

## Next action {#crm.pipeline.next}

The open activity due first (its type and due date), and **Plan an activity**.

## Activities {#crm.pipeline.activities}

The follow-ups of the lead: calls, meetings, to-dos, each with its due date, its reminder and the user it is assigned to. An overdue one of yours is on a red background. **Done** asks for a feedback that is kept in the history; **Cancel activity** keeps it as cancelled. See [Activities](#crm.activities).

## History {#crm.pipeline.timeline}

What happened, newest first: the notes, the e-mails, the changes of the main fields (stage, owner, revenue, probability, status...), the activities with their feedback, and who created, edited, moved, qualified, won, lost or restored it (from the audit log). **Older** shows the next page.

## Note {#crm.pipeline.note}

Write an internal note and click **Post**: it is added to the history with your name and the time.

## Saved views {#crm.pipeline.views}

A view keeps the filters, the sort and the columns of the list (on the kanban: the team and **Everyone / Mine**) under a name. Choose it in **View** to put them back at once. **Save view** saves what is on the screen now (choose the columns of the list there); **Update** writes the current screen into the chosen view; the bin deletes it. **Open the pipeline with this view** makes it the view the pipeline opens with the first time.

A view is yours only. A user whose role has **Shared views** (Administration > Roles, Pipeline) can **share** a view with the whole company or with the members of one sales team; the others see it under *Company views* or *My teams' views* and cannot change it.

## Related {#crm.pipeline.related}

What goes with this lead: its customer (with a link to the customer's file when your role opens it), the customer's contacts (the primary one first), the customer's other open opportunities with their value and weighted value **per currency** (for a prospect: the open opportunities of the same e-mail), the open and overdue activities, and the customer's invoices when your role opens **Sales invoices**.

## Possible duplicates {#crm.pipeline.duplicates}

Other leads that look like this one (same e-mail, phone or a close name). Click the badge to see them, and a name to open it.

The list and the kanban show the same badge on a lead that has possible duplicates still to review (plans with the advanced CRM).

## Create a quote {#crm.pipeline.createQuote}

On an open opportunity with a customer, when your role creates quotes (Sales > Quotes): makes a draft quote for the customer, linked to the opportunity, and opens it. Without a customer, choose one and save first. On the Free plan a quote counts in the 10 quotes of the month when it is saved for the first time.

## Quotes {#crm.pipeline.quotes}

The quotes made from this opportunity, newest first: their number, status and total. Click a number to open the quote. The list is hidden when your role does not open the quotes.
