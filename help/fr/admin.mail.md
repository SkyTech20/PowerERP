# Courriel {#admin.mail}

Comment une entreprise envoie ses courriels (factures, avis). Par défaut, ils passent par PowerERP; une entreprise peut plutôt utiliser son propre serveur de courriel. Pour les administrateurs du compte; avec plusieurs entreprises, choisissez l'entreprise en haut.

**Où :** **Administration > Courriel**.

## Expéditeur {#admin.mail.sender}

### Envoyer par notre propre serveur de courriel {#admin.mail.useOwn}

Décoché : les courriels passent par PowerERP, envoyés sous « Entreprise via PowerERP », et les réponses vont à l'*Adresse d'expédition*; au plus 2 000 par jour par entreprise (*La limite quotidienne de courriels … est atteinte* au-delà). Coché : ils passent par le serveur SMTP ci-dessous, sans limite de PowerERP.

### Adresse d'expédition {#admin.mail.fromAddress}

L'adresse de l'entreprise : l'expéditeur avec son propre serveur, l'adresse de réponse par PowerERP.

### Nom de l'expéditeur {#admin.mail.fromName}

Le nom que voient les destinataires.

## Serveur SMTP {#admin.mail.smtp}

Le serveur qui envoie, utilisé seulement avec *Envoyer par notre propre serveur de courriel*. Votre fournisseur de courriel donne ces valeurs.

### Serveur SMTP {#admin.mail.smtpHost}

Le nom du serveur (`smtp.exemple.com`). Obligatoire avec votre propre serveur. Il doit avoir une adresse publique : un serveur situé dans un réseau privé est refusé.

### Port {#admin.mail.smtpPort}

Habituellement 587 avec STARTTLS, 465 avec SSL / TLS. Seuls 25, 465, 587 et 2525 sont acceptés.

### Sécurité {#admin.mail.smtpSecurity}

STARTTLS ou SSL / TLS, selon votre fournisseur.

### Nom d'utilisateur {#admin.mail.smtpUsername}

Le compte utilisé pour se connecter au serveur.

### Mot de passe {#admin.mail.smtpPassword}

Conservé chiffré et jamais réaffiché. Laissé vide, le mot de passe enregistré est conservé; *Retirer le mot de passe enregistré* l'efface.

## Boîte IMAP {#admin.mail.imap}

La boîte qui reçoit, conservée pour la future GRC : rien ne la lit encore.

### Serveur IMAP {#admin.mail.imapHost}

Le nom du serveur (`imap.exemple.com`).

### Port {#admin.mail.imapPort}

Habituellement 993 avec SSL / TLS.

### Sécurité {#admin.mail.imapSecurity}

STARTTLS ou SSL / TLS.

### Nom d'utilisateur {#admin.mail.imapUsername}

Le compte de la boîte.

### Mot de passe {#admin.mail.imapPassword}

Conservé chiffré et jamais réaffiché; vide le conserve.

## Envoyer un essai {#admin.mail.test}

Envoie un court courriel avec les paramètres **enregistrés** (enregistrez d'abord). En cas d'échec, la raison n'est pas affichée : vérifiez le serveur, le port, la sécurité, le nom d'utilisateur et le mot de passe, ou demandez au soutien de PowerERP.

### Envoyer à {#admin.mail.testTo}

L'adresse qui reçoit l'essai.
