"""PostgreSQL connection (SQLAlchemy 2.0) and schema migrations (Alembic).

init() opens the engine and brings the schema up to date (alembic upgrade heads), so a new
database needs nothing else. session_scope() is one transaction: committed at the end of the
block, rolled back on error.

The engine and the session factory are module-level (one database per process): database.current() is called
by every repository without a container, and the scripts (tools/) use them too. What depends on the database
(e.g. the single-tenant default of powererp.core.tenant) is kept per engine.

Two roles (docs/decisions/0038 §2, row-level security): `engine` is DATABASE_URL, the application's connection (in
SaaS the role powererp_app: no owner rights, under row-level security); `owner_engine` is ERP_OWNER_DATABASE_URL, the
owner of the tables, for the migrations (upgrade(), start-up lock), the start-up loads (as_owner()), the backups, the
purge and the privacy work (owner_session()). Without ERP_OWNER_DATABASE_URL both are the same engine (a
single-client deployment that connects as the owner, as before).

Every transaction of a session starts with set_config('app.company_id' / 'app.account_id', <the tenant>, true): the
row-level security policies read it. Transaction-local (safe with the pool and a transaction pooler), set again at
each begin (a second transaction of the same request, e.g. an audit event written with own_transaction=True, gets
it too) and at once when the tenant changes inside an open transaction (apply_context(): tenant.use(), the request's
resolution). No tenant known: nothing is set and the policies show no row (fail closed).
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from pathlib import Path
from typing import TYPE_CHECKING

from flask import Flask, Response, g, has_request_context, request
from sqlalchemy import Connection, Engine, create_engine, event, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, Session, SessionTransaction, sessionmaker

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
owner_engine: Engine | None = None  # the owner of the tables; `engine` itself without ERP_OWNER_DATABASE_URL
SessionLocal = sessionmaker(expire_on_commit=False)


def init(url: str | None = None, migrate: bool = True, owner_url: str | None = None) -> str:
    """Open the database (DATABASE_URL by default; the owner's connection: owner_url, else ERP_OWNER_DATABASE_URL)
    and apply the pending migrations as the owner. Returns the URL.

    ValueError when the owner's URL names another server or database than the application's."""
    global engine, owner_engine
    url = str(config.database_url(url))
    owner = config.database_url(owner_url) if owner_url else config.owner_database_url()
    if owner and not _same_database(url, owner):
        raise ValueError("ERP_OWNER_DATABASE_URL must name the same server and database as DATABASE_URL")
    dispose()
    engine = create_engine(url, pool_pre_ping=True, future=True)
    owner_engine = create_engine(owner, pool_pre_ping=True, future=True) if owner and owner != url else engine
    SessionLocal.configure(bind=engine)
    if migrate:
        with startup_lock():
            upgrade()
    _warn_without_rls()
    return url


def dispose() -> None:
    """Close every connection of both engines and forget them (gunicorn's master before the fork, a new init())."""
    global engine, owner_engine
    for e in {id(x): x for x in (engine, owner_engine) if x is not None}.values():
        e.dispose()
    engine = owner_engine = None


def separate_owner() -> bool:
    """True when the owner's work has its own connection (ERP_OWNER_DATABASE_URL set)."""
    return owner_engine is not None and owner_engine is not engine


def _same_database(a: str, b: str) -> bool:
    ua, ub = make_url(a), make_url(b)
    return (ua.host, ua.port or 5432, ua.database) == (ub.host, ub.port or 5432, ub.database)


def _warn_without_rls() -> None:
    """SaaS: a start-up warning when the application's connection bypasses row-level security (the owner of the
    tables, a superuser or BYPASSRLS): the policies then protect nothing (docs/decisions/0038 §2)."""
    try:
        if not config.is_saas() or engine is None:
            return
        with engine.connect() as con:
            bypass = con.execute(
                text(
                    "SELECT r.rolsuper OR r.rolbypassrls OR EXISTS (SELECT 1 FROM pg_tables WHERE schemaname = "
                    "'public' AND tablename = 'products' AND tableowner = current_user) "
                    "FROM pg_roles r WHERE r.rolname = current_user"
                )
            ).scalar()
    except Exception:  # a configuration error shows elsewhere; this is only a warning
        logger.debug("PowerERP: row-level security check skipped", exc_info=True)
        return
    if bypass:
        logger.warning(
            "PowerERP: ERP_TENANCY=saas but DATABASE_URL connects as a role that bypasses row-level security "
            "(owner, superuser or BYPASSRLS): connect as powererp_app and set ERP_OWNER_DATABASE_URL "
            "(docs/decisions/0038, docker/README.md)"
        )


@contextmanager
def startup_lock() -> Iterator[None]:
    """pg_advisory_lock held on its own connection (the owner's) for the block: the start-up steps of two processes
    on the same database never run at the same time (the second one waits, then finds the work done)."""
    assert owner_engine is not None, "database.init() first"
    with owner_engine.connect() as con:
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
    """alembic upgrade on the owner's engine. "heads": every branch, so migrations written in parallel from the same
    parent all run. A merge migration (alembic merge heads) is required before a release: there must be one head
    again (tests/test_persistence.py checks the database is at ScriptDirectory.get_current_head())."""
    from alembic import command

    cfg = alembic_config()
    assert owner_engine is not None, "database.init() first"
    with owner_engine.begin() as con:
        cfg.attributes["connection"] = con
        command.upgrade(cfg, revision)


# ---------------------------------------------------------------- the tenant of each transaction (row-level security)


# registered by powererp.core.tenant: the (company id, account id) of the tenant known right now, or None. It never
# queries the database (it runs inside the begin of a transaction).
def _no_context() -> tuple[int, int] | None:
    return None


_context_of: Callable[[], tuple[int, int] | None] = _no_context
_SET_CONTEXT = text("SELECT set_config('app.company_id', :c, true), set_config('app.account_id', :a, true)")


def set_context_provider(provider: Callable[[], tuple[int, int] | None]) -> None:
    global _context_of
    _context_of = provider


def set_context(connection: Connection, ids: tuple[int, int] | None) -> None:
    """set_config of the company and account for the rest of this transaction ("" when None: no row under RLS)."""
    company, account = ids if ids is not None else ("", "")
    connection.execute(_SET_CONTEXT, {"c": str(company), "a": str(account)})


@event.listens_for(SessionLocal, "after_begin")
def _context_on_begin(_session: Session, _transaction: SessionTransaction, connection: Connection) -> None:
    ids = _context_of()
    if ids is not None:
        set_context(connection, ids)


def apply_context(ids: tuple[int, int] | None) -> None:
    """The tenant changed: the transaction already open by the session of the work being done (the request's or a
    unit_of_work's) gets it at once; a transaction begun later gets it from its begin."""
    s = _standalone.get()
    if s is None and has_request_context():
        s = g.get("_db_session")
    if s is not None and s.in_transaction():
        set_context(s.connection(), ids)


# ---------------------------------------------------------------- sessions

_as_owner: ContextVar[bool] = ContextVar("powererp_as_owner", default=False)


def _new_session() -> Session:
    return SessionLocal(bind=owner_engine) if _as_owner.get() and separate_owner() else SessionLocal()


@contextmanager
def as_owner() -> Iterator[None]:
    """Every session opened in the block connects as the owner of the tables (the start-up loads: secret key,
    first administrator, seed)."""
    token = _as_owner.set(True)
    try:
        yield
    finally:
        _as_owner.reset(token)


@contextmanager
def owner_session() -> Iterator[Session]:
    """The work of the block as the owner of the tables, which row-level security does not limit: the privacy work
    (anonymization updates audit_log, which the application role may not) and the purge. Its queries must filter by
    the account themselves. database.current() is this session inside the block.

    With a separate owner (ERP_OWNER_DATABASE_URL): its own transaction, committed at the end of the block (rolled
    back on error), independent of the request's. Without one: the session of the work being done (the request's
    or a unit_of_work's), as before."""
    if not separate_owner():
        try:
            mine: Session | None = current()
        except RuntimeError:  # outside a request and a unit_of_work
            mine = None
        if mine is not None:
            yield mine
            return
        with unit_of_work() as fresh:
            yield fresh
        return
    held = _standalone.get()
    if held is not None and held.get_bind() is owner_engine:
        yield held
        return
    s = SessionLocal(bind=owner_engine)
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


@contextmanager
def session_scope() -> Iterator[Session]:
    """One transaction."""
    s = _new_session()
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
            g._db_session = _new_session()
        return g._db_session
    raise RuntimeError("no database session: use database.unit_of_work() outside a request")


@contextmanager
def unit_of_work() -> Iterator[Session]:
    s = _new_session()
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
