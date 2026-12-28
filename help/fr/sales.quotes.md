# Soumissions {#sales.quotes}

Les soumissions à vos clients, avec leurs révisions (R1, R2 …), l'approbation des escomptes importants, l'envoi par courriel avec le PDF et la réponse du client (acceptée ou refusée). Les totaux et les taxes sont toujours calculés par le serveur, ligne par ligne, comme sur les factures.

**Où :** **Ventes > Soumissions**. Compris dans tous les forfaits; le forfait Gratuit crée jusqu'à 10 nouvelles soumissions par mois (comptées au premier enregistrement d'une soumission). L'approbation des escomptes et les liens d'acceptation sont dans le forfait Équipe et plus.

Vous voyez les soumissions que votre rôle peut voir : un rôle limité à ses propres dossiers voit ses soumissions; un rôle d'équipe ajoute celles de ses équipes.

## Liste {#sales.quotes.list}

Colonnes : Numéro (avec la révision en cours, p. ex. *Q-00012-R2*), Client, Vendeur, Date, Valide jusqu'au, Total (dans la devise de la soumission) et Statut. Cliquez sur une ligne pour ouvrir la soumission. **Nouveau** crée une soumission.

### Rechercher {#sales.quotes.search}

Trouve une soumission par son numéro, son client ou sa référence.

### Statut {#sales.quotes.status}

Seulement les soumissions dont la révision en cours a ce statut.

### Client {#sales.quotes.customer}

Seulement les soumissions d'un client (son code).

### Vendeur {#sales.quotes.salesperson}

Seulement les soumissions d'un vendeur (le nom d'utilisateur). **Mes soumissions** inscrit votre nom.

### Tri {#sales.quotes.sort}

L'ordre de la liste.

### Vues enregistrées {#sales.quotes.views}

Garde les filtres et le tri sous un nom, pour les rouvrir en un clic. Une vue par défaut s'ouvre à l'ouverture de la liste. Une vue partagée est vue par toute l'entreprise (un rôle qui a le droit de modifier les vues partagées).

## Vie d'une soumission {#sales.quotes.cycle}

1. **Brouillon :** la soumission est saisie et enregistrée. Le premier enregistrement lui donne son numéro. Un brouillon se modifie librement.
2. **En attente d'approbation :** une ligne a un escompte au-dessus du seuil (15 % par défaut) : la soumission est *retenue* et ne peut pas être envoyée avant qu'un gestionnaire l'approuve. Voir [Approbation](#sales.quotes.approval).
3. **Envoyée :** le PDF est produit dans la langue du document, conservé et envoyé par courriel (ou marqué comme envoyé sans courriel). Une révision envoyée ne se modifie plus : faites une nouvelle révision avec **Réviser**.
4. **Acceptée** ou **Refusée :** la réponse du client, par le lien du courriel ou saisie à la main. Une soumission acceptée ne change plus.
5. **Expirée :** une révision envoyée dont la date de validité est passée ne peut plus être acceptée.

## En-tête {#sales.quotes.header}

### Client {#sales.quotes.cCustomer}

Le client de la soumission. Obligatoire. À son choix, la soumission prend sa devise, sa langue, sa liste de prix, ses conditions de paiement et son contact principal.

Changer le client d'un brouillon recalcule aussi les prix des listes. Un prix tapé à la main est conservé seulement si la devise est la même ; un avis donne ce qui a changé. Une approbation déjà donnée est perdue.

### Contact {#sales.quotes.cContactUid}

La personne à qui s'adresse la soumission, parmi les contacts du client. Proposée dans la fenêtre d'envoi.

### Devise {#sales.quotes.cCurrency}

La devise du client. Tous les montants de la soumission sont dans cette devise. Lecture seule.

### Langue du document {#sales.quotes.cLang}

La langue du PDF et du courriel : celle du client, le français par défaut.

### Date {#sales.quotes.dDate}

La date de la soumission. Elle détermine les prix (validité des listes de prix) et les taux de taxes.

### Valide jusqu'au {#sales.quotes.dValidUntil}

Le dernier jour où le client peut accepter la soumission. Vide : la validité des paramètres de ventes. Après cette date, la soumission expire.

### Liste de prix {#sales.quotes.cPriceList}

La liste de prix de la soumission, celle du client par défaut. Un produit sans prix dans cette liste prend son prix de base.

### Référence {#sales.quotes.cReference}

Votre référence ou celle du client (un numéro de demande de prix). Imprimée sur le PDF.

### Facturer à {#sales.quotes.cBillTo}

L'adresse de facturation du client imprimée sur la soumission.

### Livrer à {#sales.quotes.cShipTo}

L'adresse de livraison. Les taxes suivent le lieu de livraison.

## Lignes {#sales.quotes.lines}

Chaque changement d'une ligne envoie la soumission au serveur, qui renvoie les prix nets, les montants, les taxes et les totaux. Une ligne en erreur est entourée de rouge avec son message. Glissez une ligne par sa poignée pour la déplacer, ou utilisez les boutons ↑ et ↓.

### Type {#sales.quotes.lines.cLineType}

*Produit* ou *Service* : une ligne avec un prix. *Section* : un titre qui regroupe les lignes sous lui. *Note* : un texte imprimé entre les lignes. Les sections et les notes n'ont pas de prix.

### Produit {#sales.quotes.lines.cProduct}

Le produit ou le service vendu. Son choix remplit sa description, son unité de vente, son prix et son escompte.

### Description {#sales.quotes.lines.cDescription}

Le texte imprimé sur la ligne. Le nom du produit par défaut; il peut être modifié.

### Qté {#sales.quotes.lines.dQty}

La quantité. Doit être plus grande que zéro. Une nouvelle quantité reprend le prix de son palier de quantité, sauf si vous avez tapé le prix.

### Unité {#sales.quotes.lines.cUOM}

L'unité de la quantité, parmi les unités du produit.

### Prix {#sales.quotes.lines.dPrice}

Le prix unitaire avant l'escompte. Proposé par la liste de prix; un prix que vous tapez est gardé. Ne peut pas être négatif.

### Esc. % {#sales.quotes.lines.dDiscountPct}

L'escompte de la ligne, de 0 à 100. Au-dessus du seuil d'approbation (15 % par défaut), la soumission doit être approuvée avant l'envoi.

### Taxes {#sales.quotes.lines.cTaxGroup}

Le groupe de taxes de la ligne (p. ex. QC = TPS + TVQ). Proposé par le client et l'adresse de livraison.

### Prix net {#sales.quotes.lines.dNetPrice}

Le prix unitaire après l'escompte. Calculé par le serveur.

### Montant {#sales.quotes.lines.dAmount}

Quantité × prix net, avant taxes. Calculé par le serveur.

## Totaux {#sales.quotes.totals}

Les escomptes, le sous-total, chaque taxe et le total, tels que calculés par le serveur. Chaque taxe est arrondie sur chaque ligne, puis additionnée. Exemple : un net de 1 080,00 $ donne TPS 54,00 $ et TVQ 107,73 $, total 1 241,73 $. Les avertissements du calcul (une ligne sans prix, une quantité nulle) sont affichés à côté des totaux.

## Conditions et notes {#sales.quotes.terms}

### Conditions de paiement {#sales.quotes.cTermCode}

Les conditions de paiement imprimées sur la soumission, celles du client par défaut.

### Conditions de livraison {#sales.quotes.cDeliveryTerms}

Comment et quand la marchandise est livrée (p. ex. « FAB Montréal, 3 semaines »). Imprimées.

### Conditions {#sales.quotes.cTermsText}

Les conditions de l'offre, imprimées à la fin du PDF.

### Notes au client {#sales.quotes.cCustomerNotes}

Un message imprimé sur le PDF.

### Notes internes {#sales.quotes.cNotes}

Pour votre équipe seulement : jamais imprimées ni envoyées.

## Enregistrer {#sales.quotes.save}

**Enregistrer** est au bas de la soumission. Si quelqu'un d'autre a modifié la soumission depuis son ouverture, l'enregistrement est refusé et un message propose de la **Recharger**. Avec le forfait Gratuit, le premier enregistrement d'une nouvelle soumission utilise une soumission du mois : quand elles sont toutes utilisées, un message mène à **Mon forfait**.

## Révisions {#sales.quotes.revisions}

La barre au-dessus de la soumission liste ses révisions R1, R2 … avec leur statut. **PDF** ouvre le PDF conservé à l'envoi d'une révision : les anciennes révisions restent disponibles. **Réviser** crée la révision suivante en brouillon, avec les mêmes lignes et prix; la précédente devient *Remplacée* et ses liens d'acceptation ne fonctionnent plus. **Aperçu PDF** montre le brouillon en cours avec le filigrane BROUILLON (non conservé).

## Approbation {#sales.quotes.approval}

Quand l'escompte d'une ligne dépasse le seuil (15 % par défaut, dans les paramètres de ventes), la soumission est *retenue* : **Soumettre pour approbation** l'envoie à un gestionnaire, qui l'**Approuve** ou la **Rejette** avec un motif (elle revient en brouillon). Personne n'approuve sa propre soumission, sauf le propriétaire de l'entreprise. Modifier une soumission approuvée annule l'approbation. Compris dans le forfait Équipe et plus.

## Envoyer {#sales.quotes.send}

Envoie le PDF par courriel aux contacts cochés et aux adresses tapées, avec le modèle et votre message, dans la langue du document. **Marquer comme envoyée sans courriel** enregistre l'envoi (p. ex. une soumission remise en main propre) sans courriel. Dans les deux cas, le PDF est conservé et la révision devient *Envoyée*.

## Acceptation manuelle {#sales.quotes.accept}

Enregistre une acceptation reçue hors du lien : qui a accepté, à quelle date, et la preuve (un fichier comme le courriel ou le bon de commande du client, ou une note). La preuve est obligatoire. Seule la révision en cours, envoyée et non expirée, peut être acceptée.

## Refus {#sales.quotes.decline}

Enregistre que le client a refusé la révision, avec le motif.

## Historique {#sales.quotes.events}

Les événements de la soumission, du plus récent au plus ancien : approbation demandée, approuvée, envoyée (à qui), consultée, acceptée, refusée, expirée, remplacée.
