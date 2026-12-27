# Importer {#crm.import}

Amène dans l'ERP des clients, des contacts de clients ou des pistes à partir d'un fichier CSV ou Excel, en trois étapes : le fichier, l'aperçu (rien n'est encore écrit), la confirmation. Demande la fonction **CRM avancé** du forfait (Équipe et plus).

**Où :** **CRM > Importer**.

## Contenu {#crm.import.kind}

**Clients**, **Contacts de clients** (chaque ligne nomme son client par son ID externe ou son code) ou **Pistes**.

## Fichier {#crm.import.file}

Un fichier CSV (séparé par `;`, `,` ou une tabulation; UTF-8, Windows-1252 ou le texte Unicode d'Excel) ou un fichier Excel (.xlsx, la première feuille). La première ligne nomme les colonnes. 5 Mo et 10 000 lignes au plus.

## Les colonnes {#crm.import.mapping}

Chaque colonne va dans un champ, deviné d'après son nom (français ou anglais : *Nom*, *Courriel*, *ID externe*, *NEQ*...). Choisissez un autre champ ou **(ne pas importer)**, puis **Appliquer les colonnes** : l'aperçu est recalculé. Le **Nom** est obligatoire; un champ ne peut pas avoir deux colonnes.

## L'aperçu {#crm.import.preview}

Chaque ligne est planifiée, et rien n'est encore écrit :

- **Créer** : une nouvelle fiche.
- **Mettre à jour** : le même **ID externe** (ou le même code de client) qu'une fiche existante : cette fiche précise est mise à jour. Une cellule vide n'efface jamais une valeur.
- **Doublon possible** : une nouvelle fiche qui ressemble à une fiche existante (un nom semblable, le même courriel, téléphone ou NEQ). Elle est créée et signalée dans **CRM > Doublons** pour révision : elle n'est jamais fusionnée d'elle-même.
- **Erreur** : la ligne n'est pas écrite (un nom manquant, un courriel invalide, le même ID externe deux fois dans le fichier, un titre de plus de 200 caractères...). Corrigez le fichier et importez-le de nouveau.

Un rôle qui ne voit pas toutes les fiches (**Dossiers visibles** dans **Administration > Rôles**) ne peut pas mettre à jour une fiche qu'il ne voit pas : la ligne est en erreur, introuvable, et un doublon possible qu'il ne voit pas n'est pas nommé.

Cliquez sur un chiffre pour ne voir que ces lignes.

## Confirmer {#crm.import.create}

Écrit les lignes de l'aperçu. Une ligne refusée à ce moment devient une ligne en erreur; les autres sont gardées. Une importation confirmée deux fois n'écrit rien la seconde fois.

Avec le forfait Gratuit, une importation qui dépasserait la limite de 100 contacts actifs n'écrit rien : le message dit combien peuvent encore être ajoutés.

## Importations récentes {#crm.import.recent}

Les dernières importations, avec leur résultat. **Ouvrir** montre leurs lignes. Vous ne voyez que vos propres importations; un rôle qui voit toutes les fiches voit celles de tout le monde.
