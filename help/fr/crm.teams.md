# Équipes de vente {#crm.teams}

Les équipes de vente, leurs membres et les étapes de leur pipeline.

**Où :** **CRM > Équipes de vente**, onglets **Équipes** et **Étapes**.

## Équipes {#crm.teams.list}

Colonnes : Code, Description, Chef d'équipe, Ordre, Utilise les pistes et Actif. Une équipe utilisée par une piste ne peut pas être supprimée : rendez-la inactive.

### Code {#crm.teams.cCode}

Code court de l'équipe, p. ex. `DIRECT`. Obligatoire. Il ne peut plus changer ensuite.

### Ordre {#crm.teams.iSeq}

L'ordre des équipes dans les listes (les plus petits d'abord).

### Actif {#crm.teams.lActive}

Une équipe inactive ne peut plus être choisie. Les pistes qu'elle a déjà la gardent.

### Utilise les pistes {#crm.teams.lUseLeads}

Coché (par défaut) : ce qui arrive (formulaire Web, importation) est une piste, à qualifier avant d'entrer dans le pipeline. Décoché : c'est tout de suite une opportunité dans la première étape.

### Description (français) {#crm.teams.cDescFR}

Le nom de l'équipe en français. Obligatoire.

### Description (anglais) {#crm.teams.cDescEN}

Le nom de l'équipe en anglais.

### Chef d'équipe {#crm.teams.cLeader}

Le chef, choisi dans la liste des utilisateurs. Il compte comme un membre de l'équipe : un rôle dont les **Dossiers visibles** sont **Équipe** voit les pistes des équipes que l'utilisateur dirige ou dont il est membre, en plus de ses propres pistes et de celles sans responsable.

### Attribution automatique {#crm.teams.lAssignEnabled}

Coché : les nouvelles pistes de l'équipe sans vendeur vont à ses membres actifs à tour de rôle, en sautant ceux qui sont en pause et ceux qui ont atteint leur capacité. L'attribution elle-même s'active dans **CRM > Paramètres GRC**, onglet **Attribution** (forfaits avec la GRC avancée).

## Membres {#crm.teams.members}

Les vendeurs de l'équipe.

### Utilisateur {#crm.teams.members.cUser}

Un utilisateur, choisi dans la liste. Chaque utilisateur une seule fois.

### Capacité {#crm.teams.members.iCapacity}

Le nombre maximal de pistes que l'attribution automatique donne à ce membre en 30 jours. **0 : sans limite.** Les pistes attribuées à la main ne sont pas limitées.

### En pause {#crm.teams.members.lPaused}

L'attribution automatique saute ce membre (vacances, carnet plein). Il garde les pistes qu'il a déjà.

### Actif {#crm.teams.members.lActive}

Décoché : n'est plus membre. La ligne est gardée, mais le membre ne reçoit plus de pistes et ne voit plus celles de l'équipe.

## Étapes {#crm.teams.crmstages}

Les colonnes du kanban. Une étape appartient à une équipe, ou à toutes les équipes quand son équipe est vide. Une étape utilisée par une piste ne peut pas être supprimée.

### Code {#crm.teams.crmstages.cCode}

Code court de l'étape, p. ex. `PROPOSITION`. Obligatoire, unique. Il ne peut plus changer ensuite.

### Équipe {#crm.teams.crmstages.cTeam}

L'équipe dont le pipeline montre l'étape ; vide : toutes les équipes.

### Ordre {#crm.teams.crmstages.iSeq}

L'ordre des colonnes, les plus petits d'abord. Placez l'étape gagnée en dernier.

### Actif {#crm.teams.crmstages.lActive}

Une étape inactive n'est plus proposée. Si elle contient encore des opportunités ouvertes, sa colonne reste dans le kanban, marquée *Inactive*, jusqu'à ce qu'elles soient déplacées : les cartes peuvent en sortir, aucune ne peut y entrer.

### Description (français) {#crm.teams.crmstages.cDescFR}

Le nom de l'étape en français. Obligatoire.

### Description (anglais) {#crm.teams.crmstages.cDescEN}

Le nom de l'étape en anglais.

### Probabilité par défaut (%) {#crm.teams.crmstages.dDefaultProbability}

La probabilité automatique d'une opportunité dans cette étape (de 0 à 100).

### Gagnée {#crm.teams.crmstages.lWon}

Entrer dans cette étape gagne l'opportunité (probabilité 100) ; en sortir la rouvre. Y déplacer une carte ou l'en sortir demande la permission **Fermer** du pipeline.

### Repliée {#crm.teams.crmstages.lFold}

La colonne est étroite dans le kanban tant qu'on ne l'ouvre pas (étapes peu utilisées).
