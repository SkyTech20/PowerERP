# CRM setup {#crm.setup}

The lists the leads use: tags, loss reasons, where the leads come from (sources, mediums, campaigns), and the activity types.

**Where:** **CRM > CRM setup**. A code used by a lead cannot be deleted: make it inactive.

## Tags {#crm.setup.tags}

Free labels put on the leads, used by the filters.

### Code {#crm.setup.cCode}

Short code of the tag. Required. It cannot be changed later.

### Colour {#crm.setup.iColor}

A colour number, 0 to 11.

### Active {#crm.setup.lActive}

An inactive tag is no longer offered.

### Description (French) {#crm.setup.cDescFR}

The name in French. Required.

### Description (English) {#crm.setup.cDescEN}

The name in English.

## Loss reasons {#crm.setup.crmlost}

Why a sale is lost, e.g. *Price*, *Timing*, *Competitor*. Required when an opportunity is marked lost.

### Code {#crm.setup.crmlost.cCode}

Short code of the reason. Required.

### Active {#crm.setup.crmlost.lActive}

An inactive reason can no longer be chosen.

### Description (French) {#crm.setup.crmlost.cDescFR}

The reason in French. Required.

### Description (English) {#crm.setup.crmlost.cDescEN}

The reason in English.

## Sources {#crm.setup.utmsources}

Where the leads come from, e.g. *Website*, *LinkedIn*, *Referral*.

### Code {#crm.setup.utmsources.cCode}

Short code. Required.

### Active {#crm.setup.utmsources.lActive}

No longer offered when inactive.

### Description (French) {#crm.setup.utmsources.cDescFR}

The name in French. Required.

### Description (English) {#crm.setup.utmsources.cDescEN}

The name in English.

## Mediums {#crm.setup.utmmediums}

How the leads come, e.g. *Form*, *E-mail*, *Trade show*.

### Code {#crm.setup.utmmediums.cCode}

Short code. Required.

### Active {#crm.setup.utmmediums.lActive}

No longer offered when inactive.

### Description (French) {#crm.setup.utmmediums.cDescFR}

The name in French. Required.

### Description (English) {#crm.setup.utmmediums.cDescEN}

The name in English.

## Campaigns {#crm.setup.utmcampaigns}

The marketing campaigns that bring leads, e.g. *Fall 2026*.

### Code {#crm.setup.utmcampaigns.cCode}

Short code. Required.

### Active {#crm.setup.utmcampaigns.lActive}

No longer offered when inactive.

### Description (French) {#crm.setup.utmcampaigns.cDescFR}

The name in French. Required.

### Description (English) {#crm.setup.utmcampaigns.cDescEN}

The name in English.

## Activity types {#crm.setup.acttypes}

The kinds of follow-ups: Call, Meeting, To-do, E-mail, Deadline are there from the start.

### Code {#crm.setup.acttypes.cCode}

Short code of the type, e.g. `CALL`. Required.

### Category {#crm.setup.acttypes.cCategory}

To-do, call, meeting, e-mail, deadline or document.

### Active {#crm.setup.acttypes.lActive}

An inactive type can no longer be chosen.

### Description (French) {#crm.setup.acttypes.cDescFR}

The name in French (the summary of an activity planned without one). Required.

### Description (English) {#crm.setup.acttypes.cDescEN}

The name in English.

### Delay (days) {#crm.setup.acttypes.iDelayDays}

The default due date of a new activity of this type: today (or the previous due date) plus this many days.

### Delay from {#crm.setup.acttypes.cDelayFrom}

**Today**, or **The previous due date** (for the next activity of a chain).

### Next activity {#crm.setup.acttypes.cNextType}

The type planned by itself when an activity of this type is done (e.g. a call followed by an e-mail).

### Assigned by default to {#crm.setup.acttypes.cDefaultUser}

A user name; empty: whoever plans the activity.
