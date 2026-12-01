# Projets {#gl.projects}

Les projets de la comptabilité, comme les comptes GL : un contrat, un chantier, un mandat. Un **produit** indique son projet (onglet **Taxes et comptabilité**), et chaque **ligne de document** en indique un aussi : bon de commande, réception, facture fournisseur, facture de vente et note de crédit. Avec le compte GL et le centre de coûts, il dit ce qu'est un montant, qui le dépense et pour quel projet.

Quand une ligne reçoit un produit, son **Projet** vide prend celui du produit (un projet saisi sur la ligne est gardé). Il en va de même du compte GL et du centre de coûts.

**Où :** **Grand livre > Projets**. Un rôle a besoin de la permission de cet écran ; elle est distincte de celle des comptes GL.

## Liste {#gl.projects.list}

Colonnes : Code, Description (dans la langue de l'écran) et Actif. Filtre : Actif. **Nouveau** crée un projet. Un projet encore indiqué par un produit ou une ligne de document ne peut pas être supprimé : rendez-le inactif.

### Code {#gl.projects.cCode}

Code du projet, comme dans le système comptable (par exemple `P-2026-01`). Obligatoire, unique (sans tenir compte des majuscules). Il ne peut plus être changé ensuite.

### Actif {#gl.projects.lActive}

Décoché : le projet est gardé (son historique reste) mais n'est plus proposé dans les listes, et un produit ou une nouvelle ligne ne peut plus l'utiliser.

### Description (français) {#gl.projects.cDesc}

Nom du projet en français. Obligatoire. C'est celui affiché quand l'anglais est vide.

### Description (anglais) {#gl.projects.cDescEN}

Nom du projet en anglais, affiché quand l'écran est en anglais.
