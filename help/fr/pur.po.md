# Bons de commande {#pur.po}

Les commandes envoyées aux fournisseurs, avec leurs lignes et leurs totaux. Les réceptions se font sur eux, et les factures fournisseurs les facturent.

**Où :** **Achats > Bons de commande**.

## Liste {#pur.po.list}

Colonnes : No de BC, Date de commande, Code fournisseur, Nom du fournisseur, Nom de l'acheteur, Lignes, Total, Commande ouverte, Non facturé et Solde fermé. Filtres : Non facturé, Solde fermé. **Nouveau** crée un bon de commande. **Inventaire > Réapprovisionnement** peut aussi en créer à partir de sa suggestion.

## Général {#pur.po.general}

### No de BC {#pur.po.cPO}

Numéro de la commande. Obligatoire, unique. Il ne peut plus être changé ensuite.

### Date de commande {#pur.po.dCreationDate}

Date de la commande. Aujourd'hui par défaut.

### Code fournisseur {#pur.po.cSupplierCode}

Le fournisseur (**Comptes fournisseurs > Fournisseurs**). Obligatoire. Le choisir remplit le nom du fournisseur ; un fournisseur sans numéro de TPS / TVQ ne facture pas de TPS / TVQ.

### Nom du fournisseur {#pur.po.cSupplierName}

Rempli à partir du fournisseur. Vide = le nom du fournisseur à l'enregistrement.

### Code acheteur {#pur.po.cBuyerCode}

Qui achète. Choisissez dans la liste ou tapez un code ; le choisir remplit le nom de l'acheteur.

### Nom de l'acheteur {#pur.po.cBuyerName}

Nom de l'acheteur.

### Demandeur {#pur.po.cApplicantCode}

Qui a demandé l'achat. Texte libre.

### Compagnie {#pur.po.COMPANY}

La compagnie de la commande. Lecture seule.

### Devise {#pur.po.cDevise}

La devise des prix : *CAD*, *USD* ou *EUR*. Vide sur une nouvelle commande : la devise de l'entreprise. Les réceptions et les factures fournisseur de la commande la prennent, et elle ne peut plus changer dès qu'il y en a une. Vide sur une ancienne commande : sa devise n'est pas connue (choisissez-la avant de recevoir le reste).

### Commande ouverte {#pur.po.lBlanketOrder}

Une commande ouverte pour une période, reçue et facturée en plusieurs fois.

### Non facturé {#pur.po.lUnbilled}

Coché : la commande attend encore une facture fournisseur (coché sur une nouvelle commande). Lecture seule : les factures fournisseur le gèrent. Il est décoché quand les factures facturent toutes les réceptions de la commande, et coché à nouveau quand l'une d'elles attend de nouveau une facture (une facture supprimée, une réception corrigée). Enregistrer la commande ne le change jamais. Les factures ne changent pas la quantité *en commande* (voir [Fermer le solde](#pur.po.close)).

## Fermer le solde {#pur.po.close}

La quantité *en commande* d'un produit (Stock en main, Réapprovisionnement) est ce qui reste à recevoir : pour chaque commande, la quantité commandée moins ce que ses réceptions ont mis en stock, facturé ou non. Une réception pas encore mise en stock ne la fait pas baisser, et recevoir trop sur une commande n'enlève rien aux autres.

Quand le fournisseur ne livrera pas le reste, **Fermer le solde** (après confirmation) le retire de la quantité en commande ; la commande affiche *Solde fermé*. Elle peut encore être reçue et facturée. **Rouvrir le solde** le remet. Ces deux boutons n'enregistrent que cela : enregistrez d'abord les autres modifications du formulaire.

L'ERP a fermé lui-même les commandes plus anciennes dont rien n'a jamais été mis en stock (facturées, ou reçues au complet avant que les réceptions entrent en stock) : elles affichent *Solde fermé par l'ERP*. Saisir, corriger, supprimer ou mettre en stock une réception d'une telle commande la rouvre ; une commande que vous avez fermée vous-même reste fermée.

## Lignes {#pur.po.lines}

Une ligne par article commandé. Une ligne sans article ni description est retirée à l'enregistrement. Le montant d'une ligne est la quantité × le coût unitaire.

Le compte GL, le centre de coûts (CC1, CC2) et le projet d'une ligne sont dans une rangée sous elle, fermée : le ⚙ au bout de la ligne l'ouvre (⚠ quand la ligne a un produit et pas de compte GL), **Afficher la comptabilité** les ouvre toutes. Un enregistrement refusé à cause de l'un d'eux ouvre la rangée de cette ligne.

### # {#pur.po.lines.cUnique}

Numéro de la ligne. Donné dans l'ordre.

### Article {#pur.po.lines.cProductcode}

Code du produit commandé.

### Description {#pur.po.lines.cProductDesc}

Ce qui est commandé.

### Qté {#pur.po.lines.dQuantity}

Quantité commandée, dans l'unité de stock.

### Coût unitaire {#pur.po.lines.dUnitCost}

Prix d'une unité.

### GL {#pur.po.lines.cGL}

Le compte du grand livre où la ligne est imputée. Vide, il est rempli à partir du produit quand la ligne en reçoit un : le *GL - inventaire* du produit s'il est stocké, sinon son *GL - achats / dépenses*. Une valeur saisie est gardée. Un produit qui n'en a pas le laisse vide : les totaux montrent alors *Lignes sans compte GL* ; l'enregistrement fonctionne quand même. Les réceptions et la facture fournisseur de la commande le reprennent.

### CC1 {#pur.po.lines.cCC1}

Le département (centre de coûts) de la ligne, choisi dans la liste (**Grand livre > Comptes GL / Centres de coûts**, onglet **Centres de coûts**). Obligatoire quand le compte GL de la ligne a *Exige un centre de coûts*. Vide (avec CC2), il prend le *Centre de coûts* du produit.

### CC2 {#pur.po.lines.cCC2}

Un sous-département du département en CC1 (la liste ne montre que les siens). Vide : le département lui-même.

### Projet {#pur.po.lines.cProject}

Le projet de la ligne (**Grand livre > Projets**). Vide, il prend le projet du produit. Il doit exister et être actif.

## Totaux {#pur.po.totals}

Sous-total (les lignes), transport, taxes et total. Les taxes sont calculées par le serveur : chaque ligne selon le groupe de taxes d'achat de son produit (**Inventaire > Produits**, par exemple ZERO : pas de taxe, QC : TPS + TVQ) ; le transport et les lignes sans produit ou sans groupe à 5 % de TPS et 9,975 % de TVQ. Un fournisseur sans numéro de TPS ne facture pas de TPS, sans numéro de TVQ pas de TVQ. Elles sont affichées de nouveau quand le fournisseur, la date, un produit, une quantité, un prix ou le transport change, et recalculées à l'enregistrement.

### Transport {#pur.po.dFreight}

Frais de livraison ajoutés à la commande. Ils sont taxés selon les numéros de TPS / TVQ du fournisseur.

### TPS {#pur.po.dGST}

La taxe fédérale. Calculée, lecture seule.

### TVQ {#pur.po.dPST}

La taxe du Québec. Calculée, lecture seule.
