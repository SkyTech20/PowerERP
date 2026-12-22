# Équipes de vente {#crm.teams}

Les équipes de vente, leurs membres et les étapes de leur pipeline.

**Où :** **GRC > Équipes de vente**, onglets **Équipes** et **Étapes**.

## Équipes {#crm.teams.list}

Colonnes : Code, Description, Chef d'équipe, Ordre, Utilise les pistes et Actif. Une équipe utilisée par une piste ne peut pas être supprimée : rendez-la inactive.

### Code {#crm.teams.cCode}

Code court de l'équipe, p. ex. `DIRECT`. Obligatoire. Il ne peut plus changer ensuite.

### Ordre {#crm.teams.iSeq}

L'ordre des équipes dans les listes (les plus petits d'abord).

### Actif {#crm.teams.lActive}

Une équipe inactive ne peut plus être choisie sur une piste.

### Utilise les pistes {#crm.teams.lUseLeads}

Coché (par défaut) : ce qui arrive (formulaire Web, courriel) est une piste, à qualifier avant d'entrer dans le pipeline. Décoché : c'est tout de suite une opportunité dans la première étape.

### Description (français) {#crm.teams.cDescFR}

Le nom de l'équipe en français. Obligatoire.

### Description (anglais) {#crm.teams.cDescEN}

Le nom de l'équipe en anglais.

### Chef d'équipe {#crm.teams.cLeader}

Le nom d'utilisateur du chef. Un rôle dont la portée est **Équipe** voit les pistes des équipes qu'il dirige ou dont il est membre.

### Objectif mensuel {#crm.teams.dMonthlyTarget}

Le revenu visé par mois, pour les rapports.

### Adresse de l'équipe {#crm.teams.cAlias}

La partie de l'adresse courriel entrante propre à l'équipe (paramètres de courriel) : le courriel reçu à cette adresse crée des pistes de cette équipe.

### Attribution automatique {#crm.teams.lAssignEnabled}

Les règles d'attribution répartissent les nouvelles pistes de l'équipe entre ses membres, selon leur capacité.

## Membres {#crm.teams.members}

Les vendeurs de l'équipe.

### Utilisateur {#crm.teams.members.cUser}

Un nom d'utilisateur du compte. Chaque utilisateur une seule fois.

### Capacité {#crm.teams.members.iCapacity}

Combien de pistes les règles d'attribution donnent au membre par 30 jours (0 : aucune).

### En pause {#crm.teams.members.lPaused}

Sauté par les règles d'attribution (vacances, carnet plein).

### Actif {#crm.teams.members.lActive}

N'est plus membre, gardé pour l'historique.

## Étapes {#crm.teams.crmstages}

Les colonnes du kanban. Une étape appartient à une équipe, ou à toutes les équipes quand son équipe est vide. Une étape utilisée par une piste ne peut pas être supprimée.

### Code {#crm.teams.crmstages.cCode}

Code court de l'étape, p. ex. `PROPOSITION`. Obligatoire, unique. Il ne peut plus changer ensuite.

### Équipe {#crm.teams.crmstages.cTeam}

L'équipe dont le pipeline montre l'étape ; vide : toutes les équipes.

### Ordre {#crm.teams.crmstages.iSeq}

L'ordre des colonnes, les plus petits d'abord. Placez l'étape gagnée en dernier.

### Actif {#crm.teams.crmstages.lActive}

Une étape inactive n'est plus affichée ni proposée.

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

### Exigences {#crm.teams.crmstages.cRequirements}

Ce qui doit être fait avant de passer à la suite, p. ex. *Budget confirmé, décideur rencontré*.
