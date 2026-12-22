"""The stale check of the documents (decision 0041 §11.2): optimistic concurrency with a version number.

A document has `iVersion` (1 when created, + 1 on each change it accepts). A client that read version n sends it
back with its change, in the body (`"iVersion": n`) or in the header `If-Match: "n"` (the `ETag` of the read; `W/"n"`
and a bare `n` are read too, `*` means "any version"). When the document's version is no longer n the change is
refused with 409 `stale_version` (`field` iVersion, `detail` the current version): another request changed it
first; read it again. A route that does not require the version (the existing `/api` routes, so the screens keep
working) checks it only when it is sent; the Sales v2 actions require it (422 `required/iVersion`).

The check is made on the row read locked (`get_for_update`, decision 0003), so two writers that both sent n cannot
both pass. No Flask here: the route passes the header (powererp.core.http.if_match()).
"""

from __future__ import annotations

import re
from collections.abc import Mapping, MutableMapping
from typing import Any

from .errors import AppError

FIELD = "iVersion"
HEADER = "If-Match"
_ETAG = re.compile(r'^(?:W/)?"?(\d{1,18})"?$')


def parse_if_match(value: str | None) -> int | None:
    """The version of an If-Match header: None when absent, empty or `*`; 422 invalid_value/If-Match otherwise."""
    raw = (value or "").strip()
    if not raw or raw == "*":
        return None
    m = _ETAG.match(raw)
    if m is None:
        raise AppError("invalid_value", HEADER)
    return int(m.group(1))


def expected(payload: Mapping[str, Any] | None = None, if_match: str | None = None) -> int | None:
    """The version the client read: the If-Match header, else the body's iVersion; None when neither is sent.
    Both sent and different: 422 invalid_value/iVersion (the client contradicts itself)."""
    header = parse_if_match(if_match)
    body: int | None = None
    raw = (payload or {}).get(FIELD)
    if raw is not None and str(raw).strip() != "":
        try:
            body = int(str(raw).strip())
        except ValueError:
            raise AppError("invalid_value", FIELD) from None
        if body < 0:
            raise AppError("invalid_value", FIELD)
    if header is not None and body is not None and header != body:
        raise AppError("invalid_value", FIELD, detail=f"{HEADER} {header} != {FIELD} {body}")
    return header if header is not None else body


def current(row: Mapping[str, Any]) -> int:
    """The version of a stored row (0 for a row written before the column existed)."""
    try:
        return int(row.get(FIELD) or 0)
    except (TypeError, ValueError):
        return 0


def check(row: Mapping[str, Any], sent: int | None, required: bool = False) -> None:
    """Refuse a change made from another version than the row's: 409 stale_version (detail = the current one).
    sent None: nothing to check, unless required (422 required/iVersion)."""
    if sent is None:
        if required:
            raise AppError("required", FIELD)
        return
    now = current(row)
    if now != sent:
        raise AppError("stale_version", FIELD, status=409, detail=str(now))


def bump(row: MutableMapping[str, Any]) -> int:
    """The row's next version, set on it (a new row: 1)."""
    row[FIELD] = current(row) + 1
    return int(row[FIELD])


def etag(version: int) -> str:
    """The ETag header of a version: "3" (what If-Match sends back)."""
    return f'"{int(version)}"'
