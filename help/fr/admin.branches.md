# Établissements {#admin.branches}

Les lieux d'affaires de chaque entreprise : une autre adresse de la même entreprise, avec le même numéro d'entreprise. Les documents, les entrepôts et les mouvements de stock appartiennent à un établissement; un utilisateur peut ne travailler que dans certains établissements (voir [Utilisateurs](#admin.users.companies)). Pour les administrateurs du compte.

**Où :** **Administration > Établissements**. Le sous-titre indique combien d'établissements les forfaits permettent.

## Liste {#admin.branches.list}

Colonnes : Entreprise, Code, Nom, Ville, Préfixe des documents, Principal et Statut. **Nouveau** crée un établissement (refusé au-delà de la limite des forfaits : *La limite de vos forfaits est atteinte*).

## Général {#admin.branches.general}

### Entreprise {#admin.branches.companyId}

L'entreprise de l'établissement. Obligatoire; elle ne peut pas être changée par la suite.

### Code {#admin.branches.code}

Code court de l'établissement, unique dans son entreprise. Obligatoire; il ne peut pas être changé par la suite.

### Nom {#admin.branches.name}

Le nom de l'établissement (affiché dans le sélecteur de la barre du haut). Obligatoire.

### Préfixe des documents {#admin.branches.docPrefix}

Jusqu'à 6 lettres majuscules ou chiffres placés devant les numéros des documents faits dans cet établissement (`MTL-PO000123`). La numérotation reste celle de l'entreprise : une seule série sans trou par entreprise, comme le demandent les règles au Canada et au Québec.

### Fuseau horaire {#admin.branches.timezone}

Le fuseau horaire de la journée d'affaires dans cet établissement. Vide : celui de l'entreprise.

### Établissement principal {#admin.branches.isMain}

Un par entreprise : le siège social. Il ne peut pas être désactivé (*L'établissement principal d'une entreprise reste actif*).

### Actif {#admin.branches.active}

Décoché : plus personne ne peut travailler dans l'établissement; ses documents restent. Le réactiver compte dans la limite des forfaits.

## Adresse {#admin.branches.address}

L'adresse imprimée sur les documents de l'établissement (l'identité légale reste celle de l'entreprise).

### Adresse {#admin.branches.address1}

Première ligne de l'adresse.

### Adresse (ligne 2) {#admin.branches.address2}

Deuxième ligne de l'adresse.

### Ville {#admin.branches.city}

La ville.

### Province {#admin.branches.province}

La province ou le territoire.

### Code postal {#admin.branches.postalCode}

Le code postal.

## Supprimer {#admin.branches.delete}

Supprime un établissement qui n'a ni document ni entrepôt (sinon *utilisé* : désactivez-le plutôt).
