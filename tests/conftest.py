"""
PowerERP test setup.

The app is imported once per test session, on a new PostgreSQL test database (a copy of the
run's template, migrated once per run) and the fictitious demo dataset (data/demo/). Every test starts from the original demo data, so
tests do not depend on each other: the demo is loaded once (demo_data below) and copied to
the schema test_snapshot; before each test the tables are emptied and filled again from that
copy (a few SQL statements instead of reloading the demo through the ERP, which took most of
the time of the suite).

Run from the PowerERP folder:
  docker compose up -d db                    (PostgreSQL on localhost:5433)
  pip install -r requirements-dev.txt
  python -m pytest -n auto                   (pytest-xdist: one process per CPU; plain `python -m pytest` works too)

The databases (docs/decisions/0037-parallel-tests.md). TEST_DATABASE_URL (default: powererp_test on
localhost:5433) names the server, the credentials and the base name, which must contain "test". The tests never
use that database itself: each run, and each xdist worker of a run, gets a database of its own on that server,
created through the `postgres` maintenance database (the user needs CREATEDB, as the docker and CI one has):
  powererp_test_r<run id>_gw0, _gw1, ...    (default) a new one per run, dropped at the end of the run;
                                             without -n there is no _gwN part
  powererp_test_<PYTEST_DB_SUFFIX>_gw0 ...   PYTEST_DB_SUFFIX=dev (letters, digits, _): a fixed name, kept after
                                             the run to look at its data, made again at the start of the next run
  powererp_test_r<run id>_tpl                the template of the run: the first process that needs a database
                                             creates it and runs the migrations (under an advisory lock, the others
                                             wait); every process then copies it (CREATE DATABASE ... TEMPLATE). The
                                             xdist controller (or the only process) drops it at the end. One
                                             migration per run, not one per worker: twelve at once ran the server
                                             out of shared memory (max_locks_per_transaction).
So two runs at the same time (two agents, two worktrees) never share a database. A run that is killed leaves its
databases behind: the next run drops every r<run id> database that has been there for more than an hour with no
connection. To drop the kept ones by hand: psql -h 127.0.0.1 -p 5433 -U powererp -d postgres -c
'DROP DATABASE "powererp_test_dev_gw0"' (the list: SELECT datname FROM pg_database).
"""

import os
import re
import sys
import time
import uuid
from pathlib import Path

import pytest
from sqlalchemy import create_engine, make_url, text

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

API_KEY = "test-api-key"
ADMIN_PASSWORD = "admin-test-pw"
PW = "/cgi-bin/cgiip.exe/WService=wsbroker1/wm/custom/vol100/SkyAI"

BASE_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://powererp:powererp@127.0.0.1:5433/powererp_test"
)
BASE_NAME = make_url(BASE_DATABASE_URL).database or ""
# the base only names the databases of the runs (never used itself); the limits keep every name quotable and under
# PostgreSQL's 63 bytes: 40 + "_" + 12 (suffix) or "_r" + 8 (run) + "_gwNN"
if "test" not in BASE_NAME or not re.fullmatch(r"[a-z0-9_]{1,40}", BASE_NAME):
    sys.exit(
        "TEST_DATABASE_URL: its database name is the base of the test databases (the tests create, empty and drop "
        "<name>_...): it must contain 'test' and have only a-z, 0-9 and _ (at most 40)."
    )
FIXED_SUFFIX = os.environ.get("PYTEST_DB_SUFFIX", "").strip().lower()
if FIXED_SUFFIX and not re.fullmatch(r"[a-z0-9_]{1,12}", FIXED_SUFFIX):
    sys.exit("PYTEST_DB_SUFFIX: letters, digits and _ only (at most 12).")
# every xdist worker of a run shares PYTEST_XDIST_TESTRUNUID; a run without xdist draws its own id
RUN_ID = (os.environ.get("PYTEST_XDIST_TESTRUNUID") or uuid.uuid4().hex)[:8].lower()
WORKER = os.environ.get("PYTEST_XDIST_WORKER", "")  # gw0, gw1, ... ("" without xdist)
RUN_MARK = "powererp pytest run"  # the comment on a per-run database: "<RUN_MARK> <epoch seconds>"
STALE_AFTER = 3600  # seconds: a per-run database older than this, with no connection, is a leftover


def _database_name():
    name = f"{BASE_NAME}_{FIXED_SUFFIX}" if FIXED_SUFFIX else f"{BASE_NAME}_r{RUN_ID}"
    return f"{name}_{WORKER}" if WORKER else name


TEST_DATABASE_NAME = _database_name()
TEST_DATABASE_URL = make_url(BASE_DATABASE_URL).set(database=TEST_DATABASE_NAME).render_as_string(hide_password=False)
# migrated once per run, copied by every process of the run (CREATE DATABASE ... TEMPLATE), dropped at the end
TEMPLATE_NAME = f"{BASE_NAME}_r{RUN_ID}_tpl"


def _maintenance_engine():
    """The `postgres` database of the same server: CREATE / DROP DATABASE run outside a transaction there."""
    from powererp.config import database_url

    url = make_url(str(database_url(BASE_DATABASE_URL))).set(database="postgres")
    return create_engine(url, isolation_level="AUTOCOMMIT")


def _drop_stale(con):
    """Drop the per-run databases left by killed runs: named <base>_r<8 hex>[_gwN|_tpl], marked with RUN_MARK, older
    than STALE_AFTER (by the server's clock) and with no connection. Hand-made databases are never touched."""
    per_run = re.compile(rf"{re.escape(BASE_NAME)}_r[0-9a-f]{{8}}(_gw\d+|_tpl)?")
    now = con.execute(text("SELECT extract(epoch FROM now())::bigint")).scalar_one()
    like = BASE_NAME.replace("_", r"\_") + r"\_r%"
    rows = con.execute(
        text(
            "SELECT d.datname, shobj_description(d.oid, 'pg_database') FROM pg_database d "
            "WHERE d.datname LIKE :like AND NOT EXISTS (SELECT 1 FROM pg_stat_activity a WHERE a.datname = d.datname)"
        ),
        {"like": like},
    ).all()
    for name, comment in rows:
        if not per_run.fullmatch(name):
            continue
        mark, _, stamp = (comment or "").rpartition(" ")
        if mark != RUN_MARK or not stamp.isdigit() or now - int(stamp) < STALE_AFTER:
            continue
        try:
            _drop(con, name)
        except Exception:  # another run dropped it first, or connected to it meanwhile: leave it
            pass


def _drop(con, name, force=False):
    """DROP DATABASE, also of the template of a run (a template database must be unflagged first)."""
    con.execute(text(f'ALTER DATABASE "{name}" IS_TEMPLATE false'))
    con.execute(text(f'DROP DATABASE IF EXISTS "{name}"' + (" WITH (FORCE)" if force else "")))


def _mark_run(con, name):
    now = con.execute(text("SELECT extract(epoch FROM now())::bigint")).scalar_one()
    con.execute(text(f"COMMENT ON DATABASE \"{name}\" IS '{RUN_MARK} {now}'"))


def _migrate_template(con):
    """The template of the run (TEMPLATE_NAME): created and migrated once per run. Every worker of the run calls it
    under one advisory lock: the first one builds it, the others find it ready (datistemplate) and do nothing. The
    migrations run in one transaction (database.upgrade): a worker killed half-way leaves an empty database, which
    the next one migrates. Only one migration per run, not one per worker: twelve at the same time each held a lock
    per relation (about 480) and ran the server out of shared memory (max_locks_per_transaction)."""
    from alembic import command
    from sqlalchemy.pool import NullPool

    from powererp import database
    from powererp.config import database_url

    ready = con.execute(text("SELECT datistemplate FROM pg_database WHERE datname = :n"), {"n": TEMPLATE_NAME}).first()
    if ready is not None and ready[0]:
        return
    if ready is None:
        con.execute(text(f'CREATE DATABASE "{TEMPLATE_NAME}" TEMPLATE template0'))
        _mark_run(con, TEMPLATE_NAME)
    url = make_url(str(database_url(BASE_DATABASE_URL))).set(database=TEMPLATE_NAME)
    engine = create_engine(url, poolclass=NullPool)  # NullPool: no connection left on the template once migrated
    try:
        with engine.begin() as tpl:
            cfg = database.alembic_config()
            cfg.attributes["connection"] = tpl
            command.upgrade(cfg, "heads")
    finally:
        engine.dispose()
    con.execute(text(f'ALTER DATABASE "{TEMPLATE_NAME}" IS_TEMPLATE true'))


OBJECT_IN_USE = "55006"  # SQLSTATE of "source database is being accessed by other users" (any server language)


def _sqlstate(exc):
    return getattr(getattr(exc, "orig", exc), "sqlstate", None)


def _clone_template(con):
    """CREATE DATABASE <this process's> TEMPLATE <the run's>. PostgreSQL refuses it (SQLSTATE 55006 object_in_use)
    while a session is connected to the template (the migrating worker's connection may take a moment to close): a
    few tries. The code, never the message: the server may answer in another language."""
    for attempt in range(20):
        try:
            con.execute(text(f'CREATE DATABASE "{TEST_DATABASE_NAME}" TEMPLATE "{TEMPLATE_NAME}"'))
            return
        except Exception as exc:
            if _sqlstate(exc) != OBJECT_IN_USE or attempt == 19:
                raise
            time.sleep(0.25)


def _create_database():
    """This process's database: a copy of the run's migrated template (dropped first if a fixed one is left)."""
    engine = _maintenance_engine()
    try:
        with engine.connect() as con:
            _drop_stale(con)
            con.execute(text("SELECT pg_advisory_lock(hashtext(:n))"), {"n": TEMPLATE_NAME})
            try:
                _migrate_template(con)
            finally:
                con.execute(text("SELECT pg_advisory_unlock(hashtext(:n))"), {"n": TEMPLATE_NAME})
            if FIXED_SUFFIX:
                con.execute(text(f'DROP DATABASE IF EXISTS "{TEST_DATABASE_NAME}" WITH (FORCE)'))
            _clone_template(con)
            if not FIXED_SUFFIX:
                _mark_run(con, TEST_DATABASE_NAME)
    finally:
        engine.dispose()


def _drop_database(name, force=True):
    engine = _maintenance_engine()
    try:
        with engine.connect() as con:  # WITH (FORCE): a connection a test left open does not stop it (PostgreSQL 13+)
            if con.execute(text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": name}).first() is not None:
                _drop(con, name, force=force)
    finally:
        engine.dispose()


# read when the app is imported (the `app` fixture), after database_for_tests has created and emptied the database
os.environ.update(
    {
        "DATABASE_URL": TEST_DATABASE_URL,
        "ERP_DATASET": "demo",
        "ERP_ADMIN_USER": "admin",
        "ERP_ADMIN_PASSWORD": ADMIN_PASSWORD,
        "ERP_API_KEY": API_KEY,
        "ERP_SECRET_KEY": "test-secret",
        "BACKUP_SCHEDULER": "0",  # tests run the backups themselves
        "ERP_PDF": "fake",  # core/pdf.py: no WeasyPrint in the tests (test_pdf.py renders the real one itself)
    }
)
os.environ.pop("ERP_COOKIE_SECURE", None)
os.environ.pop("ERP_OWNER_DATABASE_URL", None)  # the owner is the test database's own user (0038 §2)
os.environ["ERP_SCENARIO"] = "manufacturing"  # the tests start with the manufacturing demo (maple is the default)


# The templates this process knows of: on a worker (or without xdist) the one it copied; on the xdist controller the
# ones its workers report through workeroutput (its own RUN_ID is not the workers': it cannot compute the name).
_TEMPLATES_USED: list[str] = []


@pytest.fixture(scope="session")
def database_for_tests():
    """This process's database (see the module docstring): a copy of the run's migrated template; a per-run one is
    dropped at the end. A session fixture, not import-time code: with -n the controller process imports this file
    too, and it must not touch any database before the workers need one."""
    _create_database()
    _TEMPLATES_USED.append(TEMPLATE_NAME)
    yield TEST_DATABASE_URL
    from powererp import database

    if database.engine is not None:
        database.engine.dispose()
    if not FIXED_SUFFIX:
        _drop_database(TEST_DATABASE_NAME)


@pytest.hookimpl(optionalhook=True)
def pytest_testnodedown(node, error):
    """xdist controller: a worker is done; remember the template it copied."""
    name = getattr(node, "workeroutput", {}).get("powererp_template")
    if name and name not in _TEMPLATES_USED:
        _TEMPLATES_USED.append(name)


def pytest_sessionfinish(session):
    """The template of the run is dropped once nobody can still need it: by the xdist controller after every worker
    is down (a worker cannot know whether another one has still to copy it), or by the only process without xdist.
    A worker only reports the name."""
    workeroutput = getattr(session.config, "workeroutput", None)
    if workeroutput is not None:
        if _TEMPLATES_USED:
            workeroutput["powererp_template"] = _TEMPLATES_USED[0]
        return
    for name in _TEMPLATES_USED:
        _drop_database(name)


def _client_class():
    from flask.testing import FlaskClient

    class ScreenClient(FlaskClient):
        """A test client that sends the X-Requested-With header of the screens (static/js/core.js api()): the
        changes made with the session cookie need it (CSRF). Remove it from environ_base to test without."""

        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.environ_base["HTTP_X_REQUESTED_WITH"] = "PowerERP"

    return ScreenClient


@pytest.fixture(scope="session")
def app(database_for_tests):
    import app as erp_app  # noqa: E402  (needs the environment above)

    erp_app.app.config.update(TESTING=True)
    erp_app.app.test_client_class = _client_class()
    return erp_app.app


@pytest.fixture
def anon(app):
    """A client with no login and no API key."""
    return app.test_client()


@pytest.fixture
def client(app):
    """A client authenticated with the API key (what SkyAI and scripts use)."""
    c = app.test_client()
    c.environ_base["HTTP_X_API_KEY"] = API_KEY
    return c


@pytest.fixture
def admin(app):
    """A client logged in as the administrator (session cookie)."""
    c = app.test_client()
    r = c.post("/api/auth/login", json={"username": "admin", "password": ADMIN_PASSWORD})
    assert r.status_code == 200, r.get_json()
    return c


def role(code, perms, active=True, is_admin=False):
    """A role straight in the database (the Roles screen and its API come in A2)."""
    from powererp import database
    from powererp.core import tenant
    from powererp.models import Role, RolePermission

    with database.session_scope() as s:
        r = Role(
            account_id=tenant.account_id(), code=code, desc_fr=code, desc_en=code, active=active, is_admin=is_admin
        )
        s.add(r)
        s.flush()
        s.add_all(RolePermission(role_id=r.id, permission=p) for p in perms)


@pytest.fixture
def login(app, admin):
    """login(perms) -> a client logged in as a new user whose role has exactly these permissions."""
    from powererp.core import permissions as P

    count = {"n": 0}

    def make(perms, active=True):
        count["n"] += 1
        code = f"R{count['n']}"
        role(code, perms)
        name = f"u{count['n']}"
        r = admin.post("/api/users", json={"username": name, "name": name, "role": code, "password": "Secret-123"})
        assert r.status_code == 201, r.get_json()
        if not active:  # a role switched off after its users were given it
            from sqlalchemy import update

            from powererp import database
            from powererp.models import Role

            with database.session_scope() as s:
                s.execute(update(Role).where(Role.code == code).values(active=False))
        c = app.test_client()
        r = c.post("/api/auth/login", json={"username": name, "password": "Secret-123"})
        assert r.status_code == 200 and r.get_json()["permissions"] == P.clean(perms) or not active
        return c

    return make


SNAPSHOT = "test_snapshot"


class DemoSnapshot:
    """A copy of every table of the demo data (schema test_snapshot), put back before each test. Another schema
    keeps another state (the two tenants below)."""

    def __init__(self, url, schema=SNAPSHOT):
        from sqlalchemy import MetaData

        from powererp.config import database_url

        self.schema = schema
        self.engine = create_engine(database_url(url))
        meta = MetaData()
        meta.reflect(self.engine, schema="public")
        # parents before children (foreign keys); alembic_version is not data
        self.tables = [t.name for t in meta.sorted_tables if t.name != "alembic_version"]
        self.serials = [t.name for t in meta.sorted_tables if "id" in t.c and t.c.id.autoincrement is not False]
        # DELETE, not TRUNCATE: the tables are small and TRUNCATE rewrites the files of every table (10x slower)
        empty = "; ".join(f"DELETE FROM public.{n}" for n in reversed(self.tables))
        # every column but the generated ones (<col>_ci, migration 0050): PostgreSQL computes them again
        written = {t.name: ", ".join(f'"{c.name}"' for c in t.c if c.computed is None) for t in meta.sorted_tables}
        copies = "; ".join(
            f"INSERT INTO public.{n} ({written[n]}) SELECT {written[n]} FROM {schema}.{n}" for n in self.tables
        )
        sequences = ", ".join(
            f"setval(pg_get_serial_sequence('public.{n}', 'id'), "
            f"COALESCE((SELECT max(id) FROM public.{n}), 0) + 1, false)"
            for n in self.serials
        )
        self.restore_sql = f"{empty}; {copies}; SELECT {sequences}"

    def take(self):
        with self.engine.begin() as con:
            con.execute(text(f"DROP SCHEMA IF EXISTS {self.schema} CASCADE"))
            con.execute(text(f"CREATE SCHEMA {self.schema}"))
            for n in self.tables:
                con.execute(text(f"CREATE TABLE {self.schema}.{n} AS TABLE public.{n}"))

    def restore(self):
        with self.engine.begin() as con:
            con.exec_driver_sql(self.restore_sql)


def demo_data(app, scenario=""):
    """Load the demo data again in the default company, of another scenario when one is given (DataLifecycle.reset,
    in one transaction). The routes POST /api/reset and POST /api/clear are gone (decision 0044): the tests call the
    life cycle of the app's container. Returns the scenario loaded."""
    from powererp import database
    from powererp.container import container_of

    lifecycle = container_of(app).get("lifecycle")
    with database.unit_of_work():
        lifecycle.reset(scenario)
    return lifecycle.scenario


def clear_data(app):
    """Empty the business tables of the default company (DataLifecycle.clear; the units of measure go back to the
    standard list, decision 0020): what POST /api/clear did before decision 0044."""
    from powererp import database
    from powererp.container import container_of

    with database.unit_of_work():
        container_of(app).get("lifecycle").clear()


@pytest.fixture(scope="session")
def demo_snapshot(app):
    demo_data(app)
    snap = DemoSnapshot(TEST_DATABASE_URL)
    snap.take()
    yield snap
    snap.engine.dispose()


@pytest.fixture(autouse=True)
def _fresh_data(demo_snapshot):
    demo_snapshot.restore()
    yield


class FrozenClock:
    """The ERP's clock in a test (powererp/core/clock.py): frozen from the start, moved by the test.
    clock.set(datetime(2026, 12, 1, 14, 0, tzinfo=UTC)), clock.set("2026-12-01T09:00:00-05:00"),
    clock.advance(days=30), clock.now() (aware, UTC), clock.today() (the business day of the tenant)."""

    def __init__(self, module):
        self._clock = module

    def set(self, at):
        from datetime import datetime

        return self._clock.freeze(datetime.fromisoformat(at) if isinstance(at, str) else at)

    def advance(self, **delta):
        from datetime import timedelta

        return self._clock.advance(timedelta(**delta))

    def now(self):
        return self._clock.utcnow()

    def today(self):
        return self._clock.today()


@pytest.fixture
def clock():
    """Freeze the ERP's clock at the real instant for the test (set / advance it), back to the real one after."""
    from powererp.core import clock as module

    module.freeze(module.utcnow())
    try:
        yield FrozenClock(module)
    finally:
        module.reset()


# ---------------------------------------------------------------- a company on a plan tier (decision 0040, T5)

# the features of each tier the meters and count limits read (decision 0040 §1); -1 = unlimited
TIER_FEATURES = {
    "FREE": {"quota.quotes_month": 10, "quota.invoices_month": 5, "quota.ai_runs_month": 3, "limit.contacts": 100},
    "TEAM": {"quota.quotes_month": -1, "quota.invoices_month": -1, "quota.ai_runs_month": 100, "limit.contacts": -1},
    "BUSINESS": {
        "quota.quotes_month": -1,
        "quota.invoices_month": -1,
        "quota.ai_runs_month": 500,
        "trial.ai_runs_total": 30,
        "limit.contacts": -1,
    },
    "INDUSTRY": {
        "quota.quotes_month": -1,
        "quota.invoices_month": -1,
        "quota.ai_runs_month": 1500,
        "limit.contacts": -1,
    },
}
TIER_RANKS = {"FREE": 0, "TEAM": 1, "BUSINESS": 2, "INDUSTRY": 3}
_FEATURE_ROWS = {  # key -> (kind, meter, period)
    "quota.quotes_month": ("quota", "quotes", "month"),
    "quota.invoices_month": ("quota", "invoices", "month"),
    "quota.ai_runs_month": ("quota", "ai_runs", "month"),
    "trial.ai_runs_total": ("quota", "ai_runs", "trial"),
    "limit.contacts": ("limit", None, "none"),
}


class PlanTier:
    """plan_tier(company_id, "FREE" | "TEAM" | "BUSINESS" | "INDUSTRY", features=None, anchor=None, trial=False):
    ends the company's live tier / trial and starts this one (its features on a version of its own: those of
    TIER_FEATURES, updated with `features`; a paid tier is anchored at `anchor`, default the ERP clock's now; a trial
    runs 30 days from `anchor`). Returns the subscription id. The version holds the seeded tier's features (its access
    features) under those asked. The first call switches the app to ERP_TENANCY=saas: sign the clients in before it
    (in SaaS the login is by verified e-mail). No 0038 plan is added: a live legacy plan would lift the tier's numbers
    (capabilities.Legacy)."""

    def __init__(self, monkeypatch):
        self.monkeypatch = monkeypatch

    @staticmethod
    def _one(con, sql, **params):
        return con.execute(text(sql), params).scalar()

    def _plan(self, con, code):
        pid = self._one(con, "SELECT id FROM plans WHERE code = :c", c=code)
        if pid is None:
            pid = self._one(
                con,
                "INSERT INTO plans (code, name_en, name_fr, public, active, sort, kind, tier_rank, self_service) "
                "VALUES (:c, :c, :c, true, true, :r, 'tier', :r, true) RETURNING id",
                c=code,
                r=TIER_RANKS[code],
            )
        return pid

    def _version(self, con, code, values):
        """A new version of the plan with these features: published when the plan has none published (the upgrade
        guidance reads the published ones), else a draft."""
        plan_id = self._plan(con, code)
        published = self._one(
            con, "SELECT id FROM plan_versions WHERE plan_id = :p AND status = 'published'", p=plan_id
        )
        version = self._one(
            con,
            "INSERT INTO plan_versions (plan_id, version, status, published_at) VALUES (:p, "
            "(SELECT coalesce(max(version), 0) + 1 FROM plan_versions WHERE plan_id = :p), :status, now()) "
            "RETURNING id",
            p=plan_id,
            status="draft" if published is not None else "published",
        )
        con.execute(text("UPDATE plans SET self_service = true WHERE id = :p"), {"p": plan_id})
        if published is not None:  # the seeded tier's features (its access features), then those asked
            seeded = con.execute(
                text("SELECT feature_key, value FROM plan_features WHERE plan_version_id = :v"), {"v": published}
            ).all()
            values = {**{r.feature_key: r.value for r in seeded if r.feature_key not in values}, **values}
        for key, value in values.items():
            if key in _FEATURE_ROWS:
                kind, meter, period = _FEATURE_ROWS[key]
                con.execute(
                    text(
                        "INSERT INTO catalog_features (key, name_en, name_fr, kind, meter, period) "
                        "VALUES (:k, :k, :k, :kind, :meter, :period) ON CONFLICT (key) DO NOTHING"
                    ),
                    {"k": key, "kind": kind, "meter": meter, "period": period},
                )
            con.execute(
                text("INSERT INTO plan_features (plan_version_id, feature_key, value) VALUES (:v, :k, :val)"),
                {"v": version, "k": key, "val": value},
            )
        return plan_id, version

    def publish(self, code, features=None):
        """The tier exists with these features (TIER_FEATURES + `features`), published unless it has a published
        version already: what the upgrade guidance (detail.plans of the 409 answers) offers."""
        from powererp import database

        with database.engine.begin() as con:
            self._version(con, code.upper(), {**TIER_FEATURES[code.upper()], **(features or {})})

    def _price(self, con, plan_id, version_id):
        return self._one(
            con,
            "INSERT INTO plan_prices (plan_id, interval_unit, interval_count, amount, currency, plan_version_id, "
            "purpose, billing) VALUES (:p, 'month', 1, 1, 'CAD', :v, 'base', 'recurring') RETURNING id",
            p=plan_id,
            v=version_id,
        )

    def __call__(self, company_id, code="FREE", features=None, anchor=None, trial=False):
        from datetime import timedelta

        from powererp import database
        from powererp.core import clock as erp_clock

        code = code.upper()
        values = {**TIER_FEATURES[code], **(features or {})}
        start = anchor or erp_clock.utcnow()
        with database.engine.begin() as con:
            account_id = self._one(con, "SELECT account_id FROM companies WHERE id = :c", c=company_id)
            plan_id, version = self._version(con, code, values)
            con.execute(
                text(
                    "UPDATE account_subscriptions SET status = 'expired', ended_at = :now WHERE company_id = :c "
                    "AND kind IN ('tier', 'trial') AND status IN ('trialing', 'active', 'past_due', 'unpaid')"
                ),
                {"c": company_id, "now": erp_clock.utcnow()},
            )
            free = code == "FREE" and not trial
            price = None if free or trial else self._price(con, plan_id, version)
            sub = self._one(
                con,
                "INSERT INTO account_subscriptions (account_id, company_id, plan_id, plan_price_id, plan_code, "
                "plan_name_en, plan_name_fr, interval_unit, interval_count, amount, status, source, kind, "
                "plan_version_id, billing_anchor, current_period_start, current_period_end) VALUES (:a, :c, :p, "
                ":price, :code, :code, :code, 'month', 1, 0, :status, :source, :kind, :v, :anchor, :start, :end) "
                "RETURNING id",
                a=account_id,
                c=company_id,
                p=plan_id,
                price=price,
                code=code,
                status="trialing" if trial else "active",
                source="trial" if trial else ("free" if free else "manual"),
                kind="trial" if trial else "tier",
                v=version,
                anchor=None if free or trial else start,
                start=start,
                end=start + timedelta(days=30) if trial else None,
            )
        self.monkeypatch.setenv("ERP_TENANCY", "saas")
        return sub


def give_seats(company_id, seats=-1):
    """The live tier of the company gets `seats` (limit.seats, -1 = unlimited): tests of the users and invitations,
    not of the seats (decision 0040 §4: Free has one seat, so a Free company invites nobody)."""
    set_tier_value(company_id, "limit.seats", seats)


def set_tier_value(company_id, key, value):
    """The live tier of the company gets `key` = `value` in its features snapshot (what an operator's plan version
    or a negotiated plan sets), the other features of its version kept."""
    import json

    from powererp import database

    with database.engine.begin() as con:
        row = con.execute(
            text(
                "SELECT s.id, coalesce(s.plan_version_id, (SELECT v.id FROM plan_versions v WHERE v.plan_id = s.plan_id "
                "AND v.status = 'published' LIMIT 1)) AS version FROM account_subscriptions s WHERE s.company_id = :c "
                "AND s.kind IN ('tier', 'trial') AND s.status IN ('trialing', 'active', 'past_due', 'unpaid') "
                "ORDER BY s.id DESC LIMIT 1"
            ),
            {"c": company_id},
        ).first()
        if row is None:
            return
        values = dict(
            con.execute(
                text(
                    "SELECT feature_key, value FROM plan_features WHERE plan_version_id = :v AND feature_key NOT "
                    "LIKE 'legacy.%'"
                ),
                {"v": row.version},
            ).all()
        )
        values[key] = value
        con.execute(
            text("UPDATE account_subscriptions SET features = CAST(:f AS jsonb) WHERE id = :s"),
            {"f": json.dumps(values), "s": row.id},
        )


@pytest.fixture
def plan_tier(monkeypatch):
    """Put a company on a plan tier (PlanTier above) and switch to SaaS mode; the ERP clock is the `clock` fixture
    (clock.set(...), clock.advance(days=...)): the periods of the meters follow it."""
    return PlanTier(monkeypatch)


def new_po(client, cpo="990001", **over):
    body = {
        "cPO": cpo,
        "cSupplierCode": "TECBUR",
        "dCreationDate": "2026-10-01",
        "dFreight": "0",
        "dGST": "0",
        "dPST": "0",
        "lUnbilled": True,
        "lines": [
            {"cUnique": "1", "cProductcode": "ITEM-1", "cProductDesc": "Item 1", "dQuantity": "2", "dUnitCost": "10.00"}
        ],
    }
    body.update(over)
    return client.post("/api/purchase-orders", json=body)


def new_reception(client, no="990101", po="500301", **over):
    body = {
        "NoReception": no,
        "NoBonCommande": po,
        "DateReception": "2026-10-02",
        "CodeFournisseur": "PAPCEN",
        "Devise": "CAD",
        "lUnbilled": True,
        "Transport": "0",
        "TPS": "0",
        "TVQ": "0",
        "lines": [
            {
                "CodeArticle": "PAP-01",
                "Description": "Papier",
                "QuantiteCommandee": "5",
                "QuantiteRecue": "5",
                "PrixUnitaire": "4.00",
            }
        ],
    }
    body.update(over)
    return client.post("/api/receptions", json=body)


# ---------------------------------------------------------------- two tenants (docs/decisions/0038 §8)
#
# Account A is the demo's (its company A1 = the first company, branches MAIN / X / Y) plus a second company A2;
# account B is another subscriber whose company has the same code (MAIN) and the same demo data. Every name and
# description of B's rows carries MARK_B, of A2's rows MARK_A2: a body sent to a caller of A1 must contain neither.
# One row per table of B and of A2 has a key no other company has (ONLY / ONLY_NO): A's routes answer 404 for it.
# Built once per run and kept in its own schema; the `tenants` fixture puts it back before the test.

MARK_B = "ZQXB"
MARK_A2 = "ZQXA2"
ONLY = "ZQXONLY"
ONLY_NO = 990077
TENANT_PASSWORD = "Tenant-pw-123"
TENANTS_SNAPSHOT = "test_snapshot_tenants"

# the text columns marked: names and descriptions (of every table with a company_id, and of their child tables)
MARKED_COLUMN = re.compile(
    r"name|name_fr|name_en|legal_name|supplier_name|customer_name|desc_fr|desc_en|description|long_desc_fr|"
    r"long_desc_en|notes|comment|comments|product_desc|title_fr|title_en"
)
# the key column given a value of its own in one row of B and of A2 (the row with the highest id: the lowest id of
# A keeps a twin with the same key in B and A2)
ONLY_KEYS = {
    "ap_invoices": "invoice_number",
    "calendar_exceptions": "calendar",
    "calendars": "code",
    "capabilities": "code",
    "cost_centers": "cc1",
    "customers": "code",
    "downtime_reasons": "code",
    "gl_accounts": "code",
    "locations": "code",
    "lot_status": "lot",
    "nonconformances": "no",
    "operations": "code",
    "price_lists": "code",
    "product_categories": "code",
    "product_mfg": "product",
    "production_orders": "no",
    "products": "code",
    "projects": "code",
    "purchase_orders": "po_no",
    "receptions": "reception_no",
    "recipes": "product",
    "resources": "code",
    "sales_invoices": "no",
    "scrap_reasons": "code",
    "setup_families": "code",
    "setup_matrices": "scope_code",
    "stock_counts": "no",
    "stock_movements": "no",
    "stock_params": "product",
    "suppliers": "code",
    "tax_codes": "code",
    "tax_groups": "code",
    "uom_conversions": "from_uom",
    "uoms": "code",
    "warehouses": "code",
    "work_centers": "code",
}


class TenantSide:
    """One company of the two-tenant set: its ids, and per table of ONLY_KEYS one row (as a dict of columns): `key`,
    the row of A with the lowest id (B and A2 have a twin with the same key), or `only`, the row of B / A2 whose key
    no other company has."""

    def __init__(self, account_id, company_id, branch_id):
        self.account_id, self.company_id, self.branch_id = account_id, company_id, branch_id
        self.rows = {}

    def row(self, table):
        return self.rows.get(table)


class Tenants:
    """The two-tenant set (see above). a / a2 / b: TenantSide; branch_x, branch_y: two more branches of A1;
    sub_user: a user of A limited to A1 / branch X (all permissions, not an administrator); admin_b: the
    administrator of B; key_a / key_b: an Agent Key of each account (key_a works in A1, key_b in B)."""

    a: TenantSide
    a2: TenantSide
    b: TenantSide
    branch_x: int
    branch_y: int
    sub_user: str
    sub_user_id: int
    admin_b: str
    admin_b_id: int
    key_a: str
    key_b: str
    key_a_id: int
    key_b_id: int

    def login(self, app, username, password=TENANT_PASSWORD):
        c = app.test_client()
        r = c.post("/api/auth/login", json={"username": username, "password": password})
        assert r.status_code == 200, r.get_json()
        return c

    @staticmethod
    def agent(app, key):
        """A client that sends only an Agent Key (no cookie, no X-Requested-With: a bearer has no CSRF check)."""
        c = app.test_client()
        c.environ_base.pop("HTTP_X_REQUESTED_WITH", None)
        c.environ_base["HTTP_AUTHORIZATION"] = f"Bearer {key}"
        return c


def _company_tables(meta):
    """(table, parent) of every table holding a company's rows: those with a company_id (parent None) and their child
    tables (parent: the table with a company_id their parent_id points to)."""
    out = []
    for t in meta.sorted_tables:
        if "company_id" in t.c and t.name not in ("companies",):
            out.append((t, None))
    owners = {t.name for t, _p in out}
    for t in meta.sorted_tables:
        if "company_id" in t.c or "parent_id" not in t.c:
            continue
        parents = {fk.column.table for fk in t.c.parent_id.foreign_keys}
        if len(parents) == 1 and (parent := parents.pop()).name in owners:
            out.append((t, parent))
    return out


def _rows_of(t, parent, company_id):
    from sqlalchemy import select

    if parent is None:
        return select(t).where(t.c.company_id == company_id)
    return select(t).where(t.c.parent_id.in_(select(parent.c.id).where(parent.c.company_id == company_id)))


_FINGERPRINT_SQL = {}


def company_fingerprint(company_id, account_id=None):
    """{key: md5 of its rows} of a company (tables with a company_id and their child tables, key: the table) and, with
    account_id, of that account's row, companies, users and their companies, roles, Agent Keys, subscriptions and policy
    acceptances (key: "<table> (account)"): compare it before and after a call to show the call changed none
    of that company's rows. One statement (built once per run).

    Every part has a key of its own: a table with a company_id that is also read by account (user_companies,
    agent_keys, account_subscriptions since migration 0052...) gives two rows, and one key for both let dict() keep
    whichever row the UNION ALL returned last, an order PostgreSQL does not keep from one execution to the next: an
    unchanged table then looked changed (test_fingerprint_keys_are_unique)."""
    from sqlalchemy import MetaData

    from powererp import database

    key = account_id is not None
    if key not in _FINGERPRINT_SQL:
        meta = MetaData()
        meta.reflect(database.engine)
        digest = (
            "SELECT '{2}' AS t, md5(coalesce(string_agg(x::text, '|' ORDER BY x::text), '')) AS h FROM {0} x WHERE {1}"
        )
        parts = [
            digest.format(
                t.name,
                (
                    "company_id = :c"
                    if parent is None
                    else f"parent_id IN (SELECT id FROM {parent.name} WHERE company_id = :c)"
                ),
                t.name,
            )
            for t, parent in _company_tables(meta)
        ]
        if key:
            parts += [
                digest.format(n, "account_id = :a", f"{n} (account)")
                for n in (
                    "users",
                    "roles",
                    "agent_keys",
                    "role_history",
                    "companies",
                    "user_companies",
                    "account_subscriptions",
                    "subscription_events",
                    "policy_acceptances",
                )
            ]
            parts.append(digest.format("accounts", "id = :a", "accounts (account)"))
        _FINGERPRINT_SQL[key] = " UNION ALL ".join(parts)
    with database.engine.connect() as con:
        rows = con.execute(text(_FINGERPRINT_SQL[key]), {"c": company_id, "a": account_id}).all()
    out = dict(rows)
    assert len(out) == len(rows), "company_fingerprint: two parts share a key"
    return out


def _mark(con, meta, company_id, mark):
    """Put `mark` in front of every non-empty name / description of the company's rows."""
    from sqlalchemy import String, Text, update

    for t, parent in _company_tables(meta):
        cols = [c for c in t.c if isinstance(c.type, String | Text) and MARKED_COLUMN.fullmatch(c.name)]
        for c in cols:
            if getattr(c.type, "length", None):
                continue  # a bounded column (a code list): left alone
            owner = (
                t.c.company_id == company_id
                if parent is None
                else t.c.parent_id.in_(_rows_of(parent, None, company_id).with_only_columns(parent.c.id))
            )
            con.execute(update(t).where(owner, c != "").values({c.name: mark + " " + c}))


def _only_keys(con, meta, side, mark):
    """Give one row per table of ONLY_KEYS of this company a key of its own; keep it in side.rows."""
    from sqlalchemy import Integer, func, select, update

    for name, col in ONLY_KEYS.items():
        t = meta.tables[name]
        last = con.execute(select(func.max(t.c.id)).where(t.c.company_id == side.company_id)).scalar()
        if last is None:
            continue
        value = ONLY_NO if isinstance(t.c[col].type, Integer) else ONLY
        con.execute(update(t).where(t.c.id == last).values({col: value}))
        side.rows[name] = dict(con.execute(select(t).where(t.c.id == last)).mappings().one())


def _first_rows(con, meta, side):
    from sqlalchemy import select

    for name in ONLY_KEYS:
        t = meta.tables[name]
        row = con.execute(select(t).where(t.c.company_id == side.company_id).order_by(t.c.id).limit(1)).mappings()
        if (found := row.first()) is not None:
            side.rows[name] = dict(found)


LOT_HOLD = {"lots": [{"cProduct": "EXT-5LB", "cLot": "L2026-09"}], "cReason": "Hold"}  # the demo's lot in stock


def _documents(c, headers):
    """A production order, a stock count, a lot on hold and a nonconformance (the demo has none)."""
    for url, body in (
        ("/api/production-orders", {"cProduct": "JUMBO-BL17", "dQty": "10"}),
        ("/api/stock-counts", {"cWarehouse": "ENT-01", "cDescription": "Count"}),
        ("/api/lot-status/hold", LOT_HOLD),
        (
            "/api/nonconformances",
            {
                "cSource": "customer",
                "cRef": "C1",
                "cProduct": "EXT-5LB",
                "cLot": "L2026-09",
                "dQty": "1",
                "cDescription": "Torn",
            },
        ),
    ):
        r = c.post(url, json=body, headers=headers)
        assert r.status_code in (200, 201), (url, r.get_json())


def _build_tenants(app):
    """Account B, company A2, branches X / Y, the sub-user, the administrator of B and one Agent Key per account, on
    top of the demo data (see above)."""
    from sqlalchemy import MetaData
    from werkzeug.security import generate_password_hash

    from powererp import database
    from powererp.container import container_of
    from powererp.core import permissions as P
    from powererp.core import tenant
    from powererp.models import Account, Branch, Company, Role, RolePermission, User, UserBranch, UserCompany
    from powererp.models.core import ADMIN_ROLE

    ts = Tenants()
    with database.unit_of_work():
        main = tenant.current()
    with database.session_scope() as s:
        ts.a = TenantSide(main.account_id, main.company_id, main.branch_id)
        x = Branch(company_id=main.company_id, code="X", name="Branch X")
        y = Branch(company_id=main.company_id, code="Y", name="Branch Y")
        a2 = Company(account_id=main.account_id, code="A2", name=f"{MARK_A2} Second company")
        b_account = Account(name=f"{MARK_B} Account")
        s.add_all([x, y, a2, b_account])
        s.flush()
        ts.branch_x, ts.branch_y = x.id, y.id
        b = Company(account_id=b_account.id, code="MAIN", name=f"{MARK_B} Company")  # the same code as A1
        a2_main = Branch(company_id=a2.id, code="MAIN", name=f"{MARK_A2} Head office", is_main=True)
        s.add_all([b, a2_main])
        s.flush()
        b_main = Branch(company_id=b.id, code="MAIN", name=f"{MARK_B} Head office", is_main=True)
        s.add(b_main)
        s.flush()
        ts.a2 = TenantSide(main.account_id, a2.id, a2_main.id)
        ts.b = TenantSide(b_account.id, b.id, b_main.id)
        # account B: its own ADMIN role and administrator
        b_admin_role = Role(account_id=b_account.id, code=ADMIN_ROLE, desc_fr="Admin", desc_en="Admin", is_admin=True)
        b_only_role = Role(account_id=b_account.id, code=ONLY, desc_fr=MARK_B, desc_en=MARK_B)
        # account A: a role with every permission (not the administrator's) for the sub-user
        sub_role = Role(account_id=main.account_id, code="SUBX", desc_fr="Sub", desc_en="Sub")
        s.add_all([b_admin_role, b_only_role, sub_role])
        s.flush()
        s.add_all(RolePermission(role_id=sub_role.id, permission=p) for p in P.all_permissions())
        hashed = generate_password_hash(TENANT_PASSWORD)
        admin_b = User(
            account_id=b_account.id,
            username="bossb",
            name=f"{MARK_B} Boss",
            role_id=b_admin_role.id,
            all_companies=True,
            password_hash=hashed,
        )
        sub = User(
            account_id=main.account_id,
            username="subx",
            name="Sub-user of branch X",
            role_id=sub_role.id,
            all_companies=False,
            password_hash=hashed,
        )
        s.add_all([admin_b, sub])
        s.flush()
        ts.admin_b, ts.admin_b_id, ts.sub_user, ts.sub_user_id = "bossb", admin_b.id, "subx", sub.id
        s.add(UserCompany(account_id=main.account_id, user_id=sub.id, company_id=main.company_id, all_branches=False))
        s.flush()
        s.add(UserBranch(user_id=sub.id, company_id=main.company_id, branch_id=x.id))
    # the same demo data in A2 and B (through the ERP, as on a new company), then their marks and own keys
    lifecycle = container_of(app).get("lifecycle")
    for side in (ts.a2, ts.b):
        with database.unit_of_work(), tenant.use(side.company_id):
            lifecycle.seed()
    # the documents the demo does not have, made through the API in each company: A1, A2 (header) and B
    admin_a = ts.login(app, "admin", ADMIN_PASSWORD)
    b_client = ts.login(app, ts.admin_b)
    for c, headers in ((admin_a, {}), (admin_a, {"X-Company": str(ts.a2.company_id)}), (b_client, {})):
        _documents(c, headers)
    meta = MetaData()
    meta.reflect(database.engine)
    with database.engine.begin() as con:
        _first_rows(con, meta, ts.a)
        for side, mark in ((ts.a2, MARK_A2), (ts.b, MARK_B)):
            _mark(con, meta, side.company_id, mark)
            _only_keys(con, meta, side, mark)
    # one Agent Key per account, made through the API by each administrator
    r = admin_a.post("/api/admin/agent-keys", json={"name": "tenant-a"})
    assert r.status_code == 201, r.get_json()
    ts.key_a, ts.key_a_id = r.get_json()["key"], r.get_json()["id"]
    r = b_client.post("/api/admin/agent-keys", json={"name": "tenant-b"})
    assert r.status_code == 201, r.get_json()
    ts.key_b, ts.key_b_id = r.get_json()["key"], r.get_json()["id"]
    return ts


@pytest.fixture(scope="session")
def _tenants_snapshot(app, demo_snapshot):
    demo_snapshot.restore()
    ts = _build_tenants(app)
    snap = DemoSnapshot(TEST_DATABASE_URL, TENANTS_SNAPSHOT)
    snap.take()
    yield ts, snap
    snap.engine.dispose()


@pytest.fixture
def tenants(_tenants_snapshot):
    """The two-tenant set (Tenants, see above), put back before the test like the demo data."""
    ts, snap = _tenants_snapshot
    snap.restore()
    return ts


@pytest.fixture
def admin_b(app, tenants):
    """A client logged in as the administrator of account B."""
    return tenants.login(app, tenants.admin_b)


@pytest.fixture
def sub_user(app, tenants):
    """A client logged in as the sub-user of account A limited to company A1 / branch X (every permission)."""
    return tenants.login(app, tenants.sub_user)


@pytest.fixture
def agent_a(app, tenants):
    """A client with the Agent Key of account A (company A1)."""
    return tenants.agent(app, tenants.key_a)


@pytest.fixture
def agent_b(app, tenants):
    """A client with the Agent Key of account B."""
    return tenants.agent(app, tenants.key_b)


# ---------------------------------------------------------------- statement auditor (docs/decisions/0038 §2, layer 2)
#
# On in every test: a SELECT / UPDATE / DELETE of the application on a table with a company_id, without that table's
# company_id in its WHERE / JOIN (company_id = ..., company_id IN (...)), fails the test. Only SQLAlchemy statements
# are read (a text() statement is not); INSERTs are not checked (the Store and the repositories set the company).
#   UNSCOPED_TABLES: tables read across the companies of an account or before the tenant is known (§2).
#   UNSCOPED_CALLERS: code that reads several companies on purpose ("powererp/<file>.py:<function>": why), and the
#     unscoped statements known today with the task that fixes them; remove a line when its code is scoped.
#   @pytest.mark.unscoped_sql: a test that runs a platform job on purpose.

UNSCOPED_TABLES = frozenset(
    {
        "branches",
        "user_companies",
        "user_branches",
        "agent_keys",
        "audit_log",
        "mail_log",
        "account_exports",
        # SaaS v2 (docs/decisions/0040, migration 0052): account / platform billing tables with a nullable company_id,
        # read per account (the legacy subscriptions of 0038, My plan, the operator) or before the company is known
        # (the webhook inbox); not under RLS
        "account_subscriptions",
        "subscription_events",
        "billing_events",
    }
)
UNSCOPED_CALLERS: dict[str, str] = {
    "powererp/core/outbox.py:_next_due": "the outbox dispatcher: a platform job over every company (decision 0042)",
    "powererp/core/outbox.py:purge": "the purge of the published events: a platform job (decision 0042)",
    "powererp/core/idempotency.py:purge": "the 48-hour purge of the idempotency keys: a platform job (decision 0042)",
    "powererp/modules/usage/repository.py:stale_events": "the stale-reservation job: every company (decision 0040 §6)",
}


def _base_table(from_obj):
    """The table under an alias / annotation (None for a subquery or a join)."""
    from sqlalchemy import Table

    seen = 0
    while not isinstance(from_obj, Table) and hasattr(from_obj, "element") and seen < 10:
        from_obj = from_obj.element
        seen += 1
    return from_obj if isinstance(from_obj, Table) else None


def unscoped_tables(stmt):
    """The tables with a company_id that `stmt` (a SELECT / UPDATE / DELETE) reads or changes without comparing their
    company_id anywhere in it."""
    from sqlalchemy import Column, Table
    from sqlalchemy.sql import visitors
    from sqlalchemy.sql.dml import Delete, Update
    from sqlalchemy.sql.elements import BinaryExpression, False_
    from sqlalchemy.sql.selectable import CompoundSelect, Select

    if not isinstance(stmt, Select | CompoundSelect | Update | Delete):
        return set()
    where = getattr(stmt, "whereclause", None)
    if isinstance(where, False_) or isinstance(getattr(where, "element", None), False_):
        return set()  # WHERE false (and_() with false() drops the other conditions): it reads nothing
    touched, scoped = set(), set()
    for el in visitors.iterate(stmt):
        if isinstance(el, Table) and "company_id" in el.c:
            touched.add(el.name)
        elif isinstance(el, BinaryExpression):
            for side in (el.left, el.right):
                for col in visitors.iterate(side):
                    if isinstance(col, Column) and col.name == "company_id":
                        base = _base_table(col.table)
                        if base is not None:
                            scoped.add(base.name)
    return touched - scoped - UNSCOPED_TABLES


def _app_caller():
    """ "powererp/<file>.py:<function>" of the application code that sent the statement (None: not the application,
    e.g. a test or a fixture reading the database itself)."""
    root = str(ROOT / "powererp")
    frame = sys._getframe(2)
    while frame is not None:
        name = frame.f_code.co_filename
        if name.startswith(root):
            rel = Path(name).relative_to(ROOT).as_posix()
            if (rel, frame.f_code.co_name) not in _HELPERS:
                return f"{rel}:{frame.f_code.co_name}"
        elif name.startswith(str(ROOT / "tests")):
            return None  # a test calling a helper of the application with its own conditions
        frame = frame.f_back
    return None


# helpers that run the conditions their caller gives: the statement is the caller's
_HELPERS = {
    ("powererp/database.py", "current"),
    ("powererp/store.py", "update_if"),
    ("powererp/store.py", "lock_row"),
}


class StatementAuditor:
    def __init__(self):
        self.active = False
        self.found = []

    def before_execute(self, conn, clauseelement, multiparams, params, execution_options):
        if not self.active:
            return
        tables = unscoped_tables(clauseelement)
        if not tables:
            return
        caller = _app_caller()
        if caller is None or caller in UNSCOPED_CALLERS:
            return
        self.found.append((caller, sorted(tables), str(clauseelement).split("\n")[0][:200]))


AUDITOR = StatementAuditor()


@pytest.fixture(scope="session", autouse=True)
def _statement_auditor():
    from sqlalchemy import event
    from sqlalchemy.engine import Engine

    event.listen(Engine, "before_execute", AUDITOR.before_execute)
    yield AUDITOR
    event.remove(Engine, "before_execute", AUDITOR.before_execute)


def pytest_configure(config):
    config.addinivalue_line("markers", "unscoped_sql(reason): the test runs unscoped statements on purpose")


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_call(item):
    AUDITOR.found = []
    AUDITOR.active = item.get_closest_marker("unscoped_sql") is None
    outcome = yield
    AUDITOR.active = False
    found, AUDITOR.found = AUDITOR.found, []
    if found and outcome.excinfo is None:
        lines = "\n".join(
            f"  {caller}: {', '.join(tables)}: {sql}"
            for caller, tables, sql in dict.fromkeys((c, tuple(t), s) for c, t, s in found)
        )
        outcome.force_exception(
            AssertionError(
                "statements without the company filter (docs/decisions/0038 §2; tests/conftest.py UNSCOPED_*):\n"
                + lines
            )
        )
