# 0015 - A client's real data is kept out of the repository and of the images; production runs gunicorn as non-root

- **Status:** Accepted
- **Date:** 2026-11-29
- **Decided by:** user ("remove it from everything"), orchestrator, powererp-developer (infra)

## Context
`data/suppliers.json` (1,135 real Quebec suppliers: names, addresses, QST numbers, buyers' names and phone
extensions), `data/purchase_orders.json` and `data/receptions.json` (real POs, buyers), `data/gl_accounts.json`
(real chart of accounts, bank names) and `data/cost_centers.json` (2,702 real cost centres, client and project names)
were tracked in git and copied into the default Docker image (`COPY data/ ./data/`); the "full" dataset (the default)
seeded them, and the maple scenario took its GL and cost centres from them. The images also ran Flask's development
server as root, on Python 3.10 (end of life 2026-10).

## Decision
- **Real data files** (the "full" dataset): `data/suppliers.json`, `purchase_orders.json`, `receptions.json`,
  `gl_accounts.json`, `cost_centers.json`. They stay only on the PC of whoever has them: removed from the git index
  (`git rm --cached`), listed in `.gitignore` and `.dockerignore`. Purging them from the git history is a separate
  step done by the repository owner (it rewrites history).
- **Fictitious data** (tracked, in the images): `data/demo/`, `data/maple/`, `data/inventory.json`,
  `data/production.json`, `data/sales.json`. Both Dockerfiles copy exactly these (never `COPY data/`).
- `powererp/seed/demo.py`: the full dataset is used only when all five files are present
  (`full_dataset_available()`); otherwise (a fresh clone, every image) `ERP_DATASET` empty / `default` falls back to
  `data/demo` (the dataset is then named `demo...`). `ERP_DATASET=demo` always uses `data/demo`. The tests use
  `data/demo` and pass without the real files.
- `.dockerignore` also leaves out `.env` files, `backups/`, `Videos/`, `demo-invoices/`, `samples/`, `tools/`,
  `tests/`, `docs/`, `.claude/`, `.git/`, `*.dump`.
- **Images**: Python 3.12, `gunicorn app:app` (`gunicorn.conf.py`: `WEB_CONCURRENCY` workers, default 2,
  `GUNICORN_THREADS` gthread threads, default 4, `GUNICORN_TIMEOUT`, default 120 s), user `powererp` (uid 10001).
  The automatic backup thread runs in one worker only: the worker holding a file lock
  (`/tmp/powererp-backup-scheduler.lock`, taken in gunicorn's `post_fork`); the other workers get
  `BACKUP_SCHEDULER=0` before they build the app. `python app.py` stays the development server, on 127.0.0.1, and
  `FLASK_DEBUG=1` is ignored unless `ERP_ENV=development`.
- **Migrations run once, in the gunicorn master** (`on_starting` -> `powererp.gunicorn_hooks.migrate`, under the
  start-up advisory lock), before any worker: the master has no worker timeout, so a long upgrade is never killed
  half-way, and a failed one stops gunicorn instead of a restart loop of workers. The workers' `create_app()`
  upgrade is then a no-op; they do the short steps (secret key, first administrator, seed). `GUNICORN_TIMEOUT`
  (default 120 s) only bounds requests (a manual backup runs pg_dump in the request).
- The images create `/app/instance` (uid 10001, mode 700, a volume): the generated first administrator password
  is written there (0014). Without it a fresh database with no `ERP_ADMIN_PASSWORD` made every worker fail.
- Compose: the root (development) file publishes PostgreSQL and the ERP on 127.0.0.1 only and has no default admin
  password; the server file (`docker/`) defaults to `ERP_COOKIE_SECURE=1`.

## Migration 0016 (products.type)
`0016_product_classification` dropped `products.type` without converting it: every product upgraded through it got
`stock_type = physical`, `nature = product`, `item_class = ''`. It has run on every database, so it is not changed.
A database that held real products before 0016 can be fixed from a backup taken before it, with the conversion that
was missing: `stock` -> physical / product / `''`; `nonstock` -> nonphysical / product / `''`; `service` ->
nonphysical / service / `''`; `kit` -> physical / product / `kit`; `raw` -> physical / product / `raw`.
From now on, a migration that drops a column converts its data first (rule in `CONTRIBUTING.md`), and the CI runs an
upgrade / downgrade round trip and `alembic check`.

## Rejected alternatives
- Keeping the real files in git with a warning: anyone who clones the repository, or pulls a pushed image, has them.
- Encrypting them in the repository (git-crypt, sops): key management for one developer's demo data; not needed.
- An image that copies `data/` and relies on `.dockerignore` alone: one forgotten pattern ships the data again; the
  Dockerfiles list what they copy, and `.dockerignore` is the second barrier.
- `ERP_ADMIN_PASSWORD: ${...:?}` in the root compose: compose checks it for every service, so
  `docker compose up -d db` (the database of the tests) would need it too; without it the ERP writes a random
  password to `/app/instance/initial-admin-password.txt` (0014: never to the log; the images create
  `/app/instance` for uid 10001, on the volume `erp-instance`), which is no well-known default either. The
  server compose keeps `:?`.
- One scheduler per worker guarded by the backup's advisory lock only: a worker that checked "due" just before
  another finished could run a second backup.

## Consequences
- Never commit, copy into an image or push an image with the five real files. New seed data is fictitious.
- A database seeded from the full dataset keeps its data (0006); after a reset in an image it gets `data/demo`.
- Docker hosts: a bind-mounted backups folder must be writable by uid 10001 (`sudo chown 10001:10001 backups`);
  existing servers with `ERP_COOKIE_SECURE=0` in `docker/.env` keep it until they change it; set `ERP_SECRET_KEY`.
- Ruff targets py312; UP017 (`datetime.UTC`) is ignored for now to avoid rewriting files in parallel work.
