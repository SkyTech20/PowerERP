# 0037 - Parallel tests: one database per run and per worker, two CI jobs

- **Status:** Accepted
- **Date:** 2026-12-21
- **Decided by:** user (approved the plan "make the suite and the GitHub Actions faster"); details by
  powererp-developer

## Context
The GitHub Actions run took about 4 min 37 s, 3 min 36 s of it in pytest with coverage (about 1285 tests, one
process). All tests used one PostgreSQL database, `TEST_DATABASE_URL` (`powererp_test`): the session empties it,
migrates it, loads the demo and keeps a copy in the schema `test_snapshot`, put back before each test. Locally, two
runs at the same time (two agents, two worktrees) used that same database and broke each other.

## Decision
- **pytest-xdist** (`requirements-dev.txt`): `python -m pytest -n auto` spreads the tests over the CPUs. Plain
  `python -m pytest` still works.
- **One database per run and per worker**, created by `tests/conftest.py` on the server of `TEST_DATABASE_URL`
  (through its `postgres` maintenance database, so the user needs CREATEDB); the name of `TEST_DATABASE_URL` is only
  the base and must still contain "test":
  - default: `<base>_r<run id>_<worker>` (e.g. `powererp_test_r1a2b3c4d_gw0`; no `_<worker>` without `-n`). The run
    id is xdist's `PYTEST_XDIST_TESTRUNUID` (shared by the workers of a run) or a random one. It is created with a
    comment `powererp pytest run <epoch>` and dropped (`WITH (FORCE)`) at the end of the session. Isolation is
    automatic: nobody has to remember an option for two runs at the same time to be safe.
  - `PYTEST_DB_SUFFIX=<word>`: fixed names `<base>_<word>_<worker>`, kept after the run (to look at the data of a
    failing test), emptied at the start of the next run with the same suffix.
  - Leftovers: each run drops the per-run databases that are more than an hour old (by the server's clock) and have
    no connection, so a killed run does not leave databases forever. A database is a leftover only if its name is
    exactly `<base>_r<8 hex>` or `<base>_r<8 hex>_gw<N>` **and** it has the comment: hand-made databases whose name
    starts the same way (`powererp_test_rc`, `powererp_test_rev1`...) are never dropped.
  - The base name has only `a-z`, `0-9`, `_` (at most 40) and the suffix at most 12, so every name is quotable and
    under PostgreSQL's 63 bytes.
- The database work is in a session fixture (`database_for_tests`, used by `app`), not at import time: with `-n` the
  controller process imports `conftest.py` too and must not touch a database. Each worker migrates, loads the demo
  and takes its snapshot exactly as one process did before.
- **CI**: two jobs in parallel. `lint` (ruff, black, mypy, node tests; no database) and `pytest` (migration round
  trip, then `python -m pytest -q -n auto --cov=powererp --cov-report=term`; pytest-cov combines the workers'
  coverage). The PostgreSQL service is tuned for a throwaway database with `ALTER SYSTEM SET fsync = off`,
  `synchronous_commit = off`, `full_page_writes = off` and `pg_reload_conf()` (a service container takes no
  command-line options; the three settings are reloadable). Both jobs restore the pip cache with the same keys; only
  the `pytest` job saves it (on main), so the two jobs do not race on one key.
- **Expected gain in CI**: measured locally (12 CPUs) the suite went from 295 s in one process to 69 s with
  `-n auto` (94 s with coverage) and 91 s with `-n 4`. SkyTech20/PowerERP is a public repository, so `ubuntu-latest`
  has 4 vCPUs (a private one would have 2). Each worker pays its own migrate + demo reset + snapshot at the start,
  so the gain is less than the number of workers: the real CI time must be read on the first runs after the merge.

## Update (2026-12-22): one migration per run, into a template
With every worker migrating its own database at the same time (`database.upgrade` runs the whole Alembic chain in one
transaction: a lock per relation, about 480), `-n auto` on a 12-CPU machine ran the local PostgreSQL
(`max_locks_per_transaction = 64`, `max_connections = 100`) out of shared memory during the setup. Now:
- The first process of a run that needs a database creates `<base>_r<run id>_tpl` (marked with the same comment, so
  a killed run's template is dropped as a leftover too) and migrates it, under a PostgreSQL advisory lock on its
  name (`pg_advisory_lock(hashtext(name))` on the `postgres` database): the other workers wait, then find it ready
  (`ALTER DATABASE ... IS_TEMPLATE true` is the "ready" flag; a template left half-built is migrated again, the
  migration being one transaction). An advisory lock, not a file lock: no new dependency, and it also works for
  two machines on one server.
- Each process then copies it: `CREATE DATABASE <its name> TEMPLATE <template>` (retried while the migrating
  connection closes), with `PYTEST_DB_SUFFIX` the fixed database is dropped and copied again. The app still runs
  `upgrade heads` at start-up: nothing to do. The demo reset and the snapshot stay per worker.
- The template is dropped by the xdist controller after every worker is down (each worker reports its name
  through `workeroutput`; the controller's own run id is not the workers'), or by the only process without xdist.
- Tests of the migrations themselves (downgrade / upgrade in `tests/test_projects.py`, the CI round trip on
  `powererp_test`) are unchanged: they work on the worker's copy, or on the CI's base database.
- Margin: `max_locks_per_transaction = 256` in the root `docker-compose.yml` (applied when the `db` container is
  created again) and in CI (`ALTER SYSTEM` + a restart of the service container). Not needed with the template,
  but each worker's demo snapshot also locks every table and index in one transaction.

## Rejected alternatives
- **pytest-split matrix over several runners**: each runner pays its own setup (checkout, Python, pip, PostgreSQL,
  about 25 s) and the split needs a stored timing file to stay balanced; xdist on one runner uses its CPUs with no
  extra setup. Can be added later if the suite outgrows one runner.
- **Dropping coverage in CI**: it costs a little time, but the report is wanted and pytest-cov works with xdist.
- **One schema per worker in the same database**: the code and the migrations use `public` (and the snapshot its
  own schema); a database per worker needs no change outside `tests/conftest.py`.
- **A fixed name per worktree (a hash of the folder)**: two runs in the same folder would still collide, and every
  worktree would leave databases behind.
- **Keeping the old `powererp_test` database as the default**: that is what broke parallel agents.
- **Building the template in the xdist controller (`pytest_sessionstart`)** (update of 2026-12-22): the controller
  would touch the database even for a run of `tests/unit` only, and a run without xdist would need a second path.
- **Raising `max_locks_per_transaction` alone** (update of 2026-12-22): it needs a server restart, the user's
  local server is not ours to change, and twelve migrations at once still cost twelve times the setup.
- **Tuning PostgreSQL with `command:` on the service**: GitHub Actions service containers do not accept a command.

## Consequences
- Run the suite with `python -m pytest -n auto`; `-n 4` to use fewer CPUs.
- A test must not depend on the order of the tests or on another test's data (each worker runs a different subset),
  and must not write into the repository (use `tmp_path`): the workers run at the same time.
- A test that needs the database URL imports `TEST_DATABASE_URL` from `conftest` (the per-worker URL), never reads
  the environment variable.
- The PostgreSQL user of the tests needs the right to create databases (it has it in docker-compose and in CI).
