"""The clock of the ERP: the one place the code reads the time (docs/decisions/0042).

    clock.utcnow()     the instant, aware, in UTC (what the timestamp columns keep)
    clock.now()        the same instant in the business time zone of the tenant (aware)
    clock.today()      the business day of the tenant (a date)

The business time zone is values.business_tz(): the tenant's branch, else its company, else ERP_TIMEZONE
(docs/decisions/0019, 0038 §2). Tests freeze and move the clock (the `clock` fixture of tests/conftest.py):

    clock.freeze(datetime(2026, 12, 1, 14, 0, tzinfo=UTC))
    clock.advance(timedelta(days=30))
    clock.reset()

A frozen clock is the whole process's (every thread), never a request's: it is for tests and scripts only. A naive
instant given to freeze() is read as UTC. Not on this clock (on purpose): the signature of the SES requests (AWS
refuses a skewed time) and the `now()` defaults of the database columns (written by PostgreSQL itself).
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

_frozen: list[datetime] = []  # [] = the real clock; [instant] = frozen at that instant


def _aware(at: datetime) -> datetime:
    return at.replace(tzinfo=UTC) if at.tzinfo is None else at.astimezone(UTC)


def utcnow() -> datetime:
    """The instant (aware, UTC): the frozen one in a test, else the real one."""
    return _frozen[0] if _frozen else datetime.now(UTC)


def now() -> datetime:
    """The instant in the business time zone of the tenant (aware)."""
    from .values import business_tz  # here: values imports this module

    return utcnow().astimezone(business_tz())


def today() -> date:
    """The business day of the tenant (the day a user sees on the screen)."""
    return now().date()


def freeze(at: datetime) -> datetime:
    """Stop the clock at `at` (naive: UTC) until reset(); returns the instant (aware, UTC)."""
    instant = _aware(at)
    _frozen[:] = [instant]
    return instant


def advance(delta: timedelta) -> datetime:
    """Move a frozen clock forward (a negative delta: back); freezes it at the real instant first when it runs."""
    return freeze(utcnow() + delta)


def frozen() -> bool:
    return bool(_frozen)


def reset() -> None:
    """Back to the real clock."""
    _frozen.clear()
