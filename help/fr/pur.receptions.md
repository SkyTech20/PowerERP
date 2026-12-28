# Réceptions {#pur.receptions}

Les marchandises reçues sur un bon de commande. **Mettre en stock** fait entrer les marchandises en stock et baisser la quantité *en commande* des produits, avec leur lot, le lot du fournisseur, la date d'expiration et l'emplacement : c'est ce qui permet de remonter d'un lot à son fournisseur (une étape en arrière de la traçabilité des aliments, RSAC).

**Où :** **Achats > Réceptions**.

## Liste {#pur.receptions.list}

Colonnes : No de réception, Date de réception, No de BC, Code fournisseur, Nom du fournisseur, Statut, Lignes, Total, Non facturé et En stock. Filtres : Non facturé, En stock. **Nouveau** crée une réception.

## Vie d'une réception {#pur.receptions.cycle}

1. **Nouveau**, choisissez le BC : le fournisseur et les lignes sont remplis. Changez les quantités reçues, saisissez le lot du fournisseur de chaque ligne, **Enregistrer**.
2. **Vérifier** : montre où ira chaque ligne (emplacement, lot, expiration) et ce qu'il faut corriger d'abord. Rien n'est changé.
3. **Mettre en stock** : les marchandises entrent en stock. La réception affiche *En stock* et ne peut plus être modifiée ni supprimée.

Une réception nommée par une facture comptabilisée ou payée ne peut pas être supprimée, changée de bon de commande, ni réduite sous la quantité facturée.

Une erreur trouvée plus tard se corrige par un mouvement dans **Inventaire > Mouvements de stock** (un ajustement ou un transfert).

## Général {#pur.receptions.general}

### No de réception {#pur.receptions.NoReception}

Numéro de la réception, en chiffres seulement. Obligatoire, unique. Il ne peut plus être changé ensuite.

### Date de réception {#pur.receptions.DateReception}

Jour où les marchandises sont arrivées. Obligatoire. Aujourd'hui par défaut.

### No de BC {#pur.receptions.NoBonCommande}

Le bon de commande reçu : il doit exister, et le fournisseur de la réception doit être celui de la commande (avec un fournisseur choisi, seuls ses bons de commande sont proposés). Obligatoire. Le choisir remplit le fournisseur (s'il est vide), la devise de la commande et, quand la réception n'a pas encore de lignes, une ligne par ligne de la commande, avec la quantité reçue égale à la quantité commandée.

### Statut {#pur.receptions.Statut}

*Reçu*, *En cours* ou *Partiellement reçu*, ou un autre texte. À titre d'information.

### Code fournisseur {#pur.receptions.CodeFournisseur}

Le fournisseur. Rempli à partir du bon de commande ; un fournisseur sans numéro de TPS / TVQ ne facture pas de TPS / TVQ.

### Nom du fournisseur {#pur.receptions.Fournisseur}

Rempli à partir du fournisseur. Vide = le nom du fournisseur à l'enregistrement.

### Entrepôt {#pur.receptions.Entrepot}

L'entrepôt qui a reçu les marchandises.

### Reçu par {#pur.receptions.ResponsableReception}

Qui a reçu les marchandises. Texte libre.

### Devise {#pur.receptions.Devise}

*CAD*, *USD* ou *EUR* : la devise des montants, remplie à partir du bon de commande. **Vérifier** avertit quand ce n'est pas celle de la commande. Une réception dans une autre devise que celle de l'entreprise (**Administration > Paramètres du système**, Devise) a besoin de son taux de change pour entrer en stock.

### Taux de change {#pur.receptions.dTauxChange}

La devise de l'entreprise pour 1 unité de la devise de la réception, par exemple `1,365` quand 1 USD = 1,365 CAD. Requis pour entrer en stock une réception dans une autre devise : ses coûts unitaires entrent dans le stock convertis (coût moyen, dernier coût et valeur du stock dans la devise de l'entreprise). Vide pour une réception dans la devise de l'entreprise.

### Non facturé {#pur.receptions.lUnbilled}

Coché : la réception attend encore une facture fournisseur (coché sur une nouvelle réception). Lecture seule : les factures fournisseur le gèrent. Il est décoché quand les factures facturent tout ce qu'elle a reçu (pour chaque article, la quantité des lignes de facture avec son numéro de réception, et des lignes sans numéro de réception des factures de son bon de commande, atteint la quantité reçue). Supprimer une facture, baisser ses quantités, ou corriger les quantités reçues le coche à nouveau (et les corriger à ce qui est facturé le décoche). Enregistrer la réception (Enregistrer, Vérifier, Mettre en stock) ne le change jamais de lui-même.

### Commentaires {#pur.receptions.Commentaires}

Texte libre (dommages, boîtes manquantes...).

### Mise en stock le {#pur.receptions.dStockPosted}

Quand la réception a été mise en stock. Affiché une fois en stock.

### Mise en stock par {#pur.receptions.cStockPostedBy}

L'utilisateur qui a mis la réception en stock.

## Lignes {#pur.receptions.lines}

Une ligne par article reçu. Une ligne sans article ni description est retirée à l'enregistrement. Le montant d'une ligne est la quantité reçue × le coût unitaire. Les quantités sont dans l'**unité de stock** du produit (comme les lignes du BC).

Le compte GL, le centre de coûts (CC1, CC2) et le projet d'une ligne sont dans une rangée sous elle, fermée : le ⚙ au bout de la ligne l'ouvre (⚠ quand la ligne a un produit et pas de compte GL), **Afficher la comptabilité** les ouvre toutes. Un enregistrement refusé à cause de l'un d'eux ouvre la rangée de cette ligne.

Pour recevoir un article en deux lots, ajoutez une deuxième ligne avec le même article et partagez la quantité.

### Article {#pur.receptions.lines.CodeArticle}

Code du produit reçu (rempli à partir du bon de commande). Une ligne sans article (transport, un service) n'est pas mise en stock.

### Description {#pur.receptions.lines.Description}

Ce qui est reçu.

### Qté commandée {#pur.receptions.lines.QuantiteCommandee}

Quantité sur le bon de commande. Pour comparer.

### Qté reçue {#pur.receptions.lines.QuantiteRecue}

Quantité vraiment reçue, en unités de stock. C'est la quantité qui entre en stock ; elle est alors retirée de la quantité en commande. 0 = rien de reçu sur cette ligne.

### Coût unitaire {#pur.receptions.lines.PrixUnitaire}

Prix d'une unité, dans la devise de la réception. C'est le coût du stock reçu ; il met à jour le coût moyen et le dernier coût du produit ; dans une autre devise que celle de l'entreprise, il est converti avec le taux de change. Il ne peut pas être négatif ; un prix vide ou à 0 donne un avertissement à **Vérifier**.

### Lot fournisseur {#pur.receptions.lines.cSupplierLot}

Le numéro de lot du fournisseur, tel qu'imprimé sur l'emballage ou le bon de livraison. Gardé avec le lot et affiché sur le mouvement de stock : il répond à « quel lot du fournisseur est dans notre lot? » lors d'un rappel.

### Lot {#pur.receptions.lines.cLot}

Notre numéro de lot en stock. Laissez-le vide : pour un produit suivi par lot, l'ERP donne `<réception>-<ligne>` (par exemple `900107-1`). N'en saisissez un que si vous numérotez vos lots vous-même. Les produits sans suivi par lot n'ont pas de lot.

### Expiration {#pur.receptions.lines.dExpiry}

Date d'expiration des marchandises. Laissez-la vide : pour un produit avec date d'expiration, l'ERP prend la date de réception + la durée de conservation du produit (**Inventaire > Produits**, onglet Inventaire). Obligatoire quand le produit a une date d'expiration et pas de durée de conservation. Un lot a une seule date : quand il est déjà en stock avec une autre, la plus proche des deux est gardée et un avertissement le dit.

### Emplacement {#pur.receptions.lines.cLocation}

Où les marchandises sont rangées dans l'entrepôt. Laissez-le vide : l'ERP prend l'emplacement par défaut du produit dans cet entrepôt (**Inventaire > Paramètres de réapprovisionnement**), sinon l'emplacement de réception de l'entrepôt. Quand l'emplacement par défaut contient déjà un autre lot du produit (un lot par emplacement), il prend l'emplacement de réception à la place. Un emplacement saisi est gardé tel quel.

### No de série {#pur.receptions.lines.cSerial}

Pour un produit avec numéros de série : une ligne par unité, quantité 1, avec son numéro de série.

### GL {#pur.receptions.lines.cGL}

Le compte du grand livre de la ligne, pour la facture fournisseur. Vide, il prend celui de la ligne du bon de commande du même article, sinon celui du produit : le *GL - inventaire* du produit s'il est stocké, sinon son *GL - achats / dépenses*. Une valeur saisie est gardée. Un produit qui n'en a pas le laisse vide : les totaux montrent alors *Lignes sans compte GL* ; l'enregistrement fonctionne quand même.

### CC1 {#pur.receptions.lines.cCC1}

Le département (centre de coûts) de la ligne, choisi dans la liste (**Grand livre > Comptes GL / Centres de coûts**, onglet **Centres de coûts**). Obligatoire quand le compte GL de la ligne a *Exige un centre de coûts*. Vide (avec CC2), il prend celui de la ligne du bon de commande, sinon le *Centre de coûts* du produit.

### CC2 {#pur.receptions.lines.cCC2}

Un sous-département du département en CC1 (la liste ne montre que les siens). Vide : le département lui-même.

### Projet {#pur.receptions.lines.cProject}

Le projet de la ligne (**Grand livre > Projets**). Vide, il prend le projet du produit (après celui de la ligne du bon de commande). Il doit exister et être actif.

## Totaux {#pur.receptions.totals}

Sous-total (les lignes), transport, taxes et total, dans la devise de la réception. Les taxes sont calculées par le serveur : chaque ligne selon le groupe de taxes d'achat de son produit (**Inventaire > Produits**, par exemple ZERO : pas de taxe, QC : TPS + TVQ) ; le transport et les lignes sans produit ou sans groupe à 5 % de TPS et 9,975 % de TVQ. Un fournisseur sans numéro de TPS ne facture pas de TPS, sans numéro de TVQ pas de TVQ. Elles sont affichées de nouveau quand le fournisseur, la date, un produit, une quantité, un prix ou le transport change, et recalculées à l'enregistrement.

### Transport {#pur.receptions.Transport}

Frais de livraison de la réception. Ils sont taxés selon les numéros de TPS / TVQ du fournisseur.

### TPS {#pur.receptions.TPS}

La taxe fédérale. Calculée, lecture seule.

### TVQ {#pur.receptions.TVQ}

La taxe du Québec. Calculée, lecture seule.

## Boutons {#pur.receptions.buttons}

### Enregistrer {#pur.receptions.save}

Enregistre la réception. Rien n'entre encore en stock.

### Vérifier {#pur.receptions.check}

Enregistre, puis montre *Ce qui entre en stock* : pour chaque ligne la quantité, l'emplacement, le lot, le lot fournisseur, l'expiration et le numéro de série qui seront utilisés, ou pourquoi la ligne est ignorée (sans article, produit non stocké, rien de reçu). Au-dessus, *Prête* ou *À corriger avant la mise en stock* avec les problèmes : par exemple un article qui n'est pas dans les produits, un numéro de série manquant, un emplacement bloqué, un emplacement qui contient déjà un autre lot. Avertissements (elle peut quand même être mise en stock) : un produit qui n'est pas sur le bon de commande, une quantité au-delà de ce que la commande attend encore, aucun prix ou un prix de 0, une autre devise que celle de la commande, la conversion d'une autre devise, un lot déjà en stock avec une autre date d'expiration. Rien n'est changé.

### Mettre en stock {#pur.receptions.post}

Demande une confirmation, vérifie de nouveau et met toutes les lignes en stock d'un coup (un mouvement de stock par ligne, document *Réception* et le numéro de la réception). Si quelque chose échoue, rien n'entre. Ensuite la réception est en lecture seule et *Mis en stock* liste ses mouvements ; cliquez sur un numéro de mouvement pour l'ouvrir. Demande le droit *Comptabiliser* de l'écran Réceptions (**Administration > Rôles**).

### Supprimer {#pur.receptions.delete}

Seulement une réception qui n'est pas encore en stock et qu'aucune facture *Comptabilisée* ou *Payée* ne nomme.
