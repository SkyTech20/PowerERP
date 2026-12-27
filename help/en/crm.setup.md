# CRM setup {#crm.setup}

The lists the leads use: tags, loss reasons, where the leads come from (sources, mediums, campaigns), and the activity types.

**Where:** **CRM > CRM setup**. A code used by a lead cannot be deleted: make it inactive.

## Tags {#crm.setup.tags}

Free labels put on the leads, used by the filters.

### Code {#crm.setup.cCode}

Short code of the tag. Required. It cannot be changed later.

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

## Assignment {#crm.setup.crmassign}

Who gets a new lead. A lead created without a salesperson goes through the rules in order; the first that matches decides. When no rule matches, the lead stays in its team, else goes to the default team. In a team, the leads go to the active members in turn (round robin), skipping a paused member and a member who reached their capacity (leads in the last 30 days; 0 = no cap). The team must have **Automatic assignment** on (*CRM > Sales teams*). Each assignment is written on the lead's history. A notice at the top names a team or a user of these settings that is no longer active: choose another one. Team plan and above.

### Assign new leads automatically {#crm.setup.crmassign.lEnabled}

Off: new leads keep the salesperson typed (or none).

### Plan an activity for the chosen salesperson {#crm.setup.crmassign.lNotify}

The salesperson gets an activity due today, with a reminder, for each lead given to them (also on a manual reassignment).

### Default team {#crm.setup.crmassign.cDefaultTeam}

The team of a new lead that no rule takes and that has no team.

### Kind {#crm.setup.crmassign.rules.cKind}

**Territory**: the province of the lead (e.g. `QC,NB`). **Source**: its source (e.g. `web`).

### Values {#crm.setup.crmassign.rules.cValue}

The provinces or source codes the rule takes, separated by commas.

### Team {#crm.setup.crmassign.rules.cTeam}

The team the lead goes to; its members share the leads in turn.

### Salesperson {#crm.setup.crmassign.rules.cUser}

A salesperson, chosen in the list when your role can read it (a user name otherwise), who gets every lead of the rule (wins over the team's turn).

### Assign now {#crm.setup.crmassign.team}

Runs the open leads that have no salesperson through the rules (100 at a time, oldest first), for one team or all. The result gives the leads assigned, those with no salesperson available, and those not assigned because of an error. When there are more, **Continue** goes on from where it stopped. A lead can also be reassigned by hand from its form; the change is logged.

## Scoring {#crm.setup.crmscoring}

A score from 0 to 100 on each lead, to work the best ones first. Each rule that matches adds its points (negative points lower it); the sum is kept between 0 and 100. The score is computed again each time the lead is saved or one of its activities is done; **Score every lead again** recomputes all the open leads (a recent-activity rule changes with time). The probability of an opportunity does not change. Team plan and above.

### Kind {#crm.setup.crmscoring.rules.cKind}

**Source**, **Territory** (province), **Expected revenue** (at least an amount), **Recent activity** (an activity done, or the creation, within a number of days), **Field filled in**.

### Values {#crm.setup.crmscoring.rules.cValue}

The sources or provinces of the rule, separated by commas.

### Expected revenue of at least {#crm.setup.crmscoring.rules.dMin}

The rule matches when the expected revenue is at least this amount.

### Within the last (days) {#crm.setup.crmscoring.rules.iDays}

1 to 3650 days.

### Field {#crm.setup.crmscoring.rules.cField}

The field that must be filled in, e.g. the e-mail or the phone.

### Points {#crm.setup.crmscoring.rules.iPoints}

-100 to 100.

## Web form {#crm.setup.crmwebform}

A contact form to paste on your website: each request creates a lead with the source **web** (consent recorded when the box is ticked), assigned by the rules. A retry of the same request creates nothing more. The visitor is never told whether their e-mail is already known. When the contacts of the plan are full, the visitor gets a neutral message, nothing is created, and the administrators get an e-mail (once a day). Team plan and above.

### Form active {#crm.setup.crmwebform.lEnabled}

Off: the form answers "not found". Turning it on the first time makes its token and the code to paste.

### Requests per hour {#crm.setup.crmwebform.iRatePerHour}

1 to 1000. Beyond it (or 20 an hour from one address), requests are refused for the hour. A hidden trap field and, when the platform has one, the Cloudflare Turnstile captcha stop the bots.

### Team of the leads {#crm.setup.crmwebform.cTeam}

Empty: the assignment rules decide. If the team is no longer active or has no open stage, a notice says so; the form still works, and its leads go through the assignment rules without that team.

### Consent text (French) {#crm.setup.crmwebform.cConsentFR}

The text next to the consent box of the French form (1,000 characters at most). Empty: a default text.

### Consent text (English) {#crm.setup.crmwebform.cConsentEN}

The same for the English form.

### Token {#crm.setup.crmwebform.cToken}

Identifies your company's form. **New token** stops the old one at once: paste the new code on your site.

### Address it posts to {#crm.setup.crmwebform.cEndpoint}

Where the form sends its requests.

### Code to paste {#crm.setup.crmwebform.snippet}

The HTML of the form, in French and in English: paste it in a page of your site.
