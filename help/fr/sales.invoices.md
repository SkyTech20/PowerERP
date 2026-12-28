# Factures clients {#sales.invoices}

Les factures et notes de crédit à vos clients (B2B, Québec, en CAD). Une facture commence en brouillon, est vérifiée, puis comptabilisée : c'est seulement à ce moment que le stock sort et que la facture reçoit son numéro. Les paiements ne sont pas encore suivis (pas de comptes clients).

**Où :** **Ventes > Factures**.

## Liste {#sales.invoices.list}

Colonnes : Brouillon no, Type (*Facture* ou *Note de crédit*), No de facture, Facture créditée, Date, Client, Nom, BC du client, nombre de lignes, Total et Statut.

Filtres : Statut, Type et Client. **Nouveau** crée une facture en brouillon.

## Vie d'une facture {#sales.invoices.cycle}

1. **Brouillon :** créé avec **Nouveau**. Il reçoit un numéro de brouillon (*Brouillon no*) et peut être modifié ou supprimé librement.
2. **Vérifier :** dit si la facture peut être comptabilisée et montre le stock qui va sortir. Rien n'est modifié. Voir [Vérifier](#sales.invoices.check).
3. **Comptabiliser :** sort le stock, donne le numéro définitif de la facture et verrouille le document. Une facture comptabilisée ne peut plus être modifiée ni supprimée : pour la corriger, faites une [note de crédit](#sales.invoices.creditnote). Voir [Comptabiliser](#sales.invoices.post).
4. **Imprimer :** imprime ou enregistre en PDF, en français ou en anglais. Fonctionne aussi sur un brouillon, avec le filigrane BROUILLON. Voir [Imprimer](#sales.invoices.print).

## En-tête {#sales.invoices.header}

### Facture créditée {#sales.invoices.cOrigInvoice}

Notes de crédit seulement. Le numéro de la facture que la note crédite. Lecture seule.

### Client {#sales.invoices.cCustomer}

Le client facturé. Obligatoire. Seuls les clients actifs peuvent être choisis. Au choix du client, le système propose son adresse de livraison par défaut, son entrepôt, sa langue et son terme de paiement. Sur une note de crédit, il vient de la facture et ne peut pas être changé.

Quand vous changez le client d'un brouillon, la devise, le terme, les taxes et les prix deviennent ceux du nouveau client. Les prix d'une liste sont recalculés. Un prix tapé à la main est conservé seulement si la devise est la même. Si la devise change, une ligne sans prix dans la nouvelle devise doit en recevoir un avant l'enregistrement. Les escomptes sont remplacés avec leurs prix, même ceux tapés à la main. Un avis donne les lignes recalculées, les prix conservés, les lignes sans prix, les escomptes et les champs d'en-tête remplacés : vérifiez-les.

### Date {#sales.invoices.dDate}

Date de la facture. Elle détermine le prix (validité de la liste de prix) et les taux de taxes.

### BC du client {#sales.invoices.cCustomerPO}

Le numéro de bon de commande du client. Imprimé sur la facture.

### Livrer à {#sales.invoices.cShipTo}

L'adresse de livraison du client. Les taxes suivent le lieu de livraison : livrer à Ottawa la marchandise d'un client du Québec donne la TVH-ON au lieu de la TPS + TVQ.

### Groupe de taxes {#sales.invoices.cTaxGroup}

Lecture seule. Le groupe de taxes de l'adresse de livraison, sinon celui du client.

### Devise {#sales.invoices.cCurrency}

Lecture seule. La devise du client. Tous les montants de la facture sont dans cette devise, à l'écran et à l'impression.

### Entrepôt d'expédition {#sales.invoices.cWarehouse}

L'entrepôt d'où sort la marchandise quand la facture est comptabilisée.

### Langue des factures {#sales.invoices.cLang}

*Celle du client* (celle de la fiche client), *Français* ou *Anglais*, pour cette facture seulement. Elle fixe la langue de l'impression et des descriptions de produits sur les lignes.

### Terme de paiement {#sales.invoices.cTermCode}

Terme de paiement imprimé sur la facture : celui du client quand il est vide. Choisissez un terme de la liste, ou tapez un code `nXX` (par exemple `n30` : date de la facture + XX jours). Un nouveau code inconnu est refusé. Un brouillon qui en a déjà un peut encore être enregistré et comptabilisé : un avis le dit, et la facture est due à sa propre date. L'échéance est calculée à partir du terme. N'apparaît pas sur une note de crédit.

### Description du terme {#sales.invoices.cTermDesc}

Texte du terme de paiement, imprimé (par exemple *net 30 jours*). Rempli à partir du code, et modifiable.

### Notes {#sales.invoices.cNotes}

Texte imprimé sur la facture, au-dessus de la note de l'entreprise.

### Comptabilisée le {#sales.invoices.dPosted}

Date de comptabilisation. Factures comptabilisées seulement.

### Échéance {#sales.invoices.dDueDate}

Le jour où la facture doit être payée, calculé à partir de son terme de paiement à la comptabilisation. Factures comptabilisées seulement.

### Comptabilisée par {#sales.invoices.cPostedBy}

Utilisateur qui a comptabilisé la facture. Factures comptabilisées seulement.

### Coût des marchandises vendues {#sales.invoices.dCost}

Coût du stock sorti, au coût de chaque lot. Factures comptabilisées seulement.

## Lignes {#sales.invoices.lines}

Les prix, escomptes, taxes et totaux sont recalculés à la saisie.

Le compte GL, le centre de coûts (CC1, CC2) et le projet d'une ligne sont dans une rangée sous elle, fermée : le ⚙ au bout de la ligne l'ouvre (⚠ quand la ligne a un produit et pas de compte GL), **Afficher la comptabilité** les ouvre toutes. Un enregistrement refusé à cause de l'un d'eux ouvre la rangée de cette ligne.

### Produit {#sales.invoices.lines.cProduct}

Un produit vendable et actif. Le choisir remplit la description, l'unité, le prix et l'escompte du client.

### Description {#sales.invoices.lines.cDescription}

Vient du produit, dans la langue de la facture. Modifiable.

### Quantité {#sales.invoices.lines.dQty}

Quantité vendue, dans l'unité de la ligne.

### Unité {#sales.invoices.lines.cUOM}

Remplie avec l'unité de vente du produit. La liste ne montre que les unités du produit : son unité de stock, ses emballages et les conversions générales de l'unité de stock (par exemple KG, G et LB pour la farine).

### Prix unitaire {#sales.invoices.lines.dPrice}

Le prix du client à la date de la facture et dans sa devise : celui de sa propre liste de prix, sinon de sa liste par paliers, sinon le prix de base du produit (Prix 1) (voir [Comment le prix est trouvé](#sales.priceLists.order)). Un prix tapé à la main est conservé. Changer le produit, la quantité ou l'unité reprend le prix du client. Un produit dont le prix de base est dans une autre devise n'a pas de prix : saisissez-le.

### Escompte % {#sales.invoices.lines.dDiscountPct}

L'escompte du client : celui de la ligne de la liste de prix, sinon de la catégorie dans la liste, sinon du client. Un escompte tapé à la main est conservé.

### Prix net {#sales.invoices.lines.dNetPrice}

Prix × (1 − escompte %). Calculé. Sous le *Prix minimum* du produit, la facture ne peut pas être enregistrée.

### Montant {#sales.invoices.lines.dAmount}

Quantité × prix net. Calculé.

### Taxe {#sales.invoices.lines.cTaxGroup}

Groupe de taxes de la ligne : celui de la facture, sauf pour les produits détaxés (par exemple le pain, groupe ZERO), qui gardent le leur.

### Retour {#sales.invoices.lines.lReturn}

Notes de crédit seulement. Cochée : la marchandise revient en stock, dans le même lot, la même date d'expiration, le même numéro de série et le même emplacement d'où elle est sortie, au coût de sortie. Décochée : rien ne revient en stock. Avec un prix plus bas que celui de la facture, c'est un ajustement de prix : il crédite un montant seulement, et la marchandise peut encore être retournée plus tard. Seulement pour les produits stockés.

### GL {#sales.invoices.lines.cGL}

Le compte du grand livre (revenus) où la ligne est imputée. Vide, il est rempli à partir du produit quand la ligne en reçoit un : le *GL - ventes (revenus)* du produit ; sur une note de crédit, d'abord celui de la ligne de facture créditée. Une valeur saisie est gardée. Un produit qui n'en a pas le laisse vide : les totaux montrent alors *Lignes sans compte GL* ; l'enregistrement fonctionne quand même. Il n'est pas imprimé.

### CC1 {#sales.invoices.lines.cCC1}

Le département (centre de coûts) de la ligne, choisi dans la liste (**Grand livre > Comptes GL / Centres de coûts**, onglet **Centres de coûts**). Obligatoire quand le compte GL de la ligne a *Exige un centre de coûts*. Vide (avec CC2), il prend le *Centre de coûts* du produit (sur une note de crédit, d'abord celui de la ligne de facture).

### CC2 {#sales.invoices.lines.cCC2}

Un sous-département du département en CC1 (la liste ne montre que les siens). Vide : le département lui-même.

### Projet {#sales.invoices.lines.cProject}

Le projet de la ligne (**Grand livre > Projets**). Vide, il prend le projet du produit (sur une note de crédit, d'abord celui de la ligne de facture). Il doit exister et être actif.

## Totaux {#sales.invoices.totals}

- **Escomptes accordés :** ce que le client a économisé avec les escomptes.
- **Sous-total :** somme des lignes.
- **Taxes :** une ligne par taxe (TPS, TVQ, TVH...), calculée sur le total des lignes de chaque groupe de taxes, à la date de la facture.
- **Total.**

## Boutons {#sales.invoices.buttons}

### Enregistrer {#sales.invoices.save}

Enregistre le brouillon. Refusé quand le prix net d'une ligne est sous le prix minimum du produit.

### Vérifier {#sales.invoices.check}

Affiche *Prête à comptabiliser* ou *À corriger avant de comptabiliser*, avec les problèmes (par exemple stock insuffisant à la ligne 1, facture sans lignes, aucun entrepôt). Affiche aussi *Stock à sortir* : quel lot, numéro de série et emplacement vont sortir, dans l'ordre de sortie de chaque produit (FEFO, PEPS ou DEPS). Un lot expiré aujourd'hui, ou à la date de la facture, n'est jamais vendu. Rien n'est modifié.

### Comptabiliser {#sales.invoices.post}

Demande une confirmation, vérifie de nouveau et comptabilise. Si quelque chose échoue, rien ne sort du stock. Après la comptabilisation, la facture est en lecture seule et *Stock sorti* montre le coût de chaque ligne.

### Recalculer les prix {#sales.invoices.reprice}

Brouillons seulement (pas une note de crédit). Après une confirmation, enregistre le brouillon et recalcule le prix de ses lignes avec les listes de prix valides à sa date : utile quand une liste de prix a changé après la création du brouillon. Les prix tapés à la main sont conservés. Une facture comptabilisée ne change jamais. Forfaits Équipe et plus.

### Imprimer {#sales.invoices.print}

Ouvre la page d'impression, pour imprimer ou enregistrer en PDF à partir du navigateur. La langue est celle de la facture; pour en forcer une, ajoutez `?lang=en` ou `?lang=fr` à l'adresse de la page.

### Note de crédit {#sales.invoices.credit}

Factures comptabilisées seulement. Fait une note de crédit à partir de la facture : voir [Note de crédit](#sales.invoices.creditnote).

### Supprimer {#sales.invoices.delete}

Brouillons seulement. Un brouillon supprimé n'utilise pas de numéro de facture, puisque le numéro est donné à la comptabilisation.

## Numérotation {#sales.invoices.numbers}

- Brouillons : *Brouillon no* 1, 2, 3...
- Factures comptabilisées : 1, 2, 3... ou à partir du numéro de *Les numéros de facture commencent à* (**Administration > Paramètres système > Profil de l'entreprise**).
- Notes de crédit comptabilisées : NC-1, NC-2...

## Note de crédit {#sales.invoices.creditnote}

Sert à reprendre de la marchandise, ou à accorder une réduction de prix, sur une facture déjà comptabilisée.

**Comment :** ouvrez la facture comptabilisée, cliquez sur **Note de crédit** et confirmez. Une note de crédit en brouillon s'ouvre avec toutes les lignes de la facture pas encore créditées.

Ce qui change par rapport à une facture :

- *Facture créditée* montre le numéro de la facture.
- Client, Livrer à, Entrepôt d'expédition et Groupe de taxes viennent de la facture et ne peuvent pas être changés. Il n'y a pas de terme de paiement.
- Chaque ligne crédite une ligne de la facture, au prix et à l'escompte de la facture sauf si vous en tapez d'autres. La quantité ne peut pas dépasser ce qui a été facturé et pas encore crédité. Vous pouvez supprimer des lignes ou baisser des quantités. Un ajustement de prix (*Retour* décoché, prix plus bas) ne compte pas dans cette quantité. Le total crédité ne dépasse jamais la facture. Un produit qui n'est pas sur la facture est refusé.
- *Retour* décide si la marchandise revient en stock : voir [Retour](#sales.invoices.lines.lReturn).

À la comptabilisation, la note reçoit le numéro NC-n et le panneau montre *Stock remis*. **Inventaire > Mouvements de stock** montre un ajustement ADJ positif avec le document SO NC-n. La facture d'origine reste comptabilisée, avec le même numéro.

Cliquer de nouveau sur **Note de crédit** sur la facture ne reprend que ce qui reste à créditer, au prix qui reste après un ajustement de prix. Si la marchandise est revenue plus tôt à un prix plus bas (des frais de retour), elle propose le montant retenu et un avis le dit : supprimez la ligne pour le garder. Quand tout est crédité : *Toutes les lignes de cette facture sont déjà créditées*.

L'impression indique NOTE DE CRÉDIT / CREDIT NOTE, avec le numéro NC-n et la ligne *Facture créditée / Invoice credited*.

## Messages d'erreur fréquents {#sales.invoices.errors}

| Message | Cause |
|---|---|
| Le prix net est sous le prix minimum du produit | Le prix net de la ligne est plus bas que le *Prix minimum* du produit. |
| Stock disponible insuffisant | L'entrepôt n'a pas la quantité (les lots expirés ne comptent pas). |
| Plus que la quantité facturée et pas encore créditée | Une note de crédit avec une quantité au-dessus de ce qui reste sur la ligne de la facture. |
| Plus que le montant qui reste à créditer sur la ligne de la facture | Les notes de crédit d'une ligne, ajustements de prix compris, ne peuvent pas dépasser son montant. |
| Ce produit n'est pas sur la facture créditée | Une note de crédit avec un produit qui n'était pas sur la facture. |
| Seule une facture comptabilisée peut être créditée | Tentative de créditer un brouillon. |
| Ce produit n'est pas vendu | Le produit a *Vendable* décoché ou n'est pas actif. |
| Toutes les lignes de cette facture sont déjà créditées | La facture est entièrement créditée. |
