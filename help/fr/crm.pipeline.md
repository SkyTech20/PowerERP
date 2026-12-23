# Pipeline {#crm.pipeline}

Les pistes et les opportunités des équipes de vente. Une **piste** est un contact qui est arrivé (un formulaire Web, un courriel, un salon) et qui n'est pas encore qualifié ; une **opportunité** est une vente en cours, dans une étape du pipeline de son équipe. Qualifier une piste en fait une opportunité : elle garde son numéro, son historique et ses activités.

**Où :** **GRC > Pipeline**. Le **Kanban** montre les opportunités ouvertes par étape ; la **Liste** montre toutes les pistes et opportunités, avec des filtres.

## Le kanban {#crm.pipeline.board}

Une colonne par étape de l'équipe, dans l'ordre des étapes (**GRC > Équipes de vente**, onglet **Étapes**). Chaque colonne indique combien d'opportunités elle contient et leur revenu prévu, **par devise** (des montants de devises différentes ne sont jamais additionnés) ; placez la souris sur le total pour voir le revenu pondéré (chaque revenu × sa probabilité). Une carte montre le titre, l'entreprise, le revenu prévu, la probabilité, la priorité (étoiles), la date de clôture prévue et le responsable. Cliquez une carte (ou appuyez sur Entrée) pour l'ouvrir.

L'étape gagnée reste vide : une opportunité gagnée quitte le kanban (retrouvez-la dans la liste, statut *Gagnée*). Une étape **repliée** est une colonne étroite : cliquez sa flèche pour l'ouvrir.

## Déplacer une carte {#crm.pipeline.move}

Glissez une carte dans une autre colonne ou, au clavier, placez le focus sur la carte (Tab) et appuyez sur **Maj + flèche droite** (étape suivante) ou **Maj + flèche gauche** (étape précédente). La probabilité devient la probabilité par défaut de la nouvelle étape, sauf si elle a été saisie à la main.

Déplacer une carte **dans une étape gagnée gagne** l'opportunité, et la **sortir d'une étape gagnée la rouvre**. Les deux demandent la permission **Fermer** de cet écran (Administration > Rôles) : sans elle, les colonnes concernées sont grisées pendant le glissement, le déplacement est refusé et un message explique pourquoi. Sur un téléphone, ouvrez l'opportunité et cliquez son étape dans la barre des étapes.

## Équipe {#crm.pipeline.team}

Le pipeline d'une équipe (ses étapes et les étapes de toutes les équipes), ou de toutes les équipes ensemble.

## Tout le monde / Les miennes {#crm.pipeline.salesperson}

**Les miennes** ne montre que les opportunités dont vous êtes le responsable. Dans la liste, tapez un nom d'utilisateur pour voir ses pistes.

## La liste {#crm.pipeline.list}

Toutes les pistes et opportunités, 25 par page, les plus récentes d'abord. Cliquez une ligne pour l'ouvrir. Les filtres se combinent.

## Recherche {#crm.pipeline.search}

Trouve les pistes dont le titre, l'entreprise, le contact, le courriel ou le téléphone contient le texte.

## Type {#crm.pipeline.type}

Les pistes seulement, ou les opportunités seulement.

## Étape {#crm.pipeline.stage}

Les pistes d'une étape.

## Statut {#crm.pipeline.status}

Ouverte, gagnée ou perdue.

## Archivées {#crm.pipeline.active}

Une piste perdue est archivée. **Actives** (par défaut) les cache ; **Archivées** ne montre qu'elles.

## Étiquettes {#crm.pipeline.tag}

Les pistes qui portent une étiquette.

## Tri {#crm.pipeline.sort}

L'ordre de la liste : plus récentes, plus anciennes, titre, revenu prévu, clôture prévue, étape, priorité ou responsable.

## Une piste ou une opportunité {#crm.pipeline.form}

Ouvrez-en une depuis le kanban ou la liste ; **Nouveau** en crée une (depuis le **+** d'une colonne : une opportunité dans cette étape). Cliquez **Enregistrer** pour garder les changements. Une piste gagnée ou perdue est en lecture seule : cliquez **Restaurer** pour la modifier de nouveau.

### Titre {#crm.pipeline.cName}

Ce qui est vendu, p. ex. *ERP pour 3 usines*. Obligatoire.

### Type {#crm.pipeline.cType}

**Piste** (à qualifier) ou **Opportunité** (dans le pipeline tout de suite). Choisi à la création ; une équipe qui n'utilise pas les pistes en fait une opportunité.

### Priorité {#crm.pipeline.cPriority}

De 0 à 3 étoiles. Le kanban montre d'abord les cartes qui ont le plus d'étoiles.

### Équipe {#crm.pipeline.cTeam}

L'équipe de vente qui s'en occupe. Ses étapes sont celles de cette équipe et celles de toutes les équipes.

### Étape {#crm.pipeline.cStage}

L'étape d'une nouvelle opportunité (vide : la première étape de son équipe). Ensuite, l'étape change depuis la barre des étapes ou le kanban.

### Barre des étapes {#crm.pipeline.stagebar}

Les étapes de l'équipe de l'opportunité : l'étape actuelle est en surbrillance. Cliquez une autre étape pour l'y déplacer (mêmes règles que sur le kanban : une étape gagnée demande la permission **Fermer**).

### Responsable {#crm.pipeline.cSalesperson}

Le nom d'utilisateur du vendeur responsable. Vide : personne encore. Un rôle limité à ses propres enregistrements voit les pistes dont il est responsable et celles qui n'ont pas de responsable.

### Étiquettes {#crm.pipeline.tags}

Des libellés libres (Paramètres GRC, onglet **Étiquettes**), p. ex. *Manufacturier*, *Grand compte*. Utilisés par les filtres de la liste.

### Client {#crm.pipeline.cCustomer}

Un client existant. Vide pour un prospect : remplissez l'entreprise et le contact plus bas.

### Entreprise {#crm.pipeline.cPartnerName}

Le nom de l'entreprise du prospect (rempli avec le nom du client quand un client est choisi).

### Contact {#crm.pipeline.cContactName}

La personne avec qui vous parlez.

### Civilité {#crm.pipeline.cTitle}

Comment s'adresser au contact.

### Fonction {#crm.pipeline.cFunction}

Le poste du contact, p. ex. *Directeur d'usine*.

### Langue {#crm.pipeline.cLang}

La langue des documents et des courriels envoyés au contact (français quand elle est vide).

### Courriel {#crm.pipeline.cEmail}

Le courriel du contact. Sert à trouver les doublons.

### Téléphone {#crm.pipeline.cPhone}

Le téléphone du contact.

### Cellulaire {#crm.pipeline.cMobile}

Le cellulaire du contact.

### Site Web {#crm.pipeline.cWebsite}

Le site Web de l'entreprise.

### Adresse {#crm.pipeline.cAddress1}

L'adresse civique du prospect.

### Adresse (suite) {#crm.pipeline.cAddress2}

Bureau, local, bâtiment.

### Ville {#crm.pipeline.cCity}

La ville.

### Province {#crm.pipeline.cProvince}

La province ou l'État.

### Code postal {#crm.pipeline.cZipCode}

Le code postal.

### Pays {#crm.pipeline.cCountry}

Le code du pays, p. ex. `CA`.

### Revenu prévu {#crm.pipeline.dExpectedRevenue}

Le montant que la vente devrait rapporter. Ne peut pas être négatif.

### Devise {#crm.pipeline.cCurrency}

La devise du revenu prévu ; vide : la devise de l'entreprise. Les totaux du kanban sont donnés par devise.

### Probabilité (%) {#crm.pipeline.dProbability}

La chance de gagner, de 0 à 100. Automatique : la probabilité par défaut de son étape. Saisie à la main, elle reste telle quelle quand l'étape change ; **Revenir à l'automatique** remet celle de l'étape. Une opportunité gagnée est à 100, une perdue à 0.

### Clôture prévue {#crm.pipeline.dExpectedClose}

Quand la vente devrait être signée (les prévisions).

### Source {#crm.pipeline.cSource}

D'où vient la piste, p. ex. *Site Web* (Paramètres GRC, onglet **Sources**).

### Support {#crm.pipeline.cMedium}

Comment elle est arrivée, p. ex. *Formulaire*, *Courriel*, *Salon* (onglet **Supports**).

### Campagne {#crm.pipeline.cCampaign}

La campagne de marketing qui l'a amenée (onglet **Campagnes**).

### Recommandé par {#crm.pipeline.cReferredBy}

Qui a recommandé le prospect (texte libre).

### Consentement {#crm.pipeline.cConsent}

La Loi canadienne anti-pourriel (LCAP) : **Exprès** (la personne a accepté par écrit de recevoir des courriels), **Tacite** (une relation d'affaires existante, limitée dans le temps) ou **Aucun**.

### Date du consentement {#crm.pipeline.dConsentDate}

Quand le consentement a été donné (la preuve du consentement).

### Ne veut plus recevoir de courriels {#crm.pipeline.lOptOut}

La personne a demandé à ne plus recevoir de courriels commerciaux : aucun ne lui est envoyé.

### Description {#crm.pipeline.cNotes}

Une description interne. Les échanges s'écrivent plutôt en notes dans l'historique.

## Qualifier {#crm.pipeline.convert}

Fait d'une piste une opportunité : choisissez son équipe, son responsable et, s'il l'est déjà, le client. Elle entre dans la première étape de son équipe. Demande la permission **Qualifier**.

## Gagnée / Perdue / Restaurer {#crm.pipeline.close}

- **Gagnée** ferme l'opportunité comme gagnée : elle passe à l'étape gagnée de son équipe, probabilité 100.
- **Perdue** demande la **raison de la perte** (toujours obligatoire : les rapports de gains et pertes l'utilisent, Paramètres GRC onglet **Raisons de perte**) et une note. La piste est archivée, probabilité 0.
- **Restaurer** rouvre une piste gagnée ou perdue (une gagnée revient à la première étape de son équipe). Une opportunité gagnée par une commande reste gagnée.

Ces actions demandent la permission **Fermer**.

## Supprimer {#crm.pipeline.delete}

Supprime la piste avec son historique et ses activités. Une opportunité gagnée par une commande ne peut pas être supprimée.

## Prochaine action {#crm.pipeline.next}

L'activité ouverte dont l'échéance vient en premier (son type et son échéance), et **Planifier une activité**.

## Activités {#crm.pipeline.activities}

Les suivis de la piste : appels, rencontres, tâches, chacun avec son échéance, son rappel et l'utilisateur à qui il est assigné. Une activité en retard qui vous est assignée est sur fond rouge. **Fait** demande un compte rendu gardé dans l'historique ; **Annuler l'activité** la garde comme annulée. Voir [Activités](#crm.activities).

## Historique {#crm.pipeline.timeline}

Ce qui s'est passé, le plus récent d'abord : les notes, les courriels, les modifications des champs principaux (étape, responsable, revenu, probabilité, statut…), les activités avec leur compte rendu, et qui l'a créée, modifiée, déplacée, qualifiée, gagnée, perdue ou restaurée (selon le journal d'audit). **Plus ancien** montre la page suivante.

## Note {#crm.pipeline.note}

Écrivez une note interne et cliquez **Publier** : elle s'ajoute à l'historique avec votre nom et l'heure.

## Vues enregistrées {#crm.pipeline.views}

Une vue garde les filtres, le tri et les colonnes de la liste (sur le kanban : l'équipe et **Tout le monde / Les miennes**) sous un nom. Choisissez-la dans **Vue** pour les remettre d'un coup. **Enregistrer la vue** garde ce qui est à l'écran maintenant (on y choisit les colonnes de la liste) ; **Mettre à jour** écrit l'écran actuel dans la vue choisie ; la corbeille la supprime. **Ouvrir le pipeline avec cette vue** en fait la vue d'ouverture du pipeline la première fois.

Une vue est à vous seulement. Un utilisateur dont le rôle a **Vues partagées** (Administration > Rôles, Pipeline) peut **partager** une vue avec toute l'entreprise ou avec les membres d'une équipe de vente ; les autres la voient sous *Vues de l'entreprise* ou *Vues de mes équipes* et ne peuvent pas la changer.

## En lien {#crm.pipeline.related}

Ce qui va avec cette piste : son client (avec un lien vers la fiche du client quand votre rôle l'ouvre), les contacts du client (le principal d'abord), les autres opportunités ouvertes du client avec leur valeur et leur valeur pondérée **par devise** (pour un prospect : les opportunités ouvertes du même courriel), les activités ouvertes et en retard, et les factures du client quand votre rôle ouvre **Factures de vente**.

## Doublons possibles {#crm.pipeline.duplicates}

D'autres pistes qui ressemblent à celle-ci (même courriel, même téléphone ou un nom proche). Cliquez le badge pour les voir, et un nom pour l'ouvrir.

La liste et le kanban montrent le même badge sur une piste qui a des doublons possibles encore à examiner (forfaits avec la GRC avancée).

## Créer une soumission {#crm.pipeline.createQuote}

Sur une opportunité ouverte avec un client, quand votre rôle crée des soumissions (Ventes > Soumissions) : fait une soumission brouillon pour le client, liée à l'opportunité, et l'ouvre. Sans client, choisissez-en un et enregistrez d'abord. Avec le forfait gratuit, une soumission compte dans les 10 soumissions du mois quand elle est enregistrée la première fois.

## Soumissions {#crm.pipeline.quotes}

Les soumissions faites à partir de cette opportunité, la plus récente d'abord : leur numéro, statut et total. Cliquez un numéro pour ouvrir la soumission. La liste est masquée quand votre rôle n'ouvre pas les soumissions.
