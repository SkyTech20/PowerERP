"""The outbox (docs/decisions/0042): what must happen after a business change (a mail, a call to another system, the
work of another module) is written as an event in the same transaction as the change, then done by the dispatcher.
The change and its event are saved together or not at all; a failure of the work never undoes the change.

    outbox.publish("sales.invoice_posted", {"invoice": "1042"})       in the transaction of the change
    c.get("outbox_handlers").register("sales.invoice_posted", handler) at registration (one handler per type)

- The dispatcher (OutboxDispatcher.run_once, a job of core/jobs.py) takes the due pending events, oldest first, each
  in a transaction of its own with its row locked (FOR UPDATE SKIP LOCKED: two dispatchers never take the same event),
  and calls the handler of its type under the event's company (tenant.use) and correlation id (correlation.use). The
  handler's database writes are saved with the event marked published.
- A handler that raises: its writes are rolled back (a savepoint), the event keeps attempts + 1, last_error and a next
  attempt after a backoff (30 s, 1, 2, 4... min, at most 1 h); after MAX_ATTEMPTS it is failed (the failed list,
  failed()); retry() puts a failed event back. An event of a type without a handler fails the same way.
- At least once: a handler may run again for the same event (a crash after its external call); it deduplicates on the
  event id. Events are not ordered across retries.
- Published events are purged after PUBLISHED_DAYS (purge(), a job); failed ones are kept until retried.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import and_, delete, select, update

from powererp import database
from powererp.models import OutboxEvent

from . import clock, correlation, tenant
from .errors import NotFound

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 8
BACKOFF_FIRST = timedelta(seconds=30)
BACKOFF_MAX = timedelta(hours=1)
PUBLISHED_DAYS = 7
MAX_ERROR = 1000  # characters kept of the last error


@dataclass(frozen=True)
class Event:
    """What a handler receives."""

    id: int
    company_id: int
    type: str
    payload: dict[str, Any]
    correlation_id: str
    attempts: int  # the attempts before this one


Handler = Callable[[Event], None]


class OutboxHandlers:
    """The handler of each event type (container "outbox_handlers")."""

    def __init__(self) -> None:
        self._handlers: dict[str, Handler] = {}

    def register(self, event_type: str, handler: Handler) -> None:
        if event_type in self._handlers:
            raise ValueError(f"outbox: a handler of {event_type!r} is registered already")
        self._handlers[event_type] = handler

    def unregister(self, event_type: str) -> None:
        self._handlers.pop(event_type, None)

    def get(self, event_type: str) -> Handler | None:
        return self._handlers.get(event_type)

    def types(self) -> list[str]:
        return sorted(self._handlers)


def publish(event_type: str, payload: dict[str, Any] | None = None, company_id: int | None = None) -> int:
    """Write an event in the current transaction (the request's, or the unit_of_work's), for the tenant's company
    unless given; returns its id. The payload must be JSON (ids and numbers as text, as the API)."""
    if not event_type or len(event_type) > 80:
        raise ValueError("outbox: the event type is 1 to 80 characters")
    now = clock.utcnow()
    row = OutboxEvent(
        company_id=company_id if company_id is not None else tenant.company_id(),
        type=event_type,
        payload=payload or {},
        correlation_id=correlation.current(),
        status="pending",
        attempts=0,
        last_error="",
        created_at=now,
        next_attempt_at=now,
    )
    s = database.current()
    s.add(row)
    s.flush()
    return int(row.id)


def backoff(attempts: int) -> timedelta:
    """The wait before the next attempt after `attempts` failed ones (1: 30 s, 2: 1 min, 3: 2 min... at most 1 h)."""
    return min(BACKOFF_FIRST * (2 ** max(0, attempts - 1)), BACKOFF_MAX)


def view(row: OutboxEvent) -> dict[str, Any]:
    def at(value: datetime | None) -> str | None:
        return value.isoformat(timespec="seconds") if value is not None else None

    return {
        "id": row.id,
        "type": row.type,
        "payload": row.payload,
        "status": row.status,
        "attempts": row.attempts,
        "lastError": row.last_error,
        "correlationId": row.correlation_id,
        "createdAt": at(row.created_at),
        "nextAttemptAt": at(row.next_attempt_at),
        "publishedAt": at(row.published_at),
    }


class OutboxDispatcher:
    """Sends the due events to their handlers (container "outbox")."""

    def __init__(self, handlers: OutboxHandlers, max_attempts: int = MAX_ATTEMPTS) -> None:
        self.handlers, self.max_attempts = handlers, max_attempts

    # ---------------------------------------------------------------- the job
    def run_once(self, limit: int = 100) -> dict[str, int]:
        """Handle at most `limit` due events, one transaction each. Returns the counts: published, retried, failed."""
        counts = {"published": 0, "retried": 0, "failed": 0}
        for _ in range(limit):
            outcome = self._one()
            if outcome is None:
                break
            counts[outcome] += 1
        return counts

    def _one(self) -> str | None:
        now = clock.utcnow()
        with database.unit_of_work() as s:
            row = self._next_due(now)
            if row is None:
                return None
            event = Event(row.id, row.company_id, row.type, dict(row.payload or {}), row.correlation_id, row.attempts)
            handler = self.handlers.get(row.type)
            error = ""
            try:
                if handler is None:
                    raise LookupError(f"no handler for {row.type!r}")
                with s.begin_nested(), tenant.use(row.company_id), correlation.use(row.correlation_id or None):
                    handler(event)
            except Exception as exc:  # the handler's failure is the event's, never the dispatcher's
                error = f"{type(exc).__name__}: {exc}"[:MAX_ERROR]
                logger.warning("outbox: event %s (%s) failed: %s", event.id, event.type, error)
            mine = and_(OutboxEvent.id == event.id, OutboxEvent.company_id == event.company_id)
            if not error:
                s.execute(update(OutboxEvent).where(mine).values(status="published", published_at=clock.utcnow()))
                return "published"
            attempts = event.attempts + 1
            failed = attempts >= self.max_attempts
            s.execute(
                update(OutboxEvent)
                .where(mine)
                .values(
                    attempts=attempts,
                    last_error=error,
                    status="failed" if failed else "pending",
                    next_attempt_at=now + backoff(attempts),
                )
            )
            return "failed" if failed else "retried"

    @staticmethod
    def _next_due(now: datetime) -> OutboxEvent | None:
        """The oldest due pending event of any company, locked (a platform job: every company)."""
        return (
            database.current()
            .scalars(
                select(OutboxEvent)
                .where(OutboxEvent.status == "pending", OutboxEvent.next_attempt_at <= now)
                .order_by(OutboxEvent.next_attempt_at, OutboxEvent.id)
                .limit(1)
                .with_for_update(skip_locked=True)
            )
            .first()
        )

    @staticmethod
    def purge(now: datetime | None = None) -> int:
        """Delete the events published more than PUBLISHED_DAYS ago, every company (a platform job)."""
        cutoff = (now or clock.utcnow()) - timedelta(days=PUBLISHED_DAYS)
        with database.session_scope() as s:
            done = delete(OutboxEvent).where(OutboxEvent.status == "published", OutboxEvent.published_at < cutoff)
            return int(s.execute(done).rowcount or 0)

    # ---------------------------------------------------------------- the failed list (the tenant's company)
    @staticmethod
    def failed(limit: int = 100) -> list[dict[str, Any]]:
        rows = database.current().scalars(
            select(OutboxEvent)
            .where(OutboxEvent.company_id == tenant.company_id(), OutboxEvent.status == "failed")
            .order_by(OutboxEvent.id.desc())
            .limit(limit)
        )
        return [view(r) for r in rows]

    @staticmethod
    def retry(event_id: int) -> dict[str, Any]:
        """Put a failed event of the tenant's company back in the queue, its attempts at 0 (an event that is not
        failed is left as it is). 404 not_found."""
        s = database.current()
        mine = and_(OutboxEvent.company_id == tenant.company_id(), OutboxEvent.id == event_id)
        s.execute(
            update(OutboxEvent)
            .where(mine, OutboxEvent.status == "failed")
            .values(status="pending", attempts=0, next_attempt_at=clock.utcnow())
        )
        row = s.scalars(select(OutboxEvent).where(mine).execution_options(populate_existing=True)).first()
        if row is None:
            raise NotFound()
        return view(row)
