"""The correlation id of the work being done (docs/decisions/0042): one id that ties together the request, its audit
rows, the outbox events it wrote and the work those events start.

- Every request has one: the caller's `X-Request-Id` header when it is a usable id (1 to 128 characters among
  letters, digits and `._:-`), else a new one (32 hex characters). The answer carries it back in `X-Request-Id`,
  errors included, so a support request can quote it.
- Outside a request (a job, the outbox dispatcher) `use(id)` sets it for a block; current() is "" when there is none.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from flask import Flask, Response, g, has_request_context, request

HEADER = "X-Request-Id"
MAX_LENGTH = 128
_VALID = re.compile(r"[A-Za-z0-9._:\-]{1,128}")
_job: ContextVar[str] = ContextVar("powererp_correlation", default="")


def new_id() -> str:
    return uuid.uuid4().hex


def usable(value: str | None) -> bool:
    """A caller's id is kept as is only when it is short and plain (it goes to logs and to the answer's headers)."""
    return bool(value) and _VALID.fullmatch(value or "") is not None


def current() -> str:
    """The id of the block (use()), else the request's, else ""."""
    job = _job.get()
    if job:
        return job
    if has_request_context():
        return str(g.get("_erp_request_id") or "")
    return ""


@contextmanager
def use(correlation_id: str | None = None) -> Iterator[str]:
    """Work under this id inside the block (a new one when none is given): jobs, the outbox dispatcher, scripts."""
    cid = correlation_id if correlation_id and usable(correlation_id) else new_id()
    token = _job.set(cid)
    try:
        yield cid
    finally:
        _job.reset(token)


def init_app(app: Flask) -> None:
    """Read (or make) the id before anything else of the request, give it back on every answer. Call it before the
    modules register their own hooks: the guard's refusals are then logged with the id."""

    @app.before_request
    def _take() -> None:
        sent = request.headers.get(HEADER, "").strip()
        g._erp_request_id = sent if usable(sent) else new_id()

    @app.after_request
    def _give(response: Response) -> Response:
        cid = g.get("_erp_request_id")
        if cid:
            response.headers[HEADER] = cid
        return response
