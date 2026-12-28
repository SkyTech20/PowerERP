# Écarts sur prix d'achat {#ap.ppv}

Ce que les factures fournisseurs comptabilisées ont facturé à un autre prix que leurs réceptions mises en stock. Quand une facture devient *Comptabilisée* (ou arrive comptabilisée de SkyAI), chaque ligne avec un article et un numéro de réception d'une réception déjà en stock est comparée au coût unitaire que cette réception a mis en stock. La partie de la quantité encore en main absorbe l'écart dans le coût moyen du produit; le reste, la marchandise déjà sortie, est l'écart sur prix d'achat listé ici, pour la comptabilité. Pour un produit au coût standard, le coût standard ne change jamais : tout l'écart est un écart sur prix. L'écran est en lecture seule.

**Où :** **Comptes fournisseurs > Écarts sur prix d'achat**. Il faut la permission *Voir* de l'écran.

## Du {#ap.ppv.from}

La première date de facture de la période (il y a 30 jours par défaut).

## Au {#ap.ppv.to}

La dernière date de facture de la période (aujourd'hui par défaut). Vide : sans limite.

## Fournisseur {#ap.ppv.supplier}

Seulement les factures de ce fournisseur. Vide : tous les fournisseurs.

## Colonnes {#ap.ppv.columns}

Une ligne par ligne de facture comptabilisée sur une ligne de réception (une ligne de facture sur deux lignes de réception du même article donne deux lignes). Toutes les lignes avec un écart de prix sont listées, que le stock l'ait absorbé, que ce soit un écart sur prix, ou les deux.

- **Date de la facture**, **Numéro de facture** (cliquez pour ouvrir la facture) et **Code du fournisseur.**
- **Réception :** la réception et sa ligne.
- **Article :** le produit; *Standard* pour un produit au coût standard.
- **Qté :** la quantité de la ligne de facture sur cette ligne de réception.
- **Coût reçu :** le coût unitaire que la réception a mis en stock (devise de la compagnie).
- **Coût facturé :** le coût unitaire de la facture dans la devise de la compagnie (avec le taux de change de la réception quand la facture est dans la devise de la réception). Il devient le dernier coût du produit.
- **Écart :** (coût facturé - coût reçu) × quantité.
- **Absorbé par le stock :** la partie de l'écart ajoutée à la valeur du stock (la quantité encore en main × l'écart unitaire).
- **Écart sur prix :** l'écart moins ce que le stock a absorbé.
- **GL / CC :** le compte GL et les centres de coûts de la ligne de facture.

Les totaux en bas additionnent les lignes affichées.

## Raison (écarts de valeur du stock) {#ap.ppv.kind}

Le deuxième tableau, **Écarts de valeur du stock**, liste ce que valent les mouvements de stock de la période et que la valeur du stock n'a pas pris. Il suit les dates ci-dessus (ici la date du mouvement), pas le fournisseur. La liste **Raison** en garde une seule :

- **Coût différent du standard :** de la marchandise est entrée à un autre coût que le coût standard du produit. 100 unités achetées à 8,00 avec un coût standard de 5,00 entrent en stock pour 500,00 : l'écart est de 300,00.
- **Entrée dans un stock négatif :** de la marchandise déjà sortie, à un coût estimé, est entrée à un autre coût.
- **Coût standard modifié** et **Méthode de coût modifiée** sur un produit avec du stock en main : la valeur de ce stock a changé, sans mouvement.

**Écart** = valeur du mouvement - changement de la valeur du stock. Au-dessus de zéro, on a payé plus que ce que le stock montre ; en dessous, moins. Pour chaque produit, les valeurs de ses mouvements moins ses écarts donnent le changement de la valeur de son stock.

Ce n'est pas l'écart sur prix d'achat du premier tableau, qui compare la facture à la réception : un montant n'est jamais dans les deux. Les écarts sont enregistrés depuis que cette fonction existe ; les mouvements d'avant n'en ont pas.

## Exporter {#ap.ppv.export}

**Exporter (CSV)** télécharge les lignes des filtres dans un fichier CSV (séparé par des virgules), chaque tableau avec son bouton ; le premier avec plus de colonnes : la méthode de coût, le prix et la devise de la facture, le taux de change, la quantité en main et le mouvement de stock.

## Comment l'écart est calculé {#ap.ppv.rules}

- Le prix facturé est le montant de la ligne divisé par sa quantité (un prix saisi avec 4 décimales compte en entier). Quand le montant facturé est égal, au cent près, à ce que la réception a enregistré (p. ex. 12,35 facturé pour 12,3456 reçu), il n'y a pas d'écart.
- Un article au coût standard sans coût standard est traité comme un article au coût moyen.
- La facture doit être dans la devise de la compagnie ou dans celle de la réception; dans une autre devise la ligne n'est pas ajustée.
- La quantité d'une ligne de facture est prise sur les lignes de réception de son article dans leur ordre, chacune jusqu'à ce qu'elle a reçu moins ce que d'autres factures ont déjà ajusté; une quantité au-delà n'est pas ajustée.
- Une ligne de facture sans numéro de réception, dont la réception n'a pas reçu l'article, ou dont la réception n'est pas encore en stock, n'est pas ajustée à la comptabilisation.
- Les factures comptabilisées avant cette fonction n'ont laissé aucune trace de ce qu'elles ont facturé : leurs quantités ne sont pas déduites quand une facture suivante de la même ligne de réception est ajustée. Une réception mise en stock après la comptabilisation de sa facture est ajustée à ce moment.
- Chaque ajustement est un mouvement de stock *Ajustement de valeur* (sans quantité) dans **Inventaire > Mouvements de stock**, document *Facture* et le numéro de la facture. Il n'est pas sur la fiche de stock, qui liste les quantités.
- *Comptabilisée* est définitif : marquer la facture *Payée* n'ajuste plus rien.
