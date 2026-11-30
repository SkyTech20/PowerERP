"""Spreadsheet exports (.xlsx): values that are safe to put in a cell.

A text that starts with = + - @ (or a tab / carriage return before one) is read by Excel / LibreOffice as a formula
("formula injection": =HYPERLINK(...), =cmd|...). Every export of text the users typed (audit log, personal data,
traceability...) passes its cells through cell() / row(): such a text gets a leading apostrophe, which the
spreadsheet shows as plain text (docs/decisions/0014).
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def cell(value: Any) -> Any:
    """The value as written in a cell: a text that a spreadsheet would run as a formula starts with "'";
    numbers, dates and None are kept as they are."""
    if isinstance(value, str) and value.startswith(FORMULA_START):
        return "'" + value
    return value


def row(values: Iterable[Any]) -> list[Any]:
    """A line of cells (cell() of each value), for Worksheet.append()."""
    return [cell(v) for v in values]


__all__ = ["FORMULA_START", "cell", "row"]
