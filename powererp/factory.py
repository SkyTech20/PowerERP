"""Application factory: builds the Flask app of the ERP (create_app), with its database, modules and seed.

    from powererp.factory import create_app
    app = create_app()

Each module registers its services in the container and its routes in the app; the modules talk to each other
through the services they get from the container, never through module-level state.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from pathlib import Path

from flask import Flask
from werkzeug.middleware.proxy_fix import ProxyFix

from . import apidocs, config, database, settings
from .container import Container
from .core import api_version, correlation, idempotency, jobs, outbox, security_headers, tenant
from .core.errors import register_error_handlers
from .integrations import powerware
from .modules import (
    account,
    admin,
    agent_keys,
    audit,
    auth,
    billing,
    capabilities,
    catalog,
    companies,
    crm,
    crm_data,
    inventory,
    ledger,
    legal,
    manual,
    privacy,
    production,
    purchasing,
    quality,
    records,
    reports,
    sales,
    signup,
    suppliers,
    system,
    taxes,
    trial,
    usage,
)
from .modules.common.registry import ReferenceRegistry
from .seed.demo import SCENARIOS, DemoData

ROOT = Path(__file__).resolve().parent.parent
logger = logging.getLogger(__name__)

DEFAULT_MAX_CONTENT_LENGTH = 10 * 1024 * 1024  # 10 MB: the largest request body (ERP_MAX_CONTENT_LENGTH, bytes)


def max_content_length() -> int:
    """ERP_MAX_CONTENT_LENGTH (bytes), else 10 MB; a value that is not a positive number is ignored."""
    try:
        value = int(os.environ.get("ERP_MAX_CONTENT_LENGTH", "") or DEFAULT_MAX_CONTENT_LENGTH)
    except ValueError:
        value = DEFAULT_MAX_CONTENT_LENGTH
    return value if value > 0 else DEFAULT_MAX_CONTENT_LENGTH


def trusted_proxies() -> int:
    """ERP_TRUSTED_PROXIES: how many reverse proxies (nginx, a load balancer) stand before the ERP, else 0. With N > 0
    the caller's address (audit log, login throttle) is taken from the last N hops of X-Forwarded-For (ProxyFix);
    with 0 that header is ignored, since a client could write any address in it (docs/decisions/0014)."""
    try:
        return max(0, int(os.environ.get("ERP_TRUSTED_PROXIES", "") or 0))
    except ValueError:
        return 0


def create_app(database_url: str | None = None, dataset: str | None = None) -> Flask:
    # static_folder=None: no Flask /static/<path> route; the screens' files are served by /assets/ only (system)
    app = Flask("powererp", root_path=str(ROOT), static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = max_content_length()  # larger bodies: 413
    api_version.init_app(app)  # /api/v1/<rest>: the route /api/<rest> unless written under /api/v1 (decision 0041)
    if trusted_proxies():
        # x_proto: the scheme of the browser, said by the nearest proxy (it replaces the header, it does not add to it)
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=trusted_proxies(), x_proto=1)  # type: ignore[method-assign]
    c = Container()
    app.extensions["powererp"] = c
    register_error_handlers(app)

    c.register("database_url", settings.init(database_url))  # migrations, under the start-up lock
    # secret key, first administrator and seed: one process at a time (gunicorn workers, two containers), as the
    # owner of the tables (ERP_OWNER_DATABASE_URL, docs/decisions/0038 §2)
    with database.startup_lock(), database.as_owner(), _startup_tenant():
        _build(app, c, dataset)
    c.get("jobs").start()  # the outbox and the purges (BACKUP_SCHEDULER=0: not in this process)
    return app


def _startup_tenant() -> AbstractContextManager[object]:
    """The company the start-up works on: in SaaS mode there is no default tenant (core/tenant.py), so the start-up
    seed, the demo data and the first administrator use the platform's own company (the first one), as a single-tenant
    server uses its only one."""
    if not config.is_saas():
        return nullcontext()
    return tenant.use(tenant.first_company_id())


def _build(app: Flask, c: Container, dataset: str | None) -> None:
    # the scenario chosen when the demo data was last reset (System settings), else the one the database was
    # seeded with (an upgrade never replaces the data with the new default scenario), else ERP_SCENARIO
    demo = _register_all(
        app, c, lambda: DemoData.load(dataset, settings.get_setting("demo_scenario") or seeded_scenario())
    )
    c.get("lifecycle").scenarios(
        demo.scenario,
        SCENARIOS,
        lambda scenario: _switch(c, dataset, scenario),
        stored=lambda: settings.get_setting("demo_scenario"),
        rebuild=lambda scenario: demo_snapshot(dataset, scenario),
    )
    _seed_or_migrate(c, demo)


def routes_app(dataset: str | None = None) -> Flask:
    """Every route of the server, with no database (python -m powererp.apidocs export, docs/decisions/0036): the
    modules register their services and routes on an app whose ROUTES_ONLY config skips their start-up work on the
    database (secret key, first administrator, purge of the Agent Key activity, backup scheduler). No connection,
    no migration, no seed, nothing written. Its routes are those of create_app (tests/test_apidocs.py)."""
    app = Flask("powererp", root_path=str(ROOT), static_folder=None)
    app.config["ROUTES_ONLY"] = True
    c = Container()
    app.extensions["powererp"] = c
    register_error_handlers(app)
    _register_all(app, c, lambda: DemoData.load(dataset, ""))
    return app


def _register_all(app: Flask, c: Container, demo_of: Callable[[], DemoData]) -> DemoData:
    """The modules, their services and routes, in their order (create_app and routes_app)."""
    security_headers.init_app(app)  # first: its hook runs last, on the final answer (decision 0051)
    correlation.init_app(app)  # X-Request-Id: first, so every hook and audit row of the request has it
    _register_foundations(c)
    usage.register(app, c)  # the usage meters and count limits (decision 0040 §6): before the modules that count
    audit.register(app, c)  # the audit trail (its hook runs after the commit of each request)
    auth.register(app, c)  # login, users, access control
    demo = demo_of()
    _register_modules(app, c, demo)
    c.get("lookups").register("roles", auth.role_lookup(c.get("roles")))
    c.get("lifecycle").after_load(c.get("roles").load_demo)  # the example roles of the demo
    admin.register(app, c)  # Administration > Backups (BackupService "backups")
    privacy.register(app, c)  # Administration > Personal data (Quebec Law 25)
    agent_keys.register(app, c)  # Administration > API keys (Agent Keys; its activity hook runs after the commit)
    billing.register(app, c)  # plans, subscriptions, My plan, platform settings (decision 0038)
    capabilities.register(app, c)  # the plan registry seed and GET /api/account/capabilities (decision 0040)
    trial.register(app, c)  # the Business trial, the seats, the inactivity purge clock (decision 0040 §4, §5, §8)
    legal.register(app, c)  # terms of service and privacy policy, their acceptances and the gate (0038 §4b)
    signup.register(app, c)  # the sign-up and its public pages, the captcha (0038 §4, 0040 §10)
    account.register(app, c)  # onboarding, account export and closing, the purge (0038 §5, 0040 §8 and §10)
    manual.register(app, c)  # the help: manual of the screens (help/)
    apidocs.register(app, c)  # the API documentation, #/api-docs (OpenAPI, Postman; decision 0036)
    idempotency.init_app(app)  # before the commit hook: its after_request runs after the commit (decision 0042)
    database.init_app(app)  # one transaction per request
    return demo


def _register_foundations(c: Container) -> None:
    """The shared services of decision 0042: the outbox (its handlers, the dispatcher) and the periodic jobs."""
    handlers = c.register("outbox_handlers", outbox.OutboxHandlers())
    dispatcher = c.register("outbox", outbox.OutboxDispatcher(handlers))
    runner = c.register("jobs", jobs.JobRunner())
    runner.add("outbox.dispatch", dispatcher.run_once, every=15)
    runner.add("outbox.purge", dispatcher.purge, every=3600)
    runner.add("idempotency.purge", idempotency.purge, every=3600)


def seeded_scenario() -> str:
    """The scenario of the dataset the database was seeded with ("demo+history:manufacturing" -> manufacturing)."""
    name = settings.get_setting("dataset") or ""
    return name.rsplit(":", 1)[1] if ":" in name else ""


def _register_modules(app: Flask, c: Container, demo: DemoData) -> None:
    """The modules that hold the demo data (their services, routes and seed)."""
    c.register("demo", demo)
    system.register(app, c)  # lifecycle (seed / reset / clear), dashboard, lookups, the screens' files
    c.register("references", ReferenceRegistry())
    companies.register(app, c)  # Administration > Companies, Branches, Mail (decision 0038; the branch number prefix)
    ledger.register(app, c, demo.lists)
    suppliers.register(app, c, demo.lists)
    taxes.register(app, c, demo.inventory)
    catalog.register(app, c, demo.inventory)
    purchasing.register(app, c, demo.lists)
    powerware.register(app, c)  # the web services SkyAI calls
    inventory.register(app, c, demo.inventory)
    production.register(app, c, demo.production)  # reference lists of the shop floor (M0)
    quality.register(app, c)  # lot status and nonconformances (step 5 of the SCOR / ISO plan)
    sales.register(app, c, demo.sales)  # customers and company profile (V1)
    records.register(app, c)  # the chatter and the activities of any record (decision 0039 §2.1-2.2, wave V2)
    crm.register(app, c)  # leads, opportunities, pipeline, CRM masters (decisions 0039 / 0041, wave V2)
    crm_data.register(app, c)  # CRM import, duplicates review and customer merge (decision 0041 §2.4, W2)
    reports.register(app, c)  # the supply chain indicators (step 7 of the SCOR / ISO plan)
    c.get("lifecycle").use_seed(demo.story)  # the tables after the story of the scenario (data/maple/story.json)


def demo_snapshot(dataset: str | None, scenario: str) -> dict:
    """The seed of every table for another scenario: the modules are registered on a scratch app, which prepares
    the demo data the same way as at start-up (nothing is written to the database)."""
    scratch, c = Flask("powererp-seed", root_path=str(ROOT), static_folder=None), Container()
    _register_modules(scratch, c, DemoData.load(dataset, scenario))
    return c.get("lifecycle").snapshot()


def _switch(c: Container, dataset: str | None, scenario: str) -> None:
    """Reset the demo data with another scenario, and keep it for the next starts (called by the admin "reset
    demo" action: the settings are written in the transaction of that request)."""
    c.get("lifecycle").replace_snapshot(demo_snapshot(dataset, scenario))
    settings.set_setting("demo_scenario", scenario)
    settings.set_setting("dataset", DemoData.load(dataset, scenario).name)


def reseed_requested() -> str:
    """ERP_RESEED: a token ("2026-11-29-a"...) that asks for one re-seed; "", "0" or "off": none."""
    token = os.environ.get("ERP_RESEED", "").strip()
    return "" if token.lower() in ("", "0", "off", "false", "no") else token


def _seed_or_migrate(c: Container, demo: DemoData) -> None:
    """The start-up never replaces business data (docs/decisions/0006):
    - a database already seeded with this dataset keeps its data on restart;
    - the demo data is loaded only when every table of the demo is empty (a new database), or once for each new
      ERP_RESEED token (the token used is saved in the setting reseed_token: a variable left set re-seeds once, not
      at every start); a database holding data seeded from another dataset (ERP_DATASET / ERP_SCENARIO changed)
      keeps it, with one warning in the log per dataset asked: a new ERP_RESEED token switches (the screen's
      Reset demo data is gone, decision 0044);
    - data of an older database kept as JSON (legacy_datasets) is moved into the tables, and only the documents
      moved are removed (seeding never drops them).
    Everything in one transaction: the seed, the move of the JSON documents and the settings."""
    lifecycle = c.get("lifecycle")
    with database.unit_of_work():
        stored = settings.load_datasets()
        seeded_with = settings.get_setting("dataset")
        token = reseed_requested()
        reseed = bool(token) and token != settings.get_setting("reseed_token")
        if token and not reseed:
            logger.info("PowerERP: ERP_RESEED=%s was already applied; the data is kept (remove the variable)", token)
        if seeded_with != demo.name or reseed:
            if not reseed and lifecycle.has_data():
                if settings.get_setting("dataset_kept_for") != demo.name:  # once per dataset asked, not every start
                    logger.warning(
                        "PowerERP: the database holds data (seeded with %r); the dataset %r is not loaded over it. "
                        "Start once with ERP_RESEED=<new token> to replace it.",
                        seeded_with,
                        demo.name,
                    )
                    settings.set_setting("dataset_kept_for", demo.name)
            else:
                if reseed:
                    logger.warning(
                        "PowerERP: ERP_RESEED=%s: THE DEMO DATA %r REPLACES EVERY TABLE OF THE DEMO (once for this "
                        "token)",
                        token,
                        demo.name,
                    )
                    settings.set_setting("reseed_token", token)
                lifecycle.seed()
                settings.set_setting("dataset", demo.name)
        if stored:
            lifecycle.load(stored)
            settings.drop_datasets([k for k in lifecycle.keys() if k in stored])
