# Paramètres GRC {#crm.setup}

Les listes qu'utilisent les pistes : étiquettes, raisons de perte, provenance des pistes (sources, supports, campagnes) et types d'activités.

**Où :** **GRC > Paramètres GRC**. Un code utilisé par une piste ne peut pas être supprimé : rendez-le inactif.

## Étiquettes {#crm.setup.tags}

Des libellés libres posés sur les pistes, utilisés par les filtres.

### Code {#crm.setup.cCode}

Code court de l'étiquette. Obligatoire. Il ne peut plus changer ensuite.

### Couleur {#crm.setup.iColor}

Un numéro de couleur, de 0 à 11.

### Actif {#crm.setup.lActive}

Une étiquette inactive n'est plus proposée.

### Description (français) {#crm.setup.cDescFR}

Le nom en français. Obligatoire.

### Description (anglais) {#crm.setup.cDescEN}

Le nom en anglais.

## Raisons de perte {#crm.setup.crmlost}

Pourquoi une vente est perdue, p. ex. *Prix*, *Moment*, *Concurrent*. Obligatoire quand une opportunité est marquée perdue.

### Code {#crm.setup.crmlost.cCode}

Code court de la raison. Obligatoire.

### Actif {#crm.setup.crmlost.lActive}

Une raison inactive ne peut plus être choisie.

### Description (français) {#crm.setup.crmlost.cDescFR}

La raison en français. Obligatoire.

### Description (anglais) {#crm.setup.crmlost.cDescEN}

La raison en anglais.

## Sources {#crm.setup.utmsources}

D'où viennent les pistes, p. ex. *Site Web*, *LinkedIn*, *Recommandation*.

### Code {#crm.setup.utmsources.cCode}

Code court. Obligatoire.

### Actif {#crm.setup.utmsources.lActive}

N'est plus proposé quand il est inactif.

### Description (français) {#crm.setup.utmsources.cDescFR}

Le nom en français. Obligatoire.

### Description (anglais) {#crm.setup.utmsources.cDescEN}

Le nom en anglais.

## Supports {#crm.setup.utmmediums}

Comment arrivent les pistes, p. ex. *Formulaire*, *Courriel*, *Salon*.

### Code {#crm.setup.utmmediums.cCode}

Code court. Obligatoire.

### Actif {#crm.setup.utmmediums.lActive}

N'est plus proposé quand il est inactif.

### Description (français) {#crm.setup.utmmediums.cDescFR}

Le nom en français. Obligatoire.

### Description (anglais) {#crm.setup.utmmediums.cDescEN}

Le nom en anglais.

## Campagnes {#crm.setup.utmcampaigns}

Les campagnes de marketing qui amènent des pistes, p. ex. *Automne 2026*.

### Code {#crm.setup.utmcampaigns.cCode}

Code court. Obligatoire.

### Actif {#crm.setup.utmcampaigns.lActive}

N'est plus proposée quand elle est inactive.

### Description (français) {#crm.setup.utmcampaigns.cDescFR}

Le nom en français. Obligatoire.

### Description (anglais) {#crm.setup.utmcampaigns.cDescEN}

Le nom en anglais.

## Types d'activités {#crm.setup.acttypes}

Les sortes de suivis : Appel, Rencontre, À faire, Courriel et Échéance sont là dès le départ.

### Code {#crm.setup.acttypes.cCode}

Code court du type, p. ex. `CALL`. Obligatoire.

### Catégorie {#crm.setup.acttypes.cCategory}

À faire, appel, rencontre, courriel, échéance ou document.

### Actif {#crm.setup.acttypes.lActive}

Un type inactif ne peut plus être choisi.

### Description (français) {#crm.setup.acttypes.cDescFR}

Le nom en français (le résumé d'une activité planifiée sans résumé). Obligatoire.

### Description (anglais) {#crm.setup.acttypes.cDescEN}

Le nom en anglais.

### Délai (jours) {#crm.setup.acttypes.iDelayDays}

L'échéance par défaut d'une nouvelle activité de ce type : aujourd'hui (ou l'échéance précédente) plus ce nombre de jours.

### Délai à partir de {#crm.setup.acttypes.cDelayFrom}

**Aujourd'hui**, ou **L'échéance précédente** (pour l'activité suivante d'une chaîne).

### Activité suivante {#crm.setup.acttypes.cNextType}

Le type planifié tout seul quand une activité de ce type est faite (p. ex. un appel suivi d'un courriel).

### Assignée par défaut à {#crm.setup.acttypes.cDefaultUser}

Un nom d'utilisateur ; vide : la personne qui planifie l'activité.
