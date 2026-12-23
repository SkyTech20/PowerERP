# Paramètres système {#admin.settings}

Le profil de l'entreprise imprimé sur les factures et les autres documents. Seul le rôle administrateur voit cet écran.

Une entreprise ne peut pas vider ses données ni recharger les données de démonstration ici : les données d'exemple se choisissent une seule fois, à la mise en route d'une nouvelle entreprise, et les sauvegardes sont faites par la plateforme PowerERP.

**Où :** **Administration > Paramètres système**.

## Profil de l'entreprise {#admin.settings.company}

Tout ce qui est ici est imprimé en haut des factures et des notes de crédit. **Enregistrer** garde les changements ; ils comptent pour les prochaines impressions, y compris celles des factures déjà comptabilisées.

### Logo {#admin.settings.cLogo}

Le logo de l'entreprise, imprimé en haut à gauche des factures et des notes de crédit et en haut de la feuille *Résumé* du chiffrier de traçabilité (**Production > Traçabilité > Exporter vers Excel**).

- **Choisir une image…** prend un fichier PNG, JPEG, GIF ou WebP de 5 Mo au plus. Il est enregistré tout de suite (pas besoin d'appuyer sur **Enregistrer**) et montré dans le cadre.
- Une grande image ou une photo de téléphone est réduite automatiquement (600 × 240 pixels au plus, les proportions sont gardées), pour que les factures restent légères.
- Un logo large sur fond blanc ou transparent s'imprime le mieux.
- **Changer le logo…** le remplace ; **Retirer le logo** imprime de nouveau les documents sans logo.

### Nom {#admin.settings.cName}

Le nom usuel de l'entreprise. Obligatoire.

### Raison sociale {#admin.settings.cLegalName}

Le nom légal. Quand il est rempli, c'est lui qui est imprimé sur la facture.

### Adresse ligne 1 {#admin.settings.cAddress1}

Adresse de l'entreprise sur la facture. Il en va de même pour les champs suivants.

### Adresse ligne 2 {#admin.settings.cAddress2}

Deuxième ligne de l'adresse.

### Ville {#admin.settings.cCity}

Ville de l'entreprise.

### Province / État {#admin.settings.cProvince}

Province de l'entreprise (par exemple QC).

### Code postal {#admin.settings.cZipCode}

Code postal de l'entreprise.

### Pays {#admin.settings.cCountry}

Pays de l'entreprise.

### Téléphone {#admin.settings.cPhone}

Imprimé sous l'adresse.

### Courriel {#admin.settings.cEmail}

Imprimé sous l'adresse.

### Site web {#admin.settings.cWebsite}

Imprimé sous l'adresse.

### Numéro d'entreprise du Québec (NEQ) {#admin.settings.cNEQ}

Le numéro d'entreprise du Québec, imprimé à côté des numéros de taxes.

### Les numéros de facture commencent à {#admin.settings.iInvoiceStart}

Le premier numéro de facture. Vide ou 0 commence à 1. Avec 1001, la prochaine facture comptabilisée reçoit 1001. Ne compte que pour la suite : les factures déjà comptabilisées ne sont pas renumérotées.

### Devise (coûts et stock) {#admin.settings.cCurrency}

La devise de l'entreprise, un code de 3 lettres (CAD par défaut). Les coûts et les valeurs du stock sont dans cette devise : une réception dans une autre devise a besoin de son taux de change pour entrer en stock.

### Tolérance de prix des factures fournisseur (%) {#admin.settings.dMatchTolerancePct}

De combien, en pour cent, le prix unitaire d'une ligne de facture fournisseur peut différer du prix de sa ligne de bon de commande (rapprochement à trois). Au-delà, la facture s'enregistre avec un avertissement mais ne peut pas être comptabilisée. De 0 à 100 ; 2 par défaut.

### Liste par paliers par défaut {#admin.settings.cDefaultTierList}

Le code de la liste de prix de type *Paliers* (**Ventes > Listes de prix**) qui donne les paliers de quantité des clients sans *Liste par paliers* propre. Vide : aucune.

### Note de facture (français) {#admin.settings.cInvoiceNoteFR}

Texte au bas de la facture pour les clients francophones (par exemple les conditions de paiement, les coordonnées bancaires, un remerciement).

### Note de facture (anglais) {#admin.settings.cInvoiceNoteEN}

La même chose pour les clients anglophones.

### Numéros d'inscription aux taxes {#admin.settings.taxNumbers}

Les numéros de TPS / TVH et de TVQ ne sont pas tapés ici. Ils viennent des codes de taxe dans **Administration > Taxes** (le numéro d'inscription de chaque taxe) et sont affichés ici seulement pour vérification.
