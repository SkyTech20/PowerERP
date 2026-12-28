# Ordres de fabrication {#prod.orders}

Un ordre de fabrication dit quoi fabriquer, combien, dans quel entrepôt et quand. Il est fait à partir d'une recette approuvée : les matières, les opérations et le coût estimé viennent de la recette, pour la quantité de l'ordre.

**Où :** **Production > Ordres de fabrication**.

Le formulaire d'un ordre a des onglets : **Ordre** (quoi fabriquer, suivi, matières, coproduits, opérations et coût), **Atelier** (ordres lancés et en cours seulement), **Lots et coût** (dès que le stock a bougé) et **Historique**. Un ordre lancé ou en cours s'ouvre sur son onglet **Atelier**, les autres sur **Ordre**.

## Liste {#prod.orders.list}

Colonnes : N° d'ordre, Statut, Produit, Description, Quantité, Fabriqué (quantité déclarée), Entrepôt, Début, Échéance, Révision et Coût estimé.

Filtres : Statut, Produit et Entrepôt. **Nouveau** crée un ordre en brouillon.

## Vie d'un ordre {#prod.orders.cycle}

1. **Brouillon :** créé avec **Nouveau**. Il peut être modifié ou supprimé librement. Les matières, les opérations et le coût sont recalculés après chaque changement.
2. **Lancé :** l'ordre est prêt pour l'atelier. La recette est vérifiée de nouveau (elle doit toujours être approuvée) et l'ordre ne peut plus être modifié. Voir [Lancer](#prod.orders.release).
3. **En cours :** la première matière sortie ou la première quantité déclarée à l'[atelier](#prod.orders.floor) démarre l'ordre.
4. **Terminé :** la production est finie. Voir [Terminer](#prod.orders.complete). Plus rien ne peut être sorti ni déclaré ; [Rouvrir](#prod.orders.reopen) le remet en cours.
5. **Fermé :** le [coût réel](#prod.orders.actual) est gardé et l'ordre ne peut plus changer. Voir [Fermer](#prod.orders.close).
6. **Annulé :** un ordre brouillon ou lancé qui ne sera pas fabriqué. Voir [Annuler l'ordre](#prod.orders.cancel).

Un ordre lancé revient en brouillon avec [Retour en brouillon](#prod.orders.unrelease), tant que rien n'a été sorti ni produit. Une fois que le stock a bougé, un ordre ne peut plus revenir en brouillon ni être annulé : il est terminé puis fermé. Chaque changement de statut est gardé dans l'[historique](#prod.orders.history).

Les matières manquantes sont montrées sur l'ordre ; elles avertissent, elles ne bloquent pas le lancement. Le stock ne bouge qu'à l'atelier, par des mouvements de stock de document *Production* avec le numéro de l'ordre (**Inventaire > Mouvements de stock**).

## Quoi fabriquer {#prod.orders.what}

### Produit {#prod.orders.cProduct}

Le produit à fabriquer. Obligatoire. Seuls les produits avec une recette approuvée sont listés. Un produit marqué *Acheter* dans **Production > Articles fabriqués** est refusé. Choisir un autre produit reprend sa recette et son entrepôt par défaut.

### Quantité à fabriquer {#prod.orders.dQty}

Combien fabriquer, dans l'unité de la recette (affichée à côté). Obligatoire, plus grande que zéro. Les matières et les temps de la recette sont calculés pour cette quantité.

### Unité {#prod.orders.cUOM}

Lecture seule. L'unité de la recette, dans laquelle la quantité est donnée.

### Entrepôt {#prod.orders.cWarehouse}

Où le produit fabriqué entrera. Vide : l'entrepôt par défaut du produit (Inventaire > Articles). Chaque matière est prise dans l'entrepôt de sa ligne de recette, sinon dans l'entrepôt par défaut de la matière ; seule une matière qui n'a ni l'un ni l'autre est prise dans cet entrepôt (et sa disponibilité y est vérifiée). La carte *Matières* montre l'entrepôt de chaque matière quand il diffère de celui de l'ordre. Un brouillon enregistré avant un changement de ces entrepôts montre les nouveaux après son prochain enregistrement, recalcul ou lancement.

### Révision {#prod.orders.cRevision}

La version de la recette utilisée. Seules les versions approuvées sont listées (★ = celle par défaut). Vide : la recette approuvée par défaut valide à la date de début est prise, et sa révision est alors écrite ici.

### Début {#prod.orders.dStart}

Le jour où la production commence. Vide : aujourd'hui. Il décide quelle recette est valide (dates *En vigueur du / au* de la recette).

### Échéance {#prod.orders.dDue}

Le jour où le produit doit être prêt. Facultatif. Elle ne peut pas être avant le début.

### Notes {#prod.orders.cNotes}

Texte libre pour l'atelier ou le planificateur.

## Suivi {#prod.orders.tracking}

### Créé par {#prod.orders.cUser}

L'utilisateur qui a créé l'ordre. Lecture seule.

### Créé le {#prod.orders.dCreated}

Date et heure de création. Lecture seule.

### Lancé par {#prod.orders.cReleasedBy}

L'utilisateur qui a lancé l'ordre. Affiché une fois lancé.

### Lancé le {#prod.orders.dReleased}

Date et heure du lancement. Affiché une fois lancé.

### Terminé par {#prod.orders.cCompletedBy}

L'utilisateur qui a terminé l'ordre. Affiché une fois terminé.

### Terminé le {#prod.orders.dCompleted}

Date et heure de la fin.

### Fermé par {#prod.orders.cClosedBy}

L'utilisateur qui a fermé l'ordre. Affiché une fois fermé.

### Fermé le {#prod.orders.dClosed}

Date et heure de la fermeture.

### Lot fabriqué {#prod.orders.cLot}

Le lot du produit fabriqué par l'ordre (celui de la première déclaration). Affiché une fois quelque chose déclaré.

### Quantité fabriquée {#prod.orders.dQtyDone}

La quantité totale déclarée, dans l'unité de la recette.

## Matières {#prod.orders.materials}

Les matières de la recette pour la quantité de l'ordre, en unités de stock (les conversions du produit sont appliquées), avec la perte de la recette incluse.

- **Requis :** ce dont l'ordre a besoin.
- **Disponible :** stock en main moins réservé dans l'entrepôt de la matière (ou de l'ordre), sans les lots expirés.
- **Manque :** ce qui manque (requis − sorti − disponible). Un badge rouge indique un manque : recevez ou déplacez le stock avant la production. Un ✓ vert indique que la matière est là.
- **Sorti :** ce qui a déjà été sorti pour l'ordre, moins les retours (affiché une fois la production commencée). La colonne **Entrepôt** apparaît quand une matière est prise dans un autre entrepôt que celui de l'ordre.
- **Coût unitaire / Coût :** le coût de la matière dans la fiche article, pour la quantité.

## Étapes de la recette {#prod.orders.steps}

Affichées sur les ordres lancés et en cours à l'étape 2 de l'onglet **Atelier**, et sur les ordres terminés et fermés dans l'onglet **Historique** : les étapes de la recette de l'ordre (**Production > Recettes**, onglet *Étapes*), groupées par opération, comme l'opérateur les suit. La prochaine étape à faire et les étapes hors limites sont ouvertes ; les autres tiennent sur une ligne (numéro, titre, état) qui s'ouvre d'un clic. Chaque étape montre son état :

- **À faire :** pas encore enregistrée (ou pas assez d'enregistrements : voir la fréquence plus bas).
- **Fait :** enregistrée dans ses limites.
- **Écart :** le dernier enregistrement est hors limites. En rouge avec *bloque l'étape suivante* : voir plus bas.
- **Ne s'applique pas :** l'étape a une condition (par exemple *Seulement si TEMP_PATE < 24*) que les valeurs enregistrées ne remplissent pas.

En haut : combien d'étapes obligatoires sont faites, et combien d'écarts ont été enregistrés. Chaque enregistrement est listé sur son étape (le plus récent en premier) : la valeur, qui, le second signataire, quand, et pour un écart la raison, ce qu'il fait et l'action corrective. Un enregistrement n'est jamais modifié ni supprimé : l'étape est enregistrée à nouveau.

Ce que fait un écart, pour une étape **critique** (le *Si hors limites* de l'étape dans la recette) :

- **Bloque l'étape suivante :** l'ordre ne peut plus déclarer de production ni être terminé tant que l'étape n'est pas enregistrée à nouveau dans ses limites.
- **Retient le lot :** le lot fabriqué est mis *En attente* dans **Qualité > Statut des lots** (le lot de l'enregistrement, sinon tous les lots de l'ordre, et ceux qu'il déclarera ensuite), jusqu'à la décision de la qualité.
- **Avertissement :** enregistré et affiché ; rien n'est arrêté. L'écart d'une étape qui n'est pas critique est toujours un avertissement.

Les étapes obligatoires non enregistrées avertissent ; elles n'arrêtent pas l'ordre. Les enregistrements demandent la permission *Atelier* du rôle.

**Fréquence :** *Une fois* : un enregistrement dans les limites. *Chaque lot* : un par lot fabriqué. *Toutes les N unités* : un pour chaque N unités déclarées (au moins un). *Toutes les N minutes* : aussi souvent que nécessaire, au moins une fois. Le badge montre les bons enregistrements et ceux qu'il faut (par exemple 1/2).

### Valeur {#prod.orders.steps.value}

Ce qui a été mesuré, réglé ou vérifié, pour les étapes de type *Régler un paramètre*, *Mesurer* et *Vérifier* : un nombre (dans l'unité affichée, avec ses limites en dessous), Oui / Non, ou un choix de la liste. Obligatoire. Dès la saisie, elle est comparée aux limites : un ✓ vert ou la raison (par exemple *Sous le minimum*). Les autres étapes (instruction, ajout de matière, minuterie, déclaration, deuxième signature) s'enregistrent avec **Marquer comme fait**.

### Lot (étape) {#prod.orders.steps.lot}

Pour une étape faite *Chaque lot* : le lot pour lequel elle a été faite. Il commence au lot de l'ordre ; les lots déjà fabriqués sont proposés. Vide avant la première déclaration : l'enregistrement compte pour le lot déclaré ensuite.

### Action corrective {#prod.orders.steps.comment}

Ce qui a été fait pour une valeur hors limites (par exemple *Cuit 5 minutes de plus, sonde à nouveau*). Obligatoire quand la valeur est hors limites ; elle est écrite dans l'historique de l'ordre avec la valeur.

### Second signataire (utilisateur) {#prod.orders.steps.signer}

Pour une étape avec *2e signature* (et une étape *Deuxième signature*) : le nom d'utilisateur de la personne qui vérifie et signe, un autre utilisateur que celui connecté. Quand l'étape a un rôle exigé (*Signée par*), le second signataire doit avoir ce rôle (un administrateur peut toujours).

### Son mot de passe {#prod.orders.steps.password}

Le mot de passe du second signataire, saisi par lui. Il est vérifié et jamais gardé ; un mot de passe erroné est refusé et écrit dans **Administration > Journal d'audit**.

### Enregistrer / Marquer comme fait {#prod.orders.steps.record}

Enregistre l'étape avec qui (l'utilisateur connecté), quand, la valeur, les limites de l'étape à ce moment et si elle est dans ses limites. Sur une étape déjà faite, **Enregistrer à nouveau** rouvre le formulaire (une nouvelle mesure, un autre lot).

## Atelier {#prod.orders.floor}

Un onglet des ordres lancés et en cours : un guide par étapes. En haut, une barre d'avancement : **1 Matières** (✓ quand toutes les matières sorties à la main sont sorties), **2 Étapes de la recette** (étapes obligatoires faites / obligatoires ; seulement quand la recette a des étapes), **3 Production** (quantité fabriquée / quantité de l'ordre) et **4 Terminer** ; un clic sur l'une mène à sa carte. Les matières, la déclaration et la fin de l'ordre demandent la permission *Atelier* du rôle (sans elle, l'onglet montre l'avancement et les étapes). Chaque étape fait des mouvements de stock de l'ordre ; rien ne bouge tant qu'il reste un problème.

### Sortir les matières {#prod.orders.floor.issue}

Sort les matières du stock, lot par lot, de l'entrepôt de l'ordre (ou de la matière). Les lots qui expirent en premier partent en premier (la politique de prélèvement du produit : PEPS par expiration, PEPS ou DEPS) ; un lot expiré et un emplacement bloqué ne sont jamais utilisés.

La carte dit combien de matières restent à sortir. **Sortir le reste** ouvre une fenêtre avec les lots, emplacements, dates d'expiration et quantités qui sortiront (ou ce qui manque), et la date de la sortie ; rien ne bouge avant **Confirmer la sortie**. **Ajuster les quantités** ouvre le tableau des matières avec une quantité *À sortir* sur chacune ; **Sortir ces quantités** ouvre la même fenêtre pour ces quantités. Quand tout est sorti, la carte tient sur une ligne, *Toutes les matières sont sorties*, qui ouvre le tableau (en lecture).

Les matières en consommation auto (méthode *Consommation auto*) ne sont pas sorties ici : elles sortent automatiquement à la déclaration de la production. Quand toutes les matières sont en consommation auto, la carte le dit.

### À sortir {#prod.orders.floor.issueQty}

Dans **Ajuster les quantités** : la quantité de chaque matière à sortir, dans son unité de stock. Elle commence à ce qui reste à sortir (requis − sorti). Changez-la pour en sortir une partie, ou laissez 0.

### Date (sortie) {#prod.orders.floor.issueDate}

Dans la fenêtre de la sortie : la date des mouvements de stock, aujourd'hui, ou un jour passé jusqu'au lancement de l'ordre ; jamais dans le futur. L'expiration des lots pris est toujours vérifiée à la date d'aujourd'hui, quelle que soit la date tapée.

### Déclarer la production {#prod.orders.floor.report}

La carte montre ce qui a été fabriqué jusqu'ici (par exemple *Fabriqué jusqu'ici : 60 KG sur 100 KG*) avec une barre. Saisissez la **Quantité fabriquée** et cliquez sur **Déclarer**. Dessous, une ligne dit les valeurs que la déclaration utilisera, par exemple *Lot MO125 · Expiration automatique · Emplacement REC-01 (emplacement de réception) · Aujourd'hui* ; **Modifier** ouvre le lot, l'expiration, l'emplacement et la date. Quand l'entrepôt a des emplacements mais ni emplacement par défaut pour le produit ni emplacement de réception, ces champs sont ouverts dès le départ et un emplacement doit être choisi. Une valeur refusée est marquée en rouge sous son champ. Une fois la quantité de l'ordre fabriquée, la carte se replie en une ligne (par exemple *✓ 100 UN fabriqués*) ; **Déclarer plus** rouvre le formulaire, avec la quantité vide.

Met la quantité fabriquée dans le stock de l'entrepôt de l'ordre. Les matières en consommation auto sortent en même temps, pour cette quantité (requis × quantité déclarée / quantité de l'ordre). Les [coproduits et sous-produits](#prod.orders.coproducts) de la recette entrent avec elle, avec le même lot. La déclaration met en stock le coût réel de ce dont la quantité fabriquée a eu besoin (sa part des matières sorties + les opérations), partagé selon la part du coût de chaque produit. Ce qui a été sorti pour le reste de l'ordre demeure [en cours de fabrication](#prod.orders.actual). Des matières sorties après la déclaration augmentent la valeur des produits encore en stock. On peut déclarer plusieurs fois (par exemple une fois par quart).

Une matière suivie par lot qui n'a pas du tout été sortie donne un avertissement (le lot fabriqué ne la montrerait pas dans sa généalogie) ; la déclaration est refusée quand la recette le demande (*Sortir les matières suivies par lot avant de déclarer*).

Plus que ce qui reste à fabriquer est demandé à nouveau avant d'être compté ; plus de 25 % au-dessus de la quantité de l'ordre est refusé (vérifiez la quantité, ou faites un autre ordre). Une déclaration faite par erreur peut être [annulée](#prod.orders.reverse).

### Quantité fabriquée {#prod.orders.floor.reportQty}

La quantité bonne fabriquée, dans l'unité de la recette. Elle commence à ce qui reste à fabriquer.

### Lot (déclaration) {#prod.orders.floor.reportLot}

Le lot du produit fabriqué. Vide : le lot de l'ordre, sinon **MO** + le numéro de l'ordre (par exemple MO12), pour un produit suivi par lot.

### Expiration (déclaration) {#prod.orders.floor.reportExpiry}

La date d'expiration du lot fabriqué. Vide : la date + la durée de conservation du produit (Inventaire > Articles), pour un produit avec date d'expiration.

### Emplacement (déclaration) {#prod.orders.floor.reportLocation}

Où le produit entre dans l'entrepôt. *Automatique* : l'emplacement par défaut du produit dans l'entrepôt (Inventaire > Paramètres de réapprovisionnement), sinon l'emplacement de réception de l'entrepôt ; l'option dit lequel (par exemple *Automatique : REC-01 (emplacement de réception)*). L'emplacement de réception est aussi pris quand l'emplacement par défaut contient un autre lot du produit (un lot par emplacement). Sans l'un ni l'autre dans un entrepôt qui a des emplacements, il n'y a pas d'*Automatique* : choisissez l'emplacement.

### Date (déclaration) {#prod.orders.floor.reportDate}

La date des mouvements de stock (aujourd'hui, ou jusqu'au lancement de l'ordre ; jamais dans le futur) ; l'expiration du lot fabriqué est comptée à partir d'elle.

### Terminer l'ordre {#prod.orders.floor.complete}

Quand la quantité de l'ordre est fabriquée et que les étapes obligatoires sont enregistrées (aucune bloquante), la carte dit *Tout est fait* et **Terminer l'ordre** fait la même chose que [Terminer](#prod.orders.complete). Avant, elle dit ce qui manque.

## Coproduits et sous-produits {#prod.orders.coproducts}

Ce que la recette fabrique avec le produit (par exemple de la chapelure avec le pain), pour la quantité de l'ordre, dans leur unité de stock : prévu, fabriqué, et la part du coût que chacun prend. Ils entrent en stock à chaque déclaration, en proportion de la quantité déclarée, avec le lot de la déclaration (produit suivi par lot), leur propre durée de conservation et leur emplacement par défaut. Leurs lots se tracent comme ceux du produit (Production > Lots et traçabilité).

## Lots fabriqués et lots utilisés {#prod.orders.lots}

La généalogie de l'ordre : les lots du produit fabriqués (date, lot, expiration, emplacement, quantité, valeur, mouvement de stock, qui) et les lots des matières utilisés (sortie, consommation auto ou retour). Une ligne *Ajustement de coût* n'a pas de quantité : un coût arrivé après la déclaration, mis sur les produits encore en stock. Un clic sur un numéro de mouvement l'ouvre dans **Inventaire > Mouvements de stock**.

### Annuler la déclaration {#prod.orders.reverse}

Sur une déclaration des lots fabriqués, tant que l'ordre est en cours. Les produits sortent du même lot et du même emplacement, les matières consommées automatiquement reviennent au coût auquel elles sont sorties, et l'ordre retrouve sa quantité fabriquée, son coût et sa généalogie d'avant la déclaration. Les mouvements restent dans l'historique, chacun avec son contraire. Refusé quand les produits ne sont plus tous dans leur lot et leur emplacement (vendus, déplacés, utilisés). Une déclaration faite avant l'arrivée de cette fonction n'a pas de bouton **Annuler la déclaration**. Demande la permission *Déclarer*.

### Retourner {#prod.orders.return}

Sur un lot utilisé, remet en stock une quantité qui n'a pas été consommée : elle revient dans le même lot et le même emplacement, au coût auquel elle est sortie. Au plus ce qui a été sorti de ce lot, et seulement ce dont la quantité fabriquée n'a pas eu besoin : pour plus, [annulez](#prod.orders.reverse) d’abord la déclaration.

## Coût réel {#prod.orders.actual}

Affiché une fois que le stock a bougé : la valeur des matières sorties (moins les retours), le coût estimé des opérations pour la quantité fabriquée (la main-d'œuvre n'est pas encore déclarée), le coût réel et le coût réel par unité (la part du produit, sans ses coproduits), le coût estimé pour la quantité fabriquée et **Réel − estimé** (pour tout l'ordre et la quantité fabriquée, coproduits compris : rouge quand l'ordre a coûté plus).

**En cours de fabrication** est ce qui a été sorti et dont la quantité fabriquée n'a pas encore eu besoin. **Coût hors du stock (écart)** est ce qu'aucun produit ne porte : les matières sorties et non utilisées une fois l'ordre terminé, ou un coût arrivé après le départ des produits. Le coût réel est toujours la valeur mise en stock + l'en-cours + cet écart. Les chiffres sont gardés tels quels à la fermeture de l'ordre.

## Opérations et coût {#prod.orders.operations}

Les opérations de la recette avec le temps sur leur ressource (réglage, exécution, attente) pour la quantité, puis les totaux : temps total, coût des matières, coût des opérations, **coût estimé** et coût par unité du produit.

## Historique {#prod.orders.history}

Qui a créé l'ordre et changé son statut, quand, et le commentaire donné.

## Boutons {#prod.orders.buttons}

### Enregistrer {#prod.orders.save}

Enregistre le brouillon. L'ordre reçoit son numéro au premier enregistrement.

### Lancer {#prod.orders.release}

Enregistre le brouillon et le lance : la recette est vérifiée de nouveau (toujours approuvée) et les quantités recalculées. L'ordre est ensuite verrouillé. Demande la permission *Lancer* de l'écran.

### Retour en brouillon {#prod.orders.unrelease}

Ordres lancés seulement, tant que rien n'a été sorti ni produit. L'ordre peut de nouveau être modifié. Vous pouvez donner une raison ; elle va dans l'historique.

### Annuler l'ordre {#prod.orders.cancel}

Ordres brouillons ou lancés, tant que rien n'a été sorti ni produit. L'ordre reste dans la liste comme *Annulé*. Vous pouvez donner une raison ; elle va dans l'historique.

### Terminer {#prod.orders.complete}

Ordres en cours avec une quantité fabriquée. La production est finie : plus rien ne peut être sorti ni déclaré. Refusé tant qu'une étape critique qui bloque est hors limites, et tant qu'une étape obligatoire de la recette qui s'applique n'est pas faite (voir [Étapes de la recette](#prod.orders.steps)). Quand une matière de l'ordre n'a jamais été sortie, elle est nommée et une confirmation est demandée : le coût et la traçabilité du produit ne l'ont pas. Ce qui reste en cours de fabrication va dans l'écart (retournez d'abord les matières qui restent). Demande la permission *Terminer*.

### Rouvrir {#prod.orders.reopen}

Ordres terminés : de nouveau en cours, pour sortir ou déclarer plus. Vous pouvez donner une raison. Demande la permission *Rouvrir*.

### Fermer {#prod.orders.close}

Ordres terminés. Garde le coût réel et l'écart ; l'ordre ne peut plus changer. Demande la permission *Fermer*.

### Supprimer {#prod.orders.delete}

Brouillons seulement. Supprime l'ordre pour de bon. Un ordre lancé est annulé à la place, pour garder son historique.
