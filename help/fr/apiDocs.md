# Documentation de l'API {#apiDocs}

La documentation de l'API de PowerERP, pour les développeurs d'une intégration, d'un script ou d'un agent d'IA : chaque route à laquelle le serveur répond, qui peut l'appeler, ses paramètres, des exemples de requête et de réponse, et ses erreurs. Seul le rôle administrateur voit cet écran.

**Où :** la page n'a pas d'entrée de menu : connectez-vous comme administrateur et tapez son adresse, `/#/api-docs` après l'adresse de PowerERP (par exemple `http://localhost:5050/#/api-docs`). Si vous n'êtes pas connecté, l'adresse affiche d'abord la connexion, puis la page. Un autre utilisateur qui la tape arrive sur le tableau de bord.

La documentation est construite par le serveur à partir de ses propres routes : elle correspond toujours à la version en service, et une nouvelle route sans documentation fait échouer les tests. Les descriptions des opérations sont en anglais (les noms des champs sont ceux de l'API, souvent en français, comme `cNoFacture`) ; l'écran lui-même est en français et en anglais.

Les boutons du haut téléchargent la même documentation pour d'autres outils :

- **OpenAPI** : le document OpenAPI 3.1 (`openapi.json`), pour les générateurs de code et les outils d'API.
- **Collection Postman** : chaque opération sous forme de requête Postman, un dossier par module, avec des exemples de réponses enregistrés.
- **Environnement Postman** : les variables de la collection, `base_url` (l'adresse de PowerERP), `agent_key` et `api_key`. Les clés sont vides : collez les vôtres dans Postman, jamais dans un fichier que vous partagez.

## Sommaire {#apiDocs.index}

À gauche, les groupes et leurs étiquettes (un module, comme *Purchase orders*) avec leurs opérations. *PowerERP API* est l'API des écrans ; *PowerWARE-compatible services (SkyAI)* sont les services web qu'appelle SkyAI, qui gardent le contrat de PowerWARE (réponses XML, messages en français, mêmes noms de champs). Sur un téléphone, **Sommaire** ouvre et ferme la liste.

**Guide** explique ce qui vaut pour toutes les opérations : comment s'authentifier, le format des erreurs et la liste des codes d'erreur, les listes (recherche, filtres, tri, pages) et les limites d'appels.

### Recherche {#apiDocs.search}

Ne montre que les opérations dont l'adresse, le nom ou la méthode contient les mots tapés (par exemple `post invoices` ou `lot`). Une étiquette dont le nom correspond garde toutes ses opérations.

## Une opération {#apiDocs.operation}

La méthode et l'adresse, ce que fait l'opération, puis :

- **Authentification :** pour chaque façon d'appeler l'API, si elle est acceptée : la session d'un utilisateur connecté (avec la permission nommée), une clé d'agent (voir [Clés d'API](#admin.agentKeys)) et la clé de SkyAI (`X-API-Key`).
- **Paramètres :** les parties de l'adresse et les paramètres de la requête.
- **Corps de la requête :** ses champs (ouvrez **Champs**) et un exemple.
- **curl :** le même appel sous forme de commande, prête à copier. Elle lit la clé dans une variable d'environnement (`$PERP_AGENT_KEY` ou `$ERP_API_KEY`) : elle ne contient jamais de clé.
- **Réponses :** la réponse quand tout va bien, avec un exemple, puis chaque erreur que l'opération peut renvoyer, par statut HTTP, avec son code et le champ concerné.

**Copier** copie un exemple ou la commande curl.

Les exemples viennent des données de démonstration : les numéros et les codes de vos données sont différents. La clé montrée dans l'exemple d'une nouvelle clé d'API n'est pas une vraie clé.
