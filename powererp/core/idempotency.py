"""`Idempotency-Key` for the POST actions (docs/decisions/0042): a client that retries a call it is not sure went
through (a timeout, a lost answer) sends the same key and gets the first answer again instead of a second document.

    @bp.route("/api/sales-invoices/<int:no>/credit", methods=["POST"])
    @idempotent
    def sales_invoice_credit(no): ...

Without the header the route works as before. With it (1 to 255 printable ASCII characters, else 422 invalid_value on
`Idempotency-Key`), per company:
- a new key is claimed (in_progress) in a transaction of its own, then the route runs;
- the route's success answer (status < 400) is kept in the request's transaction: it is saved only with the change it
  answers; an error answer (the route's, or a commit refused) frees the key, so the same key can be sent again;
- the same key with the same request (method, path, query, body: request_hash) answers the kept answer again, with the
  header `Idempotent-Replayed: true`, and changes nothing;
- the same key with another request: 422 `idempotency_mismatch`; while the first call still runs: 409
  `idempotency_in_progress` (a claim older than STALE_AFTER is taken over: its request died).
Keys are purged KEEP_HOURS after they were claimed (purge(), a job of core/jobs.py); an expired key is new again.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from datetime import datetime, timedelta
from functools import wraps
from typing import Any, TypeVar, cast

from flask import Flask, Response, current_app, g, jsonify, request
from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert

from powererp import database
from powererp.models import IdempotencyKey

from . import clock, tenant
from .errors import AppError

HEADER = "Idempotency-Key"
REPLAYED = "Idempotent-Replayed"
MAX_KEY = 255
KEEP_HOURS = 48
STALE_AFTER = timedelta(minutes=10)

F = TypeVar("F", bound=Callable[..., Any])


def _valid(key: str) -> bool:
    return 0 < len(key) <= MAX_KEY and all(32 < ord(ch) < 127 for ch in key)


def request_hash() -> str:
    """SHA-256 of the method, the path, the query (sorted) and the body (JSON: its canonical form, else the bytes)."""
    query = sorted(request.args.items(multi=True))
    body = request.get_data(cache=True)
    try:
        canonical = json.dumps(json.loads(body), sort_keys=True, separators=(",", ":")).encode() if body else b""
    except ValueError:
        canonical = body
    head = json.dumps([request.method, request.path, query]).encode()
    return hashlib.sha256(head + b"\n" + canonical).hexdigest()


def _claim(company_id: int, key: str, digest: str) -> tuple[int, Any] | None:
    """Claim the key (None: the route runs), or the kept answer (status, body) to give again. 422 / 409 as above."""
    now = clock.utcnow()
    with database.session_scope() as s:
        claimed = s.execute(
            insert(IdempotencyKey)
            .values(company_id=company_id, key=key, request_hash=digest, status="in_progress", created_at=now)
            .on_conflict_do_nothing(constraint="uq_idempotency_keys_company_key")
            .returning(IdempotencyKey.id)
        ).first()
        if claimed is not None:
            return None
        row = s.execute(
            select(IdempotencyKey)
            .where(IdempotencyKey.company_id == company_id, IdempotencyKey.key == key)
            .with_for_update()
        ).scalar_one_or_none()
        if row is None:  # freed between the two statements: the caller sends it again
            raise AppError("idempotency_in_progress", HEADER, status=409)
        expired = row.created_at < now - timedelta(hours=KEEP_HOURS)
        stale = row.status == "in_progress" and row.created_at < now - STALE_AFTER
        if expired or (stale and row.request_hash == digest):
            s.execute(
                update(IdempotencyKey)
                .where(IdempotencyKey.company_id == company_id, IdempotencyKey.id == row.id)
                .values(
                    request_hash=digest,
                    status="in_progress",
                    created_at=now,
                    response_status=None,
                    response=None,
                    completed_at=None,
                )
            )
            return None
        if row.request_hash != digest:
            raise AppError("idempotency_mismatch", HEADER, status=422)
        if row.status == "done":
            return int(row.response_status or 200), row.response
        raise AppError("idempotency_in_progress", HEADER, status=409)


def _keep(company_id: int, key: str, response: Response) -> None:
    """The success answer, in the request's transaction (saved with the change, rolled back with it)."""
    database.current().execute(
        update(IdempotencyKey)
        .where(
            IdempotencyKey.company_id == company_id,
            IdempotencyKey.key == key,
            IdempotencyKey.status == "in_progress",
        )
        .values(
            status="done",
            response_status=response.status_code,
            response=response.get_json(silent=True) if response.is_json else None,
            completed_at=clock.utcnow(),
        )
    )


def release(company_id: int, key: str) -> None:
    """Free a claim whose request failed (own transaction): the client may send the key again."""
    with database.session_scope() as s:
        s.execute(
            delete(IdempotencyKey).where(
                IdempotencyKey.company_id == company_id,
                IdempotencyKey.key == key,
                IdempotencyKey.status == "in_progress",
            )
        )


def idempotent(view: F) -> F:
    """The route answers a retried `Idempotency-Key` with its first answer (see the top). POST action routes only."""

    @wraps(view)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        key = request.headers.get(HEADER)
        if key is None:
            return view(*args, **kwargs)
        key = key.strip()
        if not _valid(key):
            raise AppError("invalid_value", HEADER)
        company_id = tenant.company_id()
        kept = _claim(company_id, key, request_hash())
        if kept is not None:
            status, body = kept
            replay = jsonify(body) if body is not None else current_app.response_class(status=status)
            replay.status_code = status
            replay.headers[REPLAYED] = "true"
            return replay
        g._erp_idempotency = (company_id, key)
        response = current_app.make_response(view(*args, **kwargs))
        if response.status_code < 400:
            _keep(company_id, key, response)
        return response

    wrapper.idempotent = True  # type: ignore[attr-defined]
    return cast(F, wrapper)


def purge(now: datetime | None = None) -> int:
    """Delete the keys claimed more than KEEP_HOURS ago, every company (a platform job). Returns how many."""
    cutoff = (now or clock.utcnow()) - timedelta(hours=KEEP_HOURS)
    with database.session_scope() as s:
        return int(s.execute(delete(IdempotencyKey).where(IdempotencyKey.created_at < cutoff)).rowcount or 0)


def init_app(app: Flask) -> None:
    """Free the claim of a request that did not succeed. Register it before database.init_app: the hooks run in the
    reverse order, so this one sees the answer after the commit (a commit refused turns it into a 409 / 500)."""

    @app.after_request
    def _settle(response: Response) -> Response:
        claim = g.pop("_erp_idempotency", None)
        if claim is not None and response.status_code >= 400:
            release(*claim)
        return response

    @app.teardown_request
    def _left(_exc: BaseException | None) -> None:
        claim = g.pop("_erp_idempotency", None)  # only when _settle did not run (an error in another hook)
        if claim is not None:
            release(*claim)
