# Factures fournisseurs {#ap.invoices}

Les factures reçues des fournisseurs, saisies ici ou envoyées par SkyAI. Une facture facture les réceptions d'un bon de commande : quand les factures facturent toutes les quantités qu'une réception a reçues, elle n'est plus *Non facturé*. Une facture avec un bon de commande est rapprochée du bon de commande et de ses réceptions (rapprochement à trois) : le résumé sous le titre et la colonne *Rapprochement* le montrent.

**Où :** **Comptes fournisseurs > Factures**.

## Liste {#ap.invoices.list}

Colonnes : No de facture, Code fournisseur, Fournisseur, Date de facture, No de BC, Total de la facture, Statut et Source (*Saisie manuelle* ou *SkyAI*). Filtres : Statut et Source. **Nouveau** crée une facture. Le tableau de bord compte les factures *Brouillon* et *Approuvée* comme ouvertes.

## Général {#ap.invoices.general}

### Code fournisseur {#ap.invoices.cNoFourn}

Le fournisseur de la facture. Obligatoire.

### Fournisseur {#ap.invoices.cNomFourn}

Nom du fournisseur. Lecture seule, rempli à partir du code.

### Statut {#ap.invoices.cStatut}

*Brouillon*, *Approuvée*, *Comptabilisée* ou *Payée*. Une facture *Brouillon* ou *Approuvée* peut être modifiée ou supprimée, et peut devenir *Comptabilisée*. Une facture *Comptabilisée* ou *Payée* s'ouvre en lecture seule : une facture *Comptabilisée* peut seulement être marquée payée ([Marquer payée](#ap.invoices.markPaid)) et ne peut pas être supprimée. *Payée* est final. Comptabiliser une facture ajuste le coût du stock qu'elle facture ([Coût du stock ajusté à la comptabilisation](#ap.invoices.costs)). Une facture avec un bon de commande s'enregistre *Brouillon* ou *Approuvée* quel que soit son rapprochement, mais ne peut pas devenir *Comptabilisée* tant qu'une ligne facture plus que ce qui a été reçu et pas encore facturé, ou que son prix unitaire diffère de celui du bon de commande au-delà de la tolérance (**Administration > Paramètres système**, 2 % par défaut). Une facture de SkyAI arrive *Comptabilisée*, ou *Brouillon* quand SkyAI l'a trouvée incomplète (comptabiliser ce brouillon ici est rapproché). Supprimer une facture, ou retirer une réception de ses lignes, remet les réceptions qu'elle facturait *Non facturé* (sauf si une autre facture les facture).

### No de facture {#ap.invoices.cNoFacture}

Le numéro de la facture du fournisseur. Obligatoire. Un même fournisseur ne peut pas avoir deux factures avec le même numéro.

### Date de facture {#ap.invoices.dDateFacture}

Date sur la facture. Obligatoire. Aujourd'hui par défaut.

### No de BC {#ap.invoices.cNoCommAch}

Le bon de commande facturé. Il doit exister et être du fournisseur de la facture, sinon l'enregistrement est refusé (SkyAI reçoit le même refus). Avec un fournisseur choisi, seuls ses bons de commande sont proposés ; sans fournisseur, tous. Le choisir remplit le fournisseur, la devise et une ligne par ligne de réception reçue et pas encore facturée (article, description, quantité restante, coût unitaire de la réception, sinon celui du bon de commande, compte GL, centres de coûts et numéro de réception). Les lignes déjà saisies ne sont remplacées qu'après confirmation. La facture facture les quantités de ses lignes : une ligne sans numéro de réception est prise sur ce qui reste à facturer des réceptions de cette commande, et le reste peut aller sur une autre facture. Une ligne sans article et le transport ne facturent aucune marchandise. Quand toutes les réceptions de la commande sont facturées, elle n'est plus *Non facturé*. Une facture dont les lignes nomment les réceptions d'une seule commande prend cette commande quand ce champ est laissé vide. Sans bon de commande, la facture est saisie à la main (compte GL sur chaque ligne) et n'est pas rapprochée.

### Devise {#ap.invoices.cDevise}

*CAD*, *USD* ou *EUR* : la devise des montants. Elle doit être celle des réceptions facturées (sinon du bon de commande) : autrement un avertissement s'affiche sous les totaux et la facture ne peut pas devenir *Comptabilisée*.

### Reprendre une réception {#ap.invoices.cFromReception}

Les réceptions du fournisseur (et du bon de commande s'il est choisi) qui restent à facturer. En choisir une reprend seulement ses lignes (et son bon de commande), et le champ continue de l'afficher jusqu'au choix d'un autre bon de commande. Elle n'est pas enregistrée : elle sert seulement à remplir les lignes (chaque ligne montre sa réception dans la colonne *Réception*).

## Lignes {#ap.invoices.lines}

Une ligne par article ou frais facturé. Une ligne sans article, sans description et sans montant est retirée à l'enregistrement. Le montant d'une ligne est la quantité × le coût unitaire.

Le compte GL, le centre de coûts (CC1, CC2) et le projet d'une ligne sont dans une rangée sous elle, fermée : le ⚙ au bout de la ligne l'ouvre (⚠ quand la ligne a un produit et pas de compte GL), **Afficher la comptabilité** les ouvre toutes. Un enregistrement refusé à cause de l'un d'eux ouvre la rangée de cette ligne.

### Article {#ap.invoices.lines.cCodeProduit}

Code du produit facturé. Vide = `LINE`.

### Description {#ap.invoices.lines.cDescription}

Ce qui est facturé.

### Qté {#ap.invoices.lines.dQuantite}

Quantité facturée. Vide = 1. Une quantité négative est retirée des autres lignes du même article et du même genre (même réception, ou même bon de commande sans numéro de réception). Un crédit sur une réception déjà facturée au complet n'est pas encore géré.

### Coût unitaire {#ap.invoices.lines.dCoutUnitaire}

Prix d'une unité, gardé avec 4 décimales. Le montant est celui du prix saisi : avec plus de décimales, il reste tel quel quand la facture est enregistrée de nouveau. Retaper les 4 décimales affichées ne le change pas non plus : pour changer le montant, changez la quantité ou le prix.

### GL {#ap.invoices.lines.cGL}

Le compte du grand livre où la ligne est imputée. Vide, il prend celui de sa ligne de réception, sinon de la ligne du bon de commande du même article, sinon celui du produit : le *GL - inventaire* du produit s'il est stocké, sinon son *GL - achats / dépenses*. Une valeur saisie (ou envoyée par SkyAI) est gardée. Un produit qui n'en a pas le laisse vide : les totaux montrent alors *Lignes sans compte GL* ; l'enregistrement et la comptabilisation fonctionnent quand même.

### CC1 {#ap.invoices.lines.cCC1}

Le département (centre de coûts) de la ligne, choisi dans la liste (**Grand livre > Comptes GL / Centres de coûts**, onglet **Centres de coûts**). Obligatoire quand le compte GL de la ligne a *Exige un centre de coûts*. Vide (avec CC2), il prend celui de la ligne de réception, sinon de la ligne du bon de commande, sinon le *Centre de coûts* du produit.

### CC2 {#ap.invoices.lines.cCC2}

Un sous-département du département en CC1 (la liste ne montre que les siens). Vide : le département lui-même.

### Projet {#ap.invoices.lines.cProject}

Le projet de la ligne (**Grand livre > Projets**). Vide, il prend le projet du produit (après ceux de la ligne de réception et de la ligne du bon de commande). Il doit exister et être actif.

### Réception {#ap.invoices.lines.iNoReception}

La réception que cette ligne facture, choisie parmi les réceptions du fournisseur (et du bon de commande) qui restent à facturer. L'enregistrement est refusé quand la réception n'existe pas, est d'un autre fournisseur ou d'un autre bon de commande que celui de la facture, ou quand les autres factures facturent déjà tout ce qu'elle a reçu de cet article. La réception reste *Non facturé* tant que les factures ne facturent pas toutes ses quantités.

### Rapprochement {#ap.invoices.lines.match}

Affiché quand la facture a un bon de commande ou une réception ; calculé par le serveur. ✓ : la ligne concorde avec le bon de commande et la réception. Sinon ce qui diffère : *Qté au-delà du reçu* (la quantité qui reste à facturer sur la réception, ou sur toutes les réceptions du bon de commande sans numéro de réception), *Prix % vs BC* (au-delà de la tolérance ; pour un article commandé à plusieurs prix, chaque quantité est comparée à la quantité commandée à son prix), *Absent du BC*, ou le prix de la réception (information). Une quantité au-delà du restant, ou un prix au-delà de la tolérance, empêche de *Comptabiliser* la facture. Une ligne sans article n'est pas rapprochée. Un article non stocké (transport, palette, service) qui n'est pas sur le bon de commande et n'a pas été reçu sur celui-ci affiche *Non vérifiée* et *Absent du BC* : il n'empêche pas de comptabiliser la facture.

## Totaux {#ap.invoices.totals}

Sous-total (les lignes), transport, taxes et total de la facture. La TPS et la TVQ sont proposées par le serveur, comme sur les bons de commande et les réceptions : chaque ligne selon le groupe de taxes d'achat de son produit, le transport et les lignes sans groupe selon les numéros du fournisseur (un fournisseur sans numéro n'en facture pas). Elles restent modifiables : tapez le montant de la facture du fournisseur s'il diffère. Une taxe suit le calcul (fournisseur, lignes, transport, date) jusqu'à ce que vous tapiez un autre montant ; ensuite votre montant est conservé (retapez le montant calculé, ou videz-le, pour suivre le calcul à nouveau). Un montant saisi qui diffère du montant calculé de plus de 0,02 est signalé sous les totaux ; il n'est pas refusé.

### Transport {#ap.invoices.dTransport}

Frais de livraison sur la facture.

### TPS {#ap.invoices.dTotalTPS}

La TPS sur la facture : proposée par le serveur, modifiable.

### TVQ {#ap.invoices.dTotalTVP}

La TVQ sur la facture : proposée par le serveur, modifiable.

## Marquer payée {#ap.invoices.markPaid}

Affiché sur une facture *Comptabilisée* : elle devient *Payée* (après confirmation), rien d'autre ne change. *Payée* est final. Il faut la permission *Modifier* de l'écran.

## Coût du stock ajusté à la comptabilisation {#ap.invoices.costs}

Quand la facture devient *Comptabilisée* (ou arrive comptabilisée de SkyAI), chaque ligne avec un article et un numéro de réception d'une réception déjà en stock est comparée au coût unitaire que cette réception a mis en stock (dans la devise de la compagnie : une facture dans la devise de la réception utilise le taux de change de la réception). La quantité encore en main absorbe l'écart dans le coût moyen de l'article; le reste, la marchandise déjà sortie, est l'écart sur prix d'achat (**Comptes fournisseurs > [Écarts sur prix d'achat](#ap.ppv)**). Le coût unitaire de la facture devient le dernier coût de l'article. Pour un article au coût standard, le coût standard ne change pas : tout l'écart est un écart sur prix. Le panneau montre, sur une facture comptabilisée, une ligne par ligne de facture et ligne de réception : les coûts reçu et facturé, l'écart, ce que le stock a absorbé, l'écart sur prix, le coût moyen avant et après, et le mouvement de stock *Ajustement de valeur*. En dessous, les lignes non ajustées et pourquoi : aucun numéro de réception, une réception pas encore en stock (ajustée quand elle sera mise en stock), une facture dans une autre devise que celle de la compagnie et de la réception, ou une quantité au-delà de ce que la réception a reçu et que d'autres factures n'ont pas encore ajusté. *Comptabilisée* est définitif : marquer la facture payée n'ajuste plus rien.
