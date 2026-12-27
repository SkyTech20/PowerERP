"""HTTP helpers shared by the API modules."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from flask import Response, jsonify, request

from . import versioning
from .errors import AppError
from .values import readable, text


def json_payload() -> dict[str, Any]:
    """The JSON object of the request body (400 invalid_body otherwise). A text PostgreSQL cannot keep (values.readable),
    at any depth, is 422 invalid_value on the field that holds it."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise AppError("invalid_body")
    for field, value in data.items():
        if not readable(field):
            raise AppError("invalid_value")
        left = [value]
        while left:
            v = left.pop()
            if isinstance(v, str):
                if not readable(v):
                    raise AppError("invalid_value", field)
            elif isinstance(v, dict):
                left += [*v.keys(), *v.values()]
            elif isinstance(v, list):
                left += v
    return data


def query_args() -> Mapping[str, str]:
    """The parameters of the query string, 422 invalid_value/<name> for a text PostgreSQL cannot read (?q=%00)."""
    for name, value in request.args.items():
        if not readable(value):
            raise AppError("invalid_value", name if readable(name) else None)
    return request.args


def require(payload: dict[str, Any], *fields: str) -> None:
    """422 required/<field> for the first empty field."""
    for f in fields:
        if not text(payload.get(f)):
            raise AppError("required", f)


def if_match() -> str | None:
    """The If-Match header of the request (the version a change was made from, powererp.core.versioning)."""
    return request.headers.get(versioning.HEADER)


def versioned(row: Mapping[str, Any], status: int = 200) -> tuple[Response, int]:
    """The JSON of a versioned document with its ETag (its iVersion: what If-Match sends back)."""
    response = jsonify(row)
    response.headers["ETag"] = versioning.etag(versioning.current(row))
    return response, status
