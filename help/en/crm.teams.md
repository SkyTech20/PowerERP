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

An inactive team can no longer be chosen. The leads it already has keep it.

### Uses leads {#crm.teams.lUseLeads}

Checked (the default): what comes in (web form, import) is a lead, to qualify before it enters the pipeline. Unchecked: it is an opportunity in the first stage at once.

### Description (French) {#crm.teams.cDescFR}

The name of the team in French. Required.

### Description (English) {#crm.teams.cDescEN}

The name of the team in English.

### Team leader {#crm.teams.cLeader}

The leader, chosen in the list of users. The leader counts as a member of the team: a role whose **Records seen** is **Team** sees the leads of the teams its user leads or belongs to, besides that user's own leads and the leads nobody owns.

### Automatic assignment {#crm.teams.lAssignEnabled}

Checked: the new leads of the team that have no salesperson go to its active members in turn, skipping the paused ones and those who reached their capacity. The assignment itself is turned on in **CRM > CRM setup**, tab **Assignment** (plans with the advanced CRM).

## Members {#crm.teams.members}

The salespeople of the team.

### User {#crm.teams.members.cUser}

A user, chosen in the list. Each user once.

### Capacity {#crm.teams.members.iCapacity}

The most leads the automatic assignment gives this member in 30 days. **0: no limit.** Leads assigned by hand are not limited.

### Paused {#crm.teams.members.lPaused}

The automatic assignment skips this member (vacation, full schedule). The leads they already have stay theirs.

### Active {#crm.teams.members.lActive}

Unchecked: no longer a member. The line is kept, but the member receives no lead and no longer sees the team's leads.

## Stages {#crm.teams.crmstages}

The columns of the kanban. A stage belongs to one team, or to every team when its team is empty. A stage used by a lead cannot be deleted.

### Code {#crm.teams.crmstages.cCode}

Short code of the stage, e.g. `PROPOSAL`. Required, unique. It cannot be changed later.

### Team {#crm.teams.crmstages.cTeam}

The team whose pipeline shows the stage; empty: every team.

### Order {#crm.teams.crmstages.iSeq}

The order of the columns, smallest first. Put the won stage last.

### Active {#crm.teams.crmstages.lActive}

An inactive stage is no longer offered. If it still holds open opportunities, its column stays on the kanban, marked *Inactive*, until they are moved to another stage: cards can leave it, none can enter it.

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
