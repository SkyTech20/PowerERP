# PowerERP: how the code is organized

All the server code is in `powererp/` (the plan was Docs/PowerERP-Organizacao-Codigo.md in the Workflow folder);
`app.py` only builds the app. New code follows these rules.

## Layers

```
api (Flask routes)  ->  service (business rules)  ->  repository (database)  ->  models (tables, migrations)
        \-- schemas (API format <-> domain objects)
```

- **api**: reads the request, calls one service method, returns JSON. No business rule, no SQL.
- **service**: a class per responsibility, its dependencies (repositories, other services) given in `__init__`.
  No Flask import: a service can be tested without the web app.
- **repository**: the only place that reads or writes tables (`powererp/store.py` for plain tables, a `repository.py` for documents; SQLAlchemy Core).
- **schemas**: translate the API / PowerWARE format (`cCode`, `"12.50"`) to domain objects and back.
- **powererp/core**: errors (`AppError`), value parsing (`values`), pagination, HTTP helpers. Shared, no rules.
- **powererp/factory.py**: `create_app()` builds the app and registers the services in the `Container`.
  No module-level state.

## Rules

- Errors: raise `AppError(code, field)` (or a subclass); one handler turns it into `{"error", "field"}`.
- One transaction per request (`powererp.database.current()`); never commit inside a service. A commit that fails
  answers 409 `conflict` (unique violation, serialization failure, deadlock) or 500 `server_error`.
- **Lock, then re-check status** (docs/decisions/0003): a flow that checks the status of a document and then writes
  (post, receive, close a count, release an order...) first reads it locked, `store("x").get_for_update(key)` (or
  `powererp.store.lock_row(table, *where)` in a `repository.py`), and checks the status on what that returns, never
  on a copy read before. For a plain status change, `store("x").update_if(key, {"cStatus": "draft"}, {...})`
  (or `powererp.store.update_if(table, where, expected, values, field)`) changes it only while it still has the
  expected value, else 409 `conflict`.
- Money: `powererp.core.values` (`amount`, `unit_cost`, `money`, `round_half_up`): Decimal, half away from zero
  (docs/decisions/0004). Never `round(x + 1e-9, 2)`.
- A record with several child lists: `children = {key: schema}` on the `TableSpec` (tables `<name>_<key>`) and on the
  `CrudService` (`keep_child`), and `grids: [...]` on the screen (see the resources of Production).
- New tables only through an Alembic migration (`alembic revision --autogenerate -m "..."`, then review it).
  The start-up runs `alembic upgrade heads`, so migrations written in parallel from the same parent all run; a
  merge migration (`alembic merge heads`) joins the branches before a release.
- **A migration that drops a column converts its data first** (an `UPDATE` from the old column into the new ones, in
  the same migration, before `drop_column`), and its `downgrade()` converts it back when it can. "The demo data is
  seeded again" is never a reason: a real database keeps its data (docs/decisions/0006, 0015). The CI runs
  `alembic check` (models and migrations agree) and an upgrade / downgrade round trip.
- **API paths and versions** (docs/decisions/0041 §11): a new route is written under `/api/v1/...` only; every
  existing `/api/...` route also answers under `/api/v1/...` through one WSGI alias (`powererp/core/api_version.py`),
  so its guard, permissions and audit are the same. A versioned document has `iVersion` (1 at creation, + 1 per
  change): the service checks the version sent (`If-Match` or body `iVersion`) on the row read locked with
  `powererp.core.versioning` (`expected`, `check`, `bump`; 409 `stale_version`), and the route answers it with
  `core.http.versioned()` (the `ETag`).
- Sales amounts go through `powererp/modules/sales/calc.py`: discount before tax, line amounts and each tax of each line
  rounded half up to the currency's decimals (`currencies.iDecimals`), totals summed from the rounded lines.
- Type hints on public functions and methods.
- No real client data in the repository or in an image: fictitious data only in `data/demo`, `data/maple` and the
  shared `data/*.json` that are tracked (docs/decisions/0015).
- Before a commit: `ruff check .`, `black .`, `mypy`, `python -m pytest -n auto`, `node --test tests/js/forms.test.mjs tests/js/access.test.mjs tests/js/help.test.mjs tests/js/dates.test.mjs tests/js/core.test.mjs tests/js/nav.test.mjs tests/js/imports.test.mjs tests/js/icons.test.mjs tests/js/lists.test.mjs tests/js/apidocs.test.mjs tests/js/saas.test.mjs tests/js/platform.test.mjs tests/js/crm.test.mjs tests/js/capabilities.test.mjs tests/js/onboarding.test.mjs tests/js/trial.test.mjs tests/js/crm-import.test.mjs tests/js/crm-contacts.test.mjs tests/js/dashboard.test.mjs tests/js/motion.test.mjs tests/js/production.test.mjs tests/js/quotes.test.mjs tests/js/account-shell.test.mjs tests/js/layout.test.mjs tests/js/saas-only.test.mjs tests/js/privacy.test.mjs tests/js/phase1-front.test.mjs tests/js/phase1-platform.test.mjs tests/js/phase1-production.test.mjs tests/js/phase1-purchasing.test.mjs tests/js/phase1-sales.test.mjs tests/js/phase1-stock.test.mjs` (the CI runs the same).
- Tests: the API tests in `tests/` are the contract (screens, SkyAI); add unit tests in `tests/unit/` for every service.
- Test databases (docs/decisions/0037): `-n auto` (pytest-xdist) runs the suite on every CPU; plain `python -m pytest`
  works too. Every run, and every worker of a run, gets its own database on the `TEST_DATABASE_URL` server, named
  after it: `powererp_test_r<run id>_gw0`, `_gw1`... (no `_gwN` without `-n`), dropped when the run ends; so two
  runs at the same time (two agents, two worktrees) never share one. The PostgreSQL user of `TEST_DATABASE_URL` needs
  the CREATEDB right (the docker-compose and CI one has it). `PYTEST_DB_SUFFIX=dev` uses fixed names
  (`powererp_test_dev_gw0`...) kept after the run, to look at the data of a failed test. A killed run's databases
  are dropped by a later run after an hour; kept ones by hand (`DROP DATABASE "powererp_test_dev_gw0"` in psql on
  the `postgres` database). Tests never depend on their order or on a file in the repository: use `tmp_path`.

## Adding a module

Example: a `production` area (the next one). Copy the shape of a small module such as `catalog` or `taxes`.

1. **Tables**: add them in `powererp/models/`, then `alembic revision --autogenerate -m "production"` and review
   the migration in `migrations/versions/`.
2. **Package** `powererp/modules/production/`:
   - `service.py`: one class per responsibility (e.g. `WorkCenterService`, `ProductionOrderService`). A master file
     subclasses `CrudService` and only writes `validate` / `view` / `before_delete`. Raise `AppError(code, field)`.
   - `repository.py` when a plain `store("table")` is not enough (documents with lines, reports).
   - `__init__.py`: `register(app, container, seed)` builds the services, adds the routes
     (`register_crud_routes` for master files) and plugs into the registries: `references` (what blocks a delete),
     `lookups` (select fields), `dashboard`, `lifecycle` (start-up seed, onboarding demo, tests). A new lookup kind is also added to
     `LOOKUP_SCREENS` in `powererp/core/permissions.py` (the screens whose view may read it): without it only the
     administrators get it (tests/test_permissions.py and tests/js/forms.test.mjs check every use of a screen).
3. **Wire it** in `powererp/factory.py` (the list of modules registered in order).
4. **Other modules** are reached through `container.get("stock")`, `container.get("suppliers")`..., never by
   importing their repository. To know whether a record is used, register a checker in `references`.
5. **Screens**: a list / form definition in `static/js/resources/<area>.js` (imported by `main.js`), the menu entry
   in `MENU` of `routes.js`, the texts in EN and FR in an `i18n-<area>.js` loaded by `index.html`.
6. **Tests**: unit tests of each service in `tests/unit/test_<area>_*.py` (memory repositories, see
   `tests/unit/conftest.py`), and API tests of the routes in `tests/test_<area>.py`.

## Front-end (`static/`)

Plain ES modules loaded by the browser (`<script type="module" src="assets/js/main.js">`): no bundler, no build step.

- **core.js**: shared helpers only (`t`, formatting, `api`, toasts). It imports no other module. Every call to the
  server goes through `api()`: it sends `X-Requested-With: PowerERP`, without which a change is refused (CSRF).
- **state.js**: the shared state (user, screen shown, lookup cache). Other modules read the exported
  variables and change them only through the setters (`setUser`, `setView`, `setPrefill`).
  Navigation: `router.js` bumps `navSeq` (`nextNav`) on each screen change; a screen takes `const live = navGuard()`
  when it is created and draws nothing (no render, no `history.replaceState`, no focus) once `live()` is false.
  Search boxes use `debouncer(live)` (cancelled at the next navigation); `onLeave(fn)` stops timers and observers.
- **routes.js**: the menu entries and the permission helpers (`MENU`, `canOn`, `canOpen`, `routeOf`): a leaf module
  (it imports only `registry.js`, `state.js`, `views.js`). Screens and resources import them from here, never from
  `router.js` or `menu.js` (`tests/js/imports.test.mjs` fails on any import cycle).
- Numbers typed by the user are read with `num()` / `decimalText()` and rounded with `roundText()` / `round2()`: the same
  rules as the server (decision 0004). A day is `localDate()`, never `toISOString().slice(0, 10)` (the UTC day).
- **Look** (decision 0032): `styles.css` rules use the color variables only (light in `:root`, dark in
  `html[data-theme="dark"]`), never a color of their own; icons come from `icons.js` (`icon("cart")`), not emojis.
  `icons.js` and `theme.js` (theme, collapsed sidebar) import nothing. Check a new screen in both themes and at 390 px.
- **Colors of the modules and motion** (decision 0046): a new module needs `--mod-<key>` and `--mod-<key>-soft` in both
  themes and its `.mod-<key>` rule; motion uses `--ease`, `--t-fast`, `--t-mid` and `motion.js` (`busy`, `countUp`,
  `reducedMotion`), and nothing lasts more than 400 ms.
- **resources/*.js**: a new screen of an existing kind is a list / form definition added to `RES`
  (`Object.assign(RES, {...})`), not new rendering code.
- **screens/*.js**: one file per screen that is not a generic list or form.
- Every text through `t("key")`, with the key in EN and FR in the `i18n*.js` file of its area (plain scripts, `window.ERP_I18N`).
- Avoid import cycles with `core.js`: give it a callback instead (see `setUnauthorizedHandler`).
