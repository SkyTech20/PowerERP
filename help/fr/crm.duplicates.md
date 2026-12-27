# Doublons {#crm.duplicates}

Les doublons possibles signalés par les importations et par **Chercher les doublons**, pour révision. Rien n'est fusionné de soi-même : vous décidez, paire par paire. Demande la fonction **CRM avancé** du forfait (Équipe et plus).

**Où :** **CRM > Doublons**.

## Fiches {#crm.duplicates.kind}

**Clients** ou **Pistes**.

## Statut {#crm.duplicates.status}

**À réviser** (par défaut), **Pas un doublon**, **Fusionnés** ou **Tous**.

## La liste {#crm.duplicates.list}

Les deux fiches, pourquoi elles se ressemblent (nom, courriel, téléphone, NEQ) et ce qui les a signalées (une importation ou une recherche). Vous ne voyez que les paires dont vous pouvez voir les deux fiches.

## Chercher les doublons {#crm.duplicates.edit}

Compare les clients actifs et signale les nouvelles paires. Une paire marquée **Pas un doublon** n'est pas signalée de nouveau.

## Pas un doublon {#crm.duplicates.dismiss}

Les deux fiches sont différentes : la paire quitte la liste à réviser.

## Fusionner {#crm.duplicates.merge}

Deux clients seulement. Choisissez le **client conservé** : il garde son code, son identifiant et son historique. Pour chaque champ qui diffère, choisissez la valeur gardée. L'aperçu montre ce qui va vers le client conservé (contacts, adresses de livraison, pistes, activités, messages, soumissions ouvertes, factures brouillon) et ce qui reste (les factures émises et les soumissions déjà envoyées ne changent jamais). Les soumissions ouvertes gardent leurs prix et leur lieu de livraison ; leurs taxes sont recalculées pour le client conservé, et une soumission approuvée dont les montants changent redevient un brouillon.

La fusion se fait en une étape : l'autre client est archivé et pointe vers le client conservé (*Fusionné dans*), la fusion est inscrite sur les deux fiches et au journal d'audit. Une importation avec l'ID externe du client fusionné met à jour le client conservé. Quand un client a changé depuis l'aperçu, la fusion est refusée : ouvrez-la de nouveau.
