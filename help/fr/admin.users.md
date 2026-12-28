# Utilisateurs et sécurité {#admin.users}

Les personnes qui peuvent se connecter à PowerERP, et le rôle de chacune. Le rôle décide des écrans et des boutons de l'utilisateur : voir [Rôles](#admin.roles). Seul le rôle administrateur voit cet écran.

**Où :** **Administration > Utilisateurs et sécurité**.

## Liste {#admin.users.list}

Colonnes : Nom d'utilisateur, Nom complet, Courriel, Rôle, Langue, Statut, Dernière connexion et Bloqué (un utilisateur bloqué après trop de connexions refusées).

Filtres : Rôle et Statut. **Nouveau** crée un utilisateur.

## Général {#admin.users.general}

### Nom d'utilisateur {#admin.users.username}

Le nom tapé pour se connecter. Obligatoire, et unique (les majuscules ne comptent pas : `Marie` et `marie` sont le même utilisateur). Il ne peut plus être changé ensuite. Les noms que l'ERP écrit lui-même sont refusés : `system`, `api`, `agent` et tout nom qui commence par `agent:` (les [clés d'API](#admin.agentKeys)).

### Nom complet {#admin.users.name}

Le nom de la personne. Obligatoire.

### Courriel {#admin.users.email}

Courriel de la personne. À titre d'information.

### Rôle {#admin.users.role}

Le rôle de l'utilisateur : ce qu'il peut ouvrir et faire. Obligatoire. La liste ne montre que les rôles actifs. Un utilisateur a un seul rôle ; pour donner un accès différent à quelqu'un, créez un autre rôle pour cette personne dans **Administration > Rôles**.

Il doit toujours rester au moins un utilisateur actif avec le rôle administrateur : le système refuse de changer le rôle du dernier (*Il doit rester au moins un administrateur actif*).

### Langue {#admin.users.lang}

English ou Français : la langue des écrans quand cet utilisateur se connecte. Il peut quand même changer avec le bouton **EN** / **FR**.

### Actif {#admin.users.active}

Décoché : l'utilisateur ne peut plus se connecter. Le dernier administrateur actif capable de se connecter (avec un mot de passe) ne peut pas être rendu inactif.

### Toutes les entreprises et tous les établissements {#admin.users.allCompanies}

Affiché quand le compte a des entreprises et des établissements (Administration > [Entreprises](#admin.companies)). Coché : l'utilisateur travaille dans toutes les entreprises et tous les établissements du compte; les administrateurs les ont toujours tous. Décoché : l'utilisateur est un **sous-utilisateur**, qui travaille seulement là où l'indique la section *Entreprises et établissements*.

## Entreprises et établissements {#admin.users.companies}

Où un sous-utilisateur travaille. Cochez au moins une entreprise (sinon *Ce champ est obligatoire*); dans une entreprise cochée, cochez les établissements où il travaille, ou aucun pour tous les établissements de cette entreprise. L'utilisateur ne voit jamais les autres entreprises et établissements : ni dans le sélecteur de la barre du haut, ni dans aucune liste. Chaque utilisateur compte dans la limite d'utilisateurs des forfaits (voir [Mon forfait](#account.plan)).

## Mot de passe {#admin.users.passwordSection}

### Nouveau mot de passe {#admin.users.password}

Au moins 10 caractères, ni le nom d'utilisateur ni un seul caractère répété. Obligatoire pour un nouvel utilisateur. Sur le service en ligne, un nouvel utilisateur est plutôt **invité** : le champ n'est pas affiché, l'utilisateur reçoit un courriel à l'adresse du formulaire (alors obligatoire) et y choisit son mot de passe. En modification, laissez vide pour garder le mot de passe actuel. Chaque utilisateur peut aussi changer son propre mot de passe dans **Mon compte**.

Un utilisateur créé par une [clé d'API](#admin.agentKeys) n'a **pas de mot de passe** (badge *Sans mot de passe* dans la liste, un avis dans le formulaire) : personne ne peut se connecter avec ce nom tant qu'un administrateur n'a pas défini un mot de passe ici. Une clé d'API ne peut jamais définir ni changer un mot de passe, ni créer ou modifier un administrateur.

## Quand un changement compte {#admin.users.when}

Le serveur applique le nouveau rôle tout de suite, à chaque opération. Le menu et les boutons de l'utilisateur changent quand il recharge la page ou se reconnecte.

## Débloquer {#admin.users.unlock}

Après 5 connexions refusées de suite, un compte est bloqué pendant 15 minutes : l'utilisateur voit *Trop de connexions refusées* et ne peut pas se connecter, même avec le bon mot de passe. La liste montre *Bloqué*, et la fiche de l'utilisateur un avis jaune avec l'heure de fin. **Débloquer** permet à l'utilisateur de se connecter tout de suite (par exemple après lui avoir donné un nouveau mot de passe). Chaque blocage et déblocage est dans le [Journal d'audit](#admin.audit).

## Supprimer {#admin.users.delete}

Supprime l'utilisateur. Vous ne pouvez pas supprimer votre propre utilisateur, ni le dernier administrateur capable de se connecter (un administrateur sans mot de passe ne compte pas). Pour quelqu'un qui part, décocher *Actif* suffit et garde l'utilisateur au dossier.
