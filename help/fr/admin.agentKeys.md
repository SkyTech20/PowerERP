# Clés d'API {#admin.agentKeys}

Les clés d'agent : des clés nommées qui permettent à un agent automatisé (un agent d'IA, un script d'intégration) d'appeler PowerERP avec les droits d'un administrateur, sans se connecter. Seul le rôle administrateur voit cet écran, et seul un administrateur connecté à cet écran peut créer, révoquer ou lister les clés : une clé ne peut jamais gérer les clés.

**Où :** **Administration > Clés d'API**.

Une clé peut faire tout ce que peut faire un administrateur connecté, dans tous les modules : lire et modifier les fiches, utilisateurs, rôles et permissions compris, lancer une sauvegarde, réinitialiser ou vider les données de démonstration, anonymiser une personne (Loi 25). Ce qu'un administrateur ne peut pas faire, une clé ne le peut pas non plus. Une clé ne peut ni modifier les paramètres des sauvegardes ni télécharger un fichier de sauvegarde (une sauvegarde contient le hachage des mots de passe des utilisateurs) : seul un administrateur connecté le peut. Et elle ne peut pas retirer le dernier administrateur capable de se connecter : un administrateur sans mot de passe ne compte pas. Une limite de plus : **une clé ne définit ni ne change jamais un mot de passe**. Elle peut créer, modifier, désactiver et supprimer des utilisateurs, mais un utilisateur qu'elle crée n'a pas de mot de passe tant qu'un administrateur n'en définit pas un dans l'écran [Utilisateurs](#admin.users) : une clé qui a fui ne peut pas laisser derrière elle une connexion qui marche encore après sa révocation. Et **une clé ne touche jamais à un administrateur** : elle ne peut ni en créer un, ni donner le rôle administrateur, ni changer le courriel, le rôle ou l'état actif d'un administrateur, ni en inviter, déverrouiller, anonymiser ou supprimer un. Lisez son [activité](#admin.agentKeys.activity) et le [Journal d'audit](#admin.audit) pour revoir ce qu'elle a changé. L'agent envoie la clé dans l'en-tête `Authorization: Bearer <clé>` ; ses modifications paraissent dans le [Journal d'audit](#admin.audit) sous l'utilisateur `agent:<nom>`.

Gardez chaque clé secrète, comme le mot de passe d'un administrateur. Donnez à chaque agent sa propre clé : ses appels se distinguent et elle peut être révoquée seule. La clé de SkyAI (`ERP_API_KEY`, en-tête `X-API-Key`) est une autre clé et n'est pas listée ici.

## Clés {#admin.agentKeys.list}

Les clés, les plus récentes d'abord : le nom, les premiers caractères de la clé (le préfixe, assez pour reconnaître une clé sans la montrer), le statut, qui l'a créée et quand, le dernier jour où elle fonctionne, et sa dernière utilisation (date et adresse IP, mises à jour au plus une fois par minute).

- **Active :** la clé fonctionne.
- **Expirée :** son dernier jour est passé ; elle ne fonctionne plus.
- **Révoquée :** un administrateur l'a révoquée ; elle ne fonctionne plus.

### Recherche {#admin.agentKeys.q}

Une partie d'un nom ou d'un préfixe.

### Statut {#admin.agentKeys.status}

Montre seulement les clés actives, expirées ou révoquées.

## Nouvelle clé {#admin.agentKeys.new}

**Nouvelle clé** ouvre le formulaire. **Créer la clé** la crée et l'affiche une seule fois.

### Nom {#admin.agentKeys.name}

L'agent qui utilisera la clé, par exemple `skyai-agent`. Lettres, chiffres, `.`, `_` et `-`, 60 caractères au plus, et unique (une clé révoquée garde son nom). Obligatoire.

### Expire {#admin.agentKeys.expiresAt}

Le dernier jour où la clé fonctionne (compris). Vide : la clé fonctionne jusqu'à sa révocation. Un jour passé est refusé.

### La clé {#admin.agentKeys.key}

La clé entière, `perp_ak_` suivi de 43 caractères, est affichée **une seule fois**, juste après sa création. **Copier** la met dans le presse-papiers : collez-la dans les paramètres de l'agent, ou dans un gestionnaire de mots de passe. PowerERP n'en garde qu'une empreinte (SHA-256) : personne ne peut l'afficher de nouveau. Une clé perdue est révoquée et remplacée par une nouvelle.

## Révoquer {#admin.agentKeys.revoke}

Arrête la clé aussitôt et pour de bon : chaque appel fait avec elle ensuite est refusé. Révoquez une clé qui ne sert plus, ou qui a pu être vue par quelqu'un d'autre. La création et la révocation d'une clé sont écrites dans le [Journal d'audit](#admin.audit) (qui, quand, quelle clé).

## Activité {#admin.agentKeys.activity}

Chaque appel fait avec la clé, lectures comprises, les plus récents d'abord : quand, l'appel (méthode, adresse et paramètres), le résultat (le statut HTTP), la fiche touchée quand elle est connue, l'adresse IP et la durée. Le contenu envoyé et reçu n'est jamais gardé, et la valeur des paramètres dont le nom semble secret (token, password, secret, key, auth, sig, otp, pin, un code seul comme `code` ou `otp_code`... ; les codes métier comme `SupplierCode` restent lisibles) est affichée `***`. Les appels refusés parce que la clé était fausse ne sont pas ici : ils sont dans le [Journal d'audit](#admin.audit) (*Clé d'API refusée*), par adresse IP.

L'activité est gardée `ERP_AGENT_LOG_DAYS` jours (365 par défaut), puis supprimée (à chaque démarrage, à chaque lecture d'une activité et tous les 1 000 appels) : elle contient des adresses IP (Loi 25 du Québec).

Trop de clés fausses depuis une adresse font refuser ses clés fausses quelques minutes, comme pour la connexion (une clé valide n'est jamais bloquée par cela). Une clé fait au plus `ERP_AGENT_RATE_LIMIT` appels par minute (600 par défaut) ; au-delà, les appels sont refusés jusqu'à la minute suivante.

### Du {#admin.agentKeys.activity.from}

Le premier jour montré. Vide : depuis le premier appel.

### Au {#admin.agentKeys.activity.to}

Le dernier jour montré (compris). Vide : jusqu'à maintenant.

### Méthode {#admin.agentKeys.activity.method}

Seulement les appels d'une méthode HTTP : GET lit, POST / PUT / PATCH / DELETE modifient.

### Résultat {#admin.agentKeys.activity.status}

Seulement les appels réussis (2xx), refusés (4xx : données fausses, fiche introuvable, trop d'appels...) ou en erreur sur le serveur (5xx).

### Adresse {#admin.agentKeys.activity.path}

Seulement les appels dont l'adresse contient ce texte, par exemple `suppliers`.
