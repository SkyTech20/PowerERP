# Mon forfait {#account.plan}

Les forfaits du compte sur le service en ligne : ce qu'ils ouvrent, leurs prix, les limites et vos données. Tous les utilisateurs peuvent consulter cette page; seul un administrateur du compte demande un forfait, exporte les données ou ferme le compte. Rien n'est gratuit : sans forfait actif, seules cette page et l'administration du compte (utilisateurs, rôles, clés d'API, journal d'audit) sont ouvertes.

**Où :** **Mon forfait**, au bas du menu. Un module verrouillé dans le menu (cadenas, *Offert dans le forfait …*) ouvre cette page sur les forfaits qui l'ouvriraient.

## Forfait de l'entreprise et essai gratuit {#account.plan.trial}

Le forfait de l'entreprise courante : *Gratuit* ou l'*Essai* du forfait Opérations, avec la fin de l'essai, ses exécutions IA et les places utilisées. Au forfait Gratuit, le **propriétaire du compte** (la personne qui s'est inscrite, ou celle à qui il a cédé le compte; les autres voient son nom) peut démarrer un **essai gratuit de 30 jours du forfait Opérations**, une fois par entreprise et sans carte (10 places, 2 entrepôts, agents A1 à A6, 30 exécutions IA pour tout l'essai). Une bannière compte les jours et donne un conseil le 7e jour et un rappel les 23e et 28e jours (aussi envoyés par courriel). Sans forfait payant à la fin, l'entreprise revient au Gratuit : les données restent, les fonctions hors du Gratuit passent en lecture et exportation seulement, et les places au-delà de la limite du Gratuit sont suspendues.

## Places {#account.plan.seats}

Affiché quand des membres de l'entreprise ont une place suspendue. Un membre suspendu ne peut plus se connecter; ses données et son historique sont conservés, et il revient quand l'entreprise paie de nouveau. Le propriétaire du compte garde toujours sa place et est le seul à choisir qui garde les autres (un autre administrateur consulte la liste); tant qu'il n'a pas choisi, les membres connectés le plus récemment gardent les autres places. Un autre administrateur ne peut pas désactiver, rétrograder ni supprimer le propriétaire : celui-ci cède d'abord le compte à un autre administrateur actif.

### Garde une place {#account.plan.keepUserIds}

Cochez les membres qui gardent une place (au plus les places du forfait), puis **Enregistrer les places** : les autres sont suspendus et déconnectés.

## Mes abonnements {#account.plan.subscriptions}

Chaque forfait du compte avec son statut, son prix, sa période et les modules qu'il ouvre. *Actif* : les modules sont ouverts. *Paiement en retard* : encore ouverts pendant quelques jours de grâce. *Suspendu*, *Annulé*, *Expiré* : les modules du forfait sont en **lecture seule** pendant 365 jours (vous pouvez consulter et exporter les données, mais pas les modifier), puis verrouillés; les données restent jusqu'à la suppression du compte.

## Ce que vos forfaits ouvrent {#account.plan.access}

Dans le service en ligne : les écrans que le forfait de l'entreprise ouvre, par groupe du menu (en écriture, puis en lecture seule), et ses limites (places, établissements, entrepôts, contacts) avec ce qui est utilisé, les mêmes réponses que le menu. Au-delà d'une limite, en créer un de plus est refusé avec le nom de la limite (*Une limite de votre forfait est atteinte : Places 1 / 1*). Sinon : les modules ouverts en écriture, ceux en lecture seule avec le jour où ils cessent d'être consultables, et les limites des forfaits : combien d'entreprises, d'établissements, d'utilisateurs et de clés d'API le compte utilise et peut avoir. Les limites s'additionnent d'un forfait à l'autre. Au-delà d'une limite (après la fin d'un forfait), ce qui existe continue de fonctionner; en créer un nouveau est refusé (*La limite de vos forfaits est atteinte*).

## Forfaits offerts {#account.plan.available}

Les forfaits que vous pouvez demander, avec les modules qu'ils ouvrent et leurs prix (avant TPS et TVQ). Les forfaits qui ouvrent le module que vous cherchiez sont affichés en premier et signalés.

### Prix {#account.plan.priceId}

La façon dont le forfait est facturé : par mois, par année ou une autre période (un prix annuel a souvent un rabais). Choisissez-en un, puis **Demander ce forfait** : la demande est envoyée, nous activons le forfait et le confirmons par courriel. Un forfait que le compte a déjà est marqué *Abonné*.

## Exporter mes données {#account.plan.export}

Un fichier zip avec toutes les tables d'une entreprise (Excel et JSON), préparé en arrière-plan et conservé 7 jours; la liste montre les exportations et leur bouton **Télécharger** une fois prêtes. Toujours offert, même sans forfait (Loi 25 : vos données vous appartiennent). Une exportation à la fois par compte.

### Entreprise {#account.plan.exportCompany}

L'entreprise dont les données sont exportées (chaque entreprise du compte a ses propres données).

## Céder le compte {#account.plan.owner}

Affiché au propriétaire du compte seulement. Le propriétaire démarre l'essai, choisit les places et ferme le compte; pour changer qui le fait, choisissez un autre administrateur actif qui se connecte avec un mot de passe, puis **Céder le compte** (une confirmation est demandée). Vous restez administrateur; seul le nouveau propriétaire peut vous rendre le compte. Journalisé.

### Nouveau propriétaire {#account.plan.userId}

Un administrateur actif du compte qui a choisi un mot de passe (une invitation pas encore acceptée ne compte pas). Personne dans la liste : ajoutez-en un d'abord dans Administration > Utilisateurs.

## Fermer le compte {#account.plan.close}

Pour le **propriétaire du compte** seulement (les autres administrateurs voient qui il est). Le compte passe en lecture seule aussitôt, et toutes ses données, toutes les entreprises comprises, sont supprimées définitivement **30 jours plus tard**. Les administrateurs reçoivent la date par courriel.

Jusqu'à cette date, le propriétaire peut encore se connecter, exporter les données et choisir **Garder le compte** ici : le compte continue comme avant et les administrateurs sont avisés. Ensuite, rien ne peut être récupéré; les dossiers de facturation et les preuves d'acceptation des politiques sont conservés, comme la loi l'exige.

### Votre mot de passe {#account.plan.password}

Votre propre mot de passe, redemandé avant de fermer le compte. Un mot de passe erroné compte comme une connexion refusée.

### Confirmation {#account.plan.confirm}

**Fermer le compte** demande le nom exact du compte (sans tenir compte des espaces et des majuscules) dans une fenêtre de confirmation; un autre nom est refusé sous le champ.
