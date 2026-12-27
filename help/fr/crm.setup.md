# Paramètres GRC {#crm.setup}

Les listes qu'utilisent les pistes : étiquettes, raisons de perte, provenance des pistes (sources, supports, campagnes) et types d'activités.

**Où :** **CRM > Paramètres GRC**. Un code utilisé par une piste ne peut pas être supprimé : rendez-le inactif.

## Étiquettes {#crm.setup.tags}

Des libellés libres posés sur les pistes, utilisés par les filtres.

### Code {#crm.setup.cCode}

Code court de l'étiquette. Obligatoire. Il ne peut plus changer ensuite.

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

## Attribution {#crm.setup.crmassign}

Qui reçoit une nouvelle piste. Une piste créée sans vendeur passe dans les règles, dans l'ordre ; la première qui correspond décide. Si aucune règle ne correspond, la piste reste dans son équipe, sinon elle va à l'équipe par défaut. Dans une équipe, les pistes vont aux membres actifs à tour de rôle, en sautant un membre en pause et un membre qui a atteint sa capacité (pistes des 30 derniers jours ; 0 = sans limite). L'équipe doit avoir **Attribution automatique** (*CRM > Équipes de vente*). Chaque attribution est notée dans l'historique de la piste. Un avis en haut nomme une équipe ou un utilisateur de ces réglages qui n'est plus actif : choisissez-en un autre. Forfait Équipe et plus.

### Attribuer automatiquement les nouvelles pistes {#crm.setup.crmassign.lEnabled}

Désactivé : les nouvelles pistes gardent le vendeur saisi (ou aucun).

### Créer une activité pour le vendeur choisi {#crm.setup.crmassign.lNotify}

Le vendeur reçoit une activité pour aujourd'hui, avec un rappel, pour chaque piste qui lui est donnée (aussi lors d'une réattribution manuelle).

### Équipe par défaut {#crm.setup.crmassign.cDefaultTeam}

L'équipe d'une nouvelle piste qu'aucune règle ne prend et qui n'a pas d'équipe.

### Type {#crm.setup.crmassign.rules.cKind}

**Territoire** : la province de la piste (p. ex. `QC,NB`). **Source** : sa source (p. ex. `web`).

### Valeurs {#crm.setup.crmassign.rules.cValue}

Les provinces ou les codes de source de la règle, séparés par des virgules.

### Équipe {#crm.setup.crmassign.rules.cTeam}

L'équipe où va la piste ; ses membres se partagent les pistes à tour de rôle.

### Vendeur {#crm.setup.crmassign.rules.cUser}

Un vendeur, choisi dans la liste quand votre rôle peut la lire (sinon un nom d'utilisateur), qui reçoit toutes les pistes de la règle (passe avant le tour de rôle de l'équipe).

### Attribuer maintenant {#crm.setup.crmassign.team}

Passe dans les règles les pistes ouvertes sans vendeur (100 à la fois, les plus anciennes d'abord), pour une équipe ou toutes. Le résultat donne les pistes attribuées, celles sans vendeur disponible et celles non attribuées à cause d'une erreur. S'il en reste, **Continuer** reprend où le passage s'est arrêté. Une piste peut aussi être réattribuée à la main depuis sa fiche ; le changement est noté.

## Pointage {#crm.setup.crmscoring}

Un pointage de 0 à 100 sur chaque piste, pour traiter les meilleures d'abord. Chaque règle qui correspond ajoute ses points (des points négatifs le baissent) ; la somme reste entre 0 et 100. Le pointage est recalculé chaque fois que la piste est enregistrée ou qu'une de ses activités est faite ; **Recalculer tous les pointages** recalcule toutes les pistes ouvertes (une règle d'activité récente change avec le temps). La probabilité d'une opportunité ne change pas. Forfait Équipe et plus.

### Type {#crm.setup.crmscoring.rules.cKind}

**Source**, **Territoire** (province), **Revenu prévu** (au moins un montant), **Activité récente** (une activité faite, ou la création, dans un nombre de jours), **Champ rempli**.

### Valeurs {#crm.setup.crmscoring.rules.cValue}

Les sources ou les provinces de la règle, séparées par des virgules.

### Revenu prévu d'au moins {#crm.setup.crmscoring.rules.dMin}

La règle correspond quand le revenu prévu atteint au moins ce montant.

### Dans les derniers (jours) {#crm.setup.crmscoring.rules.iDays}

De 1 à 3650 jours.

### Champ {#crm.setup.crmscoring.rules.cField}

Le champ qui doit être rempli, p. ex. le courriel ou le téléphone.

### Points {#crm.setup.crmscoring.rules.iPoints}

De -100 à 100.

## Formulaire Web {#crm.setup.crmwebform}

Un formulaire de contact à coller sur votre site Web : chaque demande crée une piste avec la source **web** (consentement enregistré quand la case est cochée), attribuée par les règles. Un nouvel envoi de la même demande ne crée rien de plus. Le visiteur ne sait jamais si son courriel est déjà connu. Quand les contacts du forfait sont pleins, le visiteur reçoit un message neutre, rien n'est créé et les administrateurs reçoivent un courriel (une fois par jour). Forfait Équipe et plus.

### Formulaire actif {#crm.setup.crmwebform.lEnabled}

Désactivé : le formulaire répond « introuvable ». La première activation crée son jeton et le code à coller.

### Demandes par heure {#crm.setup.crmwebform.iRatePerHour}

De 1 à 1000. Au-delà (ou 20 par heure d'une même adresse), les demandes sont refusées pendant l'heure. Un champ piège caché et, si la plateforme en a un, le captcha Cloudflare Turnstile arrêtent les robots.

### Équipe des pistes {#crm.setup.crmwebform.cTeam}

Vide : les règles d'attribution décident. Si l'équipe n'est plus active ou n'a aucune étape ouverte, un avis le dit ; le formulaire fonctionne toujours, et ses pistes passent dans les règles d'attribution sans cette équipe.

### Texte du consentement (français) {#crm.setup.crmwebform.cConsentFR}

Le texte à côté de la case de consentement du formulaire français (1 000 caractères au plus). Vide : un texte par défaut.

### Texte du consentement (anglais) {#crm.setup.crmwebform.cConsentEN}

La même chose pour le formulaire anglais.

### Jeton {#crm.setup.crmwebform.cToken}

Identifie le formulaire de votre entreprise. **Nouveau jeton** arrête l'ancien tout de suite : collez le nouveau code sur votre site.

### Adresse d'envoi {#crm.setup.crmwebform.cEndpoint}

Où le formulaire envoie ses demandes.

### Code à coller {#crm.setup.crmwebform.snippet}

Le HTML du formulaire, en français et en anglais : collez-le dans une page de votre site.
