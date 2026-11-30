# 0003 - Lock a document before checking its status, then re-check it

- **Status:** Accepted
- **Date:** 2026-11-29
- **Decided by:** user (fix all review findings), orchestrator

## Context
Several flows read a document, check its status and then write (post a sales invoice, receive a reception, close a
stock count, release / close a production order, match a supplier invoice). Two requests doing it at the same time
both saw the old status and both wrote: a document posted twice, stock moved twice. PostgreSQL runs at READ
COMMITTED, so nothing stopped it.

## Decision
A "check status, then write" flow locks the parent row first and checks the status on what the locked read
returns, in the transaction of the request (`powererp.database.current()`). The primitives are in `powererp/store.py`:

- `store(name).get_for_update(*key_values, ci=True) -> dict | None`: `get()` with `SELECT ... FOR UPDATE` on the
  parent row (then its child lists). The row stays locked until the request's transaction ends; a second request
  waits, then reads the new status.
- `lock_row(table, *where) -> RowMapping | None`: the same for the tables of a module's `repository.py`
  (e.g. `powererp.models.purchasing`).
- `store(name).update_if(key_values, expected, changes, ci=True) -> None`: one
  `UPDATE ... WHERE key AND field = :expected` (an expected value may be a tuple / list / set of accepted values);
  no row changed -> `AppError("conflict", <first expected field>, status=409)`.
- `update_if(table, where, expected, values, field=None) -> None`: the same on a plain table (column names).

```python
inv = store("sales_invoices").get_for_update(no)        # lock first
if inv is None: raise NotFound()
if inv["cStatus"] != "draft": raise AppError("not_draft", "cStatus")   # re-check on the locked copy
... write ...
```

Also: a database error, raised by a statement (`@app.errorhandler(DBAPIError)` in `powererp/core/errors.py`) or
by the commit at the end of the request, answers 409 `{"error": "conflict"}` when another transaction caused it
(`is_conflict`: SQLSTATE 23505 unique violation, 40001 serialization failure, 40P01 deadlock, 55P03 lock not
available) or 500 `{"error": "server_error"}`; the request's session is rolled back, and the audit hook still runs
(it records nothing for an error status). `update_if`: `None` as an expected value is `IS NULL` (on a text field:
NULL or ""), an empty collection is a `ValueError`, and a case-insensitive key matching several rows is a
`ValueError` before anything is updated.

## Rejected alternatives
- SERIALIZABLE isolation for every request: every flow would need a retry loop; more aborts than needed.
- Advisory locks per document (like `powererp.stock.lock_product`): an extra key scheme to keep in sync; the row
  lock is the document itself. Advisory locks stay for the stock balances, which have no single row to lock.
- Checking the status in the service on the copy read before the write: that is the race being fixed.

## Consequences
Module developers (receptions, counts, invoices, production orders) call `get_for_update` / `lock_row` in their
repository or service before the status check, or `update_if` for a plain status change. Lock the parent before
any stock movement of the same flow, always in the same order (document, then products), to avoid deadlocks.
A composite key passed with a missing part is now a `TypeError` (it used to match every value of that part), and
a value that is not of its column's kind is `AppError("invalid_value", field)` instead of a 500.
