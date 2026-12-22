# Sales teams {#crm.teams}

The sales teams, their members, and the stages of their pipeline.

**Where:** **CRM > Sales teams**, tabs **Teams** and **Stages**.

## Teams {#crm.teams.list}

Columns: Code, Description, Team leader, Order, Uses leads and Active. A team used by a lead cannot be deleted: make it inactive.

### Code {#crm.teams.cCode}

Short code of the team, e.g. `DIRECT`. Required. It cannot be changed later.

### Order {#crm.teams.iSeq}

The order of the teams in the lists (smallest first).

### Active {#crm.teams.lActive}

An inactive team can no longer be chosen on a lead.

### Uses leads {#crm.teams.lUseLeads}

Checked (the default): what comes in (web form, e-mail) is a lead, to qualify before it enters the pipeline. Unchecked: it is an opportunity in the first stage at once.

### Description (French) {#crm.teams.cDescFR}

The name of the team in French. Required.

### Description (English) {#crm.teams.cDescEN}

The name of the team in English.

### Team leader {#crm.teams.cLeader}

The user name of the leader. A role whose record scope is **Team** sees the leads of the teams it leads or belongs to.

### Monthly target {#crm.teams.dMonthlyTarget}

The revenue aimed at per month, for the reports.

### Team address {#crm.teams.cAlias}

The team's part of the incoming e-mail address (the mail settings): mail sent to it creates leads of this team.

### Automatic assignment {#crm.teams.lAssignEnabled}

The assignment rules share the team's new leads among its members, by their capacity.

## Members {#crm.teams.members}

The salespeople of the team.

### User {#crm.teams.members.cUser}

A user name of the account. Each user once.

### Capacity {#crm.teams.members.iCapacity}

How many leads the assignment rules give the member per 30 days (0: none).

### Paused {#crm.teams.members.lPaused}

Skipped by the assignment rules (vacation, full).

### Active {#crm.teams.members.lActive}

No longer a member, kept for the history.

## Stages {#crm.teams.crmstages}

The columns of the kanban. A stage belongs to one team, or to every team when its team is empty. A stage used by a lead cannot be deleted.

### Code {#crm.teams.crmstages.cCode}

Short code of the stage, e.g. `PROPOSAL`. Required, unique. It cannot be changed later.

### Team {#crm.teams.crmstages.cTeam}

The team whose pipeline shows the stage; empty: every team.

### Order {#crm.teams.crmstages.iSeq}

The order of the columns, smallest first. Put the won stage last.

### Active {#crm.teams.crmstages.lActive}

An inactive stage is no longer shown nor offered.

### Description (French) {#crm.teams.crmstages.cDescFR}

The name of the stage in French. Required.

### Description (English) {#crm.teams.crmstages.cDescEN}

The name of the stage in English.

### Default probability (%) {#crm.teams.crmstages.dDefaultProbability}

The automatic probability of an opportunity in this stage (0 to 100).

### Won {#crm.teams.crmstages.lWon}

Entering this stage wins the opportunity (probability 100); leaving it reopens it. Moving a card into or out of it needs the **Close** permission of the pipeline.

### Folded {#crm.teams.crmstages.lFold}

The column is narrow on the kanban until it is opened (stages rarely used).

### Requirements {#crm.teams.crmstages.cRequirements}

What must be done before moving on, e.g. *Budget confirmed, decision maker met*.
