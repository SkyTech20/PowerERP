# 0006 - The start-up never replaces business data with the demo data

- **Status:** Accepted. Superseded in part by 0044 (`POST /api/reset` is gone; the seed rules stay for the start-up and `ERP_RESEED`).
- **Date:** 2026-11-29
- **Decided by:** user (fix all review findings), orchestrator

## Context
`powererp/factory.py` `_seed_or_migrate` re-seeded the database (emptying every table of the demo) whenever the
name of the dataset saved in the settings differed from the one of this start (`ERP_DATASET` / `ERP_SCENARIO`
changed, `data/demo/history.json` added...), and then dropped every JSON document of an older database
(`legacy_datasets`). The seed, the drop and the settings were three transactions; two processes starting together
(gunicorn workers, two containers) could both migrate, create two secret keys, two administrators, seed twice.

## Decision
- The demo data is loaded at start-up only when every table of the demo is empty (`DataLifecycle.has_data()`: each
  repository's `count()`, and the `has_data` check of a dataset, e.g. purchasing's POs / receptions / invoices), or
  once per `ERP_RESEED` token: `ERP_RESEED=<token>` (any text; `0` / empty is off) re-seeds only when the token
  differs from the setting `reseed_token`, which is written in the same transaction as the seed. A variable left
  set therefore re-seeds once, never at every start; a loud warning is logged when it does. A database holding data
  seeded from another dataset keeps it, with one warning per dataset asked (setting `dataset_kept_for`), and its
  `legacy_datasets` are still moved. Switching data on purpose: System settings > Reset demo data (administrator,
  `POST /api/reset`) or a new `ERP_RESEED` token.
- `legacy_datasets` is never dropped by the seed: its documents are moved into the tables (after the seed, when the
  database was empty) and only the documents moved are removed; the others stay.
- The seed, the move of the JSON documents and the settings (`dataset`) are one `database.unit_of_work()`.
- A failed reset with another scenario puts the demo snapshot and the scenario in memory back (the database is rolled
  back with the request).
- The demo scenario is synchronised across workers (gunicorn) through the setting `demo_scenario`: the scenario and
  the snapshot in memory are per process, so `DataLifecycle.sync()` runs at each reset (`POST /api/reset`) and each
  `GET /api/demo`. When the saved scenario differs from the one in memory (and is a known scenario), the snapshot of
  the saved one is rebuilt (`demo_snapshot`, nothing written). The setting is the reference, never the memory of a
  worker.
- `powererp.settings` works in the caller's transaction inside a request or a `unit_of_work()`
  (`database.current()`), so the reset's `demo_scenario` / `dataset` are saved with the data or not at all;
  `own_transaction=True` forces a separate one (the backup status, kept even when the request fails).
- Start-up steps run under `pg_advisory_lock` (`database.startup_lock()`): the migrations (`alembic upgrade heads`),
  then the secret key (`INSERT ... ON CONFLICT DO NOTHING`, then read back: `settings.setdefault_setting`), the first
  administrator and the seed.

## Rejected alternatives
- Re-seeding when the dataset name changes (the previous behaviour): one environment variable away from losing
  every invoice of a real database.
- Asking for confirmation at start-up: there is nobody to answer in a container.
- `ERP_RESEED=1` as a plain switch: left in a `.env`, it would wipe the data at every restart.

## Consequences
Changing `ERP_DATASET` / `ERP_SCENARIO` on a database that holds data no longer changes its data; the dataset
setting keeps its old value until a reset. A new module that seeds a table registers it in the lifecycle
(`add`, or `add_dataset(..., has_data=...)`) so `has_data()` sees it. Module code never calls `set_setting` expecting
its own commit inside a request; pass `own_transaction=True` when the value must survive a failed request.
