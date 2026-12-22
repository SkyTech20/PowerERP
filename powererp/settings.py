"""Settings (key / value) and the JSON datasets of older databases, in PostgreSQL.

  settings         key / value: session secret, dataset the demo data was seeded from, backup settings and status
  legacy_datasets  JSON documents of older databases (before the relational tables): moved into the tables once
                   at start-up (powererp.factory), then removed.
init() opens the database (DATABASE_URL) and applies the pending migrations.

Inside a request or a database.unit_of_work(), every function here works in that transaction (database.current()):
a setting written by a request is saved with the rest of the request, or not at all. Outside them (start-up,
scheduler threads), each call is its own transaction. own_transaction=True forces a separate one (e.g. the status
of a backup, kept even when the request that ran it fails).
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session
from sqlalchemy.orm.util import identity_key

from powererp import config, database
from powererp.core import clock
from powererp.models import LegacyDataset, Setting


def now() -> datetime:
    return clock.utcnow().replace(microsecond=0)


def init(url: str | None = None) -> str:
    """Open the database and apply the pending migrations. Returns the URL without its password."""
    return config.masked(database.init(url))


@contextmanager
def session(own_transaction: bool = False) -> Iterator[Session]:
    """The session of the current request / unit_of_work (not committed here), else a transaction of its own."""
    current = None
    if not own_transaction:
        try:
            current = database.current()
        except RuntimeError:  # outside a request and a unit_of_work
            current = None
    if current is not None:
        yield current
        return
    with database.session_scope() as s:
        yield s


# ---------------------------------------------------------------- settings


def _forget(s: Session, key: str) -> None:
    """A Setting already loaded in this session is read again (it was changed by a Core statement)."""
    obj = s.identity_map.get(identity_key(Setting, key))
    if obj is not None:
        s.expire(obj)


def get_setting(key: str, default: Any = None, own_transaction: bool = False) -> Any:
    """The value of a setting. own_transaction=True reads the committed value in a short transaction of its own
    (fresh, not the copy cached by the request's session, and no connection left open by the read)."""
    with session(own_transaction) as s:
        row = s.get(Setting, key)
        return row.value if row else default


def set_setting(key: str, value: Any, own_transaction: bool = False) -> None:
    with session(own_transaction) as s:
        s.execute(
            insert(Setting)
            .values(key=key, value=value)
            .on_conflict_do_update(index_elements=[Setting.key], set_={"value": value})
        )
        _forget(s, key)


def setdefault_setting(key: str, value: Any) -> Any:
    """Write `value` only when the key has none yet (INSERT ... ON CONFLICT DO NOTHING) and return the value kept:
    two processes starting at the same time end up with the same one."""
    with session() as s:
        s.execute(insert(Setting).values(key=key, value=value).on_conflict_do_nothing(index_elements=[Setting.key]))
        _forget(s, key)
        row = s.get(Setting, key)
        return row.value if row else value


# ---------------------------------------------------------------- legacy datasets (transition)


def load_datasets() -> dict[str, Any]:
    """{name: data} of every stored table, or {} when the ERP was never saved."""
    with session() as s:
        return {r.name: r.data for r in s.scalars(select(LegacyDataset))}


def save_datasets(datasets: dict[str, Any]) -> None:
    if not datasets:
        return
    stamp = now()
    rows = [{"name": name, "data": data, "updated_at": stamp} for name, data in datasets.items()]
    stmt = insert(LegacyDataset).values(rows)
    stmt = stmt.on_conflict_do_update(
        index_elements=[LegacyDataset.name], set_={"data": stmt.excluded.data, "updated_at": stmt.excluded.updated_at}
    )
    with session() as s:
        s.execute(stmt)


def drop_datasets(names: Iterable[str]) -> None:
    """Remove the JSON documents of tables that moved to relational tables."""
    names = list(names)
    if names:
        with session() as s:
            s.execute(delete(LegacyDataset).where(LegacyDataset.name.in_(names)))


def clear_datasets() -> None:
    with session() as s:
        s.execute(delete(LegacyDataset))
