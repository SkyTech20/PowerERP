# Entreprises {#admin.companies}

Les entités juridiques du compte (une société d'exploitation et sa société de portefeuille, par exemple). Chaque entreprise garde ses **propres** données : fournisseurs, clients, articles, documents et numéros ne sont jamais partagés entre les entreprises. Vous travaillez dans une entreprise et un établissement à la fois, choisis dans la barre du haut. Pour les administrateurs du compte.

**Où :** **Administration > Entreprises**. Le sous-titre indique combien d'entreprises les forfaits permettent.

## Liste {#admin.companies.list}

Colonnes : Code, Nom, Raison sociale, NEQ, Province et Statut. **Nouveau** crée une entreprise (refusé au-delà de la limite des forfaits : *La limite de vos forfaits est atteinte*). Une nouvelle entreprise reçoit un établissement principal.

## Entreprise {#admin.companies.identity}

### Code {#admin.companies.code}

Code court de l'entreprise, unique dans le compte. Obligatoire; il ne peut pas être changé par la suite.

### Nom {#admin.companies.name}

Le nom affiché dans l'application (le sélecteur, les listes). Obligatoire.

### Raison sociale {#admin.companies.legalName}

Le nom enregistré auprès des gouvernements, imprimé sur les documents.

### Actif {#admin.companies.active}

Décoché : plus personne ne peut travailler dans l'entreprise; ses données restent.

## Numéros d'inscription {#admin.companies.registration}

Les espaces et les tirets sont ignorés; un numéro au mauvais format affiche un avertissement et est refusé à l'enregistrement.

### Numéro d'entreprise (NE) {#admin.companies.bn}

Les 9 chiffres attribués par l'Agence du revenu du Canada.

### Numéro de TPS / TVH {#admin.companies.gstNumber}

Le numéro d'entreprise, `RT` et 4 chiffres (`123456789RT0001`).

### Numéro de TVQ {#admin.companies.qstNumber}

Le numéro de Revenu Québec : 10 chiffres, `TQ` et 4 chiffres (`1234567890TQ0001`).

### Numéro d'entreprise du Québec (NEQ) {#admin.companies.neq}

Les 10 chiffres du Registraire des entreprises du Québec.

## Paramètres {#admin.companies.settings}

### Province {#admin.companies.province}

Où l'entreprise est établie.

### Devise {#admin.companies.currency}

La devise des livres de l'entreprise : CAD.

### Fuseau horaire {#admin.companies.timezone}

Le fuseau horaire de la journée d'affaires (aujourd'hui, échéances). Vide : celui du serveur. Un établissement peut avoir le sien.
