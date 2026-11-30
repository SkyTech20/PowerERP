"""PostgreSQL connection (SQLAlchemy 2.0) and schema migrations (Alembic).

init() opens the engine and brings the schema up to date (alembic upgrade heads), so a new
database needs nothing else. session_scope() is one transaction: committed at the end of the
block, rolled back on error.

The engine and the session factory are module-level (one database per process): database.current() is called
by every repository without a container, and the scripts (tools/) use them too. What depends on the database
(e.g. the company id cache of powererp.store) is kept per engine.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from pathlib import Path
from typing import TYPE_CHECKING

from flask import Flask, Response, g, has_request_context, request
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

if TYPE_CHECKING:
    from alembic.config import Config

from . import config
from .core.errors import CONFLICT_STATES, error_response, is_conflict  # noqa: F401  (CONFLICT_STATES re-exported)

logger = logging.getLogger(__name__)

# advisory lock id of the start-up (migrations, secret key, first administrator, seed): several processes
# starting on one database (gunicorn workers, two containers) do it one after the other
STARTUP_LOCK_KEY = 784210
STARTUP_LOCK_POLL = 0.5  # seconds between two tries while another process holds the start-up lock

ROOT = Path(__file__).resolve().parent.parent
MIGRATIONS = ROOT / "migrations"


class Base(DeclarativeBase):
    pass


engine: Engine | None = None
SessionLocal = sessionmaker(expire_on_commit=False)


def init(url: str | None = None, migrate: bool = True) -> str:
    """Open the database (DATABASE_URL by default) and apply the pending migrations. Returns the URL."""
    global engine
    url = str(config.database_url(url))
    if engine is not None:
        engine.dispose()
    engine = create_engine(url, pool_pre_ping=True, future=True)
    SessionLocal.configure(bind=engine)
    if migrate:
        with startup_lock():
            upgrade()
    return url


@contextmanager
def startup_lock() -> Iterator[None]:
    """pg_advisory_lock held on its own connection for the block: the start-up steps of two processes on the same
    database never run at the same time (the second one waits, then finds the work done)."""
    assert engine is not None, "database.init() first"
    with engine.connect() as con:
        waiting = False
        while not con.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": STARTUP_LOCK_KEY}).scalar():
            con.commit()
            if not waiting:
                logger.warning("PowerERP: waiting for the start-up lock (another process is starting)")
                waiting = True
            time.sleep(STARTUP_LOCK_POLL)
        con.commit()
        try:
            yield
        finally:
            try:
                con.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": STARTUP_LOCK_KEY})
                con.commit()
            except Exception:
                # never give back to the pool a connection that may still hold the lock: closing it releases it
                logger.exception("PowerERP: release of the start-up lock failed; connection discarded")
                con.invalidate()


def alembic_config() -> Config:
    from alembic.config import Config

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(MIGRATIONS))
    return cfg


def upgrade(revision: str = "heads") -> None:
    """alembic upgrade on the open engine. "heads": every branch, so migrations written in parallel from the same
    parent all run. A merge migration (alembic merge heads) is required before a release: there must be one head
    again (tests/test_persistence.py checks the database is at ScriptDirectory.get_current_head())."""
    from alembic import command

    cfg = alembic_config()
    assert engine is not None, "database.init() first"
    with engine.begin() as con:
        cfg.attributes["connection"] = con
        command.upgrade(cfg, revision)


@contextmanager
def session_scope() -> Iterator[Session]:
    """One transaction."""
    s = SessionLocal()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


# ---------------------------------------------------------------- unit of work
# The ERP tables use one session per HTTP request (committed when the response is a success, rolled back
# otherwise), so a request that fails half-way leaves nothing behind. Outside a request (start-up, seed,
# scripts), `with unit_of_work():` gives the same.

_standalone: ContextVar[Session | None] = ContextVar("powererp_session", default=None)


def current() -> Session:
    """The session of the current request, or of the enclosing unit_of_work()."""
    s = _standalone.get()
    if s is not None:
        return s
    if has_request_context():
        if "_db_session" not in g:
            g._db_session = SessionLocal()
        return g._db_session
    raise RuntimeError("no database session: use database.unit_of_work() outside a request")


@contextmanager
def unit_of_work() -> Iterator[Session]:
    s = SessionLocal()
    token = _standalone.set(s)
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        _standalone.reset(token)
        s.close()


def init_app(app: Flask) -> None:
    """Commit the request's session on success (status < 400), roll it back otherwise.

    A commit that fails gives an error instead of the response (409 "conflict" when another transaction got there
    first, else 500 "server_error"; JSON, or the XML ttError on /cgi-bin/: core.errors.error_response); the other
    after_request hooks (the audit trail) still run and see it."""

    @app.after_request
    def _commit(response: Response) -> Response:
        s = g.pop("_db_session", None)
        if s is None:
            return response
        try:
            if response.status_code < 400:
                s.commit()
            else:
                s.rollback()
        except Exception as exc:
            with suppress(Exception):  # the connection may be gone
                s.rollback()
            if is_conflict(exc):
                logger.warning("commit of %s %s refused: %s", request.method, request.path, exc)
                response = error_response("conflict", 409)
            else:
                logger.exception("commit of %s %s failed", request.method, request.path)
                response = error_response("server_error", 500)
        finally:
            s.close()
        return response

    @app.teardown_request
    def _close(exc: BaseException | None) -> None:
        s = g.pop("_db_session", None)
        if s is not None:
            s.rollback()
            s.close()
