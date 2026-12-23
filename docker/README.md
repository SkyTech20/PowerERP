# PowerERP with Docker: PostgreSQL + the ERP

`docker-compose.yml` in this folder runs PowerERP on its own, on a server: a PostgreSQL 16 database and the ERP.
Each project is one client, with its own database volume, port and backups folder.

| File | Use |
|---|---|
| `docker/docker-compose.yml` | the ERP on a server (this guide) |
| `docker/.env.example` | the settings to copy into `docker/.env` |
| `docker/initdb-app-role.sql` | first start of an empty volume: the application role `powererp_app` (row-level security, below) |
| `../docker-compose.yml` | development and tests: PostgreSQL on port 5433 (databases `powererp` and `powererp_test`) |
| `../../docker/docker-compose.demo.yml` | the demo server: SkyAI + PowerERP together |

## Start

```bash
cd PowerERP/docker
cp .env.example .env        # then set ERP_DB_PASSWORD and ERP_ADMIN_PASSWORD
docker compose up -d --build
docker compose ps           # db and erp "healthy" after ~30 s
```

PowerShell is the same, with `Copy-Item .env.example .env`.

- Open `http://localhost:5050/` (on the server) and sign in as `admin` with `ERP_ADMIN_PASSWORD`. The first start creates the tables (Alembic migrations) and the administrator.
- The port is published on `127.0.0.1` only (`ERP_BIND`): put nginx in front with HTTPS, or set `ERP_BIND=0.0.0.0` to open it on the network.
- The database is not published on the host. Only the ERP reaches it, inside the Docker network.
- Data: the volume `<project>_pgdata` (`powererp-server_pgdata` by default). Backups: the folder `ERP_BACKUP_DIR` (default `docker/backups`).
- The ERP runs with gunicorn (`gunicorn.conf.py`: `WEB_CONCURRENCY` workers, `GUNICORN_THREADS` threads each, `GUNICORN_TIMEOUT`), as the user `powererp` (uid 10001), not root. The backups folder of the server must be writable by it: `mkdir -p backups && sudo chown 10001:10001 backups` (an existing folder written by an older image, as root, too).
- Start-up: the gunicorn master runs the database migrations once, before the workers start (no worker timeout applies, so a long upgrade finishes; a failed one stops the container, see `docker compose logs erp`). `GUNICORN_TIMEOUT` (default 120 s) only limits a request, e.g. a manual backup of a large database: raise it if "Back up now" is cut.
- `/app/instance` is the volume `<project>_erp-instance`. With `ERP_ADMIN_PASSWORD` empty (the root development compose) the first administrator's password is written there: `docker compose exec erp cat /app/instance/initial-admin-password.txt`, then delete the file once the password is changed.
- `ERP_COOKIE_SECURE` is `1` by default: the login cookie travels over HTTPS only (nginx, below). Set it to `0` only to sign in over plain HTTP from another machine. Set `ERP_SECRET_KEY` too (a long random value).
- The image carries only fictitious data (`data/demo`, `data/maple`, the shared `data/inventory.json`, `production.json`, `sales.json`): a client's real data never goes into an image (`docs/decisions/0015`).
- Keep a project name other than `powererp`: that is the development compose (`../docker-compose.yml`). Two projects with the same name share containers and the database volume, and PostgreSQL then refuses the password of the other one.

## Every day

```bash
docker compose logs -f erp          # the ERP log
docker compose restart erp
docker compose down                 # stop (the data stays in the volume)
docker compose up -d                # start again
```

## Update to a new version

```bash
git pull
docker compose up -d --build        # rebuilds the image; the migrations run when the ERP starts
docker image prune -f               # removes the old images
```

New tables start empty on an existing database. On a demo, **Administration → System settings → Reset demo data** fills them.

## Backups

- **Administration → Backups** in the ERP: the interval, the folder (keep `/app/backups`, it is the mounted `ERP_BACKUP_DIR`) and how many copies to keep. The files are `powererp-YYYYMMDD-HHMMSS.dump` (`pg_dump --format=custom`).
- A copy by hand, from the server:

```bash
docker compose exec -T db pg_dump -U powererp -d powererp --format=custom > powererp-manual.dump
```

### Restore a backup

This replaces the whole database with the dump.

```bash
docker compose stop erp
docker compose exec -T db dropdb -U powererp --force powererp
docker compose exec -T db createdb -U powererp powererp
docker compose exec -T db pg_restore -U powererp -d powererp --no-owner < backups/powererp-20261120-030000.dump
docker compose start erp
```

## Row-level security (application role)

The database protects each company's rows itself (PostgreSQL row-level security, `docs/decisions/0038` §2,
migration 0050): connected as the **application role** `powererp_app`, the ERP sees only the company of the work
being done; a query without it sees no row. The owner `powererp` is not limited: it runs the migrations, the start-up
loads, the backups, the purge and the privacy work (`ERP_OWNER_DATABASE_URL`, set by the compose file).

| Variable (`.env`) | Use |
|---|---|
| `ERP_APP_DB_PASSWORD` | password of `powererp_app`, created on the first start of an **empty** volume (`initdb-app-role.sql`) |
| `ERP_DATABASE_URL` | the ERP's connection; empty = the owner, as before. With RLS: `postgresql://powererp_app:<password>@db:5432/powererp` |
| `ERP_TENANCY` | `single` (one client per server, the default) or `saas` (many accounts in one database: always with `powererp_app`) |

- **Single client** (the default): nothing to do; the ERP keeps connecting as the owner (the policies do not limit
  the owner). Using `powererp_app` there works too.
- **New server**: set `ERP_APP_DB_PASSWORD` and `ERP_DATABASE_URL` in `.env` before the first `docker compose up -d`.
- **Existing volume** (the init script runs only on an empty one): update first (the migration creates
  `powererp_app` without login and gives it its rights), then give it a password and switch:

```bash
docker compose exec db psql -U powererp -d powererp -c "ALTER ROLE powererp_app LOGIN PASSWORD 'a-long-random-value'"
# .env: ERP_DATABASE_URL=postgresql://powererp_app:a-long-random-value@db:5432/powererp
docker compose up -d
```

- `powererp_app` has no owner rights: SELECT / INSERT / UPDATE / DELETE on the tables (new tables of later
  migrations too), never TRUNCATE, nothing on `alembic_version`, no UPDATE / DELETE on `audit_log` and
  `policy_acceptances`. With `ERP_TENANCY=saas` and a connection that bypasses the policies (the owner, a superuser),
  the log says so at start-up.
- A managed PostgreSQL whose administrator cannot create roles: create `powererp_app` (LOGIN, NOSUPERUSER,
  NOBYPASSRLS) first; the migration then gives it its rights.
- **Restore** on a new server: the dump carries the grants to `powererp_app`, so create the role first (an empty
  volume with `ERP_APP_DB_PASSWORD` does it), then `pg_restore` as above. Backups always run as the owner.

## SaaS mode (online service: sign-up, plans, many accounts)

`ERP_TENANCY=saas` runs many accounts in one database (decisions 0038 and 0040). It starts on an **empty** volume:
the migrations create the platform's own account and company, the start-up works on that company and creates the
**platform operator** (the first administrator) with `ERP_ADMIN_EMAIL`, its e-mail verified: in SaaS everybody signs
in with a verified e-mail, never with a user name. Set in `docker/.env` **before the first** `docker compose up -d`:

| Variable | Value |
|---|---|
| `ERP_TENANCY` | `saas` |
| `ERP_APP_DB_PASSWORD` | a long random value: the password of `powererp_app` (created on the first start of an empty volume) |
| `ERP_DATABASE_URL` | `postgresql://powererp_app:<ERP_APP_DB_PASSWORD>@db:5432/powererp` (the app role, under row-level security; the compose file sets `ERP_OWNER_DATABASE_URL` to the owner for the migrations) |
| `ERP_ADMIN_EMAIL` | the operator's e-mail: the login of the first administrator (password `ERP_ADMIN_PASSWORD`) |
| `ERP_ADMIN_PASSWORD` | the operator's password (12 characters or more) |
| `ERP_SECRETS_KEY` | a Fernet key, to store the mail password: `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` |
| `ERP_PUBLIC_URL` | the address people open, e.g. `https://erp.example.com` or `http://localhost:5050`: the links of the mails (verify, invite, reset, and the quote links: required to send quotes with links) |
| `ERP_SECRET_KEY` | a long random value (sessions) |
| `ERP_COOKIE_SECURE` | `1` behind HTTPS; `0` when the browser reaches the ERP over plain HTTP other than `localhost` |
| `ERP_SIGNUP` | `1` (default) open, `0` closed |
| `ERP_PDF` | `weasyprint` (default: the PDFs of quotes and invoices, libraries in the image) or `fake` (tests only) |
| `ERP_PDF_PAPER` | `letter` (default) or `A4`: the paper of the PDFs |

`ERP_API_KEY` is refused in SaaS mode (SkyAI uses an Agent Key) and `ERP_MAIL_FILE_DIR` is ignored (except in a
demo, below). Without
`ERP_ADMIN_EMAIL` nothing is created and the log says so; create the operator later with
`docker compose exec erp flask --app app platform-operator <e-mail> --create`.

Then, signed in as the operator (`/`, with the e-mail):

1. **Platform > Settings > Mail**: an SMTP server with STARTTLS or SSL (or Amazon SES) and a from address, then
   "Send a test". Without it the sign-up answers 503 `mail_not_configured`.
2. **Platform > Legal policies**: review the draft terms and privacy policy, fill the placeholders, publish both.
   Without them the sign-up answers 503 `policies_not_published`.
3. Open `/signup`: a new account gets the Free plan when its e-mail is verified, then the onboarding wizard.

The platform's own company (the first one) is where the start-up loads the demo data (`ERP_DATASET`); the accounts
that sign up start empty (or with the demo, if they choose it in the onboarding).

### Demo without SMTP

On a demo machine with no mail server, set in `docker/.env`:

```
ERP_ENV=development
ERP_MAIL_FILE_DIR=/app/backups/mail
ERP_PUBLIC_URL=http://localhost:5050
```

No mail is sent: every mail of the platform (sign-up verification, invitations, password reset, notices) is written
as one `.eml` file in that folder, and step 1 above (Platform > Settings > Mail) is not needed. `/app/backups` is
the mounted backups folder, so the files are in `docker/backups/mail/` on the machine (`ERP_BACKUP_DIR`). Open the
newest `.eml` with a text editor or a mail program: the verification link is the
`<ERP_PUBLIC_URL>/signup.html#verify=...` line (invitations `#invite=`, password reset `#reset=`); paste it in the
browser. The start-up log warns that mail is not sent. **Never use `ERP_ENV=development` in production**: leave it
empty on a real server (without it `ERP_MAIL_FILE_DIR` is ignored in SaaS mode).

On a real server also leave `ERP_MAIL_FILE_DIR` empty: in single-client mode the folder is used whatever
`ERP_ENV` says, so a leftover value would write the mails to disk instead of sending them. The `.eml` files hold
live verification and reset links: delete them after the demo and do not copy them off the machine.

## Several clients on one server

There is one project per client: its own `.env`, with another project name, port and backups folder.

```bash
cp .env.example client-b.env       # COMPOSE_PROJECT_NAME=powererp-client-b, ERP_PORT=5051, ERP_BACKUP_DIR=./backups-client-b
docker compose --env-file client-b.env up -d
docker compose --env-file client-b.env logs -f erp
```

Each project has its own volume (`powererp-client-b_pgdata`), so the databases never mix.

## HTTPS with nginx

Keep `ERP_COOKIE_SECURE=1` in `.env` (the default: the login cookie travels over HTTPS only). Example site:

```nginx
server {
    listen 443 ssl;
    server_name erp.example.com;
    # ssl_certificate / ssl_certificate_key (e.g. certbot)
    client_max_body_size 50m;
    location / {
        proxy_pass http://127.0.0.1:5050;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto https;
    }
}
```

## Start over (deletes everything)

```bash
docker compose down -v              # -v removes the database volume
docker compose up -d
```

## Build an image to push (demo server)

```bash
docker compose build                                   # ERP_IMAGE and ERP_DOCKERFILE from .env
docker push skytnttech/skyai-demo-erp-sample:latest    # when ERP_IMAGE is that name
```

Both Dockerfiles copy only the fictitious data, so the image can be pushed; `Dockerfile.demo` also sets `ERP_DATASET=demo`.
Never copy the real data files (`data/suppliers.json`, `purchase_orders.json`, `receptions.json`, `gl_accounts.json`,
`cost_centers.json`) into an image: `.dockerignore` leaves them out of the build.
