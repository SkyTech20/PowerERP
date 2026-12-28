# Mail {#admin.mail}

How a company sends its e-mails (invoices, notices). By default they go through PowerERP; a company can use its own mail server instead. For the administrators of the account; with several companies, pick the company at the top.

**Where:** **Administration > Mail**.

## Sender {#admin.mail.sender}

### Send through our own mail server {#admin.mail.useOwn}

Unchecked: the e-mails go through PowerERP, sent as "Company via PowerERP", and the replies go to the *From address*; at most 2,000 a day per company (*The daily limit of e-mails … is reached* past it). Checked: they go through the SMTP server below, with no limit from PowerERP.

### From address {#admin.mail.fromAddress}

The address of the company: the sender with its own server, the reply address through PowerERP.

### From name {#admin.mail.fromName}

The name the recipients see.

## SMTP server {#admin.mail.smtp}

The server that sends, used only with *Send through our own mail server*. Your e-mail provider gives these values.

### SMTP server {#admin.mail.smtpHost}

The name of the server (`smtp.example.com`). Required with your own server. It must have a public address: a server inside a private network is refused.

### Port {#admin.mail.smtpPort}

Usually 587 with STARTTLS, 465 with SSL / TLS. Only 25, 465, 587 and 2525 are accepted.

### Security {#admin.mail.smtpSecurity}

STARTTLS or SSL / TLS, as your provider says.

### User name {#admin.mail.smtpUsername}

The account used to sign in to the server.

### Password {#admin.mail.smtpPassword}

Stored encrypted and never shown again. Left empty, the saved password is kept; *Remove the saved password* clears it.

## IMAP mailbox {#admin.mail.imap}

The mailbox that receives, kept for the CRM to come: nothing reads it yet.

### IMAP server {#admin.mail.imapHost}

The name of the server (`imap.example.com`).

### Port {#admin.mail.imapPort}

Usually 993 with SSL / TLS.

### Security {#admin.mail.imapSecurity}

STARTTLS or SSL / TLS.

### User name {#admin.mail.imapUsername}

The account of the mailbox.

### Password {#admin.mail.imapPassword}

Stored encrypted and never shown again; empty keeps it.

## Send a test {#admin.mail.test}

Sends a short e-mail with the **saved** settings (save first). When it fails, the reason is not shown: check the server, the port, the security, the user name and the password, or ask the support of PowerERP.

### Send to {#admin.mail.testTo}

The address that receives the test.
