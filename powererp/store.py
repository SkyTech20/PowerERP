"""Access to the master data tables in the API's format.

A Store reads and writes one table of powererp.models.master as the dicts the API has always returned
(cCode, dPrice1 "1649.00", lActive True, "lines": [...]), so the routes keep their contract while the data
lives in relational tables. Every call uses the session of the current request (powererp.database.current()).

Check status, then write ("lock, then re-check status", CONTRIBUTING.md): a flow that reads a document, checks its
status and then changes it (post, receive, close a count...) reads it with Store.get_for_update() (or lock_row()
for the tables of a repository.py): the row stays locked until the end of the request, so a second request waits
and then sees the new status. update_if() is the other way: one UPDATE ... WHERE status = :expected, 409
"conflict" when another request changed the row first.
"""

from __future__ import annotations

import weakref
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import ColumnElement, Engine, Table, delete, func, insert, or_, select, update
from sqlalchemy.engine import RowMapping

from . import database
from .core.errors import AppError
from .models.master import SPECS, column_name

# where=: the columns ({field: Column}) -> the conditions, e.g. lambda c: [c["cStatus"] == "open"]
Where = Callable[..., Iterable[Any]]

# company code -> id, per engine (database.init() opens a new one): two databases opened one after the other in a
# process (tests, scripts) never share it
_company_cache: weakref.WeakKeyDictionary[Engine, dict[str, int]] = weakref.WeakKeyDictionary()


def company_id(code: str = "MAIN") -> int:
    """Id of the company the ERP works on (one company for now: MAIN). Once known, it needs no session (scheduler
    threads, scripts); the first call reads it in the current request / unit_of_work."""
    engine = database.engine
    assert engine is not None, "database.init() first"
    cache = _company_cache.setdefault(engine, {})
    if code not in cache:
        from .models import Company

        cid = database.current().scalar(select(Company.id).where(Company.code == code))
        if cid is None:
            raise RuntimeError(f"company {code} missing (migration 0001 creates MAIN)")
        cache[code] = cid
    return cache[code]


def _to_db(kind: str | tuple, value: Any, field: str | None = None) -> Any:
    """The column value of a field; a value that is not of its kind is AppError("invalid_value", field)."""
    try:
        if kind == "d":
            if value is None or str(value).strip() == "":
                return None
            d = Decimal(str(value).strip())
            if not d.is_finite():
                raise ValueError(value)
            return d
        if kind == "date":
            v = str(value or "").strip()[:10]
            return date.fromisoformat(v) if v else None
        if kind == "ts":
            v = str(value or "").strip()
            return datetime.fromisoformat(v) if v else None
        if kind == "json":
            return value
        if kind == "b":
            return bool(value)
        if kind == "i":
            return int(value or 0)
    except (InvalidOperation, ValueError, TypeError):
        raise AppError("invalid_value", field) from None
    return "" if value is None else str(value)


def _from_db(kind, value):
    if kind == "d":
        return "" if value is None else format(value, "f")
    if kind == "date":
        return value.isoformat() if value else ""
    if kind == "ts":
        return value.isoformat(timespec="seconds") if value else ""
    if kind == "json":
        return value
    if kind == "b":
        return bool(value)
    if kind == "i":
        return int(value or 0)
    return value if value is not None else ""


class Store:
    def __init__(self, name: str) -> None:
        self.spec = SPECS[name]
        self.t = self.spec.table
        self.fields = self.spec.fields
        self.cols = {f: self.t.c[column_name(f)] for f in self.fields}
        # child lists ("lines", "capabilities"...): key -> (table, {field: column}, schema)
        self.children = {
            key: (
                self.spec.child_tables[key],
                {f: self.spec.child_tables[key].c[column_name(f)] for f in schema},
                schema,
            )
            for key, schema in self.spec.child_schemas().items()
        }

    # ------------------------------------------------------------ conversion

    def _row_out(self, r):
        m = r._mapping
        return {
            f: _from_db(k, m[self.cols[f]])
            for f, k in self.fields.items()
            if not (f in self.spec.sparse and m[self.cols[f]] is None)
        }

    @staticmethod
    def _default(kind):
        return kind[0] if isinstance(kind, tuple) else None

    def _values(self, row, full=False):
        """Column values of the fields present in `row`; full=True gives every column (missing = default),
        as multi-row INSERTs need the same columns in every row."""
        return {
            self.cols[f].name: _to_db(k, row.get(f, self._default(k)), f)
            for f, k in self.fields.items()
            if full or f in row
        }

    def _line_values(self, key, ln):
        _t, cols, schema = self.children[key]
        return {cols[f].name: _to_db(k, ln.get(f, self._default(k)), f) for f, k in schema.items()}

    # ------------------------------------------------------------ queries

    def _where_key(self, key_values, ci):
        key_values = list(key_values)
        if len(key_values) != len(self.spec.keys):
            # a composite key with a missing part would match the rows of every value of that part
            raise TypeError(f"{self.t.name}: the key {self.spec.keys} needs {len(self.spec.keys)} values")
        conds = [self.t.c.company_id == company_id()]
        for f, v in zip(self.spec.keys, key_values, strict=True):
            c = self.cols[f]
            if self.fields[f] != "s":
                conds.append(c == _to_db(self.fields[f], v, f))
            else:
                conds.append(func.lower(c) == str(v or "").lower() if ci else c == str(v or ""))
        return conds

    def _order(self):
        return [self.cols[f] for f in self.spec.order] + [self.t.c.id] if self.spec.order else [self.t.c.id]

    def _attach_lines(self, rows_by_id, s):
        for key, (lt, cols, schema) in self.children.items():
            for r in rows_by_id.values():
                r[key] = []
            if not rows_by_id:
                continue
            q = select(lt).where(lt.c.parent_id.in_(list(rows_by_id))).order_by(lt.c.parent_id, lt.c.line_no)
            for ln in s.execute(q):
                m = ln._mapping
                rows_by_id[m["parent_id"]][key].append({f: _from_db(k, m[cols[f]]) for f, k in schema.items()})

    def all(self, lines: bool = True, where: Where | None = None) -> list[dict[str, Any]]:
        """Every row of the company, in the table's default order."""
        s = database.current()
        q = select(self.t).where(self.t.c.company_id == company_id()).order_by(*self._order())
        if where is not None:
            q = q.where(*where(self.cols))
        result = s.execute(q).all()
        out = {r._mapping["id"]: self._row_out(r) for r in result}
        if lines:
            self._attach_lines(out, s)
        return list(out.values())

    def get(self, *key_values: Any, ci: bool = True) -> dict | None:
        """The row with this business key (case-insensitive by default), or None."""
        s = database.current()
        r = s.execute(select(self.t).where(*self._where_key(key_values, ci))).first()
        if r is None:
            return None
        out = {r._mapping["id"]: self._row_out(r)}
        self._attach_lines(out, s)
        return out[r._mapping["id"]]

    def get_for_update(self, *key_values: Any, ci: bool = True) -> dict | None:
        """get(), with the row locked (SELECT ... FOR UPDATE) until the end of the request's transaction.

        The way to read a record before a "check its status, then write" step: a second request doing the same
        waits here until the first one is committed, then reads the new status. Re-check the status on what this
        returns, never on a copy read before the lock."""
        s = database.current()
        r = s.execute(select(self.t).where(*self._where_key(key_values, ci)).with_for_update()).first()
        if r is None:
            return None
        out = {r._mapping["id"]: self._row_out(r)}
        self._attach_lines(out, s)
        return out[r._mapping["id"]]

    def update_if(
        self, key_values: Sequence[Any], expected: Mapping[str, Any], changes: Mapping[str, Any], ci: bool = True
    ) -> None:
        """UPDATE the fields `changes` of the row with this key only while its fields still have the `expected`
        values (a value, or a tuple / list / set of the values accepted), in one statement:
            store("sales_invoices").update_if([no], {"cStatus": "draft"}, {"cStatus": "posted"})
        AppError("conflict", <first expected field>, status=409) when no row matched (another request changed
        it first, or the key is unknown)."""
        s = database.current()
        conds = []
        for f, want in expected.items():
            kind = self.fields[f]
            wanted = [None if w is None else _to_db(kind, w, f) for w in _choices(want)]
            if kind == "s" and None in wanted:
                wanted.append("")  # an empty text is kept as "" (or NULL in older rows): None means either
            conds.append(_matches(self.cols[f], wanted))
        values = {self.cols[f].name: _to_db(self.fields[f], v, f) for f, v in changes.items()}
        # the key is case-insensitive (ci): never update two rows whose codes differ only in case
        ids = s.scalars(select(self.t.c.id).where(*self._where_key(key_values, ci)).limit(2)).all()
        if len(ids) > 1:
            raise ValueError(f"{self.t.name}: several rows match {list(key_values)} ignoring case; use ci=False")
        res = s.execute(update(self.t).where(self.t.c.id.in_(ids), *conds).values(**values)) if ids else None
        if res is None or res.rowcount != 1:
            raise AppError("conflict", next(iter(expected), None), status=409)

    def exists(self, where: Where) -> bool:
        """True when a row matches where(cols) -> list of conditions."""
        s = database.current()
        q = select(self.t.c.id).where(self.t.c.company_id == company_id(), *where(self.cols)).limit(1)
        return s.execute(q).first() is not None

    def count(self, where: Where | None = None) -> int:
        s = database.current()
        q = select(func.count()).select_from(self.t).where(self.t.c.company_id == company_id())
        if where is not None:
            q = q.where(*where(self.cols))
        return int(s.scalar(q) or 0)

    # ------------------------------------------------------------ writes

    def _id(self, row, ci=True):
        s = database.current()
        return s.scalar(select(self.t.c.id).where(*self._where_key([row.get(k) for k in self.spec.keys], ci)))

    def _write_lines(self, s, parent_id, row, replace=True):
        """Write the child lists present in `row` (all of them on an insert)."""
        for key, (lt, _cols, _schema) in self.children.items():
            if key not in row and replace:
                continue
            if replace:
                s.execute(delete(lt).where(lt.c.parent_id == parent_id))
            lines = [
                {"parent_id": parent_id, "line_no": i, **self._line_values(key, ln)}
                for i, ln in enumerate(row.get(key) or [], 1)
            ]
            if lines:
                s.execute(insert(lt).values(lines))

    def insert(self, row: dict[str, Any]) -> dict[str, Any]:
        s = database.current()
        new_id = s.execute(
            insert(self.t).values(company_id=company_id(), **self._values(row, full=True)).returning(self.t.c.id)
        ).scalar()
        self._write_lines(s, new_id, row, replace=False)
        return row

    def update(self, row: dict[str, Any], key_values: Sequence[Any] | None = None) -> dict[str, Any]:
        """Replace the row found by its business key (or key_values, when the key itself changed)."""
        s = database.current()
        keys = key_values if key_values is not None else [row.get(k) for k in self.spec.keys]
        rid = s.scalar(select(self.t.c.id).where(*self._where_key(keys, True)))
        if rid is None:
            raise KeyError(keys)
        s.execute(update(self.t).where(self.t.c.id == rid).values(**self._values(row)))
        self._write_lines(s, rid, row)
        return row

    def delete(self, row: Mapping[str, Any]) -> None:
        s = database.current()
        s.execute(delete(self.t).where(*self._where_key([row.get(k) for k in self.spec.keys], True)))

    def delete_where(self, where: Where) -> None:
        s = database.current()
        s.execute(delete(self.t).where(self.t.c.company_id == company_id(), *where(self.cols)))

    def clear(self) -> None:
        s = database.current()
        s.execute(delete(self.t).where(self.t.c.company_id == company_id()))

    def replace_all(self, rows: Iterable[dict[str, Any]]) -> None:
        """Empty the table and load these rows (seed, reset, migration from the JSON datasets)."""
        self.clear()
        if not rows:
            return
        s = database.current()
        cid = company_id()
        # Multi-row INSERT ... VALUES statements (one round trip each; executemany is slow with psycopg's
        # pipeline mode on some networks), in chunks to keep the statements a reasonable size.
        params = [{"company_id": cid, **self._values(r, full=True)} for r in rows]
        key_cols = [self.cols[k] for k in self.spec.keys]
        ids = {}
        for chunk in range(0, len(params), 500):
            part = params[chunk : chunk + 500]
            if not self.children:
                s.execute(insert(self.t).values(part))
                continue
            for r in s.execute(insert(self.t).values(part).returning(self.t.c.id, *key_cols)):
                ids[tuple(str(v).lower() for v in r[1:])] = r[0]
        for key, (lt, _cols, _schema) in self.children.items():
            lines = [
                {
                    "parent_id": ids[tuple(str(r.get(k) or "").lower() for k in self.spec.keys)],
                    "line_no": i,
                    **self._line_values(key, ln),
                }
                for r in rows
                for i, ln in enumerate(r.get(key) or [], 1)
            ]
            for chunk in range(0, len(lines), 500):
                s.execute(insert(lt).values(lines[chunk : chunk + 500]))


def _choices(want: Any) -> list[Any]:
    """The values accepted: a tuple / list / set of them, or one value. An empty collection is a mistake."""
    if isinstance(want, tuple | list | set | frozenset):
        if not want:
            raise ValueError("update_if: an empty collection of expected values matches nothing")
        return list(want)
    return [want]


def _matches(col: Any, values: list[Any]) -> ColumnElement[bool]:
    """col is one of `values`; None among them is IS NULL (= NULL is never true)."""
    known = list(dict.fromkeys(v for v in values if v is not None))
    conds = []
    if known:
        conds.append(col.in_(known) if len(known) > 1 else col == known[0])
    if len(known) < len(values):
        conds.append(col.is_(None))
    return conds[0] if len(conds) == 1 else or_(*conds)


def lock_row(table: Table, *where: ColumnElement[bool]) -> RowMapping | None:
    """SELECT ... FOR UPDATE of the row of `table` matching `where` (the tables of a repository.py), or None.

    The row stays locked until the end of the request's transaction: re-check the status on what this returns.
        row = lock_row(m.Reception.__table__, m.Reception.company_id == company_id(), m.Reception.no == no)"""
    return database.current().execute(select(table).where(*where).with_for_update()).mappings().first()


def update_if(
    table: Table,
    where: Sequence[ColumnElement[bool]],
    expected: Mapping[str, Any | Collection[Any]],
    values: Mapping[str, Any],
    field: str | None = None,
) -> None:
    """UPDATE `table` SET `values` WHERE `where` AND each column of `expected` (column name -> value, or a tuple /
    list / set of the values accepted; None is IS NULL) still has that value. Exactly one row must change, otherwise
    AppError("conflict", field, status=409): another request changed it first (a `where` matching several rows also
    raises it, and the request's transaction is rolled back with the error).
        update_if(t, [t.c.id == inv_id], {"status": "draft"}, {"status": "posted"}, field="cStatus")"""
    conds = list(where) + [_matches(table.c[col], _choices(want)) for col, want in expected.items()]
    res = database.current().execute(update(table).where(*conds).values(**values))
    if res.rowcount != 1:
        raise AppError("conflict", field, status=409)


# Store objects hold no data, only the description of their table (SPECS, module-level too): shared safely.
_stores: dict[str, Store] = {}


def store(name: str) -> Store:
    if name not in _stores:
        _stores[name] = Store(name)
    return _stores[name]
