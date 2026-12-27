"""Parsing and formatting of the values typed in the screens or sent by SkyAI.

Numbers are typed in many ways ("$12.50", "12,50 $", "1 234.5"); the API keeps them as text ("12.50").
"""

from __future__ import annotations

import math
import os
import re
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Context, Decimal, InvalidOperation
from functools import lru_cache
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from . import clock
from .errors import AppError

MAX_INT = 2**31 - 1  # the largest number of an integer column
MAX_ID = 2**63 - 1  # the largest row id
MAX_DIGITS = 60  # of an amount, MAX_WHOLE of them before its decimals: what _CTX can quantize
MAX_WHOLE = 40

TRUE_VALUES = (True, "true", "True", 1, "1", "on", "yes")

# Wide enough for any amount quantized to 8 decimals (the default context has 28 digits).
_CTX = Context(prec=60, rounding=ROUND_HALF_UP)
# A float is first rounded to 8 decimals: it absorbs the binary error of a computed value (0.7 * 0.15 is
# 0.10499999999999998) the same way for positive and negative values, before the real rounding.
_FLOAT_NOISE = Decimal("1e-8")


def text(value: Any) -> str:
    """Any incoming value as a trimmed string (None -> "", booleans -> "true" / "false")."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value).strip()


def decimal_text(value: Any, default: str | None = "0") -> str | None:
    """Only the number of a typed amount ("$12.50", "12,50 $", "1 234.5") as "12.50"; `default` when there is none."""
    s = re.sub(r"[^\d,.\-]", "", text(value))
    neg = s.startswith("-")
    s = s.replace("-", "")
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".") if s.rfind(",") > s.rfind(".") else s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".") if s.count(",") == 1 else s.replace(",", "")
    if s.count(".") > 1:
        cut = s.rfind(".")
        s = s[:cut].replace(".", "") + s[cut:]
    if not re.search(r"\d", s):
        return default
    return ("-" if neg else "") + s


def number(value: Any, default: float = 0.0) -> float:
    try:
        return float(decimal_text(value, "") or "")
    except (TypeError, ValueError, AttributeError):
        return default


def to_decimal(value: Any, field: str | None = None) -> Decimal:
    """A Decimal of a number (int, float, Decimal) or of a typed amount (decimal_text); 0 when there is none.
    A number too large to be an amount (more than the 60 digits of the context) is AppError("invalid_value", field).
    """
    if isinstance(value, Decimal):
        return value if value.is_finite() else Decimal(0)
    if isinstance(value, bool):
        return Decimal(int(value))
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            return Decimal(0)
        return _quantize(Decimal(repr(value)), _FLOAT_NOISE, field)
    try:
        d = Decimal(decimal_text(value, "") or "0")
    except (InvalidOperation, ValueError):
        return Decimal(0)
    return d if d.is_finite() else Decimal(0)


def readable(value: str) -> bool:
    """A text PostgreSQL can keep or compare: no NUL character, no lone surrogate (half of an emoji)."""
    if "\x00" in value:
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def int_in(value: Any, field: str, highest: int = MAX_INT) -> int:
    """A whole number sent by a client (a page, an id...): 422 invalid_value/<field> when it is not one or is over
    `highest`."""
    try:
        out = int(text(value))
    except ValueError:
        raise AppError("invalid_value", field) from None
    if abs(out) > highest:
        raise AppError("invalid_value", field)
    return out


def _quantize(d: Decimal, exp: Decimal, field: str | None) -> Decimal:
    try:
        return _CTX.quantize(d, exp)
    except InvalidOperation:  # more digits than the context holds (1e52 with 8 decimals, 1E+70...)
        raise AppError("invalid_value", field) from None


def round_half_up(value: Any, places: int = 2, field: str | None = None) -> Decimal:
    """`value` (see to_decimal) rounded to `places` decimals, half away from zero: 0.125 -> 0.13,
    -0.125 -> -0.13, -2.345 -> -2.35. A zero result is never negative. Too large: AppError("invalid_value", field).
    """
    d = _quantize(to_decimal(value, field), Decimal(1).scaleb(-places), field)
    return d if d != 0 else abs(d)


def boolean(value: Any) -> bool:
    return value in TRUE_VALUES


def money(value: Any, field: str | None = None) -> str:
    """An amount with 2 decimals, from anything typed ("$12.5" -> "12.50"), rounded half up."""
    return f"{round_half_up(value, 2, field):.2f}"


def qty_text(value: Any) -> str:
    """A quantity of a document line: "12" or "12.50"."""
    q = round_half_up(value, 2)
    return f"{q:.0f}" if q == q.to_integral_value() else f"{q:.2f}"


def quantity(v: Any) -> str:
    """A stock quantity as text: "12", "12.5", "0.125" (4 decimals at most, rounded half up)."""
    q = round_half_up(v, 4)
    return f"{q:.0f}" if q == q.to_integral_value() else f"{q:.4f}".rstrip("0").rstrip(".")


def amount(v: Any) -> str:
    """A calculated amount, rounded half up (away from zero) to 2 decimals: "-0.13" for -0.125."""
    return f"{round_half_up(v, 2):.2f}"


def unit_cost(v: Any) -> str:
    """A unit cost (4 decimals rounded half up, trailing zeros removed down to 2)."""
    s = f"{round_half_up(v, 4):.4f}"
    return s[:-2] if s.endswith("00") else s.rstrip("0")


# ---------------------------------------------------------------- business clock (docs/decisions/0019)
DEFAULT_TIMEZONE = "America/Toronto"


@lru_cache(maxsize=8)
def _zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo(DEFAULT_TIMEZONE)


def business_tz() -> ZoneInfo:
    """The time zone of the business dates, whatever the server's clock is set to (a container runs in UTC): the
    tenant's (its branch's, else its company's: Canada spans six zones, docs/decisions/0038 §2), else ERP_TIMEZONE
    (America/Toronto by default). An unknown name falls back to the default."""
    from . import tenant  # here: tenant reads the database, values is imported everywhere

    return _zone(tenant.timezone() or os.environ.get("ERP_TIMEZONE") or DEFAULT_TIMEZONE)


def _clock() -> datetime:
    """The instant (UTC) of the ERP's clock (core/clock.py: the tests freeze it there, or patch this function)."""
    return clock.utcnow()


def now_local() -> datetime:
    """The wall-clock time of the business, naive (no offset): what the documents keep (dReleased, dAt...)."""
    return _clock().astimezone(business_tz()).replace(tzinfo=None, microsecond=0)


def filter_day(value: Any, field: str) -> str:
    """A date filter of a report or a card (?from=, ?to=): "" when empty, else exactly YYYY-MM-DD (anything else,
    trailing text included: 422 invalid_date on `field`)."""
    raw = text(value)
    if not raw:
        return ""
    try:
        if len(raw) != 10:
            raise ValueError(raw)
        return date.fromisoformat(raw).isoformat()
    except ValueError:
        raise AppError("invalid_date", field) from None


def today_date() -> date:
    """Today in the business time zone (the date a user sees on the screen, decision 0016's localDate)."""
    return now_local().date()


def today() -> str:
    """Today in the business time zone, as YYYY-MM-DD."""
    return today_date().isoformat()


def now() -> str:
    """Now in the business time zone, as YYYY-MM-DDTHH:MM:SS (no offset)."""
    return now_local().isoformat(timespec="seconds")
