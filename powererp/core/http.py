"""HTTP helpers shared by the API modules."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from flask import Response, jsonify, request

from . import versioning
from .errors import AppError
from .values import text


def json_payload() -> dict[str, Any]:
    """The JSON object of the request body (400 invalid_body otherwise)."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise AppError("invalid_body")
    return data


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
