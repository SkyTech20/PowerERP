"""
PowerERP test setup.

The app is imported once per test session, on an empty PostgreSQL test database (its
tables are dropped and re-created by the migrations at the start of the session) and the
fictitious demo dataset (data/demo/). Every test starts from the original demo data, so
tests do not depend on each other: the demo is loaded once (POST /api/reset) and copied to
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
                                             the run to look at its data, emptied again at the start of the next run
So two runs at the same time (two agents, two worktrees) never share a database. A run that is killed leaves its
databases behind: the next run drops every r<run id> database that has been there for more than an hour with no
connection. To drop the kept ones by hand: psql -h 127.0.0.1 -p 5433 -U powererp -d postgres -c
'DROP DATABASE "powererp_test_dev_gw0"' (the list: SELECT datname FROM pg_database).
"""

import os
import re
import sys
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


def _maintenance_engine():
    """The `postgres` database of the same server: CREATE / DROP DATABASE run outside a transaction there."""
    from powererp.config import database_url

    url = make_url(str(database_url(BASE_DATABASE_URL))).set(database="postgres")
    return create_engine(url, isolation_level="AUTOCOMMIT")


def _drop_stale(con):
    """Drop the per-run databases left by killed runs: named <base>_r<8 hex>[_gwN], marked with RUN_MARK, older than
    STALE_AFTER (by the server's clock) and with no connection. Hand-made databases are never touched."""
    per_run = re.compile(rf"{re.escape(BASE_NAME)}_r[0-9a-f]{{8}}(_gw\d+)?")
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
            con.execute(text(f'DROP DATABASE IF EXISTS "{name}"'))
        except Exception:  # another run dropped it first, or connected to it meanwhile: leave it
            pass


def _create_database():
    engine = _maintenance_engine()
    try:
        with engine.connect() as con:
            if not FIXED_SUFFIX:
                _drop_stale(con)
            exists = con.execute(text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": TEST_DATABASE_NAME})
            if exists.first() is None:
                con.execute(text(f'CREATE DATABASE "{TEST_DATABASE_NAME}" TEMPLATE template0'))
                if not FIXED_SUFFIX:
                    now = con.execute(text("SELECT extract(epoch FROM now())::bigint")).scalar_one()
                    con.execute(text(f"COMMENT ON DATABASE \"{TEST_DATABASE_NAME}\" IS '{RUN_MARK} {now}'"))
    finally:
        engine.dispose()


def _drop_database():
    from powererp import database

    if database.engine is not None:
        database.engine.dispose()
    engine = _maintenance_engine()
    try:
        with engine.connect() as con:  # WITH (FORCE): a connection a test left open does not stop it (PostgreSQL 13+)
            con.execute(text(f'DROP DATABASE IF EXISTS "{TEST_DATABASE_NAME}" WITH (FORCE)'))
    finally:
        engine.dispose()


def _empty_database(url):
    from powererp.config import database_url

    engine = create_engine(database_url(url))
    with engine.begin() as con:
        con.execute(text("DROP SCHEMA IF EXISTS test_snapshot CASCADE"))
        con.execute(text("DROP SCHEMA public CASCADE"))
        con.execute(text("CREATE SCHEMA public"))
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
    }
)
os.environ.pop("ERP_COOKIE_SECURE", None)
os.environ["ERP_SCENARIO"] = "manufacturing"  # the tests start with the manufacturing demo (maple is the default)


@pytest.fixture(scope="session")
def database_for_tests():
    """This process's database (see the module docstring): created if missing, emptied; a per-run one is dropped
    at the end. A session fixture, not import-time code: with -n the controller process imports this file too,
    and it must not touch any database."""
    _create_database()
    _empty_database(TEST_DATABASE_URL)
    yield TEST_DATABASE_URL
    if not FIXED_SUFFIX:
        _drop_database()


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
    """A copy of every table of the demo data (schema test_snapshot), put back before each test."""

    def __init__(self, url):
        from sqlalchemy import MetaData

        from powererp.config import database_url

        self.engine = create_engine(database_url(url))
        meta = MetaData()
        meta.reflect(self.engine, schema="public")
        # parents before children (foreign keys); alembic_version is not data
        self.tables = [t.name for t in meta.sorted_tables if t.name != "alembic_version"]
        self.serials = [t.name for t in meta.sorted_tables if "id" in t.c and t.c.id.autoincrement is not False]
        # DELETE, not TRUNCATE: the tables are small and TRUNCATE rewrites the files of every table (10x slower)
        empty = "; ".join(f"DELETE FROM public.{n}" for n in reversed(self.tables))
        copies = "; ".join(f"INSERT INTO public.{n} SELECT * FROM {SNAPSHOT}.{n}" for n in self.tables)
        sequences = ", ".join(
            f"setval(pg_get_serial_sequence('public.{n}', 'id'), "
            f"COALESCE((SELECT max(id) FROM public.{n}), 0) + 1, false)"
            for n in self.serials
        )
        self.restore_sql = f"{empty}; {copies}; SELECT {sequences}"

    def take(self):
        with self.engine.begin() as con:
            con.execute(text(f"DROP SCHEMA IF EXISTS {SNAPSHOT} CASCADE"))
            con.execute(text(f"CREATE SCHEMA {SNAPSHOT}"))
            for n in self.tables:
                con.execute(text(f"CREATE TABLE {SNAPSHOT}.{n} AS TABLE public.{n}"))

    def restore(self):
        with self.engine.begin() as con:
            con.exec_driver_sql(self.restore_sql)


@pytest.fixture(scope="session")
def demo_snapshot(app):
    c = app.test_client()  # /api/reset is for a logged-in administrator (the API key is refused there)
    assert c.post("/api/auth/login", json={"username": "admin", "password": ADMIN_PASSWORD}).status_code == 200
    assert c.post("/api/reset").status_code == 200
    snap = DemoSnapshot(TEST_DATABASE_URL)
    snap.take()
    yield snap
    snap.engine.dispose()


@pytest.fixture(autouse=True)
def _fresh_data(demo_snapshot):
    demo_snapshot.restore()
    yield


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
